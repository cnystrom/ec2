# EC2 - public domain (Unlicense). See LICENSE.
"""Data directory, public assets, per-game isolation, and the EC1 engine path."""
from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
ROOT_DIR = PACKAGE_DIR.parent
PUBLIC_DIR = ROOT_DIR / "public"
DEFAULT_DATA_DIR = Path(os.environ.get("EC2_DATA_DIR", ROOT_DIR / ".data")).expanduser()

GAMES_DIRNAME = "games"
SOLO_ID = "solo"
SOLO_DIRNAME = "solo"          # Phase 2 legacy folder at the data-dir root
SESSION_FILE = "ec2-session.json"
LOBBY_FILE = "lobby.json"
SECRET_FILE = "ec2-secret.key"
MAX_GAMES = 50

GAME_ID_RE = re.compile(r"^[a-z0-9-]{4,32}$")
RESERVED_IDS = frozenset({"games", "ec2", "www", "api", "assets", "index", "static", "walkthrough"})

# EC1 + EC2 files that lived at the data-dir root or in the legacy solo/ folder.
_MIGRATE_NAMES = (
    "BASES.DAT", "CONQUEST.DAT", "DATABASE.DAT", "FLEETS.DAT", "GALAXY.MAP",
    "IPBM.DAT", "MESSAGES.DAT", "PLANETS.DAT", "PLAYER.DAT", "RESULTS.DAT",
    "SETUP.DAT", "EC2.LCK", "ec2-session.json", "battles.json", "conquest.cfg",
    "CONQUEST.CFG", "RANKINGS.TXT", "rankings.txt",
)

# Places we look for the EC1 `estcon` package (the real rules engine).
_ESTCON_CANDIDATES = (
    os.environ.get("EC2_ESTCON_PATH", ""),
    "/workspace/esterian-conquest/estcon",
    str(ROOT_DIR.parent / "esterian-conquest" / "estcon"),
    str(ROOT_DIR.parent.parent / "esterian-conquest" / "estcon"),
    str(Path.home() / "esterian-conquest" / "estcon"),
    str(Path.home() / "estcon"),
)


class PathError(ValueError):
    """Invalid or reserved game id, or a path that escaped the games root."""


def data_dir(override: str | Path | None = None) -> Path:
    path = Path(override) if override else DEFAULT_DATA_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def games_root(root: str | Path | None = None) -> Path:
    path = data_dir(root) / GAMES_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def validate_game_id(game_id: str) -> str:
    raw = str(game_id or "").strip().lower()
    if not GAME_ID_RE.fullmatch(raw):
        raise PathError("Game id must be 4–32 characters of lowercase letters, digits, or hyphens.")
    if raw in RESERVED_IDS or raw.startswith("-") or raw.endswith("-") or "--" in raw:
        raise PathError("That game id is reserved.")
    if ".." in raw:
        raise PathError("Invalid game id.")
    return raw


def game_dir(root: str | Path | None, game_id: str) -> Path:
    """Return `<data_dir>/games/<game_id>` after validating the id cannot escape."""
    gid = validate_game_id(game_id)
    base = games_root(root).resolve()
    path = (base / gid).resolve()
    try:
        path.relative_to(base)
    except ValueError as exc:
        raise PathError("Invalid game id.") from exc
    if path == base:
        raise PathError("Invalid game id.")
    return path


def session_path(game: str | Path) -> Path:
    """Session/meta file lives inside the per-game directory."""
    return Path(game) / SESSION_FILE


def lobby_path(game: str | Path) -> Path:
    return Path(game) / LOBBY_FILE


def secret_path(root: str | Path | None = None) -> Path:
    return data_dir(root) / SECRET_FILE


def solo_path(root: str | Path | None = None) -> Path:
    """Canonical solo game directory (`games/solo`), after any legacy migration."""
    migrate_legacy(root)
    return game_dir(root, SOLO_ID)


def list_game_ids(root: str | Path | None = None) -> list[str]:
    migrate_legacy(root)
    ids = []
    for child in games_root(root).iterdir():
        if not child.is_dir():
            continue
        try:
            ids.append(validate_game_id(child.name))
        except PathError:
            continue
    return sorted(ids)


def game_count(root: str | Path | None = None) -> int:
    return len(list_game_ids(root))


def migrate_legacy(root: str | Path | None = None) -> Path | None:
    """Move a Phase 1/2 solo save into `games/solo/` if one is still at the old path.

    Layouts recognized:
    - Current: ``<data>/games/solo/CONQUEST.DAT``
    - Phase 2: ``<data>/solo/CONQUEST.DAT`` + optional ``<data>/ec2-session.json``
    - Phase 1: ``<data>/CONQUEST.DAT`` + optional session/battles beside it
    """
    root = data_dir(root)
    dest = games_root(root) / SOLO_ID
    dest.mkdir(parents=True, exist_ok=True)
    if (dest / "CONQUEST.DAT").is_file():
        # Already canonical. If a leftover root session exists, leave it.
        return dest

    old_solo = root / SOLO_DIRNAME
    moved = False
    if old_solo.is_dir() and old_solo.resolve() != dest.resolve():
        if (old_solo / "CONQUEST.DAT").is_file():
            _move_entries(old_solo, dest)
            moved = True
            try:
                next(old_solo.iterdir())
            except StopIteration:
                old_solo.rmdir()
            except OSError:
                pass

    # Phase 1 files sitting in the data-dir root (never touch games/ or the secret).
    if (root / "CONQUEST.DAT").is_file():
        for name in _MIGRATE_NAMES:
            src = root / name
            if src.is_file():
                target = dest / name
                if not target.exists():
                    shutil.move(str(src), str(target))
        moved = True

    root_session = root / SESSION_FILE
    if root_session.is_file() and not (dest / SESSION_FILE).is_file():
        shutil.move(str(root_session), str(dest / SESSION_FILE))
        moved = True

    root_battles = root / "battles.json"
    if root_battles.is_file() and not (dest / "battles.json").is_file():
        shutil.move(str(root_battles), str(dest / "battles.json"))
        moved = True

    return dest if (dest / "CONQUEST.DAT").is_file() or moved else dest


def _move_entries(src: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        target = dest / item.name
        if target.exists():
            continue
        shutil.move(str(item), str(target))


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
