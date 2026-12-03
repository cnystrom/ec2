# EC2 - public domain (Unlicense). See LICENSE.
"""Shared AI empire names and heraldry used at new-game and lobby start."""
from __future__ import annotations

import random
from typing import Any, Iterable

NAME_LIMIT = 20
PLAYER_EMPIRE = 1

# Twenty sci-fi empire names for computer-controlled seats. All are
# already within NAME_LIMIT so they fit the EC1 PLAYER.DAT name field.
AI_EMPIRE_NAMES = (
    "Esterian Hegemony",
    "Stellar Concord",
    "Iron Syndicate",
    "Valkyrie Directorate",
    "Orion Dominion",
    "Cygnus Collective",
    "Draconis Imperium",
    "Aurelian League",
    "Vega Freeholds",
    "Solari Covenant",
    "Kestrel Armada",
    "Nebula Consortium",
    "Hyperion Ascendancy",
    "Centauri Republic",
    "Obsidian Compact",
    "Altair Sovereign",
    "Polaris Federation",
    "Helios Combine",
    "Taurus Vanguard",
    "Lyra Star Empire",
)

# Andy's Phase 2 AI emblem slots. Named factions keep a stable badge;
# everyone else cycles through the same four keys.
FACTION_EMBLEMS = ("rogue", "stellar-concord", "iron-syndicate", "enemy")
NAMED_EMBLEMS = {
    "esterian hegemony": "enemy",
    "stellar concord": "stellar-concord",
    "iron syndicate": "iron-syndicate",
}


def _ii_variant(base: str) -> str:
    """Append ' II' while keeping the result within NAME_LIMIT."""
    return f"{base[:17].rstrip()} II"


def _canonical_empire_name(name: str | None) -> str:
    """Map a display name (including a ' II' variant) back to its pool base."""
    text = " ".join(str(name or "").split())
    if not text:
        return ""
    lowered = text.lower()
    for base in AI_EMPIRE_NAMES:
        if lowered == base.lower() or lowered == _ii_variant(base).lower():
            return base
    if lowered.endswith(" ii"):
        return text[:-3].rstrip()
    return text


def _taken_set(used_names: Iterable[Any] | None) -> set[str]:
    taken: set[str] = set()
    for raw in used_names or ():
        if raw is None:
            continue
        text = " ".join(str(raw).split())
        if text:
            taken.add(text.lower())
    return taken


def _rng(rng: Any | None = None, seed: int | None = None):
    if rng is not None:
        return rng
    if seed is not None:
        return random.Random(int(seed))
    return random


def pick_ai_empire_names(
    count: int,
    used_names: Iterable[Any] | None = None,
    rng: Any | None = None,
    seed: int | None = None,
) -> list[str]:
    """Return ``count`` unique names from the 20-name pool.

    Names already taken by human players are skipped (case-insensitive).
    ``rng`` should be a ``random.Random(seed)`` when the game has a seed,
    or the ``random`` module otherwise. When more names are needed than
    remain in the pool, a `` II`` suffix is appended, truncating the base
    so every name stays within ``NAME_LIMIT``.
    """
    try:
        need = int(count)
    except (TypeError, ValueError):
        need = 0
    if need <= 0:
        return []

    taken = _taken_set(used_names)
    shuffle_rng = _rng(rng, seed)
    pool = [name for name in AI_EMPIRE_NAMES if name.lower() not in taken]
    shuffle_rng.shuffle(pool)

    out: list[str] = []
    for name in pool:
        if len(out) >= need:
            break
        out.append(name)
        taken.add(name.lower())

    if len(out) < need:
        extras = list(AI_EMPIRE_NAMES)
        shuffle_rng.shuffle(extras)
        for base in extras:
            if len(out) >= need:
                break
            candidate = _ii_variant(base)
            if len(candidate) > NAME_LIMIT:
                candidate = candidate[:NAME_LIMIT].rstrip()
            if candidate.lower() not in taken:
                out.append(candidate)
                taken.add(candidate.lower())

    # Last resort for a count bigger than the 20 + 20 ' II' pool.
    suffix_n = 3
    while len(out) < need and suffix_n <= 20:
        suffix = {3: "III", 4: "IV", 5: "V"}.get(suffix_n, str(suffix_n))
        room = NAME_LIMIT - (len(suffix) + 1)
        for base in AI_EMPIRE_NAMES:
            if len(out) >= need:
                break
            candidate = f"{base[:room].rstrip()} {suffix}"
            if candidate.lower() not in taken:
                out.append(candidate)
                taken.add(candidate.lower())
        suffix_n += 1
    return out[:need]


def assign_ai_empire_names(players, used_names=None, seed: int | None = None, rng=None) -> list[str]:
    """Name every computer-run empire in ``players`` from the shared pool.

    ``players`` is the 1-indexed list used by ``estcon`` (index 0 is empire 1).
    Computer-run seats are those whose ``active`` flag equals 2 (``dropin.ROGUE``).
    """
    # Imported lazily so this module can be unit-tested without loading estcon.
    from estcon import dropin

    seats = [pl for pl in players if getattr(pl, "active", 0) == dropin.ROGUE]
    names = pick_ai_empire_names(len(seats), used_names=used_names, rng=rng, seed=seed)
    for pl, name in zip(seats, names):
        pl.name = name
    return names


def name_computer_worlds(g, seed: int | None = None, rng=None) -> list[tuple[int, str, str]]:
    """Give every world a computer-run empire holds (its homeworld at the
    start of a game) a name that fits the empire, using the EC1 engine's
    planet naming. Call it after the empires have their final names. Does
    nothing, and returns [], with an EC1 engine that has no planet naming."""
    try:
        from estcon import planets
    except ImportError:
        return []
    if rng is None:
        rng = random.Random(int(seed) * 7919 + 23) if seed is not None else random.Random()
    return planets.name_computer_planets(g, rng=rng)


AI_STRATEGY_SWITCH_CHANCE = 0.02


def assign_ai_strategies(game_path, players, seed: int | None = None, rng=None,
                         year: int = 0) -> dict[int, str]:
    """Deal each computer-run empire a hidden AI strategy and save it in the
    game's EC2.CFG (``ai_strategies`` and ``ai_strategy_switch_chance``).

    Seeded games use their own ``random.Random`` stream (separate from the
    name shuffle) so the same seed always deals the same strategies. The
    strategies live only in EC2.CFG; no API response or page reveals them.
    """
    from estcon import ai, config, dropin

    if rng is None:
        rng = random.Random(int(seed) * 7919 + 17) if seed is not None else random.Random()
    seats = [e for e, pl in enumerate(players, 1) if getattr(pl, "active", 0) == dropin.ROGUE]
    if not seats:
        return {}
    dealt = ai.assign_strategies(str(game_path), seats, rng=rng, year=year)
    config.save(str(game_path), ai_strategy_switch_chance=AI_STRATEGY_SWITCH_CHANCE)
    return dealt


def emblem_key(emp: int, yours: bool = False, name: str | None = None) -> str:
    """Stable heraldry slot for an empire.

    The human player's empire (id 1, or ``yours=True``) always uses the
    player badge. ``Esterian Hegemony``, ``Stellar Concord``, and
    ``Iron Syndicate`` (and their `` II`` variants) keep their dedicated
    Andy emblems; other pooled names cycle through the four AI slots.
    """
    if yours or int(emp or 0) == PLAYER_EMPIRE:
        return "player"
    canonical = _canonical_empire_name(name)
    key = canonical.lower()
    if key in NAMED_EMBLEMS:
        return NAMED_EMBLEMS[key]
    for i, pooled in enumerate(AI_EMPIRE_NAMES):
        if pooled.lower() == key:
            return FACTION_EMBLEMS[i % len(FACTION_EMBLEMS)]
    if not emp:
        return "enemy"
    return FACTION_EMBLEMS[(int(emp) - 2) % len(FACTION_EMBLEMS)]
