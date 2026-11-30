# EC2 - public domain (Unlicense). See LICENSE.
"""Lightweight HTTP/JSON server with a strict static-file allowlist."""
from __future__ import annotations

import json
import posixpath
import threading
from http import HTTPStatus
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from . import __version__, auth, engine, lobby, paths
from .engine import EngineError, GameSession, catalog, status_payload

MAX_BODY = 64 * 1024
STATIC_EXACT = {
    "/",
    "/index.html",
    "/favicon.ico",
    "/favicon.svg",
    "/css/app.css",
    "/js/main.js",
    "/js/api.js",
    "/js/assets.js",
    "/js/map.js",
    "/js/panel.js",
    "/js/report.js",
    "/js/diplomacy.js",
    "/js/battle.js",
    "/js/audio.js",
    "/js/lobby.js",
    "/js/roster.js",
}
ASSET_PREFIX = "/assets/"
ASSET_EXTS = {".png", ".webp", ".svg", ".jpg", ".jpeg", ".gif"}
SAFE_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-")
WALKTHROUGH_PAGES = {"/walkthrough", "/walkthrough/", "/walkthrough.html"}
WALKTHROUGH_SHOTS = {
    "01-solo-start.webp",
    "02-multiplayer-lobbies.webp",
    "03-galaxy-map.webp",
    "04-planet-production.webp",
    "05-planet-stardock.webp",
    "06-fleet-orders.webp",
    "07-diplomacy.webp",
    "08-turn-report.webp",
}
WALKTHROUGH_ALIASES = {
    "/walkthrough/css/app.css": "css/app.css",
    "/walkthrough/favicon.svg": "favicon.svg",
}

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".webp": "image/webp",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
}


class App:
    def __init__(self, data_dir: Path, public_dir: Path, local_mode: bool = False):
        self.data_dir = Path(data_dir)
        self.public_dir = Path(public_dir)
        self.local_mode = bool(local_mode)
        self.lock = threading.RLock()
        self._session: GameSession | None = None
        self._games: dict[str, GameSession] = {}
        self.secret = auth.load_or_create_secret(self.data_dir)
        self.lobby_limiter = auth.RateLimiter(window_s=60.0, max_events=8)
        self.login_limiter = auth.RateLimiter(window_s=60.0, max_events=10)

    def session(self, required: bool = True) -> GameSession | None:
        if self._session is None and GameSession.exists(self.data_dir):
            self._session = GameSession.load_existing(self.data_dir)
        if required and self._session is None:
            raise EngineError("No active game. Start a new game first.", 404)
        return self._session

    def set_session(self, sess: GameSession | None):
        self._session = sess
        if sess is not None:
            self._games[sess.game_id or "solo"] = sess

    def game_session(self, game_id: str, seat: int) -> GameSession:
        key = f"{game_id}:{int(seat)}"
        cached = self._games.get(key)
        if cached is not None:
            cached.emp = int(seat)
            cached.reload()
            return cached
        sess = lobby.open_session(self.data_dir, game_id, int(seat))
        self._games[key] = sess
        return sess


class EC2Server(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, addr, handler, app: App):
        self.app = app
        super().__init__(addr, handler)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Keep test output quiet; operators can still wrap if they want logs.
            sys_stderr = getattr(self, "_log", None)
            if os_env_debug():
                super().log_message(fmt, *args)

        def do_GET(self):
            self._dispatch("GET")

        def do_HEAD(self):
            self._dispatch("HEAD")

        def do_POST(self):
            self._dispatch("POST")

        def do_OPTIONS(self):
            # Same-origin app; no CORS wildcards. Reply simply for preflight safety.
            self._send(204, b"", "text/plain")

        def _dispatch(self, method: str):
            try:
                path = normalize_path(self.path)
            except EngineError as exc:
                self._error(exc)
                return
            api = api_route(path)
            if api is not None:
                if method == "HEAD":
                    # Body-less status for health-ish routes.
                    self._handle_api(method, api, None)
                    return
                body = None
                if method == "POST":
                    try:
                        body = self._read_body()
                    except EngineError as exc:
                        self._error(exc)
                        return
                self._handle_api(method, api, body)
                return
            if method in ("GET", "HEAD"):
                self._serve_static(path, method == "HEAD")
                return
            self._error(EngineError("Method not allowed.", 405))

        def _read_body(self) -> Any:
            raw_len = self.headers.get("Content-Length")
            if raw_len is None:
                raise EngineError("Content-Length required.", 411)
            try:
                length = int(raw_len)
            except ValueError as exc:
                raise EngineError("Invalid Content-Length.", 400) from exc
            if length < 0:
                raise EngineError("Invalid Content-Length.", 400)
            if length > MAX_BODY:
                # Consume nothing further; close the connection after 413.
                raise EngineError("Request body too large.", 413)
            data = self.rfile.read(length) if length else b""
            if not data:
                return {}
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype and ctype not in ("application/json", "text/json", "text/plain", ""):
                raise EngineError("Send JSON (application/json).", 415)
            try:
                return json.loads(data.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise EngineError("Request body must be valid JSON.") from exc

        def _handle_api(self, method: str, route: str, body: Any):
            ctx = RequestCtx(self)
            if method == "POST" and not auth.origin_ok(self.headers, self.headers.get("Host")):
                self._error(EngineError("Cross-origin request blocked.", 403))
                return
            try:
                result, status = handle_api(app, method, route, body or {}, ctx)
            except EngineError as exc:
                self._error(exc, extra=ctx.extra_headers)
                return
            except FileNotFoundError as exc:
                self._error(EngineError(str(exc), 500), extra=ctx.extra_headers)
                return
            except paths.PathError as exc:
                self._error(EngineError(str(exc), 400), extra=ctx.extra_headers)
                return
            payload = json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if method == "HEAD":
                self._send(status, b"", "application/json; charset=utf-8", length=len(payload), extra=ctx.extra_headers)
            else:
                self._send(status, payload, "application/json; charset=utf-8", extra=ctx.extra_headers)

        def _serve_static(self, path: str, head: bool):
            rel = static_relpath(path)
            if rel is None:
                self._error(EngineError("Not found.", 404))
                return
            full = (app.public_dir / rel).resolve()
            try:
                full.relative_to(app.public_dir.resolve())
            except ValueError:
                self._error(EngineError("Not found.", 404))
                return
            if not full.is_file():
                # /favicon.ico can fall back to the svg mark.
                if rel == "favicon.ico":
                    full = (app.public_dir / "favicon.svg").resolve()
                if not full.is_file():
                    # Never list directories.
                    self._error(EngineError("Not found.", 404))
                    return
            data = b"" if head else full.read_bytes()
            ctype = CONTENT_TYPES.get(full.suffix.lower(), "application/octet-stream")
            length = full.stat().st_size if head else len(data)
            self._send(200, data, ctype, length=length)

        def _error(self, exc: EngineError, extra=None):
            status = int(getattr(exc, "status", 400) or 400)
            payload = json.dumps({"error": str(exc), "status": status}).encode("utf-8")
            # Static 404s still get a small JSON body so the API and UI share a shape.
            self._send(status, payload, "application/json; charset=utf-8", extra=extra)

        def _send(self, status: int, body: bytes, content_type: str, length: int | None = None, extra=None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length if length is not None else len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src https://fonts.gstatic.com; img-src 'self' data:; "
                "connect-src 'self'; media-src 'none'; object-src 'none'; "
                "frame-ancestors 'self'; base-uri 'self'; form-action 'self'",
            )
            self.send_header("Cache-Control", "no-store" if content_type.startswith("application/json") else "public, max-age=60")
            self.send_header("Connection", "close")
            for key, val in (extra or []):
                self.send_header(key, val)
            self.end_headers()
            if body and self.command != "HEAD":
                try:
                    self.wfile.write(body)
                except BrokenPipeError:
                    pass

        def version_string(self):
            return f"EC2/{__version__}"

    return Handler


def os_env_debug() -> bool:
    import os
    return os.environ.get("EC2_HTTP_LOG", "").strip() in ("1", "true", "yes")


def normalize_path(raw: str) -> str:
    parsed = urlparse(raw)
    path = unquote(parsed.path or "/")
    if "\\" in path or "\x00" in path:
        raise EngineError("Not found.", 404)
    path = posixpath.normpath(path)
    if not path.startswith("/"):
        path = "/" + path
    if ".." in path.split("/"):
        raise EngineError("Not found.", 404)
    if path != "/" and path.endswith("/"):
        # Directories are not listed and have no index auto-serve except /.
        # Keep a trailing slash only for the two app roots.
        if path not in ("/ec2/",):
            path = path  # leave it so /css/ and /assets/ miss the exact allowlist
    return path


def strip_base(path: str) -> str:
    """Treat /ec2 and /ec2/... as the same app mounted at /ec2/."""
    if path == "/ec2":
        return "/"
    if path.startswith("/ec2/"):
        rest = path[4:]
        return rest if rest else "/"
    return path


def api_route(path: str) -> str | None:
    inner = strip_base(path)
    if inner == "/api" or inner.startswith("/api/"):
        route = inner[4:] or "/"
        if not route.startswith("/"):
            route = "/" + route
        return route
    return None



def walkthrough_shot(inner: str) -> str | None:
    """Map /walkthrough/<file>.webp and /walkthrough/walkthrough/<file>.webp.

    Relative ./walkthrough/*.webp from /walkthrough (no trailing slash) becomes
    /walkthrough/<file>.webp. The same src from /walkthrough/ becomes
    /walkthrough/walkthrough/<file>.webp. Both must resolve to the files in
    public/walkthrough/.
    """
    if inner.startswith("/walkthrough/walkthrough/"):
        inner = "/walkthrough/" + inner[len("/walkthrough/walkthrough/"):]
    if not inner.startswith("/walkthrough/"):
        return None
    rel = inner.lstrip("/")
    if not set(rel) <= SAFE_CHARS:
        return None
    if "/." in rel or rel.startswith(".") or rel.endswith("/"):
        return None
    path = Path(rel)
    if path.suffix.lower() != ".webp":
        return None
    if path.parent.as_posix() != "walkthrough":
        return None
    if path.name not in WALKTHROUGH_SHOTS:
        return None
    return rel


def static_relpath(path: str) -> str | None:
    inner = strip_base(path)
    # Accept both / and /index.html as the app shell.
    if inner in ("/", "/index.html"):
        return "index.html"
    if inner in WALKTHROUGH_PAGES:
        return "walkthrough.html"
    if inner in WALKTHROUGH_ALIASES:
        return WALKTHROUGH_ALIASES[inner]
    shot = walkthrough_shot(inner)
    if shot is not None:
        return shot
    if inner == "/favicon.ico":
        # Prefer a real ico if present; otherwise the svg.
        return "favicon.ico"
    if inner in STATIC_EXACT:
        return inner.lstrip("/")
    if inner.startswith(ASSET_PREFIX):
        rel = inner.lstrip("/")
        if not set(rel) <= SAFE_CHARS:
            return None
        if "/." in rel or rel.startswith("."):
            return None
        ext = Path(rel).suffix.lower()
        if ext not in ASSET_EXTS:
            return None
        # Must live under public/assets/ (no directory indexes).
        if rel.endswith("/"):
            return None
        return rel
    return None



class RequestCtx:
    """Per-request cookie / client metadata."""

    def __init__(self, handler):
        self.handler = handler
        self.headers = getattr(handler, "headers", None) if handler is not None else None
        self.host = ""
        self.client_ip = "local"
        self.https = False
        self.extra_headers: list[tuple[str, str]] = []
        if handler is not None:
            self.host = (self.headers.get("Host") if self.headers else "") or ""
            try:
                self.client_ip = handler.client_address[0]
            except Exception:  # noqa: BLE001
                self.client_ip = "local"
            self.https = auth.request_is_https(self.headers)

    def cookie_value(self) -> str | None:
        crumbs = auth.cookies_from_header(self.headers.get("Cookie") if self.headers else None)
        return crumbs.get(auth.COOKIE_NAME)

    def seat(self, secret: bytes):
        return auth.parse_cookie(secret, self.cookie_value())

    def issue_seat(self, secret: bytes, game_id: str, seat: int):
        value = auth.sign_cookie(secret, game_id, seat)
        self.extra_headers.append(("Set-Cookie", auth.cookie_header(value, https=self.https)))

    def clear_seat(self):
        self.extra_headers.append(("Set-Cookie", auth.clear_cookie_header(https=self.https)))


def _gid(raw: str) -> str:
    try:
        return paths.validate_game_id(raw)
    except paths.PathError as exc:
        raise EngineError(str(exc), 400) from exc


def _require_seat(app: App, ctx: RequestCtx, game_id: str) -> int:
    rec = ctx.seat(app.secret)
    if rec is None:
        raise EngineError("Sign in to your seat first.", 401)
    if rec["game_id"] != game_id:
        raise EngineError("That session belongs to a different game.", 403)
    return int(rec["seat"])


def handle_lobby_route(app: App, method: str, route: str, body: dict, ctx: RequestCtx) -> tuple[dict, int]:
    if route in ("/lobbies",) and method in ("GET", "HEAD"):
        with app.lock:
            return {"lobbies": lobby.list_public(app.data_dir), "max_games": paths.MAX_GAMES}, 200

    if route in ("/lobbies",) and method == "POST":
        ip = ctx.client_ip or "local"
        if not app.lobby_limiter.allow(f"create:{ip}"):
            raise EngineError("Too many lobbies created. Please wait a moment.", 429)
        with app.lock:
            try:
                created = lobby.create_lobby(
                    app.data_dir,
                    name=body.get("name") or body.get("game_name") or "New Game",
                    players=int(body.get("players") or body.get("empires") or 4),
                    galaxy_size=body.get("galaxy_size") if body.get("galaxy_size") is not None else (
                        body.get("map_size") if body.get("map_size") is not None else body.get("size")
                    ),
                    mode=body.get("mode") or body.get("turn_mode") or "ready",
                    seed=body.get("seed"),
                    difficulty=body.get("difficulty") or "classic",
                    classic=body.get("classic") if body.get("classic") is not None else (
                        body.get("classic_rules") if body.get("classic_rules") is not None else body.get("planet_names")
                    ),
                    daily_time=body.get("daily_time") or body.get("turn_time"),
                    daily_tz=body.get("daily_tz") or body.get("timezone"),
                    host_empire=body.get("empire_name") or body.get("host_empire") or body.get("empire"),
                    host_homeworld=body.get("homeworld_name") or body.get("homeworld") or "Homeworld",
                    host_pin=body.get("pin") or body.get("passcode") or body.get("password"),
                    host_seat=body.get("seat") or 1,
                )
            except (TypeError, ValueError) as exc:
                raise EngineError(str(exc) or "Invalid lobby request.") from exc
            except FileExistsError as exc:
                raise EngineError("That game id is already in use.") from exc
            ctx.issue_seat(app.secret, created["id"], int(created["host_seat"]))
            return {"lobby": lobby.public_lobby(created, viewer_seat=int(created["host_seat"]))}, 201

    # /lobbies/<id>/...
    rest = route[len("/lobbies/"):]
    if not rest:
        raise EngineError("Not found.", 404)
    parts = rest.split("/", 1)
    game_id = _gid(parts[0])
    tail = "/" + parts[1] if len(parts) > 1 else "/"

    if tail in ("/", "") and method in ("GET", "HEAD"):
        with app.lock:
            lb = lobby.load_lobby(app.data_dir, game_id)
            rec = ctx.seat(app.secret)
            seat = rec["seat"] if rec and rec["game_id"] == game_id else None
            return {"lobby": lobby.public_lobby(lb, viewer_seat=seat)}, 200

    if tail in ("/join", "/login") and method == "POST":
        ip = ctx.client_ip or "local"
        seat_hint = body.get("seat") if body.get("seat") is not None else body.get("empire")
        key = f"login:{ip}:{game_id}:{seat_hint or 'any'}"
        if not app.login_limiter.allow(key):
            raise EngineError("Too many sign-in attempts. Please wait a moment.", 429)
        with app.lock:
            lb, seat = lobby.claim_or_login(
                app.data_dir, game_id,
                seat=seat_hint,
                pin=body.get("pin") or body.get("passcode") or body.get("password"),
                empire_name=body.get("empire_name") or body.get("empire") or body.get("name"),
                homeworld_name=body.get("homeworld_name") or body.get("homeworld"),
            )
            ctx.issue_seat(app.secret, game_id, seat)
            return {"lobby": lobby.public_lobby(lb, viewer_seat=seat), "seat": seat}, 200

    if tail in ("/logout",) and method == "POST":
        ctx.clear_seat()
        return {"ok": True}, 200

    if tail in ("/start",) and method == "POST":
        with app.lock:
            seat = _require_seat(app, ctx, game_id)
            lb = lobby.start_game(app.data_dir, game_id, seat)
            sess = app.game_session(game_id, seat)
            return {"lobby": lobby.public_lobby(lb, viewer_seat=seat), "state": sess.view()}, 200

    if tail in ("/ready", "/unready") and method == "POST":
        with app.lock:
            seat = _require_seat(app, ctx, game_id)
            ready_flag = tail == "/ready" if "ready" not in body else bool(body.get("ready"))
            if tail == "/unready":
                ready_flag = False
            lb, all_ready = lobby.set_ready(app.data_dir, game_id, seat, ready_flag)
            advanced = None
            state = None
            if all_ready and ready_flag:
                sess = app.game_session(game_id, seat)
                advanced = sess.end_turn(seed=body.get("seed"))
                lb = lobby.load_lobby(app.data_dir, game_id)
                state = sess.view()
                if "state" not in (advanced or {}):
                    pass
                else:
                    state = advanced.get("state") or state
            else:
                try:
                    state = app.game_session(game_id, seat).view()
                except EngineError:
                    state = None
            payload = {
                "lobby": lobby.public_lobby(lb, viewer_seat=seat),
                "advanced": bool(advanced),
            }
            if advanced:
                payload["turn"] = {k: advanced[k] for k in advanced if k != "state"}
                payload["state"] = state or advanced.get("state")
            elif state is not None:
                payload["state"] = state
            return payload, 200

    if tail in ("/run-turn", "/advance") and method == "POST":
        with app.lock:
            seat = _require_seat(app, ctx, game_id)
            lb = lobby.load_lobby(app.data_dir, game_id)
            force = bool(body.get("force") or body.get("now"))
            due = lobby.is_due(lb.get("next_turn_at"))
            if lb.get("mode") == "daily" and due:
                pass
            elif force:
                lobby.require_host(lb, seat)
            else:
                if lb.get("mode") == "daily":
                    raise EngineError("The daily turn is not due yet. The host can run it now.", 403)
                raise EngineError("Only the host can force a turn, or wait until every seat is ready.", 403)
            sess = app.game_session(game_id, seat)
            result = sess.end_turn(seed=body.get("seed"))
            result["state"] = sess.view()
            result["lobby"] = lobby.public_lobby(lobby.load_lobby(app.data_dir, game_id), viewer_seat=seat)
            return result, 200

    if tail == "/game" or tail.startswith("/game/"):
        with app.lock:
            seat = _require_seat(app, ctx, game_id)
            # Auto-advance a due daily-turn game on any authenticated visit.
            lb = lobby.load_lobby(app.data_dir, game_id)
            if lb.get("status") == "playing" and lb.get("mode") == "daily" and lobby.is_due(lb.get("next_turn_at")):
                host_sess = app.game_session(game_id, int(lb.get("host_seat") or 1))
                host_sess.end_turn()
            sess = app.game_session(game_id, seat)
            # Players may not end a multiplayer turn through the solo End Turn route.
            sub = tail
            if sub in ("/game/end-turn", "/game/turn") and method == "POST":
                raise EngineError(
                    "In multiplayer, use Ready for Turn (Ready-Up) or wait for the daily turn "
                    "(the host can run it now).",
                    403,
                )
            return dispatch_game(app, method, sub, body, sess)

    raise EngineError("Not found.", 404)


def dispatch_game(app: App, method: str, route: str, body: dict, sess: GameSession) -> tuple[dict, int]:
    """Shared planet/fleet/mail commands used by both solo and multiplayer seats."""
    class _Shim:
        def __init__(self):
            self.lock = app.lock
            self.data_dir = app.data_dir
            self.secret = app.secret
            self._games = app._games
            self.lobby_limiter = app.lobby_limiter
            self.login_limiter = app.login_limiter

        def session(self, required: bool = True):
            return sess

        def set_session(self, value):
            return None

        def game_session(self, game_id, seat):
            return app.game_session(game_id, seat)

    return handle_api(_Shim(), method, route, body, RequestCtx(None))


def handle_api(app: App, method: str, route: str, body: dict, ctx: "RequestCtx | None" = None) -> tuple[dict, int]:
    # Normalize trailing slash on API routes (no directory listing semantics).
    route = route.rstrip("/") or "/"
    if not isinstance(body, dict):
        raise EngineError("JSON body must be an object.")
    ctx = ctx or RequestCtx(None)

    if route in ("/health",) and method in ("GET", "HEAD"):
        return {"ok": True, "product": "Esterian Conquest 2", "version": __version__}, 200

    if route in ("/catalog",) and method in ("GET", "HEAD"):
        return catalog(), 200

    if route in ("/status", "/game/status") and method in ("GET", "HEAD"):
        return status_payload(app.data_dir, local_mode=bool(getattr(app, "local_mode", False))), 200

    if getattr(app, "local_mode", False) and (route == "/lobbies" or route.startswith("/lobbies/")):
        raise EngineError("Multiplayer lobbies are disabled in local mode", 404)

    if route == "/game/new" and method == "POST":
        with app.lock:
            try:
                players = int(body.get("players") or body.get("empires") or 4)
            except (TypeError, ValueError) as exc:
                raise EngineError("Galaxy size must be 4, 9, 16 or 25 empires.") from exc
            sess = GameSession.new_game(
                empire_name=body.get("empire_name") or body.get("name") or body.get("empire"),
                players=players,
                seed=body.get("seed"),
                homeworld_name=body.get("homeworld_name") or body.get("homeworld") or "Homeworld",
                difficulty=body.get("difficulty") or "classic",
                classic=body.get("classic") if body.get("classic") is not None else (
                    body.get("classic_rules") if body.get("classic_rules") is not None else body.get("planet_names")
                ),
                data_root=app.data_dir,
                handle=body.get("handle") or "PLAYER",
                galaxy_size=body.get("galaxy_size") if body.get("galaxy_size") is not None else (
                    body.get("map_size") if body.get("map_size") is not None else body.get("size")
                ),
            )
            app.set_session(sess)
            return sess.view(), 201

    if route in ("/game", "/game/state") and method in ("GET", "HEAD"):
        with app.lock:
            return app.session().view(), 200

    if route in ("/game/reports", "/game/command-reports") and method in ("GET", "HEAD"):
        with app.lock:
            return app.session().command_reports(), 200

    if route == "/game/tax" and method == "POST":
        with app.lock:
            tax = app.session().set_tax(body.get("tax") if "tax" in body else body.get("rate"))
            return {"tax": tax}, 200

    if route == "/game/build" and method == "POST":
        with app.lock:
            result = app.session().set_build(
                body.get("x"), body.get("y"),
                body.get("unit") or body.get("unit_id"),
                body.get("quantity") if "quantity" in body else body.get("qty"),
            )
            return result, 200

    if route in ("/game/commission", "/game/fleet/commission") and method == "POST":
        with app.lock:
            result = app.session().commission_fleet(
                body.get("x"), body.get("y"),
                body.get("ships") or {},
                body.get("roe"),
            )
            return result, 200

    if route in ("/game/commission-base", "/game/starbase/commission") and method == "POST":
        with app.lock:
            result = app.session().commission_starbases(
                body.get("x"), body.get("y"),
                body.get("count", 1),
            )
            return result, 200

    if route in ("/game/fleet/roe", "/game/roe") and method == "POST":
        with app.lock:
            result = app.session().set_roe(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
                body.get("roe"),
            )
            return result, 200

    if route in ("/game/fleet/order", "/game/order") and method == "POST":
        with app.lock:
            result = app.session().set_order(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
                body.get("mission"),
                x=body.get("x"),
                y=body.get("y"),
                into_system=body.get("into_system") if "into_system" in body else body.get("into"),
                join_fleet=body.get("join_fleet") or body.get("host"),
                speed=body.get("speed"),
            )
            return result, 200

    if route in ("/game/fleet/cancel", "/game/order/cancel") and method == "POST":
        with app.lock:
            result = app.session().cancel_order(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
            )
            return result, 200

    if route in ("/game/eta", "/game/fleet/eta") and method == "POST":
        with app.lock:
            sess = app.session()
            f = sess.fleet(body.get("fleet") if body.get("fleet") is not None else body.get("number"))
            mission = engine.parse_mission(body.get("mission") if body.get("mission") is not None else f.mission)
            x = body.get("x", f.tx)
            y = body.get("y", f.ty)
            x, y = sess._in_galaxy(x, y)
            into = body.get("into_system") if "into_system" in body else body.get("into")
            years = sess.eta(f, mission, x, y, into, speed=body.get("speed"))
            return {
                "eta": years,
                "x": x,
                "y": y,
                "mission": mission,
                "from": {"x": f.x, "y": f.y},
                "order_text": sess.order_text(mission, x, y, int(body.get("join_fleet") or 0), into),
            }, 200

    if route in ("/game/name-world", "/game/world/name") and method == "POST":
        with app.lock:
            result = app.session().name_world(body.get("x"), body.get("y"), body.get("name"))
            return result, 200

    if route in ("/game/fleet/load", "/game/load") and method == "POST":
        with app.lock:
            result = app.session().load_armies(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
                body.get("count") if "count" in body else body.get("armies"),
            )
            return result, 200

    if route in ("/game/fleet/unload", "/game/unload") and method == "POST":
        with app.lock:
            result = app.session().unload_armies(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
                body.get("count") if "count" in body else body.get("armies"),
            )
            return result, 200

    if route in ("/game/fleet/merge", "/game/merge") and method == "POST":
        with app.lock:
            result = app.session().merge_fleets(
                body.get("source") if body.get("source") is not None else body.get("from") or body.get("fleet"),
                body.get("host") if body.get("host") is not None else body.get("into") or body.get("to"),
            )
            return result, 200

    if route in ("/game/fleet/split", "/game/split") and method == "POST":
        with app.lock:
            result = app.session().split_fleet(
                body.get("fleet") if body.get("fleet") is not None else body.get("number") or body.get("source"),
                body.get("ships") or {},
            )
            return result, 200

    if route in ("/game/fleet/transfer", "/game/transfer") and method == "POST":
        with app.lock:
            result = app.session().transfer_ships(
                body.get("source") if body.get("source") is not None else body.get("from") or body.get("fleet"),
                body.get("host") if body.get("host") is not None else body.get("into") or body.get("to"),
                body.get("ships") or {},
            )
            return result, 200

    if route in ("/game/fleet/speed", "/game/speed") and method == "POST":
        with app.lock:
            result = app.session().set_speed(
                body.get("fleet") if body.get("fleet") is not None else body.get("number"),
                body.get("speed"),
            )
            return result, 200

    if route in ("/game/starbase/order", "/game/base/order") and method == "POST":
        with app.lock:
            sess = app.session()
            number = body.get("starbase") if body.get("starbase") is not None else body.get("number") or body.get("base")
            if body.get("halt") or body.get("mission") in ("halt", "cancel", "none", 0):
                return sess.halt_starbase(number), 200
            result = sess.order_starbase(number, body.get("x"), body.get("y"))
            return result, 200

    if route in ("/game/starbase/halt", "/game/base/halt") and method == "POST":
        with app.lock:
            number = body.get("starbase") if body.get("starbase") is not None else body.get("number") or body.get("base")
            return app.session().halt_starbase(number), 200

    if route in ("/game/diplomacy", "/game/intel") and method in ("GET", "HEAD"):
        with app.lock:
            return app.session().diplomacy(), 200

    if route in ("/game/diplomacy/enemy", "/game/enemy") and method == "POST":
        with app.lock:
            flag = body.get("enemy") if "enemy" in body else body.get("is_enemy", True)
            if isinstance(flag, str):
                flag = flag.strip().lower() not in ("0", "false", "no", "neutral", "off")
            result = app.session().set_enemy(
                body.get("empire") if body.get("empire") is not None else body.get("id"),
                bool(flag),
            )
            return result, 200

    if route in ("/game/mail/send", "/game/message") and method == "POST":
        with app.lock:
            result = app.session().send_message(
                body.get("to") if body.get("to") is not None else body.get("empire"),
                body.get("text") if body.get("text") is not None else body.get("body") or body.get("message"),
            )
            return result, 200

    if route in ("/game/mail/read",) and method == "POST":
        with app.lock:
            return app.session().mark_mail_read(body.get("ids") if "ids" in body else body.get("id")), 200

    if route in ("/game/battles",) and method in ("GET", "HEAD"):
        with app.lock:
            return {"battles": app.session().battles()}, 200

    if route.startswith("/game/battles/") and method in ("GET", "HEAD"):
        with app.lock:
            battle_id = route.rsplit("/", 1)[-1]
            return app.session().battle(battle_id), 200

    if route in ("/game/end-turn", "/game/turn") and method == "POST":
        with app.lock:
            result = app.session().end_turn(seed=body.get("seed"))
            # Include a fresh state snapshot so the UI can refresh in one round-trip.
            result["state"] = app.session().view()
            return result, 200

    if route == "/lobbies" or route.startswith("/lobbies/"):
        return handle_lobby_route(app, method, route, body, ctx)

    raise EngineError("Not found.", 404)


def serve(host: str = "127.0.0.1", port: int = 8080,
          data_dir: str | Path | None = None,
          public_dir: str | Path | None = None,
          local_mode: bool = False) -> EC2Server:
    paths.ensure_estcon()
    app = App(paths.data_dir(data_dir), Path(public_dir or paths.PUBLIC_DIR), local_mode=local_mode)
    if not app.public_dir.is_dir():
        raise FileNotFoundError(f"Public directory not found: {app.public_dir}")
    httpd = EC2Server((host, port), make_handler(app), app)
    return httpd
