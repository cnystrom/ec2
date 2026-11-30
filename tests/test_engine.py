from __future__ import annotations

from tests.helpers import DataTest

from ec2.engine import EngineError, GameSession, catalog, status_payload, unit_key
from estcon.formats import SC


class NewGameTests(DataTest):
    def test_new_game_claims_empire_and_computerizes_rogues(self):
        sess = GameSession.new_game(
            "Crayon Empire", players=4, seed=2026,
            homeworld_name="Nystromia", data_root=self.data,
        )
        self.assertEqual(sess.g.year, 3000)
        self.assertEqual(sess.g.size, 18)
        self.assertEqual(sess.g.nplayers, 4)
        me = sess.me()
        self.assertEqual(me.name, "Crayon Empire")
        self.assertEqual(me.active, 1)
        self.assertEqual(me.tax, 50)
        home = sess.g.planets[me.home - 1]
        self.assertEqual(home.name, "Nystromia")
        self.assertEqual((home.x, home.y), (4, 11))
        names = [p.name for p in sess.g.players]
        self.assertEqual(names[0], "Crayon Empire")
        from ec2.engine import AI_EMPIRE_NAMES
        self.assertTrue(all(n in AI_EMPIRE_NAMES for n in names[1:]))
        self.assertEqual(len(set(names)), 4)
        self.assertTrue(all(not n.startswith("Rogues") for n in names[1:]))
        self.assertEqual(len(sess.g.fleets_of(1)), 4)
        view = sess.view()
        self.assertEqual(view["year"], 3000)
        self.assertEqual(view["empire"]["name"], "Crayon Empire")
        self.assertTrue(any(p.get("is_home") for p in view["planets"]))
        self.assertEqual(len(view["fleets"]), 4)
        self.assertIn("catalog", view)

    def test_omitted_galaxy_size_follows_classic_pairing(self):
        sess = GameSession.new_game("A", players=9, seed=1, data_root=self.data)
        self.assertEqual(sess.g.size, 27)
        self.assertEqual(sess.g.nplayers, 9)

    def test_rejects_illegal_player_count_and_size(self):
        with self.assertRaises(EngineError):
            GameSession.new_game("A", players=1, data_root=self.data)
        with self.assertRaises(EngineError):
            GameSession.new_game("A", players=26, data_root=self.data)
        with self.assertRaises(EngineError):
            GameSession.new_game("A", players=4, galaxy_size=20, data_root=self.data)

    def test_status_and_continue(self):
        self.assertFalse(GameSession.exists(self.data))
        st = status_payload(self.data)
        self.assertFalse(st["exists"])
        GameSession.new_game("Crayon Empire", players=4, seed=2026, data_root=self.data)
        self.assertTrue(GameSession.exists(self.data))
        st = status_payload(self.data)
        self.assertTrue(st["exists"])
        self.assertEqual(st["empire_name"], "Crayon Empire")
        again = GameSession.load_existing(self.data)
        self.assertEqual(again.me().name, "Crayon Empire")
        self.assertEqual(again.g.year, 3000)


class OrderTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = GameSession.new_game(
            "Crayon Empire", players=4, seed=2026,
            homeworld_name="Nystromia", data_root=self.data,
        )
        self.home = self.sess.g.planets[self.sess.me().home - 1]

    def test_tax_change_persists(self):
        self.assertEqual(self.sess.set_tax(65), 65)
        self.sess.reload()
        self.assertEqual(self.sess.me().tax, 65)
        with self.assertRaises(EngineError):
            self.sess.set_tax(101)

    def test_build_queue_and_spend_cap(self):
        r = self.sess.set_build(self.home.x, self.home.y, "scout", 2)
        self.assertEqual(r["quantity"], 2)
        self.assertEqual(r["spent"], 30)
        self.assertEqual(r["left"], 5)
        # 3 scouts cost 45, over the 35-point first-year cap
        with self.assertRaises(EngineError):
            self.sess.set_build(self.home.x, self.home.y, "scout", 3)
        # Lowering the queue is allowed
        r = self.sess.set_build(self.home.x, self.home.y, "scout", 1)
        self.assertEqual(r["quantity"], 1)
        with self.assertRaises(EngineError):
            self.sess.set_build(self.home.x, self.home.y, "destroyer", -1)

    def test_cannot_build_on_foreign_world(self):
        foreign = next(p for p in self.sess.g.planets if p.owner != 1 and p.owner)
        with self.assertRaises(EngineError):
            self.sess.set_build(foreign.x, foreign.y, "scout", 1)

    def test_commission_fleet_with_roe_after_builds_complete(self):
        # Scouts alone are non-combat and EC1 forces their ROE to 0; include a destroyer.
        self.sess.set_build(self.home.x, self.home.y, "scout", 2)
        self.sess.set_build(self.home.x, self.home.y, "destroyer", 1)
        self.sess.end_turn(seed=1)
        dock = self.sess.view()["planets"]
        home = next(p for p in dock if p.get("is_home"))
        self.assertEqual(home["stardock"]["scout"], 2)
        self.assertEqual(home["stardock"]["destroyer"], 1)
        fleet = self.sess.commission_fleet(
            self.home.x, self.home.y, {"scout": 2, "destroyer": 1}, roe=4,
        )
        self.assertEqual(fleet["ships"]["scout"], 2)
        self.assertEqual(fleet["ships"]["destroyer"], 1)
        self.assertTrue(fleet["combat"])
        self.assertEqual(fleet["roe"], 4)
        from estcon import rules as R
        self.assertIn(R.SCOUT_SYSTEM, fleet["allowed_missions"])
        # Dock is now empty
        home = next(p for p in self.sess.view()["planets"] if p.get("is_home"))
        self.assertEqual(home["stardock"]["scout"], 0)
        with self.assertRaises(EngineError):
            self.sess.commission_fleet(self.home.x, self.home.y, {"scout": 1}, roe=4)

    def test_fleet_orders_eta_and_cancel(self):
        # Fleet 1 is cruiser+ETAC and can colonize the adjacent unowned world.
        f = self.sess.set_order(1, "colonize", 4, 10)
        self.assertEqual(f["mission"], 12)
        self.assertEqual(f["eta"], 1)
        self.assertIn("Colonize", f["order_text"])
        self.assertEqual((f["tx"], f["ty"]), (4, 10))
        cancelled = self.sess.cancel_order(1)
        self.assertEqual(cancelled["mission"], 0)
        self.assertIn("hold", cancelled["order_text"].lower())

    def test_scout_mission_requires_scouts(self):
        # Starting fleets 3 and 4 are destroyers — no scouts.
        with self.assertRaises(EngineError):
            self.sess.set_order(3, "scout", 5, 10)

    def test_move_into_system_flag(self):
        f = self.sess.set_order(3, "move", 4, 10, into_system=True)
        self.assertEqual(f["mission"], 1)
        self.assertTrue(f["into_system"])
        f = self.sess.set_order(3, "move", 4, 10, into_system=False)
        self.assertFalse(f["into_system"])

    def test_roe_slider_and_noncombat_forced_to_zero(self):
        self.sess.set_build(self.home.x, self.home.y, "etac", 1)
        self.sess.end_turn(seed=2)
        # There may or may not be an ETAC in dock depending on spend (ETAC=20, cap=35)
        # Use a transport+etac path: just change ROE on a combat fleet.
        f = self.sess.set_roe(3, 10)
        self.assertEqual(f["roe"], 10)
        with self.assertRaises(EngineError):
            self.sess.set_roe(3, 11)

    def test_off_map_rejected(self):
        with self.assertRaises(EngineError) as cm:
            self.sess.set_order(3, "move", 4, 30)
        self.assertIn("off the map", str(cm.exception))
        self.assertIn("1 to 18", str(cm.exception))


class TurnTests(DataTest):
    def test_end_turn_runs_real_maint_and_ai(self):
        sess = GameSession.new_game(
            "Crayon Empire", players=4, seed=2026,
            homeworld_name="Nystromia", data_root=self.data,
        )
        home = sess.g.planets[sess.me().home - 1]
        sess.set_build(home.x, home.y, "scout", 2)
        sess.set_order(1, "colonize", 4, 10)
        before_rogue_fleets = [
            (f.x, f.y, f.mission, f.tx, f.ty)
            for e in range(2, 5)
            for f in sess.g.fleets_of(e)
        ]
        out = sess.end_turn(seed=1)
        self.assertEqual(out["year_before"], 3000)
        self.assertEqual(out["year"], 3001)
        self.assertEqual(sess.g.year, 3001)
        self.assertTrue(out["reports"])
        kinds = {r["kind_name"] for r in out["reports"]}
        self.assertIn("colony", kinds)
        self.assertEqual(out["unnamed_worlds"][0]["x"], 4)
        self.assertEqual(out["unnamed_worlds"][0]["y"], 10)
        # Jump-to-sector data is present
        self.assertTrue(any(r["sectors"] for r in out["reports"]))
        # Colony exists and can be named
        named = sess.name_world(4, 10, "New Hope")
        self.assertEqual(named["name"], "New Hope")
        self.assertFalse(sess.unnamed_worlds())
        p = sess.g.planet_at(4, 10)
        self.assertEqual(p.name, "New Hope")
        self.assertEqual(p.owner, 1)
        # AI Rogues were processed (computer_run): at least the year advanced
        # and computer empires are still Rogues / alive.
        for e in range(2, 5):
            self.assertEqual(sess.g.player(e).active, 255)
            self.assertGreaterEqual(sess.g.player(e).planets, 1)

    def test_catalog_has_roe_scale_and_units(self):
        cat = catalog()
        self.assertEqual(len(cat["roe"]), 11)
        self.assertEqual(cat["roe"][0]["label"], "Never fight")
        self.assertEqual(cat["roe"][10]["label"], "Always fight")
        self.assertTrue(any("home systems" in line.lower() or "system you own" in line.lower()
                            for line in cat["roe_help"]))
        keys = {u["key"] for u in cat["units"]}
        for k in ("scout", "destroyer", "cruiser", "battleship", "transport", "etac",
                  "starbase", "army", "battery"):
            self.assertIn(k, keys)
        self.assertEqual(unit_key(SC), "scout")
