"""Backlog fixes: end-turn seed validation, EC1 v2.3.1 ship-order parity in the
improved game, and --local solo mode together with the classic rules flag."""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.request
from pathlib import Path

from ec2.engine import EngineError, GameSession
from ec2.httpd import serve
from tests.helpers import DataTest

ROOT = Path(__file__).resolve().parent.parent


class _Http:
    def get(self, path):
        return self._req("GET", path, None)

    def post(self, path, body):
        return self._req("POST", path, body)

    def _req(self, method, path, body):
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, json.loads(res.read() or b"{}")
        except urllib.error.HTTPError as exc:
            raw = exc.read()
            try:
                return exc.code, json.loads(raw or b"{}")
            except ValueError:
                return exc.code, {"raw": raw.decode("utf-8", "replace")}


class EndTurnSeedTests(_Http, DataTest):
    def setUp(self):
        super().setUp()
        self.httpd = serve("127.0.0.1", 0, data_dir=self.data)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        status, _ = self.post("/api/game/new", {"empire_name": "Seed", "players": 4, "seed": 11})
        self.assertEqual(status, 201)

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def year(self):
        status, state = self.get("/api/game/state")
        self.assertEqual(status, 200)
        return state["year"]

    def test_bad_seed_is_a_clean_400_and_turn_does_not_run(self):
        for bad in ("abc", "1.5", [1], {"n": 1}, True, float("inf")):
            with self.subTest(seed=bad):
                status, payload = self.post("/api/game/end-turn", {"seed": bad})
                self.assertEqual(status, 400)
                self.assertEqual(payload.get("error"), "Seed must be a whole number.")
                self.assertEqual(self.year(), 3000)

    def test_good_seeds_still_run_the_turn(self):
        for good, year in ((7, 3001), ("8", 3002), (9.0, 3003), (None, 3004), ("", 3005)):
            with self.subTest(seed=good):
                status, result = self.post("/api/game/end-turn", {"seed": good})
                self.assertEqual(status, 200)
                self.assertEqual(result["year"], year)

    def test_engine_rejects_bad_seed_before_saving(self):
        sess = GameSession.new_game("E", players=4, seed=3, data_root=self.data + "-engine")
        try:
            with self.assertRaises(EngineError):
                sess.end_turn(seed="abc")
            self.assertEqual(sess.g.year, 3000)
        finally:
            shutil.rmtree(self.data + "-engine", ignore_errors=True)


class ShipOrderParityTests(DataTest):
    def summaries(self, rules):
        sess = GameSession.new_game("A", players=4, seed=5, difficulty="classic", classic=rules,
                                    data_root=self.data + "-" + rules)
        f = sess.g.fleets_of(sess.emp)[0]
        f.dd, f.ca, f.bb, f.sc, f.tt, f.et = 2, 2, 2, 1, 1, 1
        sess.save()
        state = sess.view()
        fleet = next(x for x in state["fleets"] if x["number"] == f.number)
        return state, fleet, sess.command_reports()

    def test_improved_summaries_are_largest_warship_first(self):
        state, fleet, reports = self.summaries("improved")
        self.assertEqual(state["classic"], "improved")
        self.assertEqual(fleet["ship_summary"], "2 BB · 2 CA · 2 DD · 1 SC · 1 TT · 1 ET")
        self.assertEqual(reports["fleets"][0]["ship_summary"], fleet["ship_summary"])

    def test_original_summaries_are_unchanged(self):
        # EC2 has listed summaries largest-first in every mode since Command Reports
        # (v0.3). Original mode is left exactly as it was.
        state, fleet, reports = self.summaries("original")
        self.assertEqual(state["classic"], "original")
        self.assertEqual(fleet["ship_summary"], "2 BB · 2 CA · 2 DD · 1 SC · 1 TT · 1 ET")
        self.assertEqual(list(fleet["ships"]), ["destroyer", "cruiser", "battleship", "scout",
                                              "transport", "etac"])

    def test_frontend_orders_improved_lists_and_leaves_original_alone(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        script = r'''
import { shipEntries, isImprovedRules } from "%s";
const ships = {destroyer: 2, cruiser: 2, battleship: 2, scout: 0, transport: 1, etac: 1};
const keys = (s, st) => shipEntries(s, st).filter(([, n]) => n > 0).map(([k]) => k).join(",");
const out = {
  improved: keys(ships, {classic: "improved"}),
  original: keys(ships, {classic: "original"}),
  none: keys(ships, null),
  dock: keys({destroyer: 1, starbase: 1, battleship: 1}, {classic: "improved"}),
  dockOriginal: keys({destroyer: 1, starbase: 1, battleship: 1}, {classic: "original"}),
};
console.log(JSON.stringify(out));
''' % (ROOT / "public" / "js" / "roster.js").as_uri()
        res = subprocess.run([node, "--input-type=module", "-e", script], capture_output=True,
                             text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["improved"], "battleship,cruiser,destroyer,transport,etac")
        self.assertEqual(out["original"], "destroyer,cruiser,battleship,transport,etac")
        self.assertEqual(out["none"], "destroyer,cruiser,battleship,transport,etac")
        self.assertEqual(out["dock"], "battleship,destroyer,starbase")
        self.assertEqual(out["dockOriginal"], "destroyer,starbase,battleship")

    def test_frontend_uses_rules_aware_order_in_fleet_displays(self):
        panel = (ROOT / "public" / "js" / "panel.js").read_text(encoding="utf-8")
        self.assertNotIn("Object.entries(f.ships || {})", panel)
        self.assertIn("shipEntries(f.ships, st)", panel)
        main = (ROOT / "public" / "js" / "main.js").read_text(encoding="utf-8")
        self.assertIn("shipEntries(f.ships, state)", main)
        roster = (ROOT / "public" / "js" / "roster.js").read_text(encoding="utf-8")
        self.assertIn('isImprovedRules(st) ? `${row("battleship", "Battleships")}', roster)


class LocalModeClassicRulesTests(_Http, DataTest):
    """--local solo mode on EC2 v0.4: planet naming and the classic flag still work."""

    def start(self, local=True):
        self.httpd = serve("127.0.0.1", 0, data_dir=self.data, local_mode=local)
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def home(self):
        status, state = self.get("/api/game/state")
        self.assertEqual(status, 200)
        h = next(p for p in state["planets"] if p.get("is_home"))
        return h

    def test_local_improved_classic_game_allows_rename(self):
        self.start()
        status, state = self.post("/api/game/new", {"empire_name": "L", "players": 4, "seed": 3,
                                                   "difficulty": "classic", "classic": "improved"})
        self.assertEqual(status, 201)
        self.assertEqual(state["classic"], "improved")
        self.assertTrue(state["planet_names"])
        h = self.home()
        status, out = self.post("/api/game/name-world", {"x": h["x"], "y": h["y"], "name": "New Hearth"})
        self.assertEqual(status, 200)
        self.assertEqual(out["name"], "New Hearth")
        status, payload = self.get("/api/status")
        self.assertTrue(payload["local_mode"])
        status, _ = self.post("/api/lobbies", {"name": "x"})
        self.assertEqual(status, 404)
        status, result = self.post("/api/game/end-turn", {})
        self.assertEqual(status, 200)
        self.assertEqual(result["state"]["classic"], "improved")

    def test_local_original_classic_game_refuses_rename(self):
        self.start()
        status, state = self.post("/api/game/new", {"empire_name": "L", "players": 4, "seed": 3,
                                                   "difficulty": "classic", "classic": "original"})
        self.assertEqual(status, 201)
        self.assertEqual(state["classic"], "original")
        self.assertFalse(state["planet_names"])
        h = self.home()
        status, out = self.post("/api/game/name-world", {"x": h["x"], "y": h["y"], "name": "Nope"})
        self.assertEqual(status, 400)
        self.assertEqual(out.get("error"), "Renaming a world is part of the improved game.")
        self.assertEqual(self.home()["name"], h["name"])
