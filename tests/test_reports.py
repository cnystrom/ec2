"""Command Reports drawer, EC1-matching report payloads, and decoupled galaxy size."""
from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from ec2.httpd import serve
from tests.helpers import DataTest


class ReportsAndGalaxyTests(DataTest):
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

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=15) as res:
            return res.status, res.headers, res.read()

    def post(self, path, payload):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + path,
            data=data,
            headers={"Content-Type": "application/json", "Content-Length": str(len(data))},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as res:
                return res.status, json.loads(res.read().decode())
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode()
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                body = {"error": raw}
            return exc.code, body

    def test_html_and_assets_expose_the_roster_drawer(self):
        status, headers, body = self.get("/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        for needle in (
            b'id="btn-roster"', b'id="roster-drawer"', b'id="roster-body"',
            b'id="btn-hud-empire"', b'id="btn-hud-worlds"',
            b'id="solo-empires"', b'id="solo-galaxy"',
            "18×18 (Small)".encode(), b"./js/main.js",
        ):
            self.assertIn(needle, body, msg=needle)
        for path in ("/js/roster.js", "/ec2/js/roster.js", "/css/app.css"):
            status, headers, data = self.get(path)
            self.assertEqual(status, 200, msg=path)
            self.assertGreater(len(data), 100, msg=path)
        js = self.get("/js/roster.js")[2]
        self.assertIn(b"CommandRoster", js)
        self.assertIn(b"Planet Database", js)
        css = self.get("/css/app.css")[2]
        self.assertIn(b"roster-drawer", css)
        self.assertIn(b"sector-switcher", css)
        lobby = self.get("/js/lobby.js")[2]
        self.assertIn(b'id="lobby-galaxy"', lobby)
        self.assertIn(b"galaxy_size", lobby)

    def test_command_reports_endpoint_matches_ec1_set(self):
        code, state = self.post("/api/game/new", {
            "empire_name": "Crayon Empire",
            "homeworld_name": "Nystromia",
            "players": 4,
            "seed": 2026,
        })
        self.assertEqual(code, 201)
        self.assertEqual(state["size"], 18)
        self.assertIn("efficiency", state["empire"])
        self.assertIn("ships_active", state["empire"])
        self.assertIn("ship_summary", state["fleets"][0])
        self.assertIn("relation", state["planets"][0])

        status, _, body = self.get("/api/game/reports")
        self.assertEqual(status, 200)
        reports = json.loads(body)
        blob = json.dumps(reports).lower()
        self.assertNotIn("ai_strateg", blob)
        self.assertNotIn("strategy", blob)
        self.assertEqual(reports["size"], 18)
        self.assertEqual(reports["counts"]["fleets"], 4)
        self.assertEqual(reports["counts"]["worlds"], 1)
        self.assertEqual(reports["counts"]["starbases"], 0)
        self.assertTrue(reports["fleets"][0]["ship_summary"])
        self.assertIn("idle", reports["fleets"][0])
        home = next(p for p in reports["worlds"] if p.get("is_home"))
        self.assertEqual(home["name"], "Nystromia")
        self.assertIn("stardock_count", home)
        self.assertTrue(any(p.get("relation") == "unexplored" or not p.get("explored")
                            for p in reports["database"]))
        self.assertEqual(len(reports["rankings"]), 4)
        self.assertTrue(reports["rankings"][0]["yours"])
        self.assertIn("planets_prev", reports["rankings"][0])
        ids = {item["id"] for item in reports["catalog"]}
        for needed in (
            "empire_summary", "brief_worlds", "detailed_worlds", "build_stardock",
            "brief_fleets", "detailed_fleets", "fleet_location", "starbases",
            "planet_database", "rankings",
        ):
            self.assertIn(needed, ids)

        # Starting values match previous-year figures before the first turn.
        self.assertEqual(reports["rankings"][0]["planets"], reports["rankings"][0]["planets_prev"])

    def test_decoupled_players_and_galaxy_size(self):
        code, state = self.post("/api/game/new", {
            "empire_name": "Wide Empire",
            "homeworld_name": "Horizon",
            "players": 4,
            "galaxy_size": 36,
            "seed": 1,
        })
        self.assertEqual(code, 201, state)
        self.assertEqual(state["players"], 4)
        self.assertEqual(state["size"], 36)
        self.assertTrue(any(p["x"] > 18 or p["y"] > 18 for p in state["planets"]))

        code, state = self.post("/api/game/new", {
            "empire_name": "Hexarchy",
            "players": 6,
            "map_size": "27x27",
            "seed": 2,
        })
        self.assertEqual(code, 201, state)
        self.assertEqual(state["players"], 6)
        self.assertEqual(state["size"], 27)
        self.assertEqual(len(state["empires"]), 6)

        # Omitted galaxy_size still uses the classic pairing.
        code, state = self.post("/api/game/new", {
            "empire_name": "Classic",
            "players": 9,
            "seed": 3,
        })
        self.assertEqual(code, 201, state)
        self.assertEqual((state["players"], state["size"]), (9, 27))

        code, err = self.post("/api/game/new", {"empire_name": "Nope", "players": 26})
        self.assertEqual(code, 400)
        self.assertIn("25", err.get("error", ""))

        code, err = self.post("/api/game/new", {
            "empire_name": "Nope", "players": 4, "galaxy_size": 20,
        })
        self.assertEqual(code, 400)

        # Lobby create accepts the same pair and stores them independently.
        code, data = self.post("/api/lobbies", {
            "name": "Big Board",
            "players": 6,
            "galaxy_size": 27,
            "empire_name": "Host Empire",
            "homeworld_name": "Hearth",
            "pin": "host-pin",
            "mode": "ready",
        })
        self.assertEqual(code, 201, data)
        lobby = data["lobby"]
        self.assertEqual(lobby["players"], 6)
        self.assertEqual(lobby["size"], 27)

    def test_catalog_lists_counts_and_sizes_separately(self):
        status, _, body = self.get("/api/catalog")
        self.assertEqual(status, 200)
        cat = json.loads(body)
        self.assertEqual([row["players"] for row in cat["empire_counts"]],
                         [2, 4, 6, 9, 12, 16, 20, 25])
        self.assertEqual([row["size"] for row in cat["galaxy_sizes"]], [18, 27, 36, 45])
        self.assertTrue(any("Small" in row["label"] for row in cat["galaxy_sizes"]))
