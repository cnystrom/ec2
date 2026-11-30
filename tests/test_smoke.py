from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from ec2.httpd import serve
from tests.helpers import DataTest


class SmokeTest(DataTest):
    """Stand a server on a free loopback port, exercise `/`, `/ec2/`, API and assets, stop it."""

    def test_live_loopback_round_trip(self):
        httpd = serve("127.0.0.1", 0, data_dir=self.data)
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            def pull(path):
                with urllib.request.urlopen(base + path, timeout=15) as res:
                    return res.status, res.headers.get("Content-Type", ""), res.read()

            status, ctype, body = pull("/")
            self.assertEqual(status, 200)
            self.assertIn("text/html", ctype)
            self.assertIn(b'href="./css/app.css"', body)
            self.assertIn(b'src="./js/main.js"', body)

            status, ctype, body = pull("/ec2/")
            self.assertEqual(status, 200)
            self.assertIn(b"Esterian Conquest 2", body)
            self.assertIn(b"EC2 v0.3", body)
            self.assertNotIn(b"Phase 3", body)

            status, ctype, body = pull("/css/app.css")
            self.assertEqual(status, 200)
            self.assertIn("text/css", ctype)

            status, ctype, body = pull("/ec2/js/assets.js")
            self.assertEqual(status, 200)
            self.assertIn(b"AssetLibrary", body)

            status, ctype, body = pull("/favicon.svg")
            self.assertEqual(status, 200)
            self.assertIn("image/svg", ctype)

            status, ctype, body = pull("/api/health")
            self.assertEqual(status, 200)
            self.assertTrue(json.loads(body)["ok"])

            status, ctype, body = pull("/ec2/api/status")
            self.assertEqual(status, 200)
            self.assertFalse(json.loads(body)["exists"])

            # Wired Phase 1 art is on the allowlist (PNG ships + JPG backdrop).
            status, ctype, body = pull("/assets/ships/scout.png")
            self.assertEqual(status, 200)
            self.assertIn("image/png", ctype)
            self.assertGreater(len(body), 1000)
            status, ctype, body = pull("/ec2/assets/fx/backdrop.jpg")
            self.assertEqual(status, 200)
            self.assertIn("image/jpeg", ctype)
            self.assertGreater(len(body), 1000)

            # Phase 2 art and modules are on the allowlist.
            for path in (
                "/assets/planets/jungle.png",
                "/ec2/assets/fx/beam-friendly.png",
                "/ec2/js/battle.js",
                "/ec2/js/diplomacy.js",
            ):
                status, ctype, body = pull(path)
                self.assertEqual(status, 200, msg=path)
                self.assertGreater(len(body), 100, msg=path)

            # Phase 3 audio + lobby modules, including under /ec2/.
            for path in ("/js/audio.js", "/ec2/js/audio.js", "/js/lobby.js", "/ec2/js/lobby.js",
                         "/js/roster.js", "/ec2/js/roster.js"):
                status, ctype, body = pull(path)
                self.assertEqual(status, 200, msg=path)
                self.assertGreater(len(body), 100, msg=path)
                self.assertIn("javascript", ctype)

            # CSS polish shipped (Webby P0 hidden override + color-scheme).
            css = pull("/css/app.css")[2].decode()
            self.assertIn("[hidden]", css)
            self.assertIn("color-scheme: dark", css)

            payload = json.dumps({
                "empire_name": "Smoke",
                "homeworld_name": "Hearth",
                "players": 4,
                "seed": 99,
            }).encode()
            req = urllib.request.Request(
                base + "/ec2/api/game/new",
                data=payload,
                headers={"Content-Type": "application/json", "Content-Length": str(len(payload))},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=20) as res:
                created = json.loads(res.read().decode())
                self.assertEqual(res.status, 201)
            self.assertEqual(created["empire"]["name"], "Smoke")
            self.assertEqual(created["year"], 3000)
            self.assertEqual(created.get("phase"), 3)

            with urllib.request.urlopen(base + "/api/game", timeout=10) as res:
                state = json.loads(res.read().decode())
            self.assertEqual(state["empire"]["name"], "Smoke")
            self.assertTrue(state["fleets"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=5)
