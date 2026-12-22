# EC2 - public domain (Unlicense). See LICENSE.
"""Solo-game adapter over the real EC1 rules and turn-resolution engine."""
from __future__ import annotations

import json
import os
import re
import shutil
import textwrap
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import paths
from .empires import (
    AI_EMPIRE_NAMES,
    FACTION_EMBLEMS,
    NAMED_EMBLEMS,
    assign_ai_empire_names,
    assign_ai_strategies,
    emblem_key,
    name_computer_worlds,
    pick_ai_empire_names,
)

paths.ensure_estcon()

from estcon import config as ec_config  # noqa: E402
from estcon import dropin  # noqa: E402
from estcon import maint  # noqa: E402
from estcon import rules as R  # noqa: E402
from estcon import state  # noqa: E402
from estcon.formats import (  # noqa: E402
    ARMY, BB, CA, DD, ET, GB, SB, SC, TT,
    SHIP_SPEED, UNIT_COST, UNIT_NAMES, UNIT_PLURALS,
)
from estcon.helptext import ROE_SCALE  # noqa: E402
from estcon.game import SHIP_ATTR  # noqa: E402
from estcon.maint import travel_years  # noqa: E402
from estcon.state import (  # noqa: E402
    GALAXY_SIZES, GRID, MAX_FLEETS, MAX_PLAYERS, MIN_PLAYERS,
    default_galaxy_size, fill_intel, resolve_galaxy_size,
)

PLAYER_EMPIRE = 1
EMPIRE_COUNTS = (2, 4, 6, 9, 12, 16, 20, 25)
UNIT_SHORT = {
    DD: "DD", CA: "CA", BB: "BB", SC: "SC", TT: "TT", ET: "ET",
    SB: "SB", ARMY: "Arm", GB: "GB",
}
SHIP_REPORT_ORDER = (BB, CA, DD, SC, TT, ET)
GALAXY_SIZE_LABELS = {
    18: "18×18 (Small)",
    27: "27×27 (Medium)",
    36: "36×36 (Large)",
    45: "45×45 (Huge)",
}

NAME_LIMIT = 20
MAX_BODY_NAME = 40
TAX_MIN, TAX_MAX = 0, 100
DIFFICULTIES = ("classic", "easy", "normal", "hard")
CLASSIC_RULES = ("original", "improved")

UNIT_BY_ALIAS = {}
for _u, _n in UNIT_NAMES.items():
    UNIT_BY_ALIAS[str(_u)] = _u
    UNIT_BY_ALIAS[_n.lower()] = _u
    UNIT_BY_ALIAS[UNIT_PLURALS[_u].lower()] = _u
UNIT_BY_ALIAS.update({
    "dd": DD, "destroyer": DD, "destroyers": DD,
    "ca": CA, "cruiser": CA, "cruisers": CA,
    "bb": BB, "battleship": BB, "battleships": BB,
    "sc": SC, "scout": SC, "scouts": SC,
    "tt": TT, "transport": TT, "transports": TT,
    "troop transport": TT, "troop transports": TT,
    "et": ET, "etac": ET, "etacs": ET,
    "sb": SB, "starbase": SB, "starbases": SB,
    "army": ARMY, "armies": ARMY,
    "gb": GB, "battery": GB, "batteries": GB,
    "ground battery": GB, "ground batteries": GB,
})

SHIP_UNITS = (DD, CA, BB, SC, TT, ET)
BUILD_UNITS = (DD, CA, BB, SC, TT, ET, SB, ARMY, GB)

# Short ROE labels for the slider / picker.
ROE_LABELS = {
    0: "Never fight",
    1: "Defenceless only",
    2: "Fight at 4:1 or better",
    3: "Fight at 3:1 or better",
    4: "Fight at 2:1 or better",
    5: "Fight at 3:2 or better",
    6: "Fight if equal or stronger",
    7: "Fight even when outgunned 3:2",
    8: "Fight even when outgunned 2:1",
    9: "Fight even when outgunned 3:1",
    10: "Always fight",
}

SECTOR_RE = re.compile(r"\((\d+),(\d+)\)")
XY_RE = re.compile(r"X\s*=\s*(\d+)\s*,\s*Y\s*=\s*(\d+)", re.I)

MISSION_NEEDS_WORLD = {
    R.VIEW, R.COLONIZE, R.BOMBARD, R.INVADE, R.BLITZ,
    R.SCOUT_SYSTEM, R.GUARD_WORLD, R.SALVAGE,
}
MISSION_NEEDS_TARGET = {
    R.MOVE, R.PATROL, R.GUARD_SB, R.GUARD_WORLD, R.BOMBARD, R.INVADE,
    R.BLITZ, R.VIEW, R.SCOUT_SECTOR, R.SCOUT_SYSTEM, R.COLONIZE,
    R.JOIN, R.RENDEZVOUS,
}


class EngineError(Exception):
    """A player-facing rules or request error."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _clean_name(value: Any, field: str = "name", limit: int | None = None) -> str:
    if value is None:
        raise EngineError(f"Please enter a {field}.")
    name = str(value).strip()
    # Defense in depth: no control chars or HTML metacharacters in stored names.
    name = "".join(ch for ch in name if ord(ch) >= 32 and ch not in "<>&\"\'")
    name = " ".join(name.split())
    if not name:
        raise EngineError(f"Please enter a {field}.")
    cap = NAME_LIMIT if limit is None else int(limit)
    if len(name) > cap:
        name = name[:cap]
    return name



def parse_classic_rules(value, difficulty: str = "classic") -> str:
    """`original` or `improved`. Default is original at classic difficulty,
    improved at easy, normal and hard (the default for a new classic game
    and for any existing classic game with no setting)."""
    difficulty = (difficulty or "classic").strip().lower()
    if value is None or value == "":
        return "original" if difficulty == "classic" else "improved"
    text = str(value).strip().lower()
    if text in CLASSIC_RULES:
        return text
    if text in ("on", "true", "yes"):
        return "improved"
    if text in ("off", "false", "no"):
        return "original"
    raise EngineError("Classic rules must be original or improved.")


def parse_player_count(value: Any, default: int = 4) -> int:
    if value is None or value == "":
        return int(default)
    try:
        players = int(value)
    except (TypeError, ValueError) as exc:
        raise EngineError("Number of empires must be a whole number between 2 and 25.") from exc
    if not (MIN_PLAYERS <= players <= MAX_PLAYERS):
        raise EngineError("Games can have between 2 and 25 empires (the PLAYER.DAT limit).")
    return players


def parse_map_size(value: Any) -> int | None:
    """Accept 36, '36', '36x36' or '36×36'. None means 'use the classic default'."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise EngineError("Galaxy size must be 18×18, 27×27, 36×36 or 45×45.")
    if isinstance(value, (int, float)):
        size = int(value)
    else:
        raw = str(value).strip().lower().replace("×", "x").replace(" ", "")
        if "x" in raw:
            left, right = raw.split("x", 1)
            if not (left.isdigit() and right.isdigit() and int(left) == int(right)):
                raise EngineError("Galaxy size must be 18×18, 27×27, 36×36 or 45×45.")
            size = int(left)
        elif raw.isdigit():
            size = int(raw)
        else:
            raise EngineError("Galaxy size must be 18×18, 27×27, 36×36 or 45×45.")
    if size not in GALAXY_SIZES:
        raise EngineError("Galaxy size must be 18×18 (Small), 27×27 (Medium), 36×36 (Large) or 45×45 (Huge).")
    return size


def ship_summary(ships: dict) -> str:
    parts = []
    for u in SHIP_REPORT_ORDER:
        n = int((ships or {}).get(u) or (ships or {}).get(unit_key(u)) or 0)
        if n:
            parts.append(f"{n} {UNIT_SHORT[u]}")
    return " · ".join(parts)


def _size_error(exc: Exception) -> EngineError:
    msg = str(exc)
    if "between 2 and 25" in msg:
        return EngineError("Games can have between 2 and 25 empires (the PLAYER.DAT limit).")
    if "map size must be" in msg:
        return EngineError("Galaxy size must be 18×18 (Small), 27×27 (Medium), 36×36 (Large) or 45×45 (Huge).")
    return EngineError(msg)


def parse_unit(value: Any) -> int:
    if value is None:
        raise EngineError("Which unit?")
    key = str(value).strip().lower()
    if key not in UNIT_BY_ALIAS:
        raise EngineError(f"Unknown unit '{value}'.")
    return UNIT_BY_ALIAS[key]


def parse_mission(value: Any) -> int:
    if value is None:
        raise EngineError("Which mission?")
    if isinstance(value, int) or (isinstance(value, str) and value.strip().lstrip("-").isdigit()):
        m = int(value)
        if m in R.MISSION_NAMES:
            return m
        raise EngineError(f"Unknown mission {value}.")
    key = str(value).strip().lower().replace("-", " ").replace("_", " ")
    aliases = {
        "none": R.NONE, "hold": R.NONE, "hold position": R.NONE, "cancel": R.NONE,
        "move": R.MOVE, "move fleet": R.MOVE, "move only": R.MOVE,
        "seek home": R.SEEK_HOME, "home": R.SEEK_HOME,
        "patrol": R.PATROL, "patrol a sector": R.PATROL,
        "guard starbase": R.GUARD_SB, "guard a starbase": R.GUARD_SB,
        "guard": R.GUARD_WORLD, "guard world": R.GUARD_WORLD,
        "guard/blockade": R.GUARD_WORLD, "blockade": R.GUARD_WORLD,
        "bombard": R.BOMBARD, "bombard a world": R.BOMBARD,
        "invade": R.INVADE, "invade a world": R.INVADE,
        "blitz": R.BLITZ, "blitz a world": R.BLITZ,
        "view": R.VIEW, "view a world": R.VIEW,
        "scout sector": R.SCOUT_SECTOR, "scout a sector": R.SCOUT_SECTOR,
        "scout": R.SCOUT_SYSTEM, "explore": R.SCOUT_SYSTEM,
        "scout system": R.SCOUT_SYSTEM, "scout a solar system": R.SCOUT_SYSTEM,
        "colonize": R.COLONIZE, "colonise": R.COLONIZE, "colonize a world": R.COLONIZE,
        "join": R.JOIN, "join another fleet": R.JOIN,
        "rendezvous": R.RENDEZVOUS, "rendezvous at sector": R.RENDEZVOUS,
        "salvage": R.SALVAGE, "salvage fleet": R.SALVAGE,
    }
    if key in aliases:
        return aliases[key]
    for mid, name in R.MISSION_NAMES.items():
        if name.lower() == key:
            return mid
    raise EngineError(f"Unknown mission '{value}'.")


def unit_key(u: int) -> str:
    return {
        DD: "destroyer", CA: "cruiser", BB: "battleship", SC: "scout",
        TT: "transport", ET: "etac", SB: "starbase", ARMY: "army", GB: "battery",
    }[u]


def _ships_dict(dd=0, ca=0, bb=0, sc=0, tt=0, et=0) -> dict:
    return {DD: int(dd), CA: int(ca), BB: int(bb), SC: int(sc), TT: int(tt), ET: int(et)}


@dataclass
class GameSession:
    """One local solo game, persisted as a real EC1 game directory."""

    data_root: Path
    game_path: Path
    emp: int = PLAYER_EMPIRE
    meta: dict = field(default_factory=dict)
    game_id: str = "solo"
    _g: Any = field(default=None, repr=False)

    # ------------------------------------------------------------------ io
    @property
    def g(self):
        if self._g is None:
            self.reload()
        return self._g

    def reload(self):
        self._g = state.Game.load(str(self.game_path))
        return self._g

    def save(self):
        self.g.save()
        self._write_meta()

    def _write_meta(self):
        payload = dict(self.meta)
        payload.update({
            "empire_id": self.emp,
            "year": self.g.year,
            "players": self.g.nplayers,
            "size": self.g.size,
        })
        payload.setdefault("game_id", self.game_id)
        paths.session_path(self.game_path).write_text(
            json.dumps(payload, indent=2) + "\n", encoding="utf-8"
        )

    @classmethod
    def exists(cls, data_root: str | Path | None = None) -> bool:
        root = paths.data_dir(data_root)
        game = paths.solo_path(root)
        return (game / "CONQUEST.DAT").is_file() and paths.session_path(game).is_file()

    @classmethod
    def load_existing(cls, data_root: str | Path | None = None) -> "GameSession":
        root = paths.data_dir(data_root)
        if not cls.exists(root):
            raise EngineError("No saved game to continue.", 404)
        game = paths.solo_path(root)
        meta = json.loads(paths.session_path(game).read_text(encoding="utf-8"))
        sess = cls(data_root=root, game_path=game,
                   emp=int(meta.get("empire_id", PLAYER_EMPIRE)), meta=meta,
                   game_id=str(meta.get("game_id") or "solo"))
        sess.reload()
        return sess

    @classmethod
    def new_game(
        cls,
        empire_name: str,
        players: int = 4,
        seed: int | None = None,
        homeworld_name: str = "Homeworld",
        difficulty: str = "classic",
        classic: str | None = None,
        classic_rules: str | None = None,
        data_root: str | Path | None = None,
        handle: str = "PLAYER",
        size: int | None = None,
        map_size: int | None = None,
        galaxy_size: int | None = None,
    ) -> "GameSession":
        players = parse_player_count(players)
        try:
            raw_size = size if size is not None else (map_size if map_size is not None else galaxy_size)
            size = resolve_galaxy_size(players, parse_map_size(raw_size))
        except EngineError:
            raise
        except (TypeError, ValueError) as exc:
            raise _size_error(exc) from exc
        difficulty = (difficulty or "classic").strip().lower()
        if difficulty not in DIFFICULTIES:
            raise EngineError("Difficulty must be classic, easy, normal or hard.")
        rules = parse_classic_rules(
            classic if classic is not None else classic_rules, difficulty)
        if rules == "original" and difficulty != "classic":
            raise EngineError("Classic rules 'original' applies only at classic difficulty.")
        empire_name = _clean_name(empire_name, "empire name")
        homeworld_name = _clean_name(homeworld_name or "Homeworld", "homeworld name")
        if seed is not None:
            try:
                seed = int(seed)
            except (TypeError, ValueError) as exc:
                raise EngineError("Seed must be a whole number.") from exc

        root = paths.data_dir(data_root)
        game_path = paths.solo_path(root)
        if game_path.exists():
            shutil.rmtree(game_path)
        game_path.mkdir(parents=True, exist_ok=True)

        g = state.new_game(str(game_path), players=players, seed=seed, size=size)

        # Claim empire #1 for the human player, the way first-time join does.
        pl = g.player(PLAYER_EMPIRE)
        pl.active = 1
        pl.handle = str(handle).upper()[:25]
        pl.name = empire_name
        pl.last_year = g.year
        pl.tax = 50

        hp = g.planets[pl.home - 1]
        hp.name = homeworld_name
        it = g.intel_for(PLAYER_EMPIRE, pl.home)
        fill_intel(g, it, hp, full=True, year=g.year)
        it.name = homeworld_name

        # Remaining empires become computer-run Rogues (same as ECMAINT /C),
        # each named from the shared sci-fi empire pool.
        dropin.computerize(g)
        assign_ai_empire_names(g.players, used_names=[empire_name], seed=seed)
        # Each computer empire gets a hidden strategy (EC2.CFG only).
        assign_ai_strategies(game_path, g.players, seed=seed, year=g.year)
        if rules == "improved":
            # names the world each computer empire starts on, to fit its empire name
            name_computer_worlds(g, seed=seed)

        g.save()
        # Improved (and easy/normal/hard) stores planet_names on; a classic
        # original game leaves the key off so it stays the BBS original.
        if rules == "improved":
            ec_config.save(str(game_path), difficulty=difficulty, mode="classic", planet_names=True)
        else:
            ec_config.save(str(game_path), difficulty=difficulty, mode="classic")

        meta = {
            "kind": "solo",
            "game_id": "solo",
            "mode": "instant",
            "empire_name": empire_name,
            "homeworld_name": homeworld_name,
            "seed": seed,
            "difficulty": difficulty,
            "classic": rules,
            "handle": handle,
        }
        sess = cls(data_root=root, game_path=game_path, emp=PLAYER_EMPIRE, meta=meta,
                   game_id="solo", _g=g)
        sess._write_meta()
        return sess

    # ------------------------------------------------------------------ queries
    def me(self):
        return self.g.player(self.emp)

    def has_base(self, p) -> bool:
        return p.stardock(SB) > 0 or self.g.base_at(p.x, p.y, self.emp) is not None

    def spend_info(self, p) -> tuple[float, int]:
        cap = R.spend_cap(p.production, p.stored, self.has_base(p))
        spent = sum(UNIT_COST[u] * p.queued(u) for u in BUILD_UNITS)
        return cap, spent

    def planet_at(self, x: int, y: int):
        self._in_galaxy(x, y)
        p = self.g.planet_at(int(x), int(y))
        if p is None:
            raise EngineError(f"There is no solar system at ({int(x)},{int(y)}).")
        if p.owner != self.emp:
            raise EngineError("That world is not yours.")
        return p

    def fleet(self, number: int):
        f = self.g.fleet_by_number(self.emp, int(number))
        if f is None:
            raise EngineError(f"You have no fleet #{int(number)}.")
        return f

    def _in_galaxy(self, x: int, y: int):
        try:
            x, y = int(x), int(y)
        except (TypeError, ValueError) as exc:
            raise EngineError("Coordinates must be whole numbers.") from exc
        if not (1 <= x <= self.g.size and 1 <= y <= self.g.size):
            raise EngineError(
                f"Sector {x},{y} is off the map. The galaxy runs 1 to {self.g.size}."
            )
        return x, y

    def order_text(self, m: int, x: int, y: int, host: int = 0, into: int | None = None) -> str:
        system = self.g.planet_at(x, y) is not None
        if m == R.MOVE and into is not None:
            system = system and bool(into)
        place = f"{'System' if system else 'Sector'} ({x},{y})"
        verb = {
            R.VIEW: "View world", R.COLONIZE: "Colonize world",
            R.BOMBARD: "Bombard world", R.INVADE: "Invade world",
            R.BLITZ: "Blitz world", R.GUARD_WORLD: "Guard/blockade world",
            R.SCOUT_SYSTEM: "Scout", R.SALVAGE: "Salvage fleet",
            R.GUARD_SB: "Guard starbase",
        }.get(m)
        if m == R.JOIN:
            return f"Join {state.ordinal(host)} Fleet now in {place}"
        if m == R.SALVAGE:
            return f"SALVAGE Fleet at {place}"
        if verb:
            return f"{verb} in {place}"
        if m == R.MOVE:
            return f"Move to {place}"
        if m == R.SEEK_HOME:
            return "Seek home"
        if m == R.PATROL:
            return f"Patrol {place}"
        if m == R.SCOUT_SECTOR:
            return f"Scout {place}"
        if m == R.RENDEZVOUS:
            return f"Rendezvous at {place}"
        return "None (hold position)"

    def eta(self, f, mission: int, tx: int, ty: int, into: int | None = None,
            speed: int | None = None) -> int | None:
        flag34 = f.flag34
        if mission == R.MOVE:
            flag34 = 1 if into else 0
        elif mission in MISSION_NEEDS_WORLD:
            flag34 = 1
        return travel_years(self.g, f, mission, tx, ty, flag34, speed=speed)

    # ------------------------------------------------------------------ commands
    def set_tax(self, tax: int) -> int:
        try:
            tax = int(tax)
        except (TypeError, ValueError) as exc:
            raise EngineError("Tax rate must be a whole number from 0 to 100.") from exc
        if not TAX_MIN <= tax <= TAX_MAX:
            raise EngineError("Tax rate must be a whole number from 0 to 100.")
        self.me().tax = tax
        self.save()
        return tax

    def set_build(self, x: int, y: int, unit, quantity: int) -> dict:
        p = self.planet_at(x, y)
        u = parse_unit(unit)
        try:
            quantity = int(quantity)
        except (TypeError, ValueError) as exc:
            raise EngineError("Quantity must be a whole number.") from exc
        if quantity < 0:
            raise EngineError("Quantity cannot be negative.")
        if u == 8 or u not in BUILD_UNITS:
            raise EngineError("There is no unit 8.")

        cap, spent = self.spend_info(p)
        spent_without = spent - UNIT_COST[u] * p.queued(u)
        left = int(cap - spent_without)
        most = left // UNIT_COST[u]
        if u == GB:
            most = min(most, max(0, 100 - p.batteries))
        if u == ARMY:
            most = min(most, max(0, 1000 - p.armies))
        if quantity > most:
            raise EngineError(
                f"You can order at most {most} {UNIT_PLURALS[u]} with the points left on this world."
            )
        p.set_queued(u, quantity)
        self.save()
        cap, spent = self.spend_info(p)
        return {
            "unit": unit_key(u),
            "unit_id": u,
            "quantity": p.queued(u),
            "cost": UNIT_COST[u],
            "spent": int(spent),
            "cap": int(cap),
            "left": int(cap - spent),
        }

    def commission_fleet(self, x: int, y: int, ships: dict, roe: int | None = None) -> dict:
        p = self.planet_at(x, y)
        if self.g.live_fleet_count(self.emp) >= MAX_FLEETS:
            raise EngineError("You already have the maximum number of fleets and bases.")
        take = {}
        if not isinstance(ships, dict):
            raise EngineError("ships must be an object of unit counts.")
        for key, n in ships.items():
            u = parse_unit(key)
            if u not in SHIP_UNITS:
                raise EngineError(f"{UNIT_NAMES.get(u, key)} cannot be commissioned into a fleet.")
            try:
                n = int(n)
            except (TypeError, ValueError) as exc:
                raise EngineError("Ship counts must be whole numbers.") from exc
            if n < 0:
                raise EngineError("Ship counts cannot be negative.")
            if n == 0:
                continue
            if n > p.stardock(u):
                raise EngineError(
                    f"Only {p.stardock(u)} {UNIT_PLURALS[u]} are in this stardock."
                )
            take[u] = take.get(u, 0) + n
        if not take:
            raise EngineError("Choose at least one ship from the stardock.")

        f = self.g.new_fleet(self.emp, p.x, p.y)
        for u, n in take.items():
            if u == TT:
                f.tt = f.tt + n
            else:
                attr = SHIP_ATTR.get(u)
                if not attr:
                    raise EngineError(f"Cannot commission {UNIT_NAMES[u]} into a fleet.")
                setattr(f, attr, getattr(f, attr) + n)
            p.set_stardock(u, p.stardock(u) - n)
        f.max_speed = f.slowest()
        f.speed = 0
        f.flag34 = 0
        f.mission = R.NONE
        if roe is None:
            f.roe = 6 if f.combat() else 0
        else:
            f.roe = self._valid_roe(roe, require_combat=f.combat())
        if not f.combat():
            f.roe = 0
        self.save()
        return self._fleet_view(f)

    def commission_starbases(self, x: int, y: int, count: int = 1) -> dict:
        p = self.planet_at(x, y)
        try:
            count = int(count)
        except (TypeError, ValueError) as exc:
            raise EngineError("Count must be a whole number.") from exc
        have = p.stardock(SB)
        if have <= 0:
            raise EngineError("There are no starbases in this stardock.")
        if count < 1:
            raise EngineError("Commission at least one starbase.")
        if count > have:
            raise EngineError(f"Only {have} starbases are in this stardock.")
        numbers = []
        for _ in range(count):
            if self.g.live_fleet_count(self.emp) >= MAX_FLEETS:
                raise EngineError("You already have the maximum number of fleets and bases.")
            b = self.g.new_base(self.emp, p)
            p.set_stardock(SB, p.stardock(SB) - 1)
            numbers.append(b.number)
        self.save()
        return {"commissioned": numbers, "remaining": p.stardock(SB)}

    def set_roe(self, fleet_number: int, roe: int) -> dict:
        f = self.fleet(fleet_number)
        f.roe = self._valid_roe(roe, require_combat=f.combat())
        if not f.combat():
            f.roe = 0
        self.save()
        return self._fleet_view(f)

    def _valid_roe(self, roe, require_combat: bool = True) -> int:
        try:
            roe = int(roe)
        except (TypeError, ValueError) as exc:
            raise EngineError("ROE must be a whole number from 0 to 10.") from exc
        if not 0 <= roe <= 10:
            raise EngineError("ROE must be a whole number from 0 to 10.")
        if not require_combat and roe != 0:
            # Non-combat fleets are forced to 0, matching EC1.
            return 0
        return roe

    def set_order(
        self,
        fleet_number: int,
        mission,
        x: int | None = None,
        y: int | None = None,
        into_system: bool | None = None,
        join_fleet: int | None = None,
        speed: int | None = None,
    ) -> dict:
        f = self.fleet(fleet_number)
        m = parse_mission(mission)
        allowed = [mid for mid in range(16) if R.mission_allowed(mid, f.ships(), f.tt_loaded)]
        if not self.g.bases_of(self.emp):
            allowed = [mid for mid in allowed if mid != R.GUARD_SB]
        if m not in allowed:
            raise EngineError(
                f"The {state.ordinal(f.number)} Fleet cannot take that mission "
                f"with its current ships."
            )

        tx, ty = f.x, f.y
        join_to = 0
        into = None

        if m == R.NONE:
            f.mission, f.speed, f.tx, f.ty = R.NONE, 0, f.x, f.y
            self.save()
            return self._fleet_view(f)

        if m == R.SEEK_HOME:
            hp = self.g.planets[self.me().home - 1]
            tx, ty = hp.x, hp.y
        elif m == R.SALVAGE:
            own = self.g.owned(self.emp)
            if not own:
                raise EngineError("You have no world to salvage at.")
            near = min(own, key=lambda p: R.distance(f.x, f.y, p.x, p.y))
            tx, ty = near.x, near.y
            into = 1
        elif m == R.JOIN:
            if join_fleet is None:
                raise EngineError("Choose a host fleet to join.")
            host = self.g.fleet_by_number(self.emp, int(join_fleet))
            if host is None or host is f:
                raise EngineError("Choose a different host fleet to join.")
            join_to = host.number
            tx, ty = host.x, host.y
        elif m in MISSION_NEEDS_TARGET or x is not None:
            if x is None or y is None:
                raise EngineError("Choose a destination sector on the map.")
            tx, ty = self._in_galaxy(x, y)
            if m in MISSION_NEEDS_WORLD and self.g.planet_at(tx, ty) is None:
                raise EngineError(f"There is no solar system at ({tx},{ty}).")
            if m == R.MOVE:
                into = 1 if into_system and self.g.planet_at(tx, ty) is not None else 0
            elif m in MISSION_NEEDS_WORLD:
                into = 1

        if m != R.MOVE and m in MISSION_NEEDS_WORLD:
            into = 1

        max_speed = f.max_speed
        if m == R.NONE:
            use_speed = 0
        else:
            if speed is None:
                use_speed = max_speed
            else:
                try:
                    use_speed = int(speed)
                except (TypeError, ValueError) as exc:
                    raise EngineError("Speed must be a whole number.") from exc
            if use_speed < 1 or use_speed > max_speed:
                raise EngineError(f"Speed must be between 1 and {max_speed}.")

        f.mission, f.tx, f.ty, f.speed = m, tx, ty, use_speed
        if not f.combat():
            f.roe = 0
        if m == R.JOIN:
            f.raw[35] = join_to
        if m == R.MOVE:
            f.flag34 = 1 if into else 0
        elif m in MISSION_NEEDS_WORLD:
            f.flag34 = 1
        self.me().last_year = self.g.year
        self.save()
        return self._fleet_view(f)

    def cancel_order(self, fleet_number: int) -> dict:
        return self.set_order(fleet_number, R.NONE)

    def name_world(self, x: int, y: int, name: str) -> dict:
        """Name a new colony, or (when planet naming is on) rename any world of the player's own."""
        p = self.planet_at(x, y)
        name = _clean_name(name, "world name")
        try:
            from estcon import planets as ec_planets
        except ImportError:                      # an EC1 engine without planet naming
            ec_planets = None
        if ec_planets is not None and ec_planets.clean_name(name) is None:
            raise EngineError("That name can't be used for a world. Try another.")
        if p.name != "Not Named Yet" and not ec_config.planet_names(str(self.game_path)):
            raise EngineError("Renaming a world is part of the improved game.")
        previous = p.name
        p.name = name
        it = self.g.intel_for(self.emp, self.g.planet_no(p))
        it.name = name
        self.save()
        return {"x": p.x, "y": p.y, "name": p.name, "previous": previous}

    def end_turn(self, seed: int | None = None, turn_cls=None) -> dict:
        from .replay import RecordingTurn, attach_battle_ids, store_replays, take_replays

        # A bad seed used to reach the EC1 turn program and crash the request
        # (dropped connection, traceback in the log). Check it before anything is saved.
        if seed is not None and seed != "":
            if isinstance(seed, bool):
                raise EngineError("Seed must be a whole number.")
            try:
                if isinstance(seed, float) and not seed.is_integer():
                    raise ValueError(seed)
                seed = int(seed)
            except (TypeError, ValueError, OverflowError) as exc:
                raise EngineError("Seed must be a whole number.") from exc
        else:
            seed = None

        year_before = self.g.year
        self.me().last_year = year_before
        self.save()
        RecordingTurn.last_instance = None
        self._ensure_planet_names()
        # The real EC1 turn program: economy, movement, combat, AI Rogues.
        try:
            maint.run(
                str(self.game_path),
                years=1,
                seed=seed,
                backup=True,
                write_rankings=True,
                log=False,
                wait=0.0,
                turn_cls=turn_cls or RecordingTurn,
            )
        except Exception as exc:  # noqa: BLE001 — surface engine lock/errors cleanly
            name = type(exc).__name__
            if name == "Busy":
                raise EngineError("The game is busy (turn already running).", 409) from exc
            raise
        captured = take_replays()
        self.reload()
        # If the year advanced, reports stamped with the new year are this turn's.
        # Maint writes reports during the year that just processed, typically
        # stamped with the year just completed or the new one depending on when
        # conquest.year is incremented. Include both to be safe, then unique.
        battles = store_replays(self.game_path, captured, year=self.g.year)
        reports = attach_battle_ids(self._reports_since(year_before), battles)
        if self.game_id and self.game_id != "solo":
            try:
                from . import lobby as lobby_mod
                lobby_mod.after_turn(self.data_root, self.game_id, self.g.year)
            except EngineError:
                pass
        return {
            "year": self.g.year,
            "year_before": year_before,
            "reports": reports,
            "unnamed_worlds": self.unnamed_worlds(),
            "battles": battles,
        }

    def classic_rules(self) -> str:
        return "improved" if ec_config.planet_names(str(self.game_path)) else "original"

    def _ensure_planet_names(self) -> None:
        """Nothing to migrate: a game with no planet_names key follows the
        EC1 default (on at easy and up, off at classic), so existing classic
        games stay the original play."""
        return

    def unnamed_worlds(self) -> list[dict]:
        out = []
        for p in self.g.owned(self.emp):
            if p.name == "Not Named Yet":
                out.append({
                    "x": p.x,
                    "y": p.y,
                    "production": round(p.production, 3),
                    "potential": p.potential,
                })
        return out

    def reports(self) -> list[dict]:
        out = []
        for group in self.g.reports(self.emp):
            item = self._report_item(group)
            if item:
                out.append(item)
        return out

    def _reports_for_year(self, year: int) -> list[dict]:
        return [r for r in self.reports() if r.get("year") == year]

    def _reports_since(self, year_before: int) -> list[dict]:
        # A turn produces reports stamped with the year that was just played
        # and/or the year just entered. Prefer the newest year present.
        all_r = self.reports()
        if not all_r:
            return []
        newest = max(r.get("year") or 0 for r in all_r)
        if newest >= year_before:
            return [r for r in all_r if (r.get("year") or 0) >= year_before]
        return all_r[-12:]

    def _report_item(self, group) -> dict | None:
        if not group:
            return None
        lines = [r.text for r in group if r.text and r.text != "<end of transmission>"]
        # Drop a leading "From ..." header-only line is still useful; keep it.
        if not lines:
            return None
        text = "\n".join(lines)
        kind = int(group[0].kind)
        year = int(group[0].year)
        sectors = []
        for pat in (SECTOR_RE, XY_RE):
            for m in pat.finditer(text):
                xy = (int(m.group(1)), int(m.group(2)))
                if xy not in sectors:
                    sectors.append(xy)
        title = lines[0][:72]
        kind_name = {
            4: "fleet", 5: "colony", 6: "view", 8: "combat",
            9: "scout", 10: "planet", 11: "empire",
        }.get(kind, "report")
        lower = text.lower()
        if "coloniz" in lower:
            kind_name = "colony"
        elif "bombard" in lower:
            kind_name = "bombard"
        elif "blitz" in lower or "invad" in lower:
            kind_name = "invasion"
        elif ("battle" in lower or "combat" in lower or "destroyed" in lower
              or "lost all contact" in lower or "intercept" in lower):
            kind_name = "combat"
        elif "scout" in lower:
            kind_name = "scout"
        elif "built" in lower or "completed" in lower or "construct" in lower:
            kind_name = "build"
        elif "arrived" in lower or "arrival" in lower or "movement" in lower:
            kind_name = "fleet"
        return {
            "kind": kind,
            "kind_name": kind_name,
            "year": year,
            "title": title,
            "lines": lines,
            "sectors": [{"x": x, "y": y} for x, y in sectors],
        }

    def _fleet_view(self, f) -> dict:
        ships = f.ships()
        kinds = [unit_key(u) for u in (DD, CA, BB) if ships.get(u, 0) > 0]
        bonus = 0.1 * max(0, len(kinds) - 1)
        mixed = {
            "mixed_types": kinds,
            "mixed_bonus": bonus,
            "mixed_bonus_label": f"+{int(bonus * 100)}%" if bonus else "",
            "strength": float(R.fleet_strength(ships)),
        }
        into = int(f.flag34) if f.mission == R.MOVE else (1 if f.mission in MISSION_NEEDS_WORLD else 0)
        host = f.raw[35] if f.mission == R.JOIN else 0
        eta = None
        if f.mission and f.speed:
            eta = self.eta(f, f.mission, f.tx, f.ty, into, speed=f.speed)
        return {
            "number": f.number,
            "x": f.x,
            "y": f.y,
            "fx": f.fx,
            "fy": f.fy,
            "tick": f.tick,
            "tx": f.tx,
            "ty": f.ty,
            "mission": f.mission,
            "mission_name": R.MISSION_NAMES.get(f.mission, "Unknown"),
            "order_text": self.order_text(f.mission, f.tx, f.ty, host, into if f.mission == R.MOVE else None),
            "roe": f.roe,
            "roe_label": ROE_LABELS.get(f.roe, ""),
            "speed": f.speed,
            "max_speed": f.max_speed,
            "ships": {unit_key(u): int(n) for u, n in ships.items()},
            "ship_ids": {str(u): int(n) for u, n in ships.items()},
            "tt_loaded": f.tt_loaded,
            "tt_empty": f.tt,
            "armies": int(f.tt_loaded),
            "combat": bool(f.combat()),
            "total_ships": f.total_ships(),
            "strength": mixed["strength"],
            "mixed_types": mixed["mixed_types"],
            "mixed_bonus": mixed["mixed_bonus"],
            "mixed_bonus_label": mixed["mixed_bonus_label"],
            "eta": eta,
            "into_system": bool(into),
            "join_fleet": host,
            "ship_summary": ship_summary(ships),
            "idle": f.mission == 0,
            "in_transit": bool(
                f.mission and ((f.tx, f.ty) != (f.x, f.y) or (eta or 0) > 0)
            ),
            "allowed_missions": [
                mid for mid in range(16)
                if R.mission_allowed(mid, ships, f.tt_loaded)
                and not (mid == R.GUARD_SB and not self.g.bases_of(self.emp))
            ],
        }


    def base(self, number: int):
        try:
            number = int(number)
        except (TypeError, ValueError) as exc:
            raise EngineError("Which starbase?") from exc
        for b in self.g.bases_of(self.emp):
            if b.number == number:
                return b
        raise EngineError(f"Starbase {number} was not found.")

    def _base_view(self, b) -> dict:
        eta = None
        if b.moving and (b.tx, b.ty) != (b.x, b.y):
            # Starbases move 1 sector a year (Chebyshev step).
            eta = max(abs(int(b.tx) - int(b.x)), abs(int(b.ty) - int(b.y)))
        planet = self.g.planet_at(b.x, b.y)
        return {
            "number": b.number,
            "x": b.x,
            "y": b.y,
            "tx": b.tx,
            "ty": b.ty,
            "moving": bool(b.moving),
            "in_orbit": bool(b.in_orbit),
            "eta": eta,
            "order_text": (
                f"Moving to ({b.tx},{b.ty})" if b.moving and (b.tx, b.ty) != (b.x, b.y)
                else (f"Guarding ({b.x},{b.y})" + (" in orbit" if b.in_orbit else ""))
            ),
            "planet": planet.name if planet is not None else None,
        }

    def order_starbase(self, number: int, x: int, y: int) -> dict:
        b = self.base(number)
        tx, ty = self._in_galaxy(x, y)
        b.tx, b.ty = tx, ty
        if (tx, ty) == (b.x, b.y):
            b.moving = 0
        else:
            b.moving = 1
        self.me().last_year = self.g.year
        self.save()
        return self._base_view(b)

    def halt_starbase(self, number: int) -> dict:
        b = self.base(number)
        b.tx, b.ty = b.x, b.y
        b.moving = 0
        self.save()
        return self._base_view(b)

    def _planet_of_fleet(self, f):
        p = self.g.planet_at(f.x, f.y)
        if p is None or p.owner != self.emp:
            raise EngineError("The fleet must be at one of your planets.")
        return p

    def load_armies(self, fleet_number: int, count: int | None = None) -> dict:
        f = self.fleet(fleet_number)
        p = self._planet_of_fleet(f)
        most = min(int(f.tt), max(0, int(p.armies)))
        if most <= 0:
            raise EngineError("There are no empty transports, or this world has no armies to load.")
        if count is None:
            n = most
        else:
            try:
                n = int(count)
            except (TypeError, ValueError) as exc:
                raise EngineError("Army count must be a whole number.") from exc
        if n < 1:
            raise EngineError("Load at least one army.")
        if n > most:
            raise EngineError(f"You can load at most {most} arm{'y' if most == 1 else 'ies'} here.")
        f.tt -= n
        f.tt_loaded += n
        p.armies -= n
        self.save()
        return self._fleet_view(f)

    def unload_armies(self, fleet_number: int, count: int | None = None) -> dict:
        f = self.fleet(fleet_number)
        p = self._planet_of_fleet(f)
        most = int(f.tt_loaded)
        if most <= 0:
            raise EngineError("This fleet has no loaded troop transports.")
        if count is None:
            n = most
        else:
            try:
                n = int(count)
            except (TypeError, ValueError) as exc:
                raise EngineError("Army count must be a whole number.") from exc
        if n < 1:
            raise EngineError("Unload at least one army.")
        if n > most:
            raise EngineError(f"Only {most} loaded transport{'s' if most != 1 else ''} can unload.")
        f.tt_loaded -= n
        f.tt += n
        p.armies += n
        self.save()
        return self._fleet_view(f)

    def _parse_take(self, ships: dict, src) -> dict:
        if not isinstance(ships, dict) or not ships:
            raise EngineError("Choose which ships to move.")
        take: dict[str, int] = {}
        aliases_loaded = {
            "tt_loaded", "loaded", "loaded transports", "loaded_transports",
            "loaded transport", "armies", "army",
        }
        for key, raw in ships.items():
            try:
                n = int(raw)
            except (TypeError, ValueError) as exc:
                raise EngineError("Ship counts must be whole numbers.") from exc
            if n < 0:
                raise EngineError("Ship counts cannot be negative.")
            if n == 0:
                continue
            key_l = str(key).strip().lower().replace("-", " ")
            if key_l in aliases_loaded:
                attr = "tt_loaded"
            else:
                u = parse_unit(key)
                if u == TT:
                    attr = "tt"
                else:
                    attr = SHIP_ATTR.get(u)
                    if not attr:
                        raise EngineError(f"Cannot transfer {UNIT_NAMES.get(u, key)}.")
            have = int(getattr(src, attr))
            if n > have:
                raise EngineError(f"The fleet only has {have} of those ships.")
            take[attr] = take.get(attr, 0) + n
            if take[attr] > have:
                raise EngineError(f"The fleet only has {have} of those ships.")
        if not take:
            raise EngineError("Choose at least one ship.")
        return take

    def merge_fleets(self, source: int, host: int) -> dict:
        a = self.fleet(source)
        b = self.fleet(host)
        if a is b:
            raise EngineError("Choose two different fleets to merge.")
        if (a.x, a.y) != (b.x, b.y):
            raise EngineError("The fleets must be in the same sector. Use the Join mission instead.")
        if a.total_ships() + b.total_ships() > R.MAX_FLEET_SHIPS:
            raise EngineError(f"A fleet can hold at most {R.MAX_FLEET_SHIPS} ships.")
        for at in ("bb", "ca", "dd", "tt", "tt_loaded", "et", "sc"):
            setattr(b, at, getattr(b, at) + getattr(a, at))
        b.max_speed = b.slowest()
        b.speed = min(b.speed, b.max_speed) if b.mission else 0
        if not b.combat():
            b.roe = 0
        self.g.delete_fleet(a)
        self.save()
        return self._fleet_view(b)

    def transfer_ships(self, source: int, host: int, ships: dict) -> dict:
        a = self.fleet(source)
        b = self.fleet(host)
        if a is b:
            raise EngineError("Choose two different fleets.")
        if (a.x, a.y) != (b.x, b.y):
            raise EngineError("The fleets must be in the same sector.")
        take = self._parse_take(ships, a)
        moving = sum(take.values())
        if b.total_ships() + moving > R.MAX_FLEET_SHIPS:
            raise EngineError(f"A fleet can hold at most {R.MAX_FLEET_SHIPS} ships.")
        for at, n in take.items():
            setattr(a, at, getattr(a, at) - n)
            setattr(b, at, getattr(b, at) + n)
        result = []
        for x in (a, b):
            if x.total_ships():
                x.max_speed = x.slowest()
                x.speed = min(x.speed, x.max_speed)
                if not x.combat():
                    x.roe = 0
                result.append(self._fleet_view(x))
        if not a.total_ships():
            self.g.delete_fleet(a)
        self.save()
        return {"fleets": [self._fleet_view(f) for f in self.g.fleets_of(self.emp) if f.total_ships()]}

    def split_fleet(self, fleet_number: int, ships: dict) -> dict:
        src = self.fleet(fleet_number)
        take = self._parse_take(ships, src)
        if sum(take.values()) >= src.total_ships():
            raise EngineError("A fleet must keep at least one ship.")
        if self.g.live_fleet_count(self.emp) >= MAX_FLEETS:
            raise EngineError("You already have the maximum number of fleets and bases.")
        f = self.g.new_fleet(self.emp, src.x, src.y)
        f.fx, f.fy, f.flag34 = src.fx, src.fy, src.flag34
        for at, n in take.items():
            setattr(src, at, getattr(src, at) - n)
            setattr(f, at, n)
        for x in (src, f):
            x.max_speed = x.slowest()
            x.speed = min(x.speed, x.max_speed)
            if not x.combat():
                x.roe = 0
        f.roe = src.roe if f.combat() else 0
        f.mission, f.tx, f.ty = R.NONE, f.x, f.y
        self.save()
        return {"fleet": self._fleet_view(f), "source": self._fleet_view(src)}

    def set_speed(self, fleet_number: int, speed: int) -> dict:
        f = self.fleet(fleet_number)
        try:
            speed = int(speed)
        except (TypeError, ValueError) as exc:
            raise EngineError("Speed must be a whole number.") from exc
        if f.mission == R.NONE:
            f.speed = 0
            self.save()
            return self._fleet_view(f)
        if speed < 1 or speed > f.max_speed:
            raise EngineError(f"Speed must be between 1 and {f.max_speed}.")
        f.speed = speed
        self.save()
        return self._fleet_view(f)

    def set_enemy(self, empire: int, enemy: bool = True) -> dict:
        try:
            empire = int(empire)
        except (TypeError, ValueError) as exc:
            raise EngineError("Which empire?") from exc
        if empire == self.emp:
            raise EngineError("You cannot declare war on yourself.")
        if not 1 <= empire <= len(self.g.players):
            raise EngineError("That empire does not exist.")
        self.me().set_enemy(empire, bool(enemy))
        self.save()
        return self.diplomacy()

    def _wrap_mail(self, text: str) -> list[str]:
        raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
        lines: list[str] = []
        for para in raw.split("\n"):
            para = para.strip()
            if not para:
                continue
            wrapped = textwrap.wrap(para, width=70) or [para[:70]]
            lines.extend(wrapped)
        if not lines:
            raise EngineError("Write a message first.")
        if len(lines) > 50:
            lines = lines[:50]
        return [ln[:72] for ln in lines]

    def send_message(self, to, text: str) -> dict:
        try:
            to = int(to)
        except (TypeError, ValueError) as exc:
            raise EngineError("Choose an empire to write to.") from exc
        if to == self.emp:
            raise EngineError("You cannot send a message to yourself.")
        if not 1 <= to <= len(self.g.players):
            raise EngineError("That empire does not exist.")
        lines = self._wrap_mail(text)
        self.g.add_message(self.emp, to, lines)
        sent = self.meta.setdefault("mail_sent", [])
        sent.append({
            "to": to,
            "to_name": self.g.player(to).name,
            "year": self.g.year,
            "lines": lines,
        })
        self.meta["mail_sent"] = sent[-40:]
        self.save()
        return {"ok": True, "to": to, "lines": lines, "diplomacy": self.diplomacy()}

    def mail_inbox(self) -> list[dict]:
        read = {int(i) for i in (self.meta.get("mail_read") or [])}
        out = []
        for group in self.g.messages_for(self.emp):
            if not group:
                continue
            head = group[0]
            try:
                idx = self.g.messages.index(head) + 1
            except ValueError:
                idx = 0
            sender = int(head.sender)
            out.append({
                "id": idx,
                "year": int(head.year),
                "sender": sender,
                "sender_name": (
                    self.g.player(sender).name
                    if 1 <= sender <= len(self.g.players) else "Unknown"
                ),
                "lines": [m.text for m in group],
                "unread": idx not in read,
            })
        return out

    def mark_mail_read(self, ids=None) -> dict:
        inbox = self.mail_inbox()
        if ids is None:
            mark = [m["id"] for m in inbox]
        else:
            if not isinstance(ids, (list, tuple)):
                ids = [ids]
            mark = [int(i) for i in ids]
        have = set(self.meta.get("mail_read") or [])
        have.update(mark)
        self.meta["mail_read"] = sorted(int(i) for i in have)
        self._write_meta()
        return self.diplomacy()

    def diplomacy(self) -> dict:
        standings = []
        for e, pl in enumerate(self.g.players, 1):
            alive = bool(pl.planets or self.g.fleets_of(e))
            if e == self.emp:
                status = "Alive"
                relation = "you"
            else:
                status = "Alive" if alive else "Defeated"
                relation = "enemy" if self.me().enemy(e) else "neutral"
            prev_planets, prev_prod = self._prev_empire_stats(e)
            standings.append({
                "id": e,
                "year": self.g.year,
                "name": pl.name,
                "planets": int(pl.planets),
                "planets_prev": prev_planets,
                "production": int(round(pl.total_prod)),
                "production_prev": prev_prod,
                "status": status,
                "relation": relation,
                "yours": e == self.emp,
                "rogue": pl.active == dropin.ROGUE,
                "active": bool(pl.active),
                "emblem": emblem_key(e, yours=(e == self.emp), name=pl.name),
                "capital": self._known_capital_name(e),
            })
        inbox = self.mail_inbox()
        unread = sum(1 for m in inbox if m["unread"])
        return {
            "year": self.g.year,
            "standings": standings,
            "messages": inbox,
            "sent": list(self.meta.get("mail_sent") or []),
            "unread": unread,
        }

    def _visible_battles(self, battles: list) -> list:
        out = []
        for ev in battles or []:
            sides = (ev.get("attacker") or {}, ev.get("defender") or {})
            if any(int(s.get("empire_id") or 0) == int(self.emp) for s in sides):
                out.append(ev)
        return out

    def battles(self) -> list[dict]:
        from .replay import load_battles
        return self._visible_battles(load_battles(self.game_path))

    def battle(self, battle_id: str) -> dict:
        from .replay import get_battle
        ev = get_battle(self.game_path, str(battle_id))
        if ev is None or not self._visible_battles([ev]):
            raise EngineError("Battle replay not found.", 404)
        return ev

    def turn_info(self) -> dict:
        info = {
            "kind": self.meta.get("kind") or "solo",
            "mode": self.meta.get("mode") or "instant",
            "status": "playing",
            "seat": self.emp,
            "game_id": self.game_id,
            "host": self.emp == 1 and (self.meta.get("kind") or "solo") == "solo",
            "ready": {"have": 0, "need": 0},
            "next_turn_at": None,
            "due": False,
            "game_name": self.meta.get("game_name") or self.meta.get("empire_name"),
        }
        if self.game_id and self.game_id != "solo":
            try:
                from . import lobby as lobby_mod
                lb = lobby_mod.load_lobby(self.data_root, self.game_id)
                pub = lobby_mod.public_lobby(lb, viewer_seat=self.emp)
                info.update({
                    "kind": pub["kind"],
                    "mode": pub["mode"],
                    "status": pub["status"],
                    "ready": pub["ready"],
                    "next_turn_at": pub.get("next_turn_at"),
                    "due": pub.get("due"),
                    "host": pub["host_seat"] == self.emp,
                    "game_name": pub.get("name"),
                })
            except EngineError:
                pass
        return info


    def _prev_empire_stats(self, emp: int) -> tuple[int, int]:
        """Previous-year planet count and production from SETUP.DAT (EC1 rankings)."""
        raw = self.g.setup.raw
        idx = emp - 1
        planets = raw[63 + idx]
        prod = int.from_bytes(raw[13 + 2 * idx:15 + 2 * idx], "little")
        if prod == 0xF000 or planets == 0xA0:
            return 0, 0
        return int(planets), int(prod)

    def _home_xy(self):
        pl = self.me()
        if pl.home and 1 <= pl.home <= len(self.g.planets):
            hp = self.g.planets[pl.home - 1]
            return hp.x, hp.y
        return 1, 1

    def _planet_relation(self, it, p) -> str:
        if it.owner == 0xFF:
            return "unexplored"
        if p.owner == self.emp or it.owner == self.emp:
            return "yours"
        if it.owner == 0:
            return "unowned"
        if self.me().enemy(it.owner):
            return "enemy"
        return "neutral"

    def _planet_entry(self, p, pno: int) -> dict:
        g, pl = self.g, self.me()
        it = g.intel_for(self.emp, pno)
        known = it.owner != 0xFF
        hx, hy = self._home_xy()
        entry = {
            "x": p.x,
            "y": p.y,
            "id": pno,
            "explored": known,
            "visible": True,
            "relation": self._planet_relation(it, p),
            "seen_year": None if not known else (int(it.year) or None),
            "range_from_home": round(R.distance(p.x, p.y, hx, hy), 3),
        }
        if not known:
            entry.update({
                "name": "Unexplored System",
                "owner": None,
                "owner_name": None,
                "potential": None,
                "production": None,
                "yours": False,
            })
            return entry
        owner = 0 if it.owner == 0 else int(it.owner)
        entry.update({
            "name": it.name if it.name and it.name not in ("UNKNOWN",) else (
                p.name if p.owner == self.emp else ("Unowned" if owner == 0 else "Unknown")
            ),
            "owner": owner or 0,
            "owner_name": (
                g.player(owner).name if owner and 1 <= owner <= len(g.players) else
                ("Unowned" if owner == 0 else "Unknown")
            ),
            "potential": None if it.potential == 0xFF else int(it.potential),
            "production": None if it.raw[32] != 0xFF and it.production == 0 and p.owner != self.emp else (
                int(round(p.production)) if p.owner == self.emp else (it.production if it.raw[32] == 0xFF or p.owner == self.emp else it.production)
            ),
            "yours": p.owner == self.emp,
        })
        # Scouted worlds only reveal armies/batteries when intel has a detailed report,
        # matching EC1's "Info about a Planet" / Total Planet Database rules.
        if p.owner != self.emp and it.raw[29] != 0xFF and it.year3:
            entry["armies"] = int(it.armies)
            entry["batteries"] = int(it.batteries)
            if entry.get("production") is None:
                entry["production"] = int(it.production)
        if p.owner == self.emp:
            cap, spent = self.spend_info(p)
            queue = {unit_key(u): p.queued(u) for u in BUILD_UNITS}
            dock = {unit_key(u): p.stardock(u) for u in (DD, CA, BB, SC, TT, ET, SB)}
            entry.update({
                "name": p.name,
                "production": round(p.production, 3),
                "stored": round(p.stored, 3),
                "potential": p.potential,
                "armies": p.armies,
                "batteries": p.batteries,
                "tax": pl.tax,
                "has_base": bool(g.base_at(p.x, p.y, self.emp)),
                "is_home": pno == pl.home,
                "is_capital": pno == pl.capital,
                "spend_cap": int(cap),
                "spent": int(spent),
                "left": int(cap - spent),
                "queue": queue,
                "stardock": dock,
                "queue_count": sum(queue.values()),
                "stardock_count": sum(dock.values()),
                "stardock_summary": ship_summary({u: p.stardock(u) for u in SHIP_REPORT_ORDER}) or (
                    f"{p.stardock(SB)} SB" if p.stardock(SB) else ""
                ),
                "queue_summary": " · ".join(
                    f"{n} {UNIT_SHORT[u]}" for u in BUILD_UNITS if (n := p.queued(u))
                ),
                "efficiency": round(100 * p.production / max(1, p.potential), 1),
            })
        return entry

    def _planet_entries(self) -> list[dict]:
        return [self._planet_entry(p, pno) for pno, p in enumerate(self.g.planets, 1)]

    def _empire_summary(self) -> dict:
        g, pl = self.g, self.me()
        own = g.owned(self.emp)
        active = {unit_key(u): 0 for u in (DD, CA, BB, SC, TT, ET, SB)}
        dock = dict(active)
        for f in g.fleets_of(self.emp):
            for u, n in f.ships().items():
                active[unit_key(u)] += n
        active[unit_key(SB)] = len(g.bases_of(self.emp))
        for p in own:
            for u in (DD, CA, BB, SC, TT, ET, SB):
                dock[unit_key(u)] += p.stardock(u)
        cur = sum(p.production for p in own)
        pot = sum(p.potential for p in own)
        pts = sum(p.stored for p in own)
        active_players = [o for o in g.players if o.active]
        rank_p = 1 + sum(1 for o in active_players if o.planets > pl.planets)
        rank_c = 1 + sum(1 for o in active_players if o.total_prod > pl.total_prod)
        return {
            "id": self.emp,
            "name": pl.name,
            "tax": pl.tax,
            "home": pl.home,
            "capital": pl.capital,
            "planets": len(own),
            "fleets": len(g.fleets_of(self.emp)),
            "bases": len(g.bases_of(self.emp)),
            "production": round(cur, 3),
            "potential": int(pot),
            "stored": round(pts, 3),
            "efficiency": round(100 * cur / max(1, pot), 1),
            "rank_planets": rank_p,
            "rank_planets_label": state.ordinal(rank_p),
            "rank_production": rank_c,
            "rank_production_label": state.ordinal(rank_c),
            "max_fleets": MAX_FLEETS,
            "fleet_base_count": g.live_fleet_count(self.emp),
            "ships_active": active,
            "ships_dock": dock,
            "armies": sum(p.armies for p in own),
            "batteries": sum(p.batteries for p in own),
            "autopilot": bool(pl.autopilot),
            "difficulty": self.meta.get("difficulty") or ec_config.difficulty(str(self.game_path)),
            "classic": self.classic_rules(),
            "planet_names": ec_config.planet_names(str(self.game_path)),
            "seed": self.meta.get("seed"),
            "size": g.size,
            "players": g.nplayers,
        }

    def _known_capital_name(self, e: int) -> str | None:
        """The name of empire e's capital, if the player knows it: their own,
        or one their database shows as that empire's world."""
        pl = self.g.player(e)
        pno = int(pl.capital)
        if not 1 <= pno <= len(self.g.planets):
            return None
        if e == self.emp:
            return self.g.planets[pno - 1].name.strip() or None
        it = self.g.intel_for(self.emp, pno)
        name = (it.name or "").strip()
        if it.owner != e or not name or name in ("UNKNOWN", "Not Named Yet"):
            return None
        return name

    def _ranking_rows(self) -> list[dict]:
        rows = []
        active = [o for o in self.g.players if o.active]
        for e, other in enumerate(self.g.players, 1):
            prev_planets, prev_prod = self._prev_empire_stats(e)
            rank_p = 1 + sum(1 for o in active if o.planets > other.planets)
            rank_c = 1 + sum(1 for o in active if o.total_prod > other.total_prod)
            alive = bool(other.planets or self.g.fleets_of(e))
            if e == self.emp:
                status = "Alive"
                relation = "you"
            else:
                status = "Alive" if alive else "Defeated"
                relation = "enemy" if self.me().enemy(e) else "neutral"
            rows.append({
                "id": e,
                "name": other.name,
                "yours": e == self.emp,
                "rogue": other.active == dropin.ROGUE,
                "active": bool(other.active),
                "planets": int(other.planets),
                "planets_prev": prev_planets,
                "production": int(round(other.total_prod)),
                "production_prev": prev_prod,
                "rank_planets": rank_p,
                "rank_production": rank_c,
                "status": status,
                "relation": relation,
                "emblem": emblem_key(e, yours=(e == self.emp), name=other.name),
                "capital": self._known_capital_name(e),
            })
        return rows

    def command_reports(self) -> dict:
        """Structured EC1-matching reports for the Command Reports drawer.

        Only the player's own fleets, worlds and starbases are listed in the
        command sections. The planet database uses the same fog-of-war intel
        as EC1. Hidden AI strategies are never included.
        """
        planets = self._planet_entries()
        fleets = [self._fleet_view(f) for f in self.g.fleets_of(self.emp)]
        bases = [self._base_view(b) for b in self.g.bases_of(self.emp)]
        worlds = [p for p in planets if p.get("yours")]
        summary = self._empire_summary()
        rankings = self._ranking_rows()
        return {
            "year": self.g.year,
            "size": self.g.size,
            "players": self.g.nplayers,
            "classic": self.classic_rules(),
            "planet_names": ec_config.planet_names(str(self.game_path)),
            "empire": summary,
            "fleets": fleets,
            "worlds": worlds,
            "starbases": bases,
            "database": planets,
            "rankings": rankings,
            "counts": {
                "fleets": len(fleets),
                "worlds": len(worlds),
                "starbases": len(bases),
                "known": sum(1 for p in planets if p.get("explored")),
                "empires": len(rankings),
            },
            "catalog": [
                {"id": "empire_summary", "tab": "empire", "name": "General Info / Empire Summary",
                 "ec1": "Main Menu D / General S,P — Detailed Empire Report, Status, Profile"},
                {"id": "brief_empire", "tab": "worlds", "name": "Brief Empire Report",
                 "ec1": "Main Menu B — Brief Planet List + Brief Fleet List"},
                {"id": "brief_worlds", "tab": "worlds", "name": "Brief Planet Report",
                 "ec1": "Planet Menu P — name, location, current/max production, points, armies, batteries"},
                {"id": "detailed_worlds", "tab": "worlds", "name": "Detailed Planet Report",
                 "ec1": "Planet Menu D — production, stored, stardock, build queue"},
                {"id": "build_stardock", "tab": "worlds", "name": "Planet Build / Commission / Stardock Report",
                 "ec1": "Build Menu L + Planet Detail stardock and queue"},
                {"id": "brief_fleets", "tab": "fleets", "name": "Brief Fleet Report",
                 "ec1": "Fleet Menu B — fleet #, location, destination, mission, speed, ROE, ships"},
                {"id": "detailed_fleets", "tab": "fleets", "name": "Detailed / Full Fleet Report",
                 "ec1": "Fleet Menu F,R — full composition, ETA, armies aboard"},
                {"id": "fleet_location", "tab": "fleets", "name": "Fleet Location / ETA Report",
                 "ec1": "Fleet Menu E + location columns — idle vs in-transit with ETA"},
                {"id": "starbases", "tab": "starbases", "name": "Starbase Report",
                 "ec1": "Starbase Menu S,R — number, location, destination, orders"},
                {"id": "planet_database", "tab": "database", "name": "Total Planet Database",
                 "ec1": "Main Menu T — all known/scouted worlds, filters and sorts"},
                {"id": "rankings", "tab": "rankings", "name": "Rankings / Other Empires",
                 "ec1": "General Menu O — ID, planets, production, previous year, status"},
                {"id": "diplomacy", "tab": "rankings", "name": "Enemy / Diplomacy Status",
                 "ec1": "General Menu E — also the Diplomacy & Intel drawer"},
                {"id": "turn_results", "tab": "empire", "name": "Turn Results / Messages",
                 "ec1": "General Menu R — also the Turn Report and Diplomacy drawers"},
            ],
        }

    def view(self) -> dict:
        g = self.g
        pl = self.me()
        planets = self._planet_entries()
        fleets = [self._fleet_view(f) for f in g.fleets_of(self.emp)]
        bases = [self._base_view(b) for b in g.bases_of(self.emp)]
        diplo = self.diplomacy()
        from .replay import attach_battle_ids, load_battles
        stored_battles = self._visible_battles(load_battles(self.game_path))

        empires = []
        for row in self._ranking_rows():
            empires.append({
                "id": row["id"],
                "name": row["name"],
                "yours": row["yours"],
                "rogue": row["rogue"],
                "active": row["active"],
                "planets": row["planets"],
                "planets_prev": row["planets_prev"],
                "production": row["production"],
                "production_prev": row["production_prev"],
                "rank_planets": row["rank_planets"],
                "rank_production": row["rank_production"],
                "status": (
                    "you" if row["yours"] else
                    ("rogue" if row["rogue"] else
                     ("alive" if row["active"] else "idle"))
                ),
                "relation": ("you" if row["yours"] else row["relation"]),
                "emblem": row["emblem"],
            })

        reports = attach_battle_ids(self.reports(), stored_battles)
        turn = self.turn_info()
        empire = self._empire_summary()
        return {
            "product": "Esterian Conquest 2",
            "phase": 3,
            "year": g.year,
            "size": g.size,
            "players": g.nplayers,
            "classic": self.classic_rules(),
            "planet_names": ec_config.planet_names(str(self.game_path)),
            "empire": empire,
            "empires": empires,
            "planets": planets,
            "fleets": fleets,
            "bases": bases,
            "reports": reports,
            "unnamed_worlds": self.unnamed_worlds(),
            "diplomacy": diplo,
            "battles": stored_battles[-20:],
            "mail_unread": diplo["unread"],
            "catalog": catalog(),
            "game_id": self.game_id,
            "turn": turn,
        }



def catalog() -> dict:
    missions = [
        {
            "id": mid,
            "name": name,
            "key": name.split(" (")[0].split(" a ")[0].lower().replace(" ", "_"),
            "needs_target": mid in MISSION_NEEDS_TARGET,
            "needs_world": mid in MISSION_NEEDS_WORLD,
        }
        for mid, name in R.MISSION_NAMES.items()
    ]
    units = []
    for u in BUILD_UNITS:
        units.append({
            "id": u,
            "key": unit_key(u),
            "name": UNIT_NAMES[u],
            "plural": UNIT_PLURALS[u],
            "cost": UNIT_COST[u],
            "speed": SHIP_SPEED.get(u),
            "is_ship": u in SHIP_UNITS,
        })
    classic = [
        {"players": n, "size": GRID[n], "label": f"{n} empires · {GRID[n]}×{GRID[n]} galaxy"}
        for n in sorted(GRID)
    ]
    return {
        "units": units,
        "missions": missions,
        "roe": [{"value": i, "label": ROE_LABELS[i]} for i in range(11)],
        "roe_help": list(ROE_SCALE),
        "empire_counts": [{"players": n, "label": f"{n} empires"} for n in EMPIRE_COUNTS],
        "galaxy_sizes": [{"size": n, "label": GALAXY_SIZE_LABELS[n]} for n in GALAXY_SIZES],
        "classic_pairings": classic,
        "difficulties": list(DIFFICULTIES),
        "classic_rules": list(CLASSIC_RULES),
        "roe_note": (
            "A fleet in a system you own always defends, regardless of its ROE. "
            "Mixed warship fleets get +10% strength per extra type."
        ),
    }


def status_payload(data_root: str | Path | None = None, local_mode: bool = False) -> dict:
    root = paths.data_dir(data_root)
    if not GameSession.exists(root):
        return {"exists": False, "catalog": catalog(), "local_mode": bool(local_mode)}
    meta = {}
    sp = paths.session_path(paths.solo_path(root))
    if sp.is_file():
        meta = json.loads(sp.read_text(encoding="utf-8"))
    return {
        "exists": True,
        "year": meta.get("year"),
        "empire_name": meta.get("empire_name"),
        "empire_id": meta.get("empire_id", PLAYER_EMPIRE),
        "players": meta.get("players"),
        "size": meta.get("size"),
        "seed": meta.get("seed"),
        "difficulty": meta.get("difficulty"),
        "classic": meta.get("classic"),
        "game_id": meta.get("game_id") or "solo",
        "kind": meta.get("kind") or "solo",
        "catalog": catalog(),
        "local_mode": bool(local_mode),
    }
