# Esterian Conquest 2 (EC2 v0.4)

A modern, web-playable command deck for **Esterian Conquest**, running the
**real EC1 v2.3 rules and turn-resolution engine** (`estcon`). Solo instant-turn
and multiplayer lobbies share the same rules engine: an interactive star map,
planet and fleet command panels, full EC1 fleet and ground orders, diplomacy
and inter-empire mail, animated 2D battle replay, synthesized sci-fi audio,
and Ready-Up or Daily-Turn multiplayer.

The public path is `https://esterian-conquest.org/ec2/`.
The app works at both `/` (local) and `/ec2/` (production base path)
through relative URLs.

## Play Locally

```bash
python3 -m ec2 --local
```

That starts a solo-only command deck on `127.0.0.1`, picks a free port,
prints the real `http://127.0.0.1:<port>/` URL, opens your browser, and
saves the campaign in an OS-standard data directory:

- Linux: `$XDG_DATA_HOME/ec2` or `~/.local/share/ec2`
- macOS: `~/Library/Application Support/EC2`
- Windows: `%LOCALAPPDATA%\EC2` (fallback `~/EC2`)

Pass `--no-browser` to skip opening a window, or `--port` / `--host` /
`--data-dir` to override the defaults.

The EC1 engine (`estcon`) is found automatically, in this order:

1. `--estcon` or `EC2_ESTCON_PATH`, if you set it
2. An already-installed `estcon` package (`pip install -e ../estcon` or `PYTHONPATH`)
3. A sibling or local checkout: `../estcon`, `../esterian-conquest/estcon`,
   `./estcon`, `~/estcon`, or `~/esterian-conquest/estcon`

If it still cannot be found:

```bash
git clone https://github.com/cnystrom/estcon.git ../estcon
# or
pip install git+https://github.com/cnystrom/estcon.git
```

Normal web/server mode is unchanged (`python3 -m ec2` — Multiplayer included,
default `127.0.0.1:8080`, data in `./.data/`). That is the mode used on
olenska at `/ec2/`.

## Requirements

- Python 3.11+ (3.12 / 3.13 fine)
- The EC1 v2.3 engine (`estcon`). Auto-discovered from a sibling checkout,
  or set `EC2_ESTCON_PATH` / `--estcon` to the directory that contains the
  `estcon` package — for example `/workspace/esterian-conquest/estcon`
- No other Python dependencies; the frontend is zero-build ES modules

Environment variables:

| Variable | Meaning |
|---|---|
| `EC2_DATA_DIR` | Where the solo game is saved (default: `./.data/`, gitignored) |
| `EC2_ESTCON_PATH` | Path to the EC1 `estcon` package root |
| `EC2_HOST` / `EC2_PORT` | Bind address (default `127.0.0.1:8080`) |
| `EC2_SCRYPT_N` | scrypt N for seat PIN hashing (power of two; tests use `1024`) |

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Features

Phase 1 command deck:


- New Game / Continue (empire name, 4/9/16/25 empires, optional seed, difficulty)
- Zoom/pan canvas star map with Andy's deep-space backdrop, sector coordinates,
  fog / Unknown Space, owned / scouted / alien worlds, fleet badges,
  animated route lines with ETA, Center Homeworld and +/- controls
- Planet panel: production, stores, tax slider, build queue, commission
  fleet with 0–10 ROE picker (real scale text)
- Fleet panel: roster, ROE slider, click-on-map orders matching EC1
  missions, cancel/change before ending the turn
- End Turn runs `estcon.maint` + AI Rogues and fills the Turn Report
  drawer (Jump to Sector, world-naming prompt for new colonies)
- Planet names: in the improved game, computer empires name the worlds they
  start on, found or conquer to fit their empire (Lyra Star Empire: Sheliak,
  Harp's Rest), never repeating a name in a game; you name new colonies and
  can rename any of your worlds from its panel ("Rename world",
  `POST /api/game/name-world`). Rankings show each empire's capital once you
  have scouted it. Easy, normal and hard are improved. Classic defaults to
  the original BBS play (`classic=original` on `/api/game/new` and lobby
  create); pass `classic=improved` for naming. Existing classic games stay
  original. This needs the EC1 engine with planet naming (IMPROVEMENTS 24).
- Andy's art packs are wired in `public/assets/` (ships, planets, emblems,
  deep-space backdrop, and Phase 2 combat FX). See `ASSETS-FOR-ANDY.md`.

Phase 2:

- Starbases: commission, move one sector a year, guard/defend a sector,
  drawn with Andy's starbase sprite and an orbit ring
- Troop transports: load and unload armies at owned worlds; Invade and
  Blitz orders against enemy or unowned worlds (army counts shown on
  fleets and in planet panels)
- Full EC1 mission set: Move, Patrol/Guard Sector, Guard Starbase, View
  / Scout World, Colonize, Bombard, Invade, Blitz, Join/Merge, Rendezvous
- Fleet management: split, merge, transfer, cruise speed, 0–10 ROE, and a
  +10% / +20% mixed-warship badge when a fleet has 2+ of DD/CA/BB
- Diplomacy & Intel drawer: empire standings, Enemy toggle wired to the
  EC1 enemy list, inter-empire messages, unread badge in the HUD
- Animated 2D battle replay (HTML5 Canvas): Watch Battle on turn-report
  combat / bombard / invasion entries, Andy's ship sprites and FX,
  Play / Pause / Step / 1x–2x / Replay

## Security (from day one)

- Explicit static-file allowlist; directory listing is disabled
- JSON request bodies capped at 64 KiB
- Path traversal rejected; no secrets in the codebase
- Game data stays in `EC2_DATA_DIR`

## Layout

```
ec2/          Python package (engine adapter + HTTP/JSON server)
public/       Frontend (HTML/CSS/ES modules) and asset slots
tests/        Unit, API, security, and local smoke tests
```

The game math is not reimplemented here. `ec2/engine.py` talks to
`estcon.state`, `estcon.rules`, `estcon.maint`, and `estcon.ai`.

Phase 3:

- Toggleable Web Audio SFX (synthesized, no audio files): clicks, fleet launch,
  warp arrival, cyan/crimson lasers, shield hits, explosions, and turn fanfare.
  Mute persists in `localStorage`; the AudioContext starts on the first gesture
- Multiplayer lobbies alongside solo instant-turn. Isolated saves under
  `games/<game_id>/`. Create/join with a hashed seat PIN, Ready-Up or Daily-Turn
  (America/Denver by default), host Start / Run Turn Now, unclaimed seats become
  computer Rogues. Seat sessions use an HttpOnly SameSite=Lax cookie
- UI polish for desktop and mobile (Webby's P0–P2 plan): `[hidden]` override,
  `color-scheme: dark`, 16px mobile inputs, focus-visible rings, 44px touch
  targets, safe-area / `100dvh`, non-stacking drawers, aria live/labels/inert,
  guarded hotkeys, Escape to close, `tabular-nums`, Andy's palette tokens, and
  `prefers-reduced-motion` in the map and battle viewer
