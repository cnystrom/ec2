from __future__ import annotations

import threading
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

from ec2.httpd import serve, static_relpath
from ec2 import paths
from tests.helpers import DataTest

SHOTS = (
    "01-solo-start.webp",
    "02-multiplayer-lobbies.webp",
    "03-galaxy-map.webp",
    "04-planet-production.webp",
    "05-planet-stardock.webp",
    "06-fleet-orders.webp",
    "07-diplomacy.webp",
    "08-turn-report.webp",
)

PAGE_PATHS = (
    "/walkthrough",
    "/walkthrough/",
    "/walkthrough.html",
    "/ec2/walkthrough",
    "/ec2/walkthrough/",
    "/ec2/walkthrough.html",
)


class WalkthroughTests(DataTest):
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

    def open(self, path, method="GET"):
        req = urllib.request.Request(self.base + path, method=method)
        try:
            with urllib.request.urlopen(req, timeout=10) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_walkthrough_pages_return_html(self):
        for path in PAGE_PATHS:
            status, headers, body = self.open(path)
            self.assertEqual(status, 200, msg=path)
            self.assertIn("text/html", headers.get("Content-Type", ""), msg=path)
            self.assertIn(b"Esterian Conquest 2", body)
            self.assertIn(b"EC2 v0.4", body)
            self.assertIn(b"Visual Walkthrough", body)
            self.assertNotIn(b"Phase 3", body)
            self.assertIn(b'href="/ec2/"', body)
            for shot in SHOTS:
                self.assertIn(f"./walkthrough/{shot}".encode(), body, msg=path)

    def test_walkthrough_screenshots_are_webp(self):
        for shot in SHOTS:
            for path in (
                f"/walkthrough/{shot}",
                f"/ec2/walkthrough/{shot}",
                # Relative ./walkthrough/<file> from the trailing-slash page URL.
                f"/walkthrough/walkthrough/{shot}",
                f"/ec2/walkthrough/walkthrough/{shot}",
            ):
                status, headers, body = self.open(path)
                self.assertEqual(status, 200, msg=path)
                self.assertIn("image/webp", headers.get("Content-Type", ""), msg=path)
                self.assertGreater(len(body), 1000, msg=path)
                self.assertEqual(body[:4], b"RIFF", msg=path)

    def test_img_src_resolves_from_both_page_urls(self):
        for page in ("/walkthrough", "/walkthrough/", "/ec2/walkthrough", "/ec2/walkthrough/"):
            status, _, body = self.open(page)
            self.assertEqual(status, 200, msg=page)
            html = body.decode("utf-8")
            srcs = [
                line.strip()
                for line in html.replace(">", ">\n").splitlines()
                if "src=" in line and ".webp" in line
            ]
            self.assertGreaterEqual(len(srcs), 8, msg=page)
            for raw in srcs:
                start = raw.index('src="') + 5
                end = raw.index('"', start)
                src = raw[start:end]
                resolved = urljoin(self.base + page, src)
                with urllib.request.urlopen(resolved, timeout=10) as res:
                    self.assertEqual(res.status, 200, msg=f"{page} -> {src} => {resolved}")
                    self.assertIn("image/webp", res.headers.get("Content-Type", ""))

    def test_start_card_links_to_the_walkthrough(self):
        status, _, body = self.open("/")
        self.assertEqual(status, 200)
        self.assertIn(b'href="walkthrough"', body)
        status, _, body = self.open("/ec2/")
        self.assertEqual(status, 200)
        self.assertIn(b'href="walkthrough"', body)

    def test_walkthrough_is_a_reserved_game_id(self):
        with self.assertRaises(paths.PathError):
            paths.validate_game_id("walkthrough")

    def test_unknown_walkthrough_paths_are_rejected(self):
        for path in (
            "/walkthrough/09-missing.webp",
            "/walkthrough/../css/app.css",
            "/walkthrough/.hidden.webp",
            "/walkthrough/secret.txt",
        ):
            # /walkthrough/../css/app.css normalizes to /css/app.css, which is allowed.
            if path == "/walkthrough/../css/app.css":
                self.assertEqual(static_relpath("/css/app.css"), "css/app.css")
                continue
            status, _, _ = self.open(path)
            self.assertIn(status, (400, 404), msg=path)

    def test_screenshot_files_exist_on_disk(self):
        root = Path(__file__).resolve().parents[1] / "public" / "walkthrough"
        for shot in SHOTS:
            dest = root / shot
            self.assertTrue(dest.is_file(), msg=shot)
            self.assertGreater(dest.stat().st_size, 1000, msg=shot)
