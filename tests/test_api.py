from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from ec2.httpd import serve
from tests.helpers import DataTest


class ApiServerTest(DataTest):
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

    def get(self, path, prefix=""):
        url = self.base + prefix + path
        with urllib.request.urlopen(url, timeout=15) as res:
            body = res.read()
            return res.status, res.headers, body

    def post(self, path, payload, prefix=""):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + prefix + path,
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

    def test_health_and_catalog(self):
        status, _, body = self.get("/api/health")
        self.assertEqual(status, 200)
        data = json.loads(body)
        self.assertTrue(data["ok"])
        status, _, body = self.get("/api/catalog")
        cat = json.loads(body)
        self.assertIn("units", cat)
        self.assertIn("roe", cat)

    def test_new_game_state_tax_build_order_end_turn_name(self):
        code, state = self.post("/api/game/new", {
            "empire_name": "Crayon Empire",
            "homeworld_name": "Nystromia",
            "players": 4,
            "seed": 2026,
        })
        self.assertEqual(code, 201)
        self.assertEqual(state["year"], 3000)
        self.assertEqual(state["empire"]["name"], "Crayon Empire")
        home = next(p for p in state["planets"] if p.get("is_home"))
        self.assertEqual((home["x"], home["y"]), (4, 11))

        code, data = self.post("/api/game/tax", {"tax": 60})
        self.assertEqual(code, 200)
        self.assertEqual(data["tax"], 60)

        code, data = self.post("/api/game/build", {
            "x": 4, "y": 11, "unit": "scout", "quantity": 2,
        })
        self.assertEqual(code, 200)
        self.assertEqual(data["quantity"], 2)
        code, data = self.post("/api/game/build", {
            "x": 4, "y": 11, "unit": "destroyer", "quantity": 1,
        })
        self.assertEqual(code, 200)

        code, data = self.post("/api/game/fleet/order", {
            "fleet": 1, "mission": "colonize", "x": 4, "y": 10,
        })
        self.assertEqual(code, 200)
        self.assertEqual(data["mission"], 12)

        code, data = self.post("/api/game/eta", {
            "fleet": 1, "mission": "colonize", "x": 4, "y": 10,
        })
        self.assertEqual(code, 200)
        self.assertEqual(data["eta"], 1)

        code, data = self.post("/api/game/end-turn", {"seed": 1})
        self.assertEqual(code, 200)
        self.assertEqual(data["year"], 3001)
        self.assertTrue(data["reports"])
        self.assertEqual(data["unnamed_worlds"][0]["x"], 4)
        self.assertIn("state", data)
        self.assertEqual(data["state"]["year"], 3001)

        # Commission scouts + a destroyer so the fleet can take a non-zero ROE
        code, fleet = self.post("/api/game/commission", {
            "x": 4, "y": 11, "ships": {"scout": 2, "destroyer": 1}, "roe": 3,
        })
        self.assertEqual(code, 200)
        self.assertEqual(fleet["roe"], 3)
        self.assertEqual(fleet["ships"]["scout"], 2)
        self.assertEqual(fleet["ships"]["destroyer"], 1)

        code, data = self.post("/api/game/name-world", {
            "x": 4, "y": 10, "name": "New Hope",
        })
        self.assertEqual(code, 200)
        self.assertEqual(data["name"], "New Hope")

        status, _, body = self.get("/api/game")
        state = json.loads(body)
        colony = next(p for p in state["planets"] if p["x"] == 4 and p["y"] == 10)
        self.assertEqual(colony["name"], "New Hope")
        self.assertTrue(colony["yours"])

    def test_api_also_served_under_ec2_prefix(self):
        status, _, body = self.get("/api/health", prefix="/ec2")
        self.assertEqual(status, 200)
        self.assertTrue(json.loads(body)["ok"])
        code, state = self.post("/api/game/new", {
            "empire_name": "Prefix Test",
            "players": 4,
            "seed": 7,
        }, prefix="/ec2")
        self.assertEqual(code, 201)
        self.assertEqual(state["empire"]["name"], "Prefix Test")

    def test_status_before_and_after(self):
        status, _, body = self.get("/api/status")
        self.assertFalse(json.loads(body)["exists"])
        self.post("/api/game/new", {"empire_name": "A", "players": 4, "seed": 1})
        status, _, body = self.get("/api/status")
        self.assertTrue(json.loads(body)["exists"])
        self.assertEqual(json.loads(body)["empire_name"], "A")
