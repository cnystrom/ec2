from __future__ import annotations

import threading
import urllib.error
import urllib.request

from ec2.httpd import serve
from tests.helpers import DataTest

# Every Andy asset wired into public/assets/ must serve 200 through the allowlist.
WIRED = [
    # Ships: 512 inspection + 64 map icons
    "/assets/ships/scout.png",
    "/assets/ships/scout-64.png",
    "/assets/ships/destroyer.png",
    "/assets/ships/destroyer-64.png",
    "/assets/ships/cruiser.png",
    "/assets/ships/cruiser-64.png",
    "/assets/ships/battleship.png",
    "/assets/ships/battleship-64.png",
    "/assets/ships/transport.png",
    "/assets/ships/transport-64.png",
    "/assets/ships/etac.png",
    "/assets/ships/etac-64.png",
    "/assets/ships/starbase.png",
    "/assets/ships/starbase-64.png",
    # Planets: 512 + 128 (v2 desert and gas)
    "/assets/planets/homeworld.png",
    "/assets/planets/homeworld-128.png",
    "/assets/planets/terran.png",
    "/assets/planets/terran-128.png",
    "/assets/planets/desert.png",
    "/assets/planets/desert-128.png",
    "/assets/planets/ice.png",
    "/assets/planets/ice-128.png",
    "/assets/planets/gas.png",
    "/assets/planets/gas-128.png",
    # Emblems
    "/assets/emblems/player.png",
    "/assets/emblems/player-128.png",
    "/assets/emblems/enemy.png",
    "/assets/emblems/enemy-128.png",
    "/assets/emblems/rogue.png",
    "/assets/emblems/rogue-128.png",
    # Backdrop (JPG must be allowed under assets/fx/)
    "/assets/fx/backdrop.jpg",
]

# Still vector fallbacks — must not be invented by the server.
OPTIONAL_ABSENT = [
    "/assets/planets/jungle.png",
    "/assets/planets/barren.png",
    "/assets/planets/volcanic.png",
    "/assets/planets/unowned.png",
    "/assets/planets/unknown.png",
    "/assets/emblems/fleet.png",
]


class WiredAssetTests(DataTest):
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

    def pull(self, path):
        with urllib.request.urlopen(self.base + path, timeout=10) as res:
            return res.status, res.headers.get("Content-Type", ""), res.read()

    def test_all_wired_assets_serve_200(self):
        for path in WIRED:
            status, ctype, body = self.pull(path)
            self.assertEqual(status, 200, msg=path)
            self.assertGreater(len(body), 500, msg=path)
            if path.endswith(".jpg"):
                self.assertIn("image/jpeg", ctype, msg=path)
                self.assertTrue(body.startswith(b"\xff\xd8"), msg=path)
            else:
                self.assertIn("image/png", ctype, msg=path)
                self.assertTrue(body.startswith(b"\x89PNG"), msg=path)

    def test_wired_assets_also_under_ec2_prefix(self):
        # Spot-check each category under /ec2/.
        for path in (
            "/ec2/assets/ships/battleship-64.png",
            "/ec2/assets/planets/desert.png",
            "/ec2/assets/emblems/player.png",
            "/ec2/assets/fx/backdrop.jpg",
        ):
            status, ctype, body = self.pull(path)
            self.assertEqual(status, 200, msg=path)
            self.assertGreater(len(body), 500, msg=path)

    def test_optional_slots_remain_absent(self):
        for path in OPTIONAL_ABSENT:
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.pull(path)
            self.assertEqual(cm.exception.code, 404, msg=path)

    def test_asset_directories_are_not_listed(self):
        for path in ("/assets/", "/assets/ships/", "/assets/fx/", "/ec2/assets/planets/"):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                self.pull(path)
            self.assertEqual(cm.exception.code, 404, msg=path)
            self.assertNotIn(b"index of", cm.exception.read().lower())

    def test_loader_looks_up_wired_filenames(self):
        from pathlib import Path
        js = (Path(__file__).resolve().parents[1] / "public/js/assets.js").read_text(encoding="utf-8")
        self.assertIn("assets/fx/backdrop.jpg", js)
        self.assertIn("${k}-64", js)
        self.assertIn("assets/ships/", js)
        self.assertIn("getBackdrop", js)
        map_js = (Path(__file__).resolve().parents[1] / "public/js/map.js").read_text(encoding="utf-8")
        self.assertIn("rotate(heading)", map_js)
        self.assertIn("clockwise from north", map_js)
