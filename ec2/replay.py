# EC2 - public domain (Unlicense). See LICENSE.
"""Structured battle replay capture.

Subclasses ``estcon.maint.Turn`` so End Turn can record fleet battles,
starbase fights, bombardment and invasions without editing the EC1 engine.
Round-by-round ``fight`` / ``base_fight`` loops are faithful copies of the
official algorithms (same RNG draws, constants, and ROE checks) with
snapshots taken at each volley.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from estcon import maint
from estcon import rules as R
from estcon.formats import BB, CA, DD, ET, SB, SC, TT


def unit_key(u: int) -> str:
    return {
        DD: "destroyer", CA: "cruiser", BB: "battleship", SC: "scout",
        TT: "transport", ET: "etac", SB: "starbase",
    }.get(u, f"unit{u}")

PLAYER_EMPIRE = 1
MAX_STORED_BATTLES = 80

# Official unit ids used as keys in Fleet.ships() / fight() dicts.
_ALL_SHIP_UNITS = (DD, CA, BB, SC, TT, ET)


def roster(ships: dict | None, loaded: int = 0) -> dict:
    """Human-readable ship counts, including empty keys omitted."""
    out = {}
    if not ships:
        return out
    for u in _ALL_SHIP_UNITS:
        n = int(ships.get(u, 0) or 0)
        if n:
            out[unit_key(u)] = n
    if loaded:
        out["armies"] = int(loaded)
    return out


def roster_diff(before: dict, after: dict) -> dict:
    """Ships lost (before - after) in roster-key form."""
    keys = set(before) | set(after)
    lost = {}
    for k in keys:
        if k == "armies":
            continue
        n = int(before.get(k, 0) or 0) - int(after.get(k, 0) or 0)
        if n > 0:
            lost[k] = n
    return lost


def ships_from_fleet(f) -> dict:
    return dict(f.ships()) if f is not None and getattr(f, "total_ships", lambda: 0)() else dict(getattr(f, "ships", lambda: {})())


def mixed_info(ships: dict) -> dict:
    kinds = [unit_key(u) for u in (DD, CA, BB) if ships.get(u, 0) > 0]
    extra = max(0, len(kinds) - 1)
    bonus = 0.1 * extra
    return {
        "mixed_types": kinds,
        "mixed_bonus": bonus,
        "mixed_bonus_label": f"+{int(bonus * 100)}%" if bonus else "",
        "strength": float(R.fleet_strength(ships or {})),
    }


def _empire_name(g, emp: int) -> str:
    if not emp or emp < 1 or emp > len(g.players):
        return "Unknown"
    return g.player(emp).name


FACTION_EMBLEMS = ("rogue", "stellar-concord", "iron-syndicate", "enemy")


def _emblem(emp: int) -> str:
    if emp == PLAYER_EMPIRE:
        return "player"
    if not emp:
        return "enemy"
    return FACTION_EMBLEMS[(int(emp) - 2) % len(FACTION_EMBLEMS)]


def _side(g, emp: int, *, fleet=None, base=None, ships=None, roe=None, loaded=0) -> dict:
    ships = dict(ships or (fleet.ships() if fleet is not None else {}))
    info = mixed_info(ships)
    return {
        "empire_id": int(emp or 0),
        "empire_name": _empire_name(g, emp) if emp else "Unknown",
        "emblem": _emblem(emp) if emp else "enemy",
        "fleet": int(fleet.number) if fleet is not None else None,
        "starbase": int(base.number) if base is not None else None,
        "roe": int(roe) if roe is not None else (int(fleet.roe) if fleet is not None else None),
        "ships": roster(ships, loaded),
        "ships_after": None,
        "tt_loaded": int(loaded),
        "strength": info["strength"],
        "mixed_types": info["mixed_types"],
        "mixed_bonus": info["mixed_bonus"],
        "mixed_bonus_label": info["mixed_bonus_label"],
    }


def _outcome_for_player(kind: str, attacker_id: int, defender_id: int,
                        attacker_left: dict, defender_left: dict,
                        fled: dict, planet_captured: bool, bombard: bool,
                        invade_failed: bool) -> tuple[str, str]:
    """Return (code, label) from the human player's point of view when they fought."""
    if planet_captured:
        if attacker_id == PLAYER_EMPIRE:
            return "planet_captured", "Planet Captured"
        return "defeat", "Defeat"
    if bombard:
        return "bombardment", "Bombardment"
    if invade_failed:
        if attacker_id == PLAYER_EMPIRE:
            return "invasion_failed", "Invasion Failed"
        return "victory", "Victory"

    a_ships = sum(v for k, v in (attacker_left or {}).items() if k != "armies")
    d_ships = sum(v for k, v in (defender_left or {}).items() if k != "armies")
    if fled.get("attacker") and a_ships:
        loser = "attacker"
        code, label = "retreat", "Retreat"
    elif fled.get("defender") and d_ships:
        loser = "defender"
        code, label = "retreat", "Retreat"
    elif a_ships and not d_ships:
        loser = "defender"
        code, label = "victory", "Victory"
    elif d_ships and not a_ships:
        loser = "attacker"
        code, label = "victory", "Victory"
    elif not a_ships and not d_ships:
        code, label = "draw", "Mutual Destruction"
        loser = None
    else:
        code, label = "draw", "Stalemate"
        loser = None

    # Flip victory/defeat (and retreat labeling) to the human side when involved.
    if PLAYER_EMPIRE in (attacker_id, defender_id):
        human_is_attacker = attacker_id == PLAYER_EMPIRE
        if code == "victory":
            if (loser == "defender" and human_is_attacker) or (loser == "attacker" and not human_is_attacker):
                return "victory", "Victory"
            return "defeat", "Defeat"
        if code == "retreat":
            fled_human = (human_is_attacker and fled.get("attacker")) or (
                (not human_is_attacker) and fled.get("defender")
            )
            if fled_human:
                return "retreat", "Retreat"
            # The other side fled: that's a victory for the human.
            return "victory", "Victory"
    return code, label


class RecordingTurn(maint.Turn):
    """Turn processor that also records structured battle replays."""

    last_instance: "RecordingTurn | None" = None

    def __init__(self, g, rng):
        super().__init__(g, rng)
        self.replays: list[dict] = []
        self._fight_rounds: list[dict] | None = None
        self._fight_result: tuple[bool, bool] | None = None
        self._base_rounds: list[dict] | None = None
        RecordingTurn.last_instance = self

    # ------------------------------------------------------------------ hooks
    def battle(self, a, b):
        sa0, sb0 = dict(a.ships()), dict(b.ships())
        loaded_a, loaded_b = int(a.tt_loaded), int(b.tt_loaded)
        roe_a, roe_b = int(a.roe), int(b.roe)
        owners = (int(a.owner), int(b.owner))
        numbers = (int(a.number), int(b.number))
        sector = {"x": int(a.x), "y": int(a.y)}
        defending_owned = bool(self.own_system(b) or self.own_system(a))
        self._fight_rounds = None
        self._fight_result = None
        super().battle(a, b)
        if self._fight_result is None and not self._fight_rounds:
            # Peace, ROE-avoid, or no close: not a watchable battle.
            return
        # Post-state: fleets may have been deleted.
        def leftover(owner, number, initial):
            live = self.g.fleet_by_number(owner, number)
            if live is not None and live.total_ships():
                return dict(live.ships()), int(live.tt_loaded)
            return {u: 0 for u in initial}, 0

        sa1, la1 = leftover(owners[0], numbers[0], sa0)
        sb1, lb1 = leftover(owners[1], numbers[1], sb0)
        fled_a, fled_b = self._fight_result or (False, False)
        attacker = _side(self.g, owners[0], ships=sa0, roe=roe_a, loaded=loaded_a)
        attacker["fleet"] = numbers[0]
        attacker["ships_after"] = roster(sa1, la1)
        defender = _side(self.g, owners[1], ships=sb0, roe=roe_b, loaded=loaded_b)
        defender["fleet"] = numbers[1]
        defender["ships_after"] = roster(sb1, lb1)
        fled = {"attacker": bool(fled_a), "defender": bool(fled_b)}
        code, label = _outcome_for_player(
            "battle", owners[0], owners[1],
            attacker["ships_after"], defender["ships_after"],
            fled, False, False, False,
        )
        self.replays.append({
            "kind": "battle",
            "year": int(self.g.year),
            "sector": sector,
            "defending_owned_system": defending_owned,
            "attacker": attacker,
            "defender": defender,
            "planet": self._planet_snapshot(sector["x"], sector["y"]),
            "rounds": list(self._fight_rounds or []),
            "fled": fled,
            "outcome": code,
            "outcome_label": label,
        })

    def fight(self, a, b, sa: dict, sb: dict):
        """Official volley loop (maint.Turn.fight) with per-round snapshots.

        RNG consumption, HIT, COMBAT_HULL, and will_engage checks are identical
        to the EC1 implementation so a given seed produces the same losses.
        """
        fa, fb = R.fleet_strength(sa), R.fleet_strength(sb)
        if fa == 0 or fb == 0:
            side = sa if fa == 0 else sb
            before = roster(side)
            for _ in range(self.rng.choice((0, 1, 1, 2))):
                pool = [u for u, n in side.items() for _ in range(n)]
                if len(pool) > 1:
                    side[self.rng.choice(pool)] -= 1
            self._fight_rounds = [{
                "n": 1,
                "kind": "scatter",
                "attacker_hits": 0,
                "defender_hits": 0,
                "attacker_ships": roster(sa),
                "defender_ships": roster(sb),
                "losses_attacker": roster_diff(roster(sa if fa else {**sa, **{}}), roster(sa)) if False else (
                    roster_diff(before, roster(sa)) if fa == 0 else {}
                ),
                "losses_defender": roster_diff(before, roster(sb)) if fb == 0 else {},
            }]
            # Fix scatter losses cleanly:
            if fa == 0:
                self._fight_rounds[0]["losses_attacker"] = roster_diff(before, roster(sa))
                self._fight_rounds[0]["losses_defender"] = {}
            else:
                self._fight_rounds[0]["losses_attacker"] = {}
                self._fight_rounds[0]["losses_defender"] = roster_diff(before, roster(sb))
            self._fight_result = (False, False)
            return False, False

        rounds: list[dict] = []
        n = 0
        while R.fleet_strength(sa) and R.fleet_strength(sb):
            n += 1
            before_a, before_b = roster(sa), roster(sb)
            ha = sum(1 for _ in range(int(R.fleet_strength(sa))) if self.rng.random() < self.HIT)
            hb = sum(1 for _ in range(int(R.fleet_strength(sb))) if self.rng.random() < self.HIT)
            for side, hits in ((sb, ha), (sa, hb)):
                ships = [[u, 0] for u, n_ships in side.items() for _ in range(n_ships)]
                for _ in range(hits):
                    self.rng.choice(ships)[1] += 1
                alive: dict = {}
                for u, d in ships:
                    if d < self.COMBAT_HULL.get(u, 1):
                        alive[u] = alive.get(u, 0) + 1
                for u in side:
                    side[u] = alive.get(u, 0)
            after_a, after_b = roster(sa), roster(sb)
            rounds.append({
                "n": n,
                "kind": "volley",
                "attacker_hits": int(ha),
                "defender_hits": int(hb),
                "attacker_ships": after_a,
                "defender_ships": after_b,
                "losses_attacker": roster_diff(before_a, after_a),
                "losses_defender": roster_diff(before_b, after_b),
            })
            if not sum(sa.values()) or not sum(sb.values()):
                break
            fa, fb = R.fleet_strength(sa), R.fleet_strength(sb)
            if not R.will_engage(a.roe, fa, fb, fb == 0):
                self._fight_rounds = rounds
                self._fight_result = (True, False)
                return True, False
            if not R.will_engage(max(b.roe, 1), fb, fa, fa == 0):
                self._fight_rounds = rounds
                self._fight_result = (False, True)
                return False, True
        self._fight_rounds = rounds
        self._fight_result = (False, False)
        return False, False

    def base_fight(self, ships: dict) -> int:
        """Official starbase volley loop with per-round snapshots."""
        hull = self.pick("base_hull", lambda: self.BASE_HULL)
        hull0 = hull
        rounds = 0
        recorded: list[dict] = []
        while hull > 0 and sum(ships.values()) and rounds < 20:
            rounds += 1
            before = roster(ships)
            hits_on_base = sum(1 for _ in range(int(R.fleet_strength(ships)))
                               if self.rng.random() < self.HIT)
            hits = sum(1 for _ in range(int(R.ATTACK[SB])) if self.rng.random() < self.HIT)
            pool = [[u, 0] for u, n in ships.items() for _ in range(n)]
            for _ in range(hits):
                if pool:
                    self.rng.choice(pool)[1] += 1
            alive: dict = {}
            for u, d in pool:
                if d < self.COMBAT_HULL.get(u, 1):
                    alive[u] = alive.get(u, 0) + 1
            for u in ships:
                ships[u] = alive.get(u, 0)
            hull -= hits_on_base
            recorded.append({
                "n": rounds,
                "kind": "volley",
                "attacker_hits": int(hits_on_base),
                "defender_hits": int(hits),
                "attacker_ships": roster(ships),
                "defender_ships": {"starbase": 1 if hull > 0 else 0},
                "losses_attacker": roster_diff(before, roster(ships)),
                "losses_defender": {"starbase": 1} if hull <= 0 < hull0 and hull + hits_on_base > 0 else {},
                "base_hull": max(0, hull),
            })
        self._base_rounds = recorded
        return max(0, hull)

    def base_battle(self, f, b):
        ships0 = dict(f.ships())
        loaded0 = int(f.tt_loaded)
        roe = int(f.roe)
        owners = (int(f.owner), int(b.owner))
        numbers = (int(f.number), int(b.number))
        sector = {"x": int(f.x), "y": int(f.y)}
        self._base_rounds = None
        super().base_battle(f, b)
        live = self.g.fleet_by_number(owners[0], numbers[0])
        if live is not None and live.total_ships():
            ships1, loaded1 = dict(live.ships()), int(live.tt_loaded)
        else:
            ships1, loaded1 = {u: 0 for u in ships0}, 0
        base_left = any(bb.owner == owners[1] and bb.number == numbers[1] for bb in self.g.bases)
        attacker = _side(self.g, owners[0], ships=ships0, roe=roe, loaded=loaded0)
        attacker["fleet"] = numbers[0]
        attacker["ships_after"] = roster(ships1, loaded1)
        defender = _side(self.g, owners[1], ships={SB: 1}, roe=None, loaded=0)
        defender["starbase"] = numbers[1]
        defender["ships"] = {"starbase": 1}
        defender["ships_after"] = {"starbase": 1 if base_left else 0}
        defender["strength"] = float(R.ATTACK.get(SB, 0) or 0)
        fled = {"attacker": False, "defender": False}
        planet_ok = False
        if base_left and sum(ships1.values()):
            code, label = ("draw", "Starbase Held") if owners[0] != PLAYER_EMPIRE else ("defeat", "Defeat")
            if owners[1] == PLAYER_EMPIRE:
                code, label = "victory", "Victory"
            elif owners[0] == PLAYER_EMPIRE:
                code, label = "defeat", "Defeat"
        elif not base_left:
            if owners[0] == PLAYER_EMPIRE:
                code, label = "victory", "Victory"
            elif owners[1] == PLAYER_EMPIRE:
                code, label = "defeat", "Defeat"
            else:
                code, label = "victory", "Victory"
        else:
            # Fleet destroyed, base stands.
            if owners[1] == PLAYER_EMPIRE:
                code, label = "victory", "Victory"
            elif owners[0] == PLAYER_EMPIRE:
                code, label = "defeat", "Defeat"
            else:
                code, label = "defeat", "Defeat"
        self.replays.append({
            "kind": "starbase",
            "year": int(self.g.year),
            "sector": sector,
            "defending_owned_system": True,
            "attacker": attacker,
            "defender": defender,
            "planet": self._planet_snapshot(sector["x"], sector["y"]),
            "rounds": list(self._base_rounds or []),
            "fled": fled,
            "outcome": code,
            "outcome_label": label,
        })

    def assault(self, f, p, who, where):
        if p is None:
            return super().assault(f, p, who, where)
        mission = int(f.mission)
        kind = {R.BOMBARD: "bombard", R.INVADE: "invade", R.BLITZ: "blitz"}.get(mission, "assault")
        ships0 = dict(f.ships())
        loaded0 = int(f.tt_loaded)
        roe = int(f.roe)
        owner_f = int(f.owner)
        number = int(f.number)
        owner_p = int(p.owner or 0)
        armies0, bat0 = int(p.armies), int(p.batteries)
        prod0 = float(p.production)
        name = p.name
        sector = {"x": int(p.x), "y": int(p.y)}
        super().assault(f, p, who, where)
        live = self.g.fleet_by_number(owner_f, number)
        if live is not None and live.total_ships():
            ships1, loaded1 = dict(live.ships()), int(live.tt_loaded)
        else:
            ships1, loaded1 = {u: 0 for u in ships0}, 0
        # Planet record is the same object (or reloaded later); read current fields.
        owner_after = int(p.owner or 0)
        armies1, bat1 = int(p.armies), int(p.batteries)
        captured = bool(owner_p and owner_after == owner_f and owner_after != owner_p)
        failed = bool(kind in ("invade", "blitz") and not captured)
        bombard = kind == "bombard"
        attacker = _side(self.g, owner_f, ships=ships0, roe=roe, loaded=loaded0)
        attacker["fleet"] = number
        attacker["ships_after"] = roster(ships1, loaded1)
        defender = _side(self.g, owner_p, ships={}, roe=None, loaded=0)
        defender["ships"] = {"army": armies0, "battery": bat0}
        defender["ships_after"] = {"army": armies1, "battery": bat1}
        defender["tt_loaded"] = 0
        defender["strength"] = 0.0
        planet = {
            "name": name,
            "x": sector["x"],
            "y": sector["y"],
            "armies_before": armies0,
            "armies_after": armies1,
            "batteries_before": bat0,
            "batteries_after": bat1,
            "production_before": prod0,
            "production_after": float(p.production),
            "owner_before": owner_p,
            "owner_after": owner_after,
            "owner_name_before": _empire_name(self.g, owner_p) if owner_p else "Unowned",
            "owner_name_after": _empire_name(self.g, owner_after) if owner_after else "Unowned",
        }
        fled = {"attacker": False, "defender": False}
        code, label = _outcome_for_player(
            kind, owner_f, owner_p,
            attacker["ships_after"], defender["ships_after"],
            fled, captured, bombard, failed,
        )
        # Synthetic "rounds" so the viewer has something to animate.
        rounds = [{
            "n": 1,
            "kind": kind,
            "attacker_hits": 1,
            "defender_hits": 1 if (bat0 or armies0) else 0,
            "attacker_ships": attacker["ships_after"],
            "defender_ships": defender["ships_after"],
            "losses_attacker": roster_diff(roster(ships0, loaded0), attacker["ships_after"]),
            "losses_defender": {
                k: v for k, v in {
                    "army": max(0, armies0 - armies1),
                    "battery": max(0, bat0 - bat1),
                }.items() if v
            },
        }]
        self.replays.append({
            "kind": kind,
            "year": int(self.g.year),
            "sector": sector,
            "defending_owned_system": True,
            "attacker": attacker,
            "defender": defender,
            "planet": planet,
            "rounds": rounds,
            "fled": fled,
            "outcome": code,
            "outcome_label": label,
        })

    def _planet_snapshot(self, x: int, y: int) -> dict | None:
        p = self.g.planet_at(x, y)
        if p is None:
            return None
        return {
            "name": p.name,
            "x": int(p.x),
            "y": int(p.y),
            "armies_before": int(p.armies),
            "armies_after": int(p.armies),
            "batteries_before": int(p.batteries),
            "batteries_after": int(p.batteries),
            "owner_before": int(p.owner or 0),
            "owner_after": int(p.owner or 0),
            "owner_name_before": _empire_name(self.g, p.owner) if p.owner else "Unowned",
            "owner_name_after": _empire_name(self.g, p.owner) if p.owner else "Unowned",
        }


def take_replays() -> list[dict]:
    inst = RecordingTurn.last_instance
    RecordingTurn.last_instance = None
    if inst is None:
        return []
    return list(inst.replays)


def battles_path(data_root) -> Path:
    return Path(data_root) / "battles.json"


def load_battles(data_root) -> list[dict]:
    path = battles_path(data_root)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    return data if isinstance(data, list) else []


def store_replays(data_root, new_replays: list[dict], year: int) -> list[dict]:
    """Assign ids, persist, and return the newly stored records."""
    existing = load_battles(data_root)
    used = {b.get("id") for b in existing}
    seq = 1
    stamped = []
    for ev in new_replays:
        rec = dict(ev)
        rec["year"] = int(rec.get("year") or year)
        while True:
            ident = f"{rec['year']}-{seq}"
            seq += 1
            if ident not in used:
                break
        rec["id"] = ident
        used.add(ident)
        stamped.append(rec)
    all_b = existing + stamped
    if len(all_b) > MAX_STORED_BATTLES:
        all_b = all_b[-MAX_STORED_BATTLES:]
    path = battles_path(data_root)
    path.write_text(json.dumps(all_b, indent=2) + "\n", encoding="utf-8")
    return stamped


def attach_battle_ids(reports: list[dict], battles: list[dict]) -> list[dict]:
    """Stamp matching turn-report entries with a Watch Battle id."""
    if not reports or not battles:
        return reports
    used: set[int] = set()
    combat_words = (
        "battle", "combat", "destroyed", "bombard", "invad", "blitz",
        "starbase", "lost all contact", "casualt", "intercept",
        "attacked", "assault", "troop", "armies destroyed", "we have bombarded",
        "planet captured", "taken the planet", "ground forces",
    )
    for ev in battles:
        sector = ev.get("sector") or {}
        bx, by = int(sector.get("x", -1)), int(sector.get("y", -1))
        year = int(ev.get("year") or 0)
        for i, r in enumerate(reports):
            if i in used or r.get("battle_id"):
                continue
            ry = int(r.get("year") or 0)
            if year and ry and abs(ry - year) > 1:
                continue
            text = " ".join(r.get("lines") or []).lower() + " " + (r.get("title") or "").lower()
            sectors = {(int(s["x"]), int(s["y"])) for s in (r.get("sectors") or []) if "x" in s}
            kind = (r.get("kind_name") or "").lower()
            combatish = kind in ("combat", "bombard", "invasion", "battle") or any(
                w in text for w in combat_words
            )
            sector_ok = (not sectors) or (bx, by) in sectors
            if combatish and sector_ok:
                r["battle_id"] = ev["id"]
                if kind not in ("colony", "scout", "build") and kind != "combat":
                    if ev.get("kind") in ("bombard",):
                        r["kind_name"] = "bombard"
                    elif ev.get("kind") in ("invade", "blitz"):
                        r["kind_name"] = "invasion"
                    else:
                        r["kind_name"] = "combat"
                used.add(i)
                break
    return reports


def get_battle(data_root, battle_id: str) -> dict | None:
    for ev in load_battles(data_root):
        if ev.get("id") == battle_id:
            return ev
    return None
