# EC2 - public domain (Unlicense). See LICENSE.
"""Multiplayer lobby state: seats, PINs, ready-up, and daily-turn metadata."""
from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from . import auth, paths
from .engine import (EngineError, GameSession, _clean_name, DIFFICULTIES, parse_classic_rules, assign_ai_empire_names,
                     assign_ai_strategies, parse_map_size, parse_player_count, _size_error)
from .empires import name_computer_worlds

from estcon.state import GRID, resolve_galaxy_size
from estcon import config as ec_config
from estcon import dropin
from estcon import state
from estcon.state import fill_intel

SOLO_ID = paths.SOLO_ID
MAX_GAMES = paths.MAX_GAMES
MODES = ("ready", "daily")
STATUSES = ("lobby", "playing", "ended")
DEFAULT_TZ = "America/Denver"
DEFAULT_DAILY = "18:00"
NAME_LIMIT = 40


def _now(tz_name: str = DEFAULT_TZ) -> datetime:
    try:
        tz = ZoneInfo(tz_name or DEFAULT_TZ)
    except Exception:  # noqa: BLE001
        tz = ZoneInfo(DEFAULT_TZ)
    return datetime.now(tz)


def _parse_hhmm(value: str) -> tuple[int, int]:
    text = str(value or "").strip()
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", text)
    if not m:
        raise EngineError("Daily turn time must be HH:MM (24-hour).")
    hh, mm = int(m.group(1)), int(m.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        raise EngineError("Daily turn time must be HH:MM (24-hour).")
    return hh, mm


def next_daily_turn(daily_time: str, tz_name: str = DEFAULT_TZ, after: datetime | None = None) -> str:
    hh, mm = _parse_hhmm(daily_time)
    try:
        tz = ZoneInfo(tz_name or DEFAULT_TZ)
    except Exception as exc:  # noqa: BLE001
        raise EngineError("Unknown timezone.") from exc
    now = after.astimezone(tz) if after is not None else datetime.now(tz)
    candidate = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if candidate <= now:
        candidate = candidate + timedelta(days=1)
    return candidate.isoformat()


def is_due(next_turn_at: str | None, now: datetime | None = None) -> bool:
    if not next_turn_at:
        return False
    try:
        when = datetime.fromisoformat(str(next_turn_at))
    except ValueError:
        return False
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    stamp = now or datetime.now(when.tzinfo)
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp >= when


def read_lobby(game: Path) -> dict | None:
    path = paths.lobby_path(game)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def write_lobby(game: Path, lobby: dict):
    path = paths.lobby_path(game)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(lobby, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def infer_solo_lobby(root, game_id: str = SOLO_ID) -> dict | None:
    path = paths.game_dir(root, game_id)
    if not (path / "CONQUEST.DAT").is_file():
        return None
    meta = {}
    sp = paths.session_path(path)
    if sp.is_file():
        try:
            meta = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    return {
        "id": game_id,
        "name": meta.get("empire_name") or "Solo campaign",
        "kind": "solo",
        "status": "playing",
        "mode": "instant",
        "players": meta.get("players") or 4,
        "size": meta.get("size"),
        "year": meta.get("year"),
        "host_seat": 1,
        "seats": {
            "1": {
                "claimed": True,
                "empire_name": meta.get("empire_name"),
                "homeworld_name": meta.get("homeworld_name"),
                "ready": False,
            }
        },
        "seed": meta.get("seed"),
        "difficulty": meta.get("difficulty") or "classic",
    }


def load_lobby(root, game_id: str) -> dict:
    path = paths.game_dir(root, game_id)
    lobby = read_lobby(path)
    if lobby is None:
        if game_id == SOLO_ID:
            lobby = infer_solo_lobby(root, game_id)
        if lobby is None:
            raise EngineError("Lobby not found.", 404)
    return lobby


def _human_seats(lobby: dict) -> list[int]:
    out = []
    for key, seat in (lobby.get("seats") or {}).items():
        if seat.get("rogue") or not seat.get("claimed"):
            continue
        try:
            out.append(int(key))
        except (TypeError, ValueError):
            continue
    return sorted(out)


def ready_counts(lobby: dict) -> dict:
    humans = _human_seats(lobby)
    have = 0
    for s in humans:
        rec = (lobby.get("seats") or {}).get(str(s)) or {}
        if rec.get("ready"):
            have += 1
    return {"have": have, "need": len(humans), "humans": humans}


def public_lobby(lobby: dict, viewer_seat: int | None = None) -> dict:
    """Safe lobby payload: no PIN hashes, no secrets."""
    seats = []
    n = int(lobby.get("players") or 0)
    stored = lobby.get("seats") or {}
    for i in range(1, n + 1):
        rec = stored.get(str(i)) or {}
        claimed = bool(rec.get("claimed"))
        rogue = bool(rec.get("rogue"))
        seats.append({
            "id": i,
            "claimed": claimed and not rogue,
            "open": not claimed and not rogue and lobby.get("status") == "lobby",
            "rogue": rogue,
            "host": i == int(lobby.get("host_seat") or 1),
            "empire_name": rec.get("empire_name") if (claimed or rogue) else None,
            "homeworld_name": rec.get("homeworld_name") if claimed and not rogue else None,
            "ready": bool(rec.get("ready")) if claimed and not rogue else False,
            "yours": viewer_seat is not None and i == int(viewer_seat),
        })
    ready = ready_counts(lobby)
    return {
        "id": lobby.get("id"),
        "name": lobby.get("name"),
        "kind": lobby.get("kind") or "multiplayer",
        "status": lobby.get("status") or "lobby",
        "mode": lobby.get("mode") or "ready",
        "difficulty": lobby.get("difficulty") or "classic",
        "classic": lobby.get("classic") or "original",
        "players": n,
        "size": lobby.get("size") or GRID.get(n),
        "year": lobby.get("year"),
        "seed": lobby.get("seed") if lobby.get("kind") == "solo" else None,
        "host_seat": int(lobby.get("host_seat") or 1),
        "daily_time": lobby.get("daily_time"),
        "daily_tz": lobby.get("daily_tz"),
        "next_turn_at": lobby.get("next_turn_at"),
        "ready": {"have": ready["have"], "need": ready["need"]},
        "seats": seats,
        "due": is_due(lobby.get("next_turn_at")) if lobby.get("mode") == "daily" else False,
    }


def list_public(root) -> list[dict]:
    paths.migrate_legacy(root)
    out = []
    for gid in paths.list_game_ids(root):
        try:
            lobby = load_lobby(root, gid)
        except EngineError:
            continue
        out.append(public_lobby(lobby))
    # Solo first, then newest-looking names
    out.sort(key=lambda r: (0 if r.get("kind") == "solo" else 1, r.get("name") or ""))
    return out


def _unique_id(root, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "game").lower()).strip("-")
    slug = (slug or "game")[:20]
    if len(slug) < 4:
        slug = (slug + "-game")[:32]
    candidate = slug
    try:
        if candidate == SOLO_ID:
            raise paths.PathError("reserved")
        paths.validate_game_id(candidate)
        dest = paths.game_dir(root, candidate)
        if not dest.exists():
            return candidate
    except paths.PathError:
        pass
    for _ in range(12):
        suffix = secrets.token_hex(3)
        candidate = f"{slug[:20]}-{suffix}"[:32]
        try:
            paths.validate_game_id(candidate)
        except paths.PathError:
            continue
        if not paths.game_dir(root, candidate).exists():
            return candidate
    raise EngineError("Could not allocate a game id.", 500)


def create_lobby(
    root,
    *,
    name: str,
    players: int = 4,
    mode: str = "ready",
    seed: int | None = None,
    difficulty: str = "classic",
    classic: str | None = None,
    classic_rules: str | None = None,
    daily_time: str | None = None,
    daily_tz: str | None = None,
    host_empire: str,
    host_homeworld: str = "Homeworld",
    host_pin: str,
    host_seat: int = 1,
    size: int | None = None,
    map_size: int | None = None,
    galaxy_size: int | None = None,
) -> dict:
    if paths.game_count(root) >= MAX_GAMES:
        raise EngineError(f"This server already has the maximum of {MAX_GAMES} games.", 429)
    players = parse_player_count(players)
    try:
        raw_size = size if size is not None else (map_size if map_size is not None else galaxy_size)
        size = resolve_galaxy_size(players, parse_map_size(raw_size))
    except EngineError:
        raise
    except (TypeError, ValueError) as exc:
        raise _size_error(exc) from exc
    mode = (mode or "ready").strip().lower().replace("-", "").replace("_", "")
    if mode in ("readyup", "ready"):
        mode = "ready"
    elif mode in ("daily", "dailyturn"):
        mode = "daily"
    else:
        raise EngineError("Turn mode must be Ready-Up or Daily-Turn.")
    difficulty = (difficulty or "classic").strip().lower()
    if difficulty not in DIFFICULTIES:
        raise EngineError("Difficulty must be classic, easy, normal or hard.")
    rules = parse_classic_rules(classic if classic is not None else classic_rules, difficulty)
    if rules == "original" and difficulty != "classic":
        raise EngineError("Classic rules 'original' applies only at classic difficulty.")
    name = _clean_name(name, "game name", limit=NAME_LIMIT) if name else "New Game"
    if len(name) > NAME_LIMIT:
        name = name[:NAME_LIMIT]
    host_empire = _clean_name(host_empire, "empire name")
    host_homeworld = _clean_name(host_homeworld or "Homeworld", "homeworld name")
    try:
        pin_record = auth.hash_pin(host_pin)
    except ValueError as exc:
        raise EngineError(str(exc)) from exc
    try:
        host_seat = int(host_seat or 1)
    except (TypeError, ValueError) as exc:
        raise EngineError("Host seat must be a whole number.") from exc
    if not 1 <= host_seat <= players:
        raise EngineError(f"Host seat must be between 1 and {players}.")
    if seed is not None and seed != "":
        try:
            seed = int(seed)
        except (TypeError, ValueError) as exc:
            raise EngineError("Seed must be a whole number.") from exc
    else:
        seed = None

    tz_name = daily_tz or DEFAULT_TZ
    dtime = daily_time or (DEFAULT_DAILY if mode == "daily" else None)
    next_at = None
    if mode == "daily":
        next_at = next_daily_turn(dtime or DEFAULT_DAILY, tz_name)

    gid = _unique_id(root, name)
    path = paths.game_dir(root, gid)
    path.mkdir(parents=True, exist_ok=False)
    lobby = {
        "id": gid,
        "name": name,
        "kind": "multiplayer",
        "status": "lobby",
        "mode": mode,
        "players": players,
        "size": size,
        "seed": seed,
        "difficulty": difficulty,
        "classic": rules,
        "host_seat": host_seat,
        "created": _now(tz_name).isoformat(),
        "daily_time": dtime if mode == "daily" else None,
        "daily_tz": tz_name if mode == "daily" else None,
        "next_turn_at": next_at,
        "year": None,
        "seats": {
            str(host_seat): {
                "claimed": True,
                "empire_name": host_empire,
                "homeworld_name": host_homeworld,
                "pin": pin_record,
                "ready": False,
                "handle": "P" + str(host_seat),
            }
        },
    }
    write_lobby(path, lobby)
    return lobby


def _seat_record(lobby: dict, seat: int) -> dict:
    seats = lobby.setdefault("seats", {})
    rec = seats.get(str(seat))
    if rec is None:
        rec = {}
        seats[str(seat)] = rec
    return rec


def claim_or_login(root, game_id: str, *, seat: int | None, pin: str,
                   empire_name: str | None = None, homeworld_name: str | None = None) -> tuple[dict, int]:
    """Claim an open seat or sign back into a claimed one. Returns (lobby, seat)."""
    lobby = load_lobby(root, game_id)
    if lobby.get("kind") == "solo":
        raise EngineError("That is a solo campaign, not a multiplayer lobby.")
    n = int(lobby.get("players") or 0)
    if seat is None:
        # Pick the first open seat when still in lobby.
        if lobby.get("status") != "lobby":
            raise EngineError("Choose your seat to sign back in.")
        seat = next((i for i in range(1, n + 1)
                     if not (_seat_record(lobby, i).get("claimed") or _seat_record(lobby, i).get("rogue"))),
                    None)
        if seat is None:
            raise EngineError("No open seats remain.")
    try:
        seat = int(seat)
    except (TypeError, ValueError) as exc:
        raise EngineError("Which seat?") from exc
    if not 1 <= seat <= n:
        raise EngineError(f"Seat must be between 1 and {n}.")

    rec = _seat_record(lobby, seat)
    if rec.get("rogue"):
        raise EngineError("That seat is played by the computer.")
    if rec.get("claimed"):
        if not auth.verify_pin(pin, rec.get("pin")):
            raise EngineError("That PIN does not match this seat.", 401)
        return lobby, seat
    if lobby.get("status") != "lobby":
        raise EngineError("This game has already started; that seat is not yours.", 403)
    # Claim
    try:
        pin_record = auth.hash_pin(pin)
    except ValueError as exc:
        raise EngineError(str(exc)) from exc
    rec["claimed"] = True
    rec["empire_name"] = _clean_name(empire_name or f"Empire {seat}", "empire name")
    rec["homeworld_name"] = _clean_name(homeworld_name or "Homeworld", "homeworld name")
    rec["pin"] = pin_record
    rec["ready"] = False
    rec["handle"] = "P" + str(seat)
    write_lobby(paths.game_dir(root, game_id), lobby)
    return lobby, seat


def start_game(root, game_id: str, seat: int) -> dict:
    lobby = load_lobby(root, game_id)
    if lobby.get("kind") == "solo":
        raise EngineError("Solo games are already running.")
    if int(seat) != int(lobby.get("host_seat") or 1):
        raise EngineError("Only the host can start this game.", 403)
    if lobby.get("status") != "lobby":
        raise EngineError("This game has already started.")
    path = paths.game_dir(root, game_id)
    players = int(lobby["players"])
    seed = lobby.get("seed")
    difficulty = lobby.get("difficulty") or "classic"
    rules = parse_classic_rules(lobby.get("classic") or lobby.get("classic_rules"), difficulty)
    humans = {}
    for i in range(1, players + 1):
        rec = (lobby.get("seats") or {}).get(str(i)) or {}
        if rec.get("claimed") and not rec.get("rogue"):
            humans[i] = rec

    g = state.new_game(str(path), players=players, seed=seed, size=lobby.get("size"))
    for e, pl in enumerate(g.players, 1):
        if e in humans:
            rec = humans[e]
            pl.active = 1
            pl.handle = str(rec.get("handle") or f"P{e}").upper()[:25]
            pl.name = rec["empire_name"]
            pl.last_year = g.year
            pl.tax = 50
            hp = g.planets[pl.home - 1]
            hp.name = rec["homeworld_name"]
            it = g.intel_for(e, pl.home)
            fill_intel(g, it, hp, full=True, year=g.year)
            it.name = rec["homeworld_name"]
        else:
            pl.active = 0
    dropin.computerize(g)
    used = [rec["empire_name"] for rec in humans.values() if rec.get("empire_name")]
    assign_ai_empire_names(g.players, used_names=used, seed=seed)
    # Each computer empire gets a hidden strategy (EC2.CFG only).
    assign_ai_strategies(path, g.players, seed=seed, year=g.year)
    if rules == "improved":
        name_computer_worlds(g, seed=seed)         # the worlds they start on
    for e, rogue in enumerate(g.players, 1):
        if rogue.active == dropin.ROGUE:
            rec = _seat_record(lobby, e)
            rec["claimed"] = False
            rec["rogue"] = True
            rec["empire_name"] = rogue.name
            rec.pop("pin", None)
            rec["ready"] = False
    g.save()
    if rules == "improved":
        ec_config.save(str(path), difficulty=difficulty, mode="classic", planet_names=True)
    else:
        ec_config.save(str(path), difficulty=difficulty, mode="classic")

    lobby["status"] = "playing"
    lobby["year"] = g.year
    if lobby.get("mode") == "daily":
        lobby["next_turn_at"] = next_daily_turn(
            lobby.get("daily_time") or DEFAULT_DAILY,
            lobby.get("daily_tz") or DEFAULT_TZ,
        )
    for rec in (lobby.get("seats") or {}).values():
        rec["ready"] = False
    write_lobby(path, lobby)

    # Write a compact session meta so GameSession can load it.
    meta = {
        "kind": "multiplayer",
        "game_id": game_id,
        "game_name": lobby["name"],
        "mode": lobby["mode"],
        "seed": seed,
        "difficulty": difficulty,
        "classic": rules,
        "year": g.year,
        "players": players,
        "size": g.size,
        "empire_id": int(lobby.get("host_seat") or 1),
        "empire_name": (humans.get(int(lobby.get("host_seat") or 1)) or {}).get("empire_name"),
    }
    paths.session_path(path).write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return lobby


def set_ready(root, game_id: str, seat: int, ready: bool = True) -> tuple[dict, bool]:
    """Mark a human seat ready. Returns (lobby, all_ready)."""
    lobby = load_lobby(root, game_id)
    if lobby.get("status") != "playing":
        raise EngineError("The game has not started yet.")
    if lobby.get("mode") != "ready":
        raise EngineError("This game uses Daily-Turn, not Ready-Up.")
    rec = (lobby.get("seats") or {}).get(str(int(seat))) or {}
    if not rec.get("claimed") or rec.get("rogue"):
        raise EngineError("That seat cannot ready up.", 403)
    rec["ready"] = bool(ready)
    counts = ready_counts(lobby)
    all_ready = counts["need"] > 0 and counts["have"] >= counts["need"]
    write_lobby(paths.game_dir(root, game_id), lobby)
    return lobby, all_ready


def clear_ready(lobby: dict) -> dict:
    for rec in (lobby.get("seats") or {}).values():
        rec["ready"] = False
    return lobby


def after_turn(root, game_id: str, year: int) -> dict:
    lobby = load_lobby(root, game_id)
    lobby["year"] = year
    clear_ready(lobby)
    if lobby.get("mode") == "daily":
        lobby["next_turn_at"] = next_daily_turn(
            lobby.get("daily_time") or DEFAULT_DAILY,
            lobby.get("daily_tz") or DEFAULT_TZ,
        )
    write_lobby(paths.game_dir(root, game_id), lobby)
    return lobby


def require_host(lobby: dict, seat: int):
    if int(seat) != int(lobby.get("host_seat") or 1):
        raise EngineError("Only the host can do that.", 403)


def open_session(root, game_id: str, seat: int) -> GameSession:
    path = paths.game_dir(root, game_id)
    if not (path / "CONQUEST.DAT").is_file():
        raise EngineError("This game has not started yet.", 409)
    meta = {}
    sp = paths.session_path(path)
    if sp.is_file():
        try:
            meta = json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    meta = dict(meta)
    meta["game_id"] = game_id
    sess = GameSession(data_root=paths.data_dir(root), game_path=path,
                       emp=int(seat), meta=meta, game_id=game_id)
    sess.reload()
    return sess
