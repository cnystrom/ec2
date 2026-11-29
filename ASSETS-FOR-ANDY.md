# Art assets for Andy — Esterian Conquest 2 (Phase 1)

Drop transparent PNGs into `public/assets/` using the **exact filenames
and pixel sizes** below. The game already looks sharp with built-in
vector art; when a file is present the loader uses it automatically.
**No code changes are required** when you add or replace a sprite.

Visual brief: **crisp modern sci-fi**, Master of Orion / Stellaris vibe.
Deep-space lighting, readable silhouettes at small sizes, no cartoon
style, no chunky pixel art, no photographic collage. Cool cyan / amber /
emerald accents are welcome. Paint at the stated size; keep a little
padding so glows do not clip.

All files are **PNG with a transparent background** (no baked-in
rectangular backdrop). sRGB, no EXIF junk. Ships should face **right
(east)** and be centred. Planets are **spheres**, lit from the upper
left, centred in the frame, with a soft atmosphere or rim light that
fades to transparent.

---

## Ships — `public/assets/ships/`

**256 × 256 px**, transparent PNG, designed to stay clear when drawn at
about 32–64 px on the star map and larger in the command panel.

| File | Subject |
|---|---|
| `public/assets/ships/scout.png` | Fast, lean recon craft. Light and open. |
| `public/assets/ships/destroyer.png` | Small warship, sharp profile, modest guns. |
| `public/assets/ships/cruiser.png` | Mid-size warship, longer hull, visible turrets. |
| `public/assets/ships/battleship.png` | Heavy capital ship, imposing mass, broadside presence. |
| `public/assets/ships/transport.png` | Troop transport: roomy cargo hull, less aggressive. |
| `public/assets/ships/etac.png` | Colony ship / ETAC. Scientific or terraforming look (domes, rings, or a habitat section). |
| `public/assets/ships/starbase.png` | Orbital station, not a ship. Cross, ring, or modular dock; reads as a base from any angle. |

Optional retina (used automatically *if you also add them later* — not
required for Phase 1): the 256×256 masters already cover 2× displays.

---

## Planets — `public/assets/planets/`

**256 × 256 px**, transparent PNG, spherical, lit from the upper left.
The game picks a style from world identity (homeworld, unexplored, etc.).

| File | Subject |
|---|---|
| `public/assets/planets/homeworld.png` | Player capital. Distinctive, lived-in, maybe a faint ring or city lights. |
| `public/assets/planets/terran.png` | Blue-green temperate world. |
| `public/assets/planets/desert.png` | Amber / ochre arid world. |
| `public/assets/planets/ice.png` | Pale cyan / white ice world. |
| `public/assets/planets/jungle.png` | Deep green, cloudy world. |
| `public/assets/planets/barren.png` | Grey-brown rock, little atmosphere. |
| `public/assets/planets/gas.png` | Banded gas giant (still circular, no square frame). |
| `public/assets/planets/volcanic.png` | Dark rock, lava glow. |
| `public/assets/planets/unowned.png` | Quiet unclaimed world — cooler, less “owned”. |
| `public/assets/planets/unknown.png` | Unexplored system marker. Can be a shrouded sphere or a mysterious body; it must still read at 32 px. A subtle “?” is acceptable if it stays elegant. |

---

## Emblems — `public/assets/emblems/`

**128 × 128 px**, transparent PNG, centred emblem / badge, high contrast
at small sizes (fleet list, panel headers).

| File | Subject |
|---|---|
| `public/assets/emblems/player.png` | The human player’s mark (cyan-friendly). |
| `public/assets/emblems/rogue.png` | Computer Rogues (warmer or crimson). |
| `public/assets/emblems/enemy.png` | Generic alien / rival empire. |
| `public/assets/emblems/fleet.png` | Fleet badge (chevron or sigil) used on the map if you want a custom one. |

---

## Optional backdrop (nice, not required)

**1920 × 1080 px** (or 2560 × 1440) transparent or very dark PNG. The
map already paints a procedural starfield and nebula; these only appear
if present, and are *not* wired in Phase 1 unless we add a later hook.
If you want to paint them now, use:

| File | Subject |
|---|---|
| `public/assets/fx/nebula.png` | Soft colour wash, no stars required, edges fade to transparent. |
| `public/assets/fx/starfield.png` | Sparse star layer, transparent background. |

Skip these if you would rather spend the time on ships and planets.

---

## Style notes for consistency

- Palette: deep navy / obsidian space, cyan `#6ee7ff`, amber `#ffc857`,
  emerald `#4ade80`. Metals can be cool grey with a slight cyan rim.
- Keep a 8–12% transparent margin so glows do not clip at the PNG edge.
- No typography on the ship or planet sprites (the `unknown` “?” is the
  only exception, and only if it is part of the art).
- No drop shadows that assume a particular background colour; use a soft
  self-glow instead.
- Deliver as the filenames above, not `Scout_final_v3.png`. If a
  revision is needed, overwrite the same path.

When the files are in place, reload the local game — the asset loader
picks them up on the next page load.
