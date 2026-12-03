from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request

from ec2.httpd import MAX_BODY, serve, static_relpath, normalize_path
from tests.helpers import DataTest


class SecurityTests(DataTest):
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

    def open(self, path, method="GET", data=None, headers=None, timeout=10):
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=headers or {},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout) as res:
                return res.status, dict(res.headers), res.read()
        except urllib.error.HTTPError as exc:
            return exc.code, dict(exc.headers), exc.read()

    def test_index_and_css_allowed(self):
        status, headers, body = self.open("/")
        self.assertEqual(status, 200)
        self.assertIn(b"Esterian Conquest 2", body)
        self.assertIn(b"EC2 v0.4", body)
        self.assertNotIn(b"Phase 3", body)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        status, headers, body = self.open("/css/app.css")
        self.assertEqual(status, 200)
        self.assertIn(b"--cyan", body)
        status, _, body = self.open("/js/main.js")
        self.assertEqual(status, 200)
        self.assertIn(b"endTurn", body)
        status, _, body = self.open("/favicon.svg")
        self.assertEqual(status, 200)

    def test_ec2_base_path_serves_the_same_app(self):
        status, _, body = self.open("/ec2/")
        self.assertEqual(status, 200)
        self.assertIn(b"Esterian Conquest 2", body)
        self.assertIn(b"EC2 v0.4", body)
        self.assertNotIn(b"Phase 3", body)
        status, _, body = self.open("/ec2/css/app.css")
        self.assertEqual(status, 200)
        self.assertIn(b"--cyan", body)
        status, _, body = self.open("/ec2/index.html")
        self.assertEqual(status, 200)

    def test_no_directory_listing(self):
        for path in ("/css/", "/css", "/js/", "/assets/", "/assets/ships/",
                     "/ec2/css/", "/ec2/assets/"):
            status, _, body = self.open(path)
            self.assertEqual(status, 404, msg=path)
            # Must not look like a listing
            lower = body.lower()
            self.assertNotIn(b"index of", lower)
            self.assertNotIn(b"<ul", lower)

    def test_unknown_and_disallowed_paths(self):
        for path in (
            "/secret.py",
            "/ec2/engine.py",
            "/README.md",
            "/../README.md",
            "/css/../js/main.js",  # normpath would be /js/main.js — we also reject `..` before that? 
            "/assets/ships/nope.txt",
            "/js/not-a-module.js",
        ):
            # After normalize, /css/../js/main.js becomes /js/main.js if `..` is collapsed
            # Our normalize uses posixpath.normpath THEN rejects leftover `..`.
            # /css/../js/main.js normalizes to /js/main.js which IS allowed.
            if path == "/css/../js/main.js":
                continue
            status, _, _ = self.open(path)
            self.assertIn(status, (400, 404), msg=path)

    def test_path_traversal_rejected(self):
        # Normalization may collapse `..`, but the result is still not on the allowlist
        # and is never resolved onto the filesystem outside public/.
        self.assertEqual(normalize_path("/ec2/../../etc/passwd"), "/etc/passwd")
        self.assertIsNone(static_relpath("/etc/passwd"))
        self.assertIsNone(static_relpath(normalize_path("/assets/../../ec2/engine.py")))
        status, _, _ = self.open("/../../etc/passwd")
        self.assertIn(status, (400, 404))
        status, _, _ = self.open("/ec2/../../etc/passwd")
        self.assertIn(status, (400, 404))

    def test_normalized_relative_still_only_allowlist(self):
        # A sneaky request that normalizes onto an allowed file should work,
        # but a normalized path outside the allowlist must not.
        status, _, body = self.open("/css/../js/main.js")
        self.assertEqual(status, 200)
        self.assertIn(b"endTurn", body)

    def test_oversized_body_rejected(self):
        blob = json.dumps({"empire_name": "X" * (MAX_BODY)}).encode()
        self.assertGreater(len(blob), MAX_BODY)
        status, _, body = self.open(
            "/api/game/new",
            method="POST",
            data=blob,
            headers={"Content-Type": "application/json", "Content-Length": str(len(blob))},
        )
        self.assertEqual(status, 413)
        payload = json.loads(body)
        self.assertIn("too large", payload["error"].lower())

    def test_missing_content_length(self):
        # urllib always sends Content-Length; speak to the handler logic via a raw request.
        import socket
        s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            s.sendall(b"POST /api/game/tax HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            data = s.recv(4096)
        finally:
            s.close()
        self.assertTrue(data.startswith(b"HTTP/1.1 411") or b" 411 " in data)

    def test_no_secrets_in_tree(self):
        from pathlib import Path
        root = Path(__file__).resolve().parents[1]
        banned = ("BEGIN " "PRIVATE KEY", "AKIA", "ghp_", "xoxb-", "SECRET_KEY =")
        for path in root.rglob("*"):
            if path.suffix in {".py", ".js", ".html", ".md", ".css", ".json"} and path.is_file():
                if ".data" in path.parts or "__pycache__" in path.parts or "tests" in path.parts:
                    continue
                text = path.read_text(encoding="utf-8", errors="replace")
                for token in banned:
                    self.assertNotIn(token, text, msg=str(path))
