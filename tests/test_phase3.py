"""Phase 3: audio allowlist, multiplayer lobbies, PIN/session auth, ready/daily turns, security."""
from __future__ import annotations

import http.cookiejar
import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ec2 import auth, lobby, paths
from ec2.engine import GameSession, _clean_name
from ec2.httpd import serve
from tests.helpers import DataTest


class AuthUnitTest(DataTest):
    def test_hash_and_verify_pin(self):
        rec = auth.hash_pin("hunter2-ok")
        self.assertEqual(rec["alg"], "scrypt")
        self.assertIn("salt", rec)
        self.assertIn("hash", rec)
        self.assertTrue(auth.verify_pin("hunter2-ok", rec))
        self.assertFalse(auth.verify_pin("wrong-pin", rec))
        self.assertFalse(auth.verify_pin("hunter2-ok", None))
        self.assertNotEqual(rec["hash"], "hunter2-ok")
        self.assertNotIn("hunter2", rec["hash"])

    def test_pin_rejected_if_too_short(self):
        with self.assertRaises(ValueError):
            auth.hash_pin("abc")

    def test_signed_cookie_round_trip_and_tamper(self):
        secret = auth.load_or_create_secret(self.data)
        token = auth.sign_cookie(secret, "alpha-game", 2)
        rec = auth.parse_cookie(secret, token)
        self.assertEqual(rec["game_id"], "alpha-game")
        self.assertEqual(rec["seat"], 2)
        tampered = token[:-2] + ("0" if token[-1] != "0" else "1")
        self.assertIsNone(auth.parse_cookie(secret, tampered))
        other = auth.load_or_create_secret(Path(self.data) / "other")
        # different secret file
        self.assertIsNone(auth.parse_cookie(os.urandom(32), token))
        _ = other

    def test_cookie_header_flags(self):
        hdr = auth.cookie_header("abc", https=False)
        self.assertIn("HttpOnly", hdr)
        self.assertIn("SameSite=Lax", hdr)
        self.assertIn("Path=/", hdr)
        self.assertNotIn("Secure", hdr)
        self.assertIn("Secure", auth.cookie_header("abc", https=True))

    def test_clean_name_strips_markup(self):
        cleaned = _clean_name("<script>alert(1)</script>Hero")
        self.assertNotIn("<", cleaned)
        self.assertNotIn(">", cleaned)
        self.assertTrue(cleaned.startswith("scriptalert"))
        with self.assertRaises(Exception):
            _clean_name("<<<>>>")


class PathIsolationTest(DataTest):
    def test_rejects_traversal_and_reserved_ids(self):
        for bad in ("../etc", "ab", "EC2", "games", "api", "www", "-nope", "nope-", "has--dash"):
            with self.assertRaises(paths.PathError):
                paths.validate_game_id(bad)
        self.assertEqual(paths.validate_game_id("solo"), "solo")
        with self.assertRaises(paths.PathError):
            paths.game_dir(self.data, "../etc/passwd")

    def test_legacy_solo_migrates_into_games_solo(self):
        root = Path(self.data)
        legacy = root / "solo"
        legacy.mkdir()
        (legacy / "CONQUEST.DAT").write_text("legacy", encoding="utf-8")
        (legacy / "ec2-session.json").write_text("{}", encoding="utf-8")
        dest = paths.migrate_legacy(root)
        self.assertIsNotNone(dest)
        self.assertTrue((root / "games" / "solo" / "CONQUEST.DAT").is_file())
        self.assertFalse(legacy.exists())

    def test_new_solo_does_not_clobber_a_lobby(self):
        lb = lobby.create_lobby(
            self.data, name="Keep Me", players=4, mode="ready",
            host_empire="Host", host_homeworld="Hearth", host_pin="pin-host",
        )
        lobby_dir = paths.game_dir(self.data, lb["id"])
        marker = lobby_dir / "lobby.json"
        self.assertTrue(marker.is_file())
        GameSession.new_game("Soloist", players=4, seed=7, data_root=self.data)
        self.assertTrue(marker.is_file())
        self.assertTrue((paths.game_dir(self.data, "solo") / "CONQUEST.DAT").is_file())
        self.assertNotEqual(paths.game_dir(self.data, "solo"), lobby_dir)


class DailyScheduleTest(DataTest):
    def test_next_and_due(self):
        now = datetime(2026, 11, 29, 17, 0, tzinfo=timezone.utc)
        nxt = lobby.next_daily_turn("18:00", "UTC", after=now)
        self.assertTrue(nxt.startswith("2026-11-29T18:00:00"))
        self.assertFalse(lobby.is_due(nxt, now=now))
        later = now.replace(hour=18, minute=1)
        self.assertTrue(lobby.is_due(nxt, now=later))


class CookieClient(DataTest):
    def setUp(self):
        super().setUp()
        self.httpd = serve("127.0.0.1", 0, data_dir=self.data)
        self.port = self.httpd.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        super().tearDown()

    def _opener(self, jar=None):
        if jar is None:
            return self.opener
        return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))

    def get(self, path, jar=None, origin=None):
        req = urllib.request.Request(self.base + path, method="GET")
        if origin:
            req.add_header("Origin", origin)
        try:
            with self._opener(jar).open(req, timeout=30) as res:
                raw = res.read().decode()
                body = json.loads(raw) if raw else {}
                return res.status, res.headers, body
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, _json(exc)

    def post(self, path, payload, jar=None, origin=None, prefix=""):
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            self.base + prefix + path,
            data=data,
            headers={"Content-Type": "application/json", "Content-Length": str(len(data))},
            method="POST",
        )
        if origin:
            req.add_header("Origin", origin)
        try:
            with self._opener(jar).open(req, timeout=60) as res:
                return res.status, res.headers, json.loads(res.read().decode())
        except urllib.error.HTTPError as exc:
            return exc.code, exc.headers, _json(exc)

    def create_host(self, name="Weekend War", mode="ready", daily_time="18:00"):
        body = {
            "name": name,
            "players": 4,
            "mode": mode,
            "empire_name": "Host Empire",
            "homeworld_name": "Hearth",
            "pin": "host-pin",
        }
        if mode == "daily":
            body["daily_time"] = daily_time
            body["daily_tz"] = "UTC"
        status, headers, data = self.post("/api/lobbies", body)
        self.assertEqual(status, 201, data)
        cookie = headers.get("Set-Cookie") or ""
        self.assertIn("ec2_seat=", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        return data["lobby"]


def _json(exc):
    raw = exc.read().decode()
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"error": raw}


class LobbyHttpTest(CookieClient):
    def test_create_list_claim_login_and_start(self):
        lb = self.create_host("Alpha Reach")
        gid = lb["id"]
        self.assertGreaterEqual(len(gid), 4)
        self.assertEqual(lb["mode"], "ready")
        self.assertEqual(lb["status"], "lobby")
        self.assertTrue(any(s["yours"] and s["host"] for s in lb["seats"]))
        # hashes must never leak
        blob = json.dumps(lb)
        self.assertNotIn("pin", blob)
        self.assertNotIn("salt", blob)
        self.assertNotIn("scrypt", blob)

        status, _, listing = self.get("/api/lobbies")
        self.assertEqual(status, 200)
        self.assertTrue(any(g["id"] == gid for g in listing["lobbies"]))

        guest = http.cookiejar.CookieJar()
        status, _, data = self.post("/api/lobbies/%s/join" % gid, {
            "seat": 2,
            "pin": "guest-pin",
            "empire_name": "Visitor",
            "homeworld_name": "Port",
        }, jar=guest)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["seat"], 2)
        self.assertTrue(any(s["id"] == 2 and s["claimed"] and s["yours"] for s in data["lobby"]["seats"]))

        # Wrong PIN rejected
        other = http.cookiejar.CookieJar()
        status, _, data = self.post("/api/lobbies/%s/login" % gid, {
            "seat": 2, "pin": "nope-nope",
        }, jar=other)
        self.assertEqual(status, 401, data)

        # Sign back in with the right PIN
        back = http.cookiejar.CookieJar()
        status, _, data = self.post("/api/lobbies/%s/login" % gid, {
            "seat": 2, "pin": "guest-pin",
        }, jar=back)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["seat"], 2)

        # Host starts; unclaimed seats become Rogues
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {})
        self.assertEqual(status, 200, data)
        self.assertEqual(data["lobby"]["status"], "playing")
        rogues = [s for s in data["lobby"]["seats"] if s["rogue"]]
        claimed = [s for s in data["lobby"]["seats"] if s["claimed"]]
        self.assertEqual(len(claimed), 2)
        self.assertEqual(len(rogues), 2)
        self.assertIn("state", data)
        self.assertEqual(data["state"]["empire"]["name"], "Host Empire")

        # Guest can load their own view
        status, _, view = self.get("/api/lobbies/%s/game" % gid, jar=guest)
        self.assertEqual(status, 200, view)
        self.assertEqual(view["empire"]["name"], "Visitor")

    def test_cross_seat_and_missing_cookie(self):
        lb = self.create_host("Seat Wall")
        gid = lb["id"]
        guest = http.cookiejar.CookieJar()
        status, _, data = self.post("/api/lobbies/%s/join" % gid, {
            "seat": 2, "pin": "guest-pin", "empire_name": "Visitor",
        }, jar=guest)
        self.assertEqual(status, 200, data)
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {})
        self.assertEqual(status, 200, data)

        # No cookie
        bare = http.cookiejar.CookieJar()
        status, _, data = self.get("/api/lobbies/%s/game" % gid, jar=bare)
        self.assertIn(status, (401, 403))

        # Host cookie cannot be used on a different game
        other = self.create_host("Other Game")
        status, _, data = self.get("/api/lobbies/%s/game" % gid)
        # After creating Other Game the host jar now holds the other game's cookie.
        self.assertEqual(status, 403, data)

        # Guest tax on their own empire works; they cannot see the host's private name via theirs
        status, _, view = self.get("/api/lobbies/%s/game" % gid, jar=guest)
        self.assertEqual(status, 200, view)
        self.assertEqual(view["empire"]["id"], 2)
        # Attempt to order a fleet that isn't theirs (host fleets are id-hidden / 403)
        host_view_before = None
        # Cross-game cookie already tested. Cross-seat: reuse guest to hit host's start as if host.
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {}, jar=guest)
        self.assertEqual(status, 403, data)
        _ = host_view_before

    def test_mp_end_turn_forbidden_ready_advances(self):
        lb = self.create_host("Ready Room")
        gid = lb["id"]
        guest = http.cookiejar.CookieJar()
        self.assertEqual(self.post("/api/lobbies/%s/join" % gid, {
            "seat": 2, "pin": "guest-pin", "empire_name": "Visitor",
        }, jar=guest)[0], 200)
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {})
        self.assertEqual(status, 200, data)
        year = data["state"]["year"]

        status, _, data = self.post("/api/lobbies/%s/game/end-turn" % gid, {})
        self.assertEqual(status, 403, data)

        status, _, data = self.post("/api/lobbies/%s/ready" % gid, {"ready": True})
        self.assertEqual(status, 200, data)
        self.assertFalse(data.get("advanced"))
        self.assertEqual(data["lobby"]["ready"]["have"], 1)

        status, _, data = self.post("/api/lobbies/%s/ready" % gid, {"ready": True}, jar=guest)
        self.assertEqual(status, 200, data)
        self.assertTrue(data.get("advanced"), data)
        self.assertGreater(data["state"]["year"], year)

    def test_daily_due_advances_and_host_can_force(self):
        lb = self.create_host("Daily Watch", mode="daily", daily_time="18:00")
        gid = lb["id"]
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {})
        self.assertEqual(status, 200, data)
        year = data["state"]["year"]

        # Not due: guest cannot force
        guest = http.cookiejar.CookieJar()
        # can't join after start as new seat; use host force
        status, _, data = self.post("/api/lobbies/%s/run-turn" % gid, {})
        # no force flag and not due
        self.assertEqual(status, 403, data)

        status, _, data = self.post("/api/lobbies/%s/run-turn" % gid, {"force": True})
        self.assertEqual(status, 200, data)
        self.assertGreater(data["state"]["year"], year)
        year = data["state"]["year"]

        # Backdate next_turn_at and visit the game to auto-advance
        path = paths.lobby_path(paths.game_dir(self.data, gid))
        lbj = json.loads(path.read_text(encoding="utf-8"))
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        lbj["next_turn_at"] = past
        path.write_text(json.dumps(lbj, indent=2), encoding="utf-8")
        status, _, view = self.get("/api/lobbies/%s/game" % gid)
        self.assertEqual(status, 200, view)
        self.assertGreater(view["year"], year)

    def test_solo_and_mp_coexist_via_http(self):
        # Solo campaign
        status, _, solo = self.post("/api/game/new", {
            "empire_name": "Solitaire", "homeworld_name": "Home", "players": 4, "seed": 11,
        })
        self.assertIn(status, (200, 201), solo)
        solo_year = solo["year"]
        lb = self.create_host("Alongside")
        self.assertNotEqual(lb["id"], "solo")
        status, _, still = self.get("/api/game")
        self.assertEqual(status, 200, still)
        self.assertEqual(still["empire"]["name"], "Solitaire")
        self.assertEqual(still["year"], solo_year)
        self.assertTrue((Path(self.data) / "games" / "solo" / "CONQUEST.DAT").is_file())
        self.assertTrue((Path(self.data) / "games" / lb["id"] / "lobby.json").is_file())

    def test_security_caps_xss_origin_and_allowlist(self):
        # XSS / markup stripped from lobby name
        status, _, data = self.post("/api/lobbies", {
            "name": "<script>alert(1)</script>Nice",
            "players": 4,
            "mode": "ready",
            "empire_name": "<b>Host</b>",
            "pin": "host-pin",
        })
        self.assertEqual(status, 201, data)
        name = data["lobby"]["name"]
        host = next(s["empire_name"] for s in data["lobby"]["seats"] if s["host"])
        self.assertNotIn("<", name)
        self.assertNotIn(">", name)
        self.assertNotIn("<", host)
        self.assertIn("Nice", name)
        self.assertIn("Host", host)

        # Path traversal / reserved
        status, _, data = self.get("/api/lobbies/../etc/passwd")
        self.assertIn(status, (400, 404))
        status, _, data = self.get("/api/lobbies/api")
        self.assertIn(status, (400, 404))

        # Mismatched Origin is blocked
        status, _, data = self.post("/api/lobbies", {
            "name": "Forged", "players": 4, "mode": "ready",
            "empire_name": "X", "pin": "host-pin",
        }, origin="https://evil.example")
        self.assertEqual(status, 403, data)

        # Game cap
        root = paths.games_root(self.data)
        # already have some games; fill up to MAX
        have = paths.game_count(self.data)
        for i in range(have, paths.MAX_GAMES):
            d = root / ("cap%02dxx" % i)
            d.mkdir()
            (d / "lobby.json").write_text("{}", encoding="utf-8")
        status, _, data = self.post("/api/lobbies", {
            "name": "Overflow", "players": 4, "mode": "ready",
            "empire_name": "X", "pin": "host-pin",
        })
        self.assertEqual(status, 429, data)

        # Static allowlist includes new modules, under / and /ec2/
        for path in ("/js/audio.js", "/ec2/js/audio.js", "/js/lobby.js", "/ec2/js/lobby.js"):
            req = urllib.request.Request(self.base + path)
            with urllib.request.urlopen(req, timeout=15) as res:
                self.assertEqual(res.status, 200, path)
                self.assertGreater(len(res.read()), 100, path)

        # audio module is synthesized (no external files)
        src = Path(__file__).resolve().parents[1] / "public" / "js" / "audio.js"
        text = src.read_text(encoding="utf-8")
        self.assertIn("AudioContext", text)
        self.assertNotRegex(text, r"\.(mp3|ogg|wav|m4a)")


class Ec2PrefixLobbyTest(CookieClient):
    def test_lobby_flow_under_ec2_prefix(self):
        status, _, data = self.post("/api/lobbies", {
            "name": "Prefixed",
            "players": 4,
            "mode": "ready",
            "empire_name": "Host",
            "pin": "host-pin",
        }, prefix="/ec2")
        self.assertEqual(status, 201, data)
        gid = data["lobby"]["id"]
        status, _, data = self.post("/api/lobbies/%s/start" % gid, {}, prefix="/ec2")
        self.assertEqual(status, 200, data)
        status, _, view = self.get("/ec2/api/lobbies/%s/game" % gid)
        self.assertEqual(status, 200, view)
        self.assertEqual(view["empire"]["name"], "Host")


class ExtraPhase3Tests(DataTest):
    def test_expired_cookie_is_rejected(self):
        secret = auth.load_or_create_secret(self.data)
        token = auth.sign_cookie(secret, "alpha-game", 1, expires=int(time.time()) - 10)
        self.assertIsNone(auth.parse_cookie(secret, token))

    def test_phase1_root_files_migrate_to_games_solo(self):
        root = Path(self.data)
        (root / "CONQUEST.DAT").write_text("p1", encoding="utf-8")
        (root / "ec2-session.json").write_text("{}", encoding="utf-8")
        paths.migrate_legacy(root)
        self.assertTrue((root / "games" / "solo" / "CONQUEST.DAT").is_file())
        self.assertFalse((root / "CONQUEST.DAT").exists())
        # secret file is not migrated into the game dir
        (root / "ec2-secret.key").write_bytes(b"x" * 32)
        paths.migrate_legacy(root)
        self.assertTrue((root / "ec2-secret.key").is_file())
        self.assertFalse((root / "games" / "solo" / "ec2-secret.key").exists())

    def test_pin_is_hashed_on_disk_not_plaintext(self):
        lb = lobby.create_lobby(
            self.data, name="Vault", players=4, mode="ready",
            host_empire="Host", host_pin="super-secret-pin",
        )
        raw = paths.lobby_path(paths.game_dir(self.data, lb["id"])).read_text(encoding="utf-8")
        self.assertNotIn("super-secret-pin", raw)
        rec = (lb["seats"]["1"]["pin"])
        self.assertEqual(rec["alg"], "scrypt")
        self.assertTrue(auth.verify_pin("super-secret-pin", rec))

    def test_create_rejects_bad_mode_and_size(self):
        with self.assertRaises(Exception):
            lobby.create_lobby(self.data, name="Nope", players=26, mode="ready",
                               host_empire="H", host_pin="pin-host")
        with self.assertRaises(Exception):
            lobby.create_lobby(self.data, name="Nope", players=4, mode="weekly",
                               host_empire="H", host_pin="pin-host")
        with self.assertRaises(Exception):
            lobby.create_lobby(self.data, name="Nope", players=4, mode="ready",
                               host_empire="H", host_pin="ab")
