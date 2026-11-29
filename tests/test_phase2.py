from __future__ import annotations

import json
import random
import threading
import urllib.request

from estcon import maint
from estcon import rules as R
from estcon import state
from estcon.formats import BB, CA, DD, ET, SB, SC, TT

from ec2.engine import EngineError, GameSession
from ec2.httpd import serve
from ec2.replay import RecordingTurn, roster
from tests.helpers import DataTest


class AlwaysContact(RecordingTurn):
    """Force a contact every stardate so End Turn combat is deterministic."""
    P_CONTACT = 1.0


def _session(test, **kw):
    return GameSession.new_game(
        kw.get("name", "Crayon Empire"),
        players=kw.get("players", 4),
        seed=kw.get("seed", 2026),
        homeworld_name=kw.get("homeworld", "Nystromia"),
        data_root=test.data,
    )


class StarbaseTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = _session(self)
        self.home = self.sess.g.planets[self.sess.me().home - 1]

    def test_commission_and_move_starbase(self):
        self.home.set_stardock(SB, 2)
        self.sess.save()
        out = self.sess.commission_starbases(self.home.x, self.home.y, 1)
        self.assertEqual(len(out["commissioned"]), 1)
        number = out["commissioned"][0]
        view = self.sess.view()
        bases = view["bases"]
        self.assertEqual(len(bases), 1)
        self.assertTrue(bases[0]["in_orbit"])
        self.assertIn("Guard", bases[0]["order_text"] + "orbit")
        dest = self.sess.order_starbase(number, 6, 12)
        self.assertTrue(dest["moving"])
        self.assertEqual((dest["tx"], dest["ty"]), (6, 12))
        self.assertGreaterEqual(dest["eta"], 1)
        halted = self.sess.halt_starbase(number)
        self.assertFalse(halted["moving"])
        self.assertEqual((halted["tx"], halted["ty"]), (halted["x"], halted["y"]))

    def test_cannot_order_missing_starbase(self):
        with self.assertRaises(EngineError):
            self.sess.order_starbase(99, 4, 11)


class TransportAndAssaultOrderTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = _session(self)
        self.home = self.sess.g.planets[self.sess.me().home - 1]
        # Use starting destroyer fleet 3, add empty + room for armies.
        self.fleet = self.sess.fleet(3)
        self.fleet.tt = 5
        self.fleet.tt_loaded = 0
        self.home.armies = 8
        self.sess.save()

    def test_load_and_unload_armies(self):
        view = self.sess.load_armies(3, 3)
        self.assertEqual(view["tt_loaded"], 3)
        self.assertEqual(view["tt_empty"], 2)
        self.assertEqual(view["armies"], 3)
        self.sess.reload()
        self.assertEqual(self.sess.g.planet_at(self.home.x, self.home.y).armies, 5)
        view = self.sess.unload_armies(3, 2)
        self.assertEqual(view["tt_loaded"], 1)
        self.assertEqual(view["armies"], 1)
        self.sess.reload()
        self.assertEqual(self.sess.g.planet_at(self.home.x, self.home.y).armies, 7)

    def test_load_requires_owned_planet(self):
        f = self.sess.fleet(3)
        f.x, f.y = 1, 1
        self.sess.save()
        with self.assertRaises(EngineError):
            self.sess.load_armies(3, 1)

    def test_bombard_invade_blitz_orders(self):
        # Need loaded armies and a target world. (4,10) is unowned adjacent.
        self.sess.load_armies(3, 4)
        bomb = self.sess.set_order(3, "bombard", 4, 10)
        self.assertEqual(bomb["mission"], R.BOMBARD)
        self.assertIn("Bombard", bomb["order_text"])
        inv = self.sess.set_order(3, "invade", 4, 10)
        self.assertEqual(inv["mission"], R.INVADE)
        self.assertIn("Invade", inv["order_text"])
        blitz = self.sess.set_order(3, "blitz", 4, 10)
        self.assertEqual(blitz["mission"], R.BLITZ)
        self.assertIn("Blitz", blitz["order_text"])
        # Invade is refused without loaded transports
        self.sess.unload_armies(3)
        with self.assertRaises(EngineError):
            self.sess.set_order(3, "invade", 4, 10)

    def test_full_mission_set_still_exposed(self):
        wanted = {
            R.MOVE, R.PATROL, R.GUARD_WORLD, R.VIEW, R.COLONIZE,
            R.BOMBARD, R.INVADE, R.BLITZ, R.JOIN, R.RENDEZVOUS, R.SCOUT_SYSTEM,
        }
        # After loading, destroyer fleet can invade/bombard; still no scouts/ETAC.
        self.sess.load_armies(3, 2)
        allowed = set(self.sess._fleet_view(self.sess.fleet(3))["allowed_missions"])
        for mid in (R.MOVE, R.PATROL, R.GUARD_WORLD, R.VIEW, R.BOMBARD, R.INVADE, R.BLITZ, R.JOIN, R.RENDEZVOUS):
            self.assertIn(mid, allowed, msg=R.MISSION_NAMES[mid])
        # Scout / colonize still require the right ships (Phase 1 behavior).
        self.assertNotIn(R.SCOUT_SYSTEM, allowed)
        # Fleet 1 (CA+ETAC) can colonize; Guard Starbase appears once a base exists.
        f1 = self.sess._fleet_view(self.sess.fleet(1))
        self.assertIn(R.COLONIZE, f1["allowed_missions"])
        self.assertNotIn(R.GUARD_SB, f1["allowed_missions"])
        self.home.set_stardock(SB, 1)
        self.sess.commission_starbases(self.home.x, self.home.y, 1)
        f1 = self.sess._fleet_view(self.sess.fleet(1))
        self.assertIn(R.GUARD_SB, f1["allowed_missions"])


class FleetManageTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = _session(self)

    def test_merge_and_mixed_fleet_bonus(self):
        # Fleet 1 is CA+ETAC, fleet 3 is DD — same home sector.
        a = self.sess.fleet(1)
        b = self.sess.fleet(3)
        self.assertEqual((a.x, a.y), (b.x, b.y))
        before = a.total_ships() + b.total_ships()
        view = self.sess.merge_fleets(3, 1)
        self.assertEqual(view["number"], 1)
        self.assertEqual(view["total_ships"], before)
        self.assertGreaterEqual(view["ships"].get("cruiser", 0), 1)
        self.assertGreaterEqual(view["ships"].get("destroyer", 0), 1)
        self.assertAlmostEqual(view["mixed_bonus"], 0.1, places=5)
        self.assertEqual(view["mixed_bonus_label"], "+10%")
        self.assertEqual(view["mixed_types"], ["destroyer", "cruiser"])
        self.assertGreater(view["strength"], 0)
        # No leftover fleet 3
        numbers = {f.number for f in self.sess.g.fleets_of(1)}
        self.assertNotIn(3, numbers)

    def test_split_and_transfer(self):
        f = self.sess.fleet(3)
        f.dd = 6
        self.sess.save()
        out = self.sess.split_fleet(3, {"destroyer": 2})
        self.assertEqual(out["fleet"]["ships"]["destroyer"], 2)
        self.assertEqual(out["source"]["ships"]["destroyer"], 4)
        new_no = out["fleet"]["number"]
        # Transfer one DD back
        self.sess.transfer_ships(new_no, 3, {"destroyer": 1})
        self.assertEqual(self.sess.fleet(3).dd, 5)
        self.assertEqual(self.sess.fleet(new_no).dd, 1)

    def test_split_must_leave_a_ship(self):
        f = self.sess.fleet(3)
        with self.assertRaises(EngineError):
            self.sess.split_fleet(3, {"destroyer": f.dd})

    def test_set_speed_and_roe(self):
        self.sess.set_order(3, "move", 8, 8)
        view = self.sess.set_speed(3, 1)
        self.assertEqual(view["speed"], 1)
        with self.assertRaises(EngineError):
            self.sess.set_speed(3, 99)
        view = self.sess.set_roe(3, 10)
        self.assertEqual(view["roe"], 10)

    def test_three_warship_types_get_20_percent(self):
        f = self.sess.fleet(3)
        f.dd, f.ca, f.bb = 2, 2, 1
        self.sess.save()
        view = self.sess._fleet_view(f)
        self.assertAlmostEqual(view["mixed_bonus"], 0.2, places=5)
        self.assertEqual(view["mixed_bonus_label"], "+20%")


class DiplomacyTests(DataTest):
    def setUp(self):
        super().setUp()
        self.sess = _session(self)

    def test_standings_and_enemy_toggle(self):
        diplo = self.sess.diplomacy()
        self.assertEqual(len(diplo["standings"]), 4)
        you = next(s for s in diplo["standings"] if s["yours"])
        self.assertEqual(you["name"], "Crayon Empire")
        self.assertEqual(you["relation"], "you")
        self.assertEqual(you["status"], "Alive")
        self.assertEqual(you["emblem"], "player")
        other = next(s for s in diplo["standings"] if s["id"] == 2)
        self.assertEqual(other["relation"], "neutral")
        self.assertEqual(other["status"], "Alive")
        self.assertIn(other["emblem"], ("rogue", "stellar-concord", "iron-syndicate", "enemy"))
        self.sess.set_enemy(2, True)
        self.assertTrue(self.sess.me().enemy(2))
        diplo = self.sess.diplomacy()
        other = next(s for s in diplo["standings"] if s["id"] == 2)
        self.assertEqual(other["relation"], "enemy")
        # Wired into the real EC1 enemy list
        self.assertTrue(self.sess.g.player(1).enemy(2))
        self.sess.set_enemy(2, False)
        self.assertFalse(self.sess.me().enemy(2))
        with self.assertRaises(EngineError):
            self.sess.set_enemy(1, True)

    def test_send_and_read_messages(self):
        out = self.sess.send_message(2, "Greetings from Nystromia.\nWe will be watching.")
        self.assertTrue(out["ok"])
        self.assertEqual(out["to"], 2)
        self.assertGreaterEqual(len(out["lines"]), 1)
        # Stored in real EC1 state for the recipient
        groups = self.sess.g.messages_for(2)
        self.assertTrue(groups)
        self.assertIn("Greetings", groups[0][0].text)
        # Player's own inbox starts empty; unread badge is zero
        self.assertEqual(self.sess.diplomacy()["unread"], 0)
        # Plant a message to the player and read it
        self.sess.g.add_message(2, 1, ["A warning from the void."])
        self.sess.save()
        inbox = self.sess.mail_inbox()
        self.assertEqual(len(inbox), 1)
        self.assertTrue(inbox[0]["unread"])
        self.assertEqual(self.sess.diplomacy()["unread"], 1)
        self.sess.mark_mail_read()
        self.assertEqual(self.sess.diplomacy()["unread"], 0)
        self.assertFalse(self.sess.mail_inbox()[0]["unread"])


class BattleReplayTests(DataTest):
    def test_fight_matches_official_turn(self):
        """RecordingTurn.fight consumes RNG the same way as maint.Turn.fight."""
        class Dummy:
            def __init__(self, roe):
                self.roe = roe

        for seed in (1, 7, 99, 2026):
            sa = {DD: 10, CA: 0, BB: 0, SC: 0, TT: 0, ET: 0}
            sb = {DD: 8, CA: 1, BB: 0, SC: 0, TT: 0, ET: 0}
            a, b = Dummy(10), Dummy(10)
            official = maint.Turn(None, random.Random(seed))
            sa_o, sb_o = dict(sa), dict(sb)
            official_result = official.fight(a, b, sa_o, sb_o)

            rec = RecordingTurn(None, random.Random(seed))
            sa_r, sb_r = dict(sa), dict(sb)
            rec_result = rec.fight(a, b, sa_r, sb_r)
            self.assertEqual(official_result, rec_result, msg=f"seed={seed}")
            self.assertEqual(sa_o, sa_r, msg=f"seed={seed} attacker")
            self.assertEqual(sb_o, sb_r, msg=f"seed={seed} defender")
            self.assertTrue(rec._fight_rounds)

    def test_end_turn_captures_structured_battle(self):
        sess = _session(self)
        rogue_home = sess.g.planets[sess.g.player(2).home - 1]
        # Beef up a player warship fleet and jump it into the rogue home system.
        f = sess.fleet(3)
        f.dd, f.ca, f.bb = 20, 4, 2
        f.tt = f.tt_loaded = f.sc = f.et = 0
        f.x, f.y = rogue_home.x, rogue_home.y
        f.tx, f.ty = rogue_home.x, rogue_home.y
        f.fx, f.fy, f.tick = 0.5, 0.5, 1.0
        f.mission, f.speed, f.roe = R.NONE, 0, 10
        f.max_speed = f.slowest()
        # Match defending fleets inside the system.
        for rf in sess.g.fleets_of(2):
            if (rf.x, rf.y) == (rogue_home.x, rogue_home.y):
                rf.tick = 1.0
                rf.roe = 10
        sess.me().set_enemy(2, True)
        sess.save()

        out = sess.end_turn(seed=7, turn_cls=AlwaysContact)
        self.assertEqual(out["year"], 3001)
        battles = out["battles"]
        self.assertTrue(battles, "End Turn should have captured at least one battle replay")
        ev = next((b for b in battles if b.get("kind") == "battle"), battles[0])
        self.assertIn(ev["kind"], ("battle", "starbase", "bombard", "invade", "blitz"))
        self.assertIn("id", ev)
        self.assertIn("year", ev)
        self.assertIn("x", ev["sector"])
        self.assertIn("y", ev["sector"])
        for side in ("attacker", "defender"):
            self.assertTrue(ev[side]["empire_name"])
            self.assertIn(ev[side]["emblem"], (
                "player", "rogue", "stellar-concord", "iron-syndicate", "enemy",
            ))
            self.assertIsInstance(ev[side]["ships"], dict)
            self.assertIsInstance(ev[side]["ships_after"], dict)
        self.assertTrue(ev["rounds"])
        # At least one side took losses, or there is a decisive outcome.
        lost = False
        for rnd in ev["rounds"]:
            if rnd.get("losses_attacker") or rnd.get("losses_defender"):
                lost = True
        self.assertTrue(
            lost or ev["outcome"] in {
                "victory", "defeat", "retreat", "draw", "planet_captured",
                "bombardment", "invasion_failed",
            },
            msg=json.dumps(ev, indent=2)[:1500],
        )
        self.assertIn(ev["outcome"], {
            "victory", "defeat", "retreat", "draw", "planet_captured",
            "bombardment", "invasion_failed",
        })
        self.assertTrue(ev["outcome_label"])
        # Turn reports can launch the viewer.
        self.assertTrue(
            any(r.get("battle_id") for r in out["reports"]) or ev["id"],
            "replay id should exist even if a report was not stamped",
        )
        # Persist and reload
        self.assertTrue(sess.battles())
        loaded = sess.battle(ev["id"])
        self.assertEqual(loaded["id"], ev["id"])
        view = sess.view()
        self.assertTrue(view["battles"])
        self.assertEqual(view["phase"], 2)


class Phase2ApiTests(DataTest):
    def setUp(self):
        super().setUp()
        self.httpd = serve("127.0.0.1", 0, data_dir=self.data)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def _json(self, path, payload=None, method=None):
        if payload is None and method is None:
            req = urllib.request.Request(self.base + path)
        else:
            data = json.dumps(payload or {}).encode()
            req = urllib.request.Request(
                self.base + path, data=data,
                headers={"Content-Type": "application/json", "Content-Length": str(len(data))},
                method=method or "POST",
            )
        with urllib.request.urlopen(req, timeout=20) as res:
            return res.status, json.loads(res.read().decode())

    def test_new_routes_and_phase2_modules(self):
        status, body = self._json("/api/game/new", {
            "empire_name": "Api Empire", "homeworld_name": "Hearth",
            "players": 4, "seed": 2026,
        })
        self.assertEqual(status, 201)
        self.assertEqual(body["phase"], 2)
        self.assertIn("diplomacy", body)
        self.assertEqual(len(body["diplomacy"]["standings"]), 4)

        # Static Phase 2 modules + new art under / and /ec2/
        for path in (
            "/js/battle.js", "/js/diplomacy.js",
            "/ec2/js/battle.js", "/ec2/js/diplomacy.js",
            "/assets/planets/jungle.png", "/ec2/assets/planets/barren.png",
            "/assets/fx/beam-friendly.png", "/ec2/assets/fx/explosion.png",
            "/assets/emblems/fleet.png", "/assets/emblems/stellar-concord.png",
            "/assets/emblems/iron-syndicate.png",
        ):
            with urllib.request.urlopen(self.base + path, timeout=10) as res:
                self.assertEqual(res.status, 200, msg=path)
                self.assertGreater(len(res.read()), 100, msg=path)

        status, diplo = self._json("/api/game/diplomacy/enemy", {"empire": 3, "enemy": True})
        self.assertEqual(status, 200)
        row = next(s for s in diplo["standings"] if s["id"] == 3)
        self.assertEqual(row["relation"], "enemy")

        status, mail = self._json("/api/game/mail/send", {"to": 2, "text": "Hello from the API."})
        self.assertEqual(status, 200)
        self.assertTrue(mail["ok"])
