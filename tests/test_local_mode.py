# EC2 - public domain (Unlicense). See LICENSE.
"""--local mode, OS data-dir defaults, lobby lockout, and estcon auto-discovery."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from ec2 import paths
from ec2.__main__ import parse_runtime
from ec2.httpd import serve
from tests.helpers import ROOT, DataTest


class DefaultLocalDataDirTest(unittest.TestCase):
    def test_linux_xdg_and_fallback(self):
        home = Path("/home/chris")
        with_xdg = paths.default_local_data_dir(
            platform="linux",
            environ={"XDG_DATA_HOME": "/custom/data"},
            home=home,
        )
        self.assertEqual(with_xdg, Path("/custom/data/ec2"))
        fallback = paths.default_local_data_dir(
            platform="linux",
            environ={},
            home=home,
        )
        self.assertEqual(fallback, home / ".local" / "share" / "ec2")

    def test_macos_application_support(self):
        home = Path("/Users/chris")
        got = paths.default_local_data_dir(platform="darwin", environ={}, home=home)
        self.assertEqual(got, home / "Library" / "Application Support" / "EC2")

    def test_windows_localappdata_and_fallback(self):
        home = Path("C:/Users/chris")
        with_local = paths.default_local_data_dir(
            platform="win32",
            environ={"LOCALAPPDATA": "C:/Users/chris/AppData/Local"},
            home=home,
        )
        self.assertEqual(with_local, Path("C:/Users/chris/AppData/Local") / "EC2")
        fallback = paths.default_local_data_dir(
            platform="win32",
            environ={},
            home=home,
        )
        self.assertEqual(fallback, home / "EC2")


class LocalCliOptionsTest(unittest.TestCase):
    def test_local_defaults_loopback_ephemeral_port_and_os_data_dir(self):
        opts = parse_runtime(["--local"], environ={})
        self.assertTrue(opts.local_mode)
        self.assertEqual(opts.host, "127.0.0.1")
        self.assertEqual(opts.port, 0)
        self.assertTrue(opts.open_browser)
        self.assertEqual(
            Path(opts.data_dir),
            paths.default_local_data_dir(platform=sys.platform, environ={}),
        )

    def test_local_respects_explicit_host_port_data_dir_and_no_browser(self):
        opts = parse_runtime(
            ["--local", "--no-browser", "--host", "0.0.0.0", "--port", "9000", "--data-dir", "/tmp/ec2-x"],
            environ={"EC2_HOST": "1.2.3.4", "EC2_PORT": "1111", "EC2_DATA_DIR": "/ignored"},
        )
        self.assertTrue(opts.local_mode)
        self.assertEqual(opts.host, "0.0.0.0")
        self.assertEqual(opts.port, 9000)
        self.assertEqual(opts.data_dir, "/tmp/ec2-x")
        self.assertFalse(opts.open_browser)
        self.assertTrue(opts.host_explicit)
        self.assertTrue(opts.port_explicit)
        self.assertTrue(opts.data_dir_explicit)

    def test_local_respects_ec2_port_and_data_dir_env_when_flags_omitted(self):
        opts = parse_runtime(
            ["--local", "--no-browser"],
            environ={"EC2_PORT": "9090", "EC2_DATA_DIR": "/var/ec2-saves", "EC2_HOST": "0.0.0.0"},
        )
        self.assertEqual(opts.host, "127.0.0.1")  # --local wins unless --host is passed
        self.assertEqual(opts.port, 9090)
        self.assertEqual(opts.data_dir, "/var/ec2-saves")

    def test_normal_mode_defaults_unchanged(self):
        opts = parse_runtime([], environ={})
        self.assertFalse(opts.local_mode)
        self.assertEqual(opts.host, "127.0.0.1")
        self.assertEqual(opts.port, 8080)
        self.assertIsNone(opts.data_dir)
        self.assertFalse(opts.open_browser)

    def test_normal_mode_uses_env_defaults(self):
        opts = parse_runtime(
            [],
            environ={"EC2_HOST": "0.0.0.0", "EC2_PORT": "8088", "EC2_DATA_DIR": "/srv/ec2"},
        )
        self.assertFalse(opts.local_mode)
        self.assertEqual(opts.host, "0.0.0.0")
        self.assertEqual(opts.port, 8088)
        self.assertEqual(opts.data_dir, "/srv/ec2")


class EstconDiscoveryTest(unittest.TestCase):
    def _tree(self):
        tmp = Path(tempfile.mkdtemp(prefix="ec2-estcon-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        repo = tmp / "ec2"
        repo.mkdir()
        sibling = tmp / "estcon"
        pkg = sibling / "estcon"
        pkg.mkdir(parents=True)
        (pkg / "__init__.py").write_text("# sibling estcon\n", encoding="utf-8")
        return tmp, repo, sibling

    def test_finds_sibling_estcon_without_env(self):
        tmp, repo, sibling = self._tree()
        found = paths.find_estcon_path(
            explicit=None,
            environ={},
            repo_root=repo,
            cwd=repo,
            home=tmp / "no-home",
            try_import=False,
        )
        self.assertEqual(found, sibling.resolve())

    def test_explicit_path_wins_over_sibling(self):
        tmp, repo, sibling = self._tree()
        other = tmp / "other-estcon"
        (other / "estcon").mkdir(parents=True)
        (other / "estcon" / "__init__.py").write_text("# explicit\n", encoding="utf-8")
        found = paths.find_estcon_path(
            explicit=str(other),
            environ={"EC2_ESTCON_PATH": str(sibling)},
            repo_root=repo,
            cwd=repo,
            home=tmp / "no-home",
            try_import=False,
        )
        self.assertEqual(found, other.resolve())

    def test_env_used_when_no_explicit_argument(self):
        tmp, repo, sibling = self._tree()
        other = tmp / "env-estcon"
        (other / "estcon").mkdir(parents=True)
        (other / "estcon" / "__init__.py").write_text("# env\n", encoding="utf-8")
        found = paths.find_estcon_path(
            explicit=None,
            environ={"EC2_ESTCON_PATH": str(other)},
            repo_root=repo,
            cwd=repo,
            home=tmp / "no-home",
            try_import=False,
        )
        self.assertEqual(found, other.resolve())

    def test_cwd_parent_esterian_conquest_layout(self):
        tmp = Path(tempfile.mkdtemp(prefix="ec2-estcon-layout-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        engine = tmp / "esterian-conquest" / "estcon"
        (engine / "estcon").mkdir(parents=True)
        (engine / "estcon" / "__init__.py").write_text("# layout\n", encoding="utf-8")
        cwd = tmp / "work"
        cwd.mkdir()
        found = paths.find_estcon_path(
            explicit=None,
            environ={},
            repo_root=tmp / "missing-ec2-repo",
            cwd=cwd,
            home=tmp / "no-home",
            try_import=False,
        )
        self.assertEqual(found, engine.resolve())

    def test_missing_estcon_prints_setup_commands(self):
        tmp = Path(tempfile.mkdtemp(prefix="ec2-estcon-missing-"))
        self.addCleanup(lambda: shutil.rmtree(tmp, ignore_errors=True))
        with self.assertRaises(FileNotFoundError) as ctx:
            paths.find_estcon_path(
                explicit=None,
                environ={},
                repo_root=tmp / "ec2",
                cwd=tmp / "ec2",
                home=tmp / "no-home",
                try_import=False,
            )
        msg = str(ctx.exception)
        self.assertIn("git clone https://github.com/cnystrom/estcon.git ../estcon", msg)
        self.assertIn("pip install git+https://github.com/cnystrom/estcon.git", msg)


class _HttpMixin:
    def get(self, path):
        url = self.base + path
        try:
            with urllib.request.urlopen(url, timeout=15) as res:
                body = res.read()
                return res.status, json.loads(body) if "json" in (res.headers.get("Content-Type") or "") else body
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode()
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                body = {"error": raw}
            return exc.code, body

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


class LocalModeServerTest(_HttpMixin, DataTest):
    def setUp(self):
        super().setUp()
        self.httpd = serve("127.0.0.1", 0, data_dir=self.data, local_mode=True)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def test_binds_open_port_status_blocks_lobbies_and_allows_solo(self):
        self.assertIsInstance(self.port, int)
        self.assertGreater(self.port, 0)

        status, payload = self.get("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["local_mode"])
        self.assertFalse(payload["exists"])

        status, payload = self.get("/api/lobbies")
        self.assertEqual(status, 404)
        self.assertEqual(payload.get("error"), "Multiplayer lobbies are disabled in local mode")

        status, payload = self.post("/api/lobbies", {"name": "Nope", "pin": "1234"})
        self.assertEqual(status, 404)
        self.assertEqual(payload.get("error"), "Multiplayer lobbies are disabled in local mode")

        status, state = self.post("/api/game/new", {
            "empire_name": "Local Empire",
            "homeworld_name": "Hearth",
            "players": 4,
            "seed": 2026,
        })
        self.assertEqual(status, 201)
        self.assertEqual(state["empire"]["name"], "Local Empire")
        self.assertEqual(state["year"], 3000)

        status, payload = self.get("/api/status")
        self.assertEqual(status, 200)
        self.assertTrue(payload["local_mode"])
        self.assertTrue(payload["exists"])
        self.assertEqual(payload["empire_name"], "Local Empire")

        status, state = self.get("/api/game/state")
        self.assertEqual(status, 200)
        self.assertEqual(state["empire"]["name"], "Local Empire")

        status, result = self.post("/api/game/end-turn", {"seed": 1})
        self.assertEqual(status, 200)
        self.assertEqual(result["year"], 3001)
        self.assertIn("state", result)
        self.assertEqual(result["state"]["year"], 3001)


class NormalModeServerUnchangedTest(_HttpMixin, DataTest):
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

    def test_status_is_not_local_and_lobbies_still_work(self):
        self.assertFalse(getattr(self.httpd.app, "local_mode", True))
        status, payload = self.get("/api/status")
        self.assertEqual(status, 200)
        self.assertFalse(payload["local_mode"])
        self.assertFalse(payload["exists"])

        status, payload = self.get("/api/lobbies")
        self.assertEqual(status, 200)
        self.assertIn("lobbies", payload)
        self.assertEqual(payload["lobbies"], [])

        status, payload = self.post("/api/lobbies", {
            "name": "Weekend Campaign",
            "players": 4,
            "empire_name": "Host",
            "pin": "2468",
        })
        self.assertEqual(status, 201)
        self.assertEqual(payload["lobby"]["name"], "Weekend Campaign")


class LocalCliSmokeTest(unittest.TestCase):
    def test_subprocess_local_no_browser_serves_and_prints_url(self):
        data = Path("/tmp/ec2-local-smoke")
        if data.exists():
            shutil.rmtree(data)
        env = os.environ.copy()
        for key in ("EC2_ESTCON_PATH", "EC2_PORT", "EC2_HOST", "EC2_DATA_DIR"):
            env.pop(key, None)
        env["PYTHONUNBUFFERED"] = "1"
        env.setdefault("EC2_SCRYPT_N", "1024")
        proc = subprocess.Popen(
            [sys.executable, "-m", "ec2", "--local", "--no-browser", "--data-dir", str(data)],
            cwd=str(ROOT),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        output = ""
        try:
            url = None
            port = None
            deadline = time.time() + 20
            while time.time() < deadline:
                line = proc.stdout.readline()
                if not line:
                    if proc.poll() is not None:
                        break
                    time.sleep(0.05)
                    continue
                output += line
                match = re.search(r"http://127\.0\.0\.1:(\d+)/", line)
                if match:
                    port = int(match.group(1))
                    url = f"http://127.0.0.1:{port}"
                    break
            self.assertIsNotNone(url, msg=f"CLI did not print a URL.\nstdout={output!r}\nstderr={proc.stderr.read() if proc.poll() is not None else ''}")
            self.assertGreater(port, 0)
            self.assertIn(str(data), output)

            with urllib.request.urlopen(url + "/", timeout=15) as res:
                self.assertEqual(res.status, 200)
                body = res.read()
                self.assertIn(b"Esterian Conquest", body)

            with urllib.request.urlopen(url + "/api/status", timeout=15) as res:
                self.assertEqual(res.status, 200)
                payload = json.loads(res.read().decode())
            self.assertTrue(payload["local_mode"])
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
            if proc.stdout:
                try:
                    leftover = proc.stdout.read()
                    output += leftover
                except Exception:  # noqa: BLE001
                    pass
                proc.stdout.close()
            if proc.stderr:
                proc.stderr.close()
            shutil.rmtree(data, ignore_errors=True)
        self.assertFalse(data.exists())



class LocalModeFrontendTest(unittest.TestCase):
    def test_ui_hides_multiplayer_when_status_local_mode(self):
        index = (ROOT / "public" / "index.html").read_text(encoding="utf-8")
        main = (ROOT / "public" / "js" / "main.js").read_text(encoding="utf-8")
        lobby = (ROOT / "public" / "js" / "lobby.js").read_text(encoding="utf-8")
        self.assertIn('id="start-tabs"', index)
        self.assertIn('id="tab-multi"', index)
        self.assertIn('id="lobby-root"', index)
        self.assertIn("applyLocalMode", main)
        self.assertIn("status.local_mode", main)
        self.assertIn('tabs.hidden = localMode', main)
        self.assertIn("if (localMode)", main)
        self.assertIn("this.disabled = false", lobby)
        self.assertIn("if (this.disabled) return;", lobby)
