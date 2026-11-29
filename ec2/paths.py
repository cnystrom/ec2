# EC2 - public domain (Unlicense). See LICENSE.
"""Data directory, public assets, and the EC1 engine import path."""
from __future__ import annotations

import os
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent
PUBLIC_DIR = ROOT_DIR / "public"
DEFAULT_DATA_DIR = Path(os.environ.get("EC2_DATA_DIR", ROOT_DIR / ".data")).expanduser()
SOLO_DIRNAME = "solo"
SESSION_FILE = "ec2-session.json"

# Places we look for the EC1 `estcon` package (the real rules engine).
_ESTCON_CANDIDATES = (
    os.environ.get("EC2_ESTCON_PATH", ""),
    "/workspace/esterian-conquest/estcon",
    str(ROOT_DIR.parent / "esterian-conquest" / "estcon"),
    str(ROOT_DIR.parent.parent / "esterian-conquest" / "estcon"),
    str(Path.home() / "esterian-conquest" / "estcon"),
    str(Path.home() / "estcon"),
)


def data_dir(override: str | Path | None = None) -> Path:
    path = Path(override) if override else DEFAULT_DATA_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def solo_path(root: str | Path | None = None) -> Path:
    return data_dir(root) / SOLO_DIRNAME


def session_path(root: str | Path | None = None) -> Path:
    return data_dir(root) / SESSION_FILE


def find_estcon_root() -> Path | None:
    """Return the directory that contains the `estcon` package, if found."""
    try:
        import estcon  # noqa: F401
        return Path(estcon.__file__).resolve().parent.parent
    except ImportError:
        pass
    for raw in _ESTCON_CANDIDATES:
        if not raw:
            continue
        p = Path(raw).expanduser().resolve()
        if (p / "estcon" / "state.py").is_file():
            return p
    return None


def ensure_estcon() -> Path:
    """Make the EC1 engine importable. Raises FileNotFoundError if missing."""
    try:
        import estcon  # noqa: F401
        return Path(estcon.__file__).resolve().parent.parent
    except ImportError:
        pass
    root = find_estcon_root()
    if root is None:
        raise FileNotFoundError(
            "Cannot find the Esterian Conquest engine (estcon). "
            "Set EC2_ESTCON_PATH to the directory that contains the `estcon` package, "
            "for example /workspace/esterian-conquest/estcon."
        )
    added = str(root)
    if added not in sys.path:
        sys.path.insert(0, added)
    import estcon  # noqa: F401
    return root
