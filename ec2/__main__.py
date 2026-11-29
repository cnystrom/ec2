# EC2 - public domain (Unlicense). See LICENSE.
"""python -m ec2  — run the local Phase 1 server."""
from __future__ import annotations

import argparse
import os
import sys

from . import PRODUCT, SHORT, __version__, paths
from .httpd import serve


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="ec2",
        description="Esterian Conquest 2 — local solo instant-turn server (Phase 1).",
    )
    p.add_argument("--host", default=os.environ.get("EC2_HOST", "127.0.0.1"),
                   help="Bind address (default 127.0.0.1; set 0.0.0.0 only on a trusted host).")
    p.add_argument("--port", type=int, default=int(os.environ.get("EC2_PORT", "8080")))
    p.add_argument("--data-dir", default=os.environ.get("EC2_DATA_DIR"),
                   help="Game data directory (default: ./.data, or EC2_DATA_DIR).")
    p.add_argument("--estcon", default=os.environ.get("EC2_ESTCON_PATH"),
                   help="Path to the EC1 estcon package directory.")
    p.add_argument("--public", default=None, help="Override the public/ static directory.")
    args = p.parse_args(argv)

    if args.estcon:
        os.environ["EC2_ESTCON_PATH"] = args.estcon
    try:
        root = paths.ensure_estcon()
    except FileNotFoundError as exc:
        print(exc, file=sys.stderr)
        return 2

    httpd = serve(host=args.host, port=args.port, data_dir=args.data_dir, public_dir=args.public)
    host, port = httpd.server_address[:2]
    data = httpd.app.data_dir
    print(f"{PRODUCT} {SHORT} v{__version__}  (Phase 1)")
    print(f"Engine:  {root}")
    print(f"Data:    {data}")
    print(f"Listen:  http://{host}:{port}/")
    print(f"Also at: http://{host}:{port}/ec2/")
    print("Press Ctrl+C to stop.")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        httpd.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
