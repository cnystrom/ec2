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

## Remaining optional slots (Phase 2 / 3)

These still use the built-in vector fallbacks. Add a transparent PNG at
the path below if you want to replace one; no code change is needed.
Preferred sizes match the pack: planets 512 + 128, emblems 512 + 128,
ships 512 + 64.

| File | Notes |
|---|---|
| `public/assets/planets/jungle.png` (+ `jungle-128.png`) | Deep green, cloudy world. |
| `public/assets/planets/barren.png` (+ `barren-128.png`) | Distinct grey-brown rock, if it should differ from desert. |
| `public/assets/planets/volcanic.png` (+ `volcanic-128.png`) | Dark rock, lava glow. |
| `public/assets/planets/unowned.png` (+ `unowned-128.png`) | Quiet unclaimed world — cooler, less “owned”. |
| `public/assets/planets/unknown.png` (+ `unknown-128.png`) | Unexplored system marker; must read at 32 px. A discreet “?” is fine if it stays elegant. |
| `public/assets/emblems/fleet.png` (+ `fleet-128.png`) | Optional custom fleet badge. |
| Extra faction emblems | More rival marks if later empires get their own heraldry. |
| `public/assets/fx/backdrop-hi.png` | Optional 2560×1440 deep-space PNG for retina kiosks; not needed on the web path. |
| Combat / arrival FX, UI chrome, audio | Phase 2–3 polish, not sprite slots the current loader looks for. |

Style to stay consistent with the wired pack: crisp modern sci-fi
(Stellaris / Master of Orion), transparent background, sRGB, ~8–12%
margin so glows do not clip, no typography on sprites (except a possible
“?” on `unknown`), no drop shadows that assume a background colour.
