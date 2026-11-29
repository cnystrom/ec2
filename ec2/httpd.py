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

from . import __version__, engine, paths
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
}
ASSET_PREFIX = "/assets/"
ASSET_EXTS = {".png", ".webp", ".svg", ".jpg", ".jpeg", ".gif"}
SAFE_CHARS = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/-")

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
    def __init__(self, data_dir: Path, public_dir: Path):
        self.data_dir = Path(data_dir)
        self.public_dir = Path(public_dir)
        self.lock = threading.RLock()
        self._session: GameSession | None = None

    def session(self, required: bool = True) -> GameSession | None:
        if self._session is None and GameSession.exists(self.data_dir):
            self._session = GameSession.load_existing(self.data_dir)
        if required and self._session is None:
            raise EngineError("No active game. Start a new game first.", 404)
        return self._session

    def set_session(self, sess: GameSession | None):
        self._session = sess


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
            try:
                result, status = handle_api(app, method, route, body or {})
            except EngineError as exc:
                self._error(exc)
                return
            except FileNotFoundError as exc:
                self._error(EngineError(str(exc), 500))
                return
            payload = json.dumps(result, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            if method == "HEAD":
                self._send(status, b"", "application/json; charset=utf-8", length=len(payload))
            else:
                self._send(status, payload, "application/json; charset=utf-8")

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

        def _error(self, exc: EngineError):
            status = int(getattr(exc, "status", 400) or 400)
            payload = json.dumps({"error": str(exc), "status": status}).encode("utf-8")
            # Static 404s still get a small JSON body so the API and UI share a shape.
            self._send(status, payload, "application/json; charset=utf-8")

        def _send(self, status: int, body: bytes, content_type: str, length: int | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(length if length is not None else len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "SAMEORIGIN")
            self.send_header("Cache-Control", "no-store" if content_type.startswith("application/json") else "public, max-age=60")
            self.send_header("Connection", "close")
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


def static_relpath(path: str) -> str | None:
    inner = strip_base(path)
    # Accept both / and /index.html as the app shell.
    if inner in ("/", "/index.html"):
        return "index.html"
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


def handle_api(app: App, method: str, route: str, body: dict) -> tuple[dict, int]:
    # Normalize trailing slash on API routes (no directory listing semantics).
    route = route.rstrip("/") or "/"
    if not isinstance(body, dict):
        raise EngineError("JSON body must be an object.")

    if route in ("/health",) and method in ("GET", "HEAD"):
        return {"ok": True, "product": "Esterian Conquest 2", "version": __version__}, 200

    if route in ("/catalog",) and method in ("GET", "HEAD"):
        return catalog(), 200

    if route in ("/status", "/game/status") and method in ("GET", "HEAD"):
        return status_payload(app.data_dir), 200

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
                data_root=app.data_dir,
                handle=body.get("handle") or "PLAYER",
            )
            app.set_session(sess)
            return sess.view(), 201

    if route in ("/game", "/game/state") and method in ("GET", "HEAD"):
        with app.lock:
            return app.session().view(), 200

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

    raise EngineError("Not found.", 404)


def serve(host: str = "127.0.0.1", port: int = 8080,
          data_dir: str | Path | None = None,
          public_dir: str | Path | None = None) -> EC2Server:
    paths.ensure_estcon()
    app = App(paths.data_dir(data_dir), Path(public_dir or paths.PUBLIC_DIR))
    if not app.public_dir.is_dir():
        raise FileNotFoundError(f"Public directory not found: {app.public_dir}")
    httpd = EC2Server((host, port), make_handler(app), app)
    return httpd
