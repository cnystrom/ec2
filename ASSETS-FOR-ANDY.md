# Art assets for Andy — Esterian Conquest 2

Phase 1 art from Andy's v1 pack is **wired in**. The loader still falls
back to crisp vector/Canvas art for any file that is not present, so new
PNGs can drop into the same slots with no code changes.

**Convention (Andy's pack):** ship noses point **north (up, 0°)**. The
map rotates a fleet sprite with `ctx.rotate(heading)`, where heading is
measured **clockwise from north**, pivot at the image centre. Lighting is
painted into the sprites (key light from the upper left, cyan rim on the
lower right) and turns with the ship — that is expected on the strategy
map. Starbases do not rotate.

Palette used in the pack: Deep Space `#050814`–`#0C1528`, Hull Slate
`#4B5B71`, Specular Steel `#C9D6E6`, Ion Cyan `#38E8FF`, Command Amber
`#FFB347`, Alert Crimson `#FF3B4E`.

---

## Wired in Phase 1

Inspection masters (512×512 RGBA PNG, transparent) live at the canonical
names below. Map icons are the matching 64×64 (ships) and 128×128
(planets, emblems) files; the canvas uses those at map scale and the 512
masters in the command panel.

### Ships — `public/assets/ships/`

| Slot (512 / 64) | Source in Andy's pack |
|---|---|
| `scout.png` / `scout-64.png` | `ship-scout-v1.png` |
| `destroyer.png` / `destroyer-64.png` | `ship-destroyer-v1.png` |
| `cruiser.png` / `cruiser-64.png` | `ship-cruiser-v1.png` |
| `battleship.png` / `battleship-64.png` | `ship-battleship-v1.png` |
| `transport.png` / `transport-64.png` | `ship-troop-transport-v1.png` |
| `etac.png` / `etac-64.png` | `ship-etac-colony-v1.png` |
| `starbase.png` / `starbase-64.png` | `ship-starbase-v1.png` |

Map scale: scout ×0.6, destroyer ×0.75, cruiser ×0.9, battleship ×1.1,
transport ×0.9, ETAC ×0.9, starbase ×1.25.

### Planets — `public/assets/planets/`

| Slot (512 / 128) | Source in Andy's pack |
|---|---|
| `homeworld.png` / `homeworld-128.png` | `planet-colonized-v1.png` (orbital ring) |
| `terran.png` / `terran-128.png` | `planet-terran-v1.png` |
| `desert.png` / `desert-128.png` | `planet-desert-v2.png` (not v1) |
| `ice.png` / `ice-128.png` | `planet-ice-v1.png` |
| `gas.png` / `gas-128.png` | `planet-gas-v2.png` (ringed; not v1) |

If `barren.png` is absent, the map temporarily uses the desert art for
barren worlds (Andy's brief lists desert as “desert / barren”).

### Emblems — `public/assets/emblems/`

| Slot (512 / 128) | Source in Andy's pack |
|---|---|
| `player.png` / `player-128.png` | `emblem-terran-dominion-v1.png` |
| `enemy.png` / `enemy-128.png` | `emblem-esterian-hegemony-v1.png` |
| `rogue.png` / `rogue-128.png` | same Hegemony emblem (computer Rogues) |

### Backdrop — `public/assets/fx/`

| Slot | Source | Why this file |
|---|---|---|
| `backdrop.jpg` (1920×1080) | `backdrop-deep-space-1920x1080-v1.jpg` | 146 KB, allowed `.jpg` under `assets/fx/`. The 2560×1440 PNG is 965 KB, so it is not shipped; the JPG is drawn as a cover image with slow camera parallax. |

---

## Phase 2 art pack (wired)

Andy's Phase 2 pack fills the remaining planet and emblem slots and adds
combat FX for the tactical battle replay viewer. Current picks only
(earlier `-v1` / `-v2` drafts in the pack are kept for the record and
were not copied).

### Planets — `public/assets/planets/`

| Slot (512 / 128) | Source in Andy's pack |
|---|---|
| `jungle.png` / `jungle-128.png` | `planet-jungle-v2.png` |
| `barren.png` / `barren-128.png` | `planet-barren-v1.png` (cool grey-brown, distinct from desert v2) |
| `volcanic.png` / `volcanic-128.png` | `planet-volcanic-v2.png` |
| `unowned.png` / `unowned-128.png` | `planet-unowned-v3.png` |
| `unknown.png` / `unknown-128.png` | `planet-unknown-v2.png` (holo orb + discreet “?”) |

Unexplored systems use `unknown`. Unclaimed explored worlds use `unowned`.
Barren worlds now use the barren art (the desert fallback only applies if
`barren.png` is missing).

### Emblems — `public/assets/emblems/`

| Slot (512 / 128) | Source in Andy's pack |
|---|---|
| `fleet.png` / `fleet-128.png` | `emblem-fleet-v1.png` |
| `rogue.png` / `rogue-128.png` | `emblem-rogue-corsairs-v2.png` (distinct from the Hegemony `enemy` mark) |
| `stellar-concord.png` / `stellar-concord-128.png` | `emblem-stellar-concord-v2.png` |
| `iron-syndicate.png` / `iron-syndicate-128.png` | `emblem-iron-syndicate-v1.png` |

The player empire still uses Terran Dominion (`player`). Additional AI
empires cycle `rogue` → `stellar-concord` → `iron-syndicate` → `enemy`
(Hegemony) by empire id so standings and battle replays have distinct
heraldry.

### Combat FX — `public/assets/fx/`

| Slot | Source | Notes |
|---|---|---|
| `beam-friendly.png` (512×128) | `fx-laser-beam-cyan-v3.png` | Attacker / friendly volleys |
| `beam-hostile.png` (512×128) | `fx-laser-beam-crimson-v3.png` | Defender / hostile volleys |
| `explosion.png` (512×512) | `fx-explosion-v3.png` | Hull losses |
| `shield-impact.png` (512×512) | `fx-shield-impact-v2.png` | Incoming hits; arc faces the shot |
| `warp-arrival.png` (512×512) | `fx-warp-arrival-v2.png` | Replay open / fleet fade-in |

The battle viewer composites these as emissive sprites (`lighter` / additive)
per Andy's notes: beams translate to the muzzle, rotate by `atan2(dy, dx)`,
scale x by `dist/400` (y stays 1) with the emitter at (70, 64); shield
impact is offset ~20 px left of centre and rotated so the arc faces the
incoming shot; explosion / shield / warp scale and fade over a few hundred
milliseconds.

## Remaining optional slots

| File | Notes |
|---|---|
| `public/assets/fx/backdrop-hi.png` | Optional 2560×1440 deep-space PNG for retina kiosks; not needed on the web path. |
| UI chrome, audio | Later polish. |

Style to stay consistent with the wired pack: crisp modern sci-fi
(Stellaris / Master of Orion), transparent background, sRGB, ~8–12%
margin so glows do not clip, no typography on sprites (except a possible
“?” on `unknown`), no drop shadows that assume a background colour.
