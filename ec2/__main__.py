# EC2 - public domain (Unlicense). See LICENSE.
"""python -m ec2  — run the local EC2 v0.4 server."""
from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from dataclasses import dataclass
from typing import Mapping

from . import PRODUCT, SHORT, __version__, paths


class _StoreExplicit(argparse.Action):
    """Store a value and remember that the option was passed on the command line."""

    def __call__(self, parser, namespace, values, option_string=None):
        setattr(namespace, self.dest, values)
        setattr(namespace, f"{self.dest}_explicit", True)


@dataclass(frozen=True)
class RuntimeOptions:
    host: str
    port: int
    data_dir: str | None
    public_dir: str | None
    estcon: str | None
    local_mode: bool
    open_browser: bool
    host_explicit: bool
    port_explicit: bool
    data_dir_explicit: bool


def build_parser(environ: Mapping[str, str] | None = None) -> argparse.ArgumentParser:
    env = os.environ if environ is None else environ
    p = argparse.ArgumentParser(
        prog="ec2",
        description="Esterian Conquest 2 (EC2 v0.4) — local solo instant-turn server.",
    )
    p.set_defaults(
        host_explicit=False,
        port_explicit=False,
        data_dir_explicit=False,
        estcon_explicit=False,
    )
    p.add_argument(
        "--host",
        default=env.get("EC2_HOST", "127.0.0.1"),
        action=_StoreExplicit,
        help="Bind address (default 127.0.0.1; set 0.0.0.0 only on a trusted host).",
    )
    p.add_argument(
        "--port",
        type=int,
        default=int(env.get("EC2_PORT", "8080")),
        action=_StoreExplicit,
        help="Bind port (default 8080, or EC2_PORT). With --local, a free port is chosen if omitted.",
    )
    p.add_argument(
        "--data-dir",
        default=env.get("EC2_DATA_DIR"),
        action=_StoreExplicit,
        help="Game data directory (default: ./.data, or EC2_DATA_DIR; --local uses an OS data dir).",
    )
    p.add_argument(
        "--estcon",
        default=env.get("EC2_ESTCON_PATH"),
        action=_StoreExplicit,
        help="Path to the directory that contains the EC1 estcon package.",
    )
    p.add_argument(
        "--public",
        default=None,
        help="Override the public/ static directory.",
    )
    p.add_argument(
        "--local",
        action="store_true",
        help=(
            "Solo local mode: bind 127.0.0.1, pick a free port, open the browser, "
            "use a persistent OS data directory, and hide Multiplayer."
        ),
    )
    p.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not open a browser window (useful with --local in tests or over SSH).",
    )
    return p


def resolve_runtime(
    args: argparse.Namespace,
    environ: Mapping[str, str] | None = None,
) -> RuntimeOptions:
    env = os.environ if environ is None else environ
    local = bool(getattr(args, "local", False))
    host = args.host
    port = int(args.port)
    data_dir = args.data_dir
    if local:
        if not getattr(args, "host_explicit", False):
            host = "127.0.0.1"
        if not getattr(args, "port_explicit", False) and "EC2_PORT" not in env:
            port = 0
        if not getattr(args, "data_dir_explicit", False) and not (env.get("EC2_DATA_DIR") or "").strip():
            data_dir = str(paths.default_local_data_dir(environ=env))
    return RuntimeOptions(
        host=host,
        port=port,
        data_dir=data_dir,
        public_dir=args.public,
        estcon=args.estcon,
        local_mode=local,
        open_browser=local and not bool(getattr(args, "no_browser", False)),
        host_explicit=bool(getattr(args, "host_explicit", False)),
        port_explicit=bool(getattr(args, "port_explicit", False)),
        data_dir_explicit=bool(getattr(args, "data_dir_explicit", False)),
    )


def parse_runtime(
    argv: list[str] | None = None,
    environ: Mapping[str, str] | None = None,
) -> RuntimeOptions:
    return resolve_runtime(build_parser(environ).parse_args(argv), environ)


def open_browser_later(url: str, delay: float = 0.2) -> threading.Timer:
    """Open the default browser after a short delay. Failures on headless systems are ignored."""

    def _go():
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass

    timer = threading.Timer(delay, _go)
    timer.daemon = True
    timer.start()
    return timer


def main(argv: list[str] | None = None) -> int:
    opts = parse_runtime(argv)

    if opts.estcon:
        os.environ["EC2_ESTCON_PATH"] = opts.estcon
    try:
        root = paths.ensure_estcon()
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 2

    # Import the server only after estcon is on sys.path (so --estcon is honored).
    from .httpd import serve

    httpd = serve(
        host=opts.host,
        port=opts.port,
        data_dir=opts.data_dir,
        public_dir=opts.public_dir,
        local_mode=opts.local_mode,
    )
    host, port = httpd.server_address[:2]
    data = httpd.app.data_dir
    url = f"http://{host}:{port}/"
    print(f"{PRODUCT} ({SHORT})")
    if opts.local_mode:
        print("Mode:    local solo (multiplayer disabled)")
    print(f"Engine:  {root}")
    print(f"Data:    {data}")
    print(f"Listen:  {url}")
    print(f"Also at: http://{host}:{port}/ec2/")
    print("Press Ctrl+C to stop.")
    if opts.open_browser:
        open_browser_later(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
