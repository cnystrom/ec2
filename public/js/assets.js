// Asset loader: PNG sprites from ./assets/ when present, crisp vector
// fallbacks otherwise. Andy can drop files in with zero code changes.

import { BASE } from "./api.js";

export const SHIP_KEYS = ["scout", "destroyer", "cruiser", "battleship", "transport", "etac", "starbase"];
export const PLANET_KEYS = [
  "homeworld", "terran", "desert", "ice", "jungle",
  "barren", "gas", "volcanic", "unowned", "unknown",
];
export const EMBLEM_KEYS = ["player", "rogue", "enemy", "fleet", "stellar-concord", "iron-syndicate"];
export const FX_KEYS = ["beam-friendly", "beam-hostile", "explosion", "shield-impact", "warp-arrival"];
export const FACTION_EMBLEMS = ["rogue", "stellar-concord", "iron-syndicate", "enemy"];
export const AI_EMPIRE_NAMES = [
  "Esterian Hegemony", "Stellar Concord", "Iron Syndicate", "Valkyrie Directorate",
  "Orion Dominion", "Cygnus Collective", "Draconis Imperium", "Aurelian League",
  "Vega Freeholds", "Solari Covenant", "Kestrel Armada", "Nebula Consortium",
  "Hyperion Ascendancy", "Centauri Republic", "Obsidian Compact", "Altair Sovereign",
  "Polaris Federation", "Helios Combine", "Taurus Vanguard", "Lyra Star Empire",
];
export const NAMED_EMBLEMS = {
  "esterian hegemony": "enemy",
  "stellar concord": "stellar-concord",
  "iron syndicate": "iron-syndicate",
};
function iiVariant(base) {
  return `${base.slice(0, 17).replace(/\s+$/, "")} II`;
}
function canonicalEmpireName(name) {
  const text = String(name || "").trim().replace(/\s+/g, " ");
  if (!text) return "";
  const lower = text.toLowerCase();
  for (const base of AI_EMPIRE_NAMES) {
    if (lower === base.toLowerCase() || lower === iiVariant(base).toLowerCase()) return base;
  }
  return text.replace(/\s+ii$/i, "").trim() || text;
}
export function emblemKeyForEmpire(emp, yours = false, name = "") {
  if (yours || Number(emp) === 1) return "player";
  const key = canonicalEmpireName(name).toLowerCase();
  if (NAMED_EMBLEMS[key]) return NAMED_EMBLEMS[key];
  const idx = AI_EMPIRE_NAMES.findIndex((n) => n.toLowerCase() === key);
  if (idx >= 0) return FACTION_EMBLEMS[idx % FACTION_EMBLEMS.length];
  const i = Math.max(0, Number(emp) - 2);
  return FACTION_EMBLEMS[i % FACTION_EMBLEMS.length];
}

const SHIP_FILES = Object.fromEntries(SHIP_KEYS.map((k) => [k, `assets/ships/${k}.png`]));
const PLANET_FILES = Object.fromEntries(PLANET_KEYS.map((k) => [k, `assets/planets/${k}.png`]));
const EMBLEM_FILES = Object.fromEntries(EMBLEM_KEYS.map((k) => [k, `assets/emblems/${k}.png`]));

const SHIP_COLORS = {
  scout: "#9ae6ff",
  destroyer: "#6ee7ff",
  cruiser: "#67e8f9",
  battleship: "#c4b5fd",
  transport: "#fde68a",
  etac: "#86efac",
  starbase: "#fb7185",
};

const PLANET_PALETTES = {
  homeworld: ["#1d4ed8", "#22d3ee", "#4ade80"],
  terran: ["#1e3a8a", "#2563eb", "#22c55e"],
  desert: ["#92400e", "#f59e0b", "#fde68a"],
  ice: ["#0e7490", "#67e8f9", "#e0f2fe"],
  jungle: ["#14532d", "#16a34a", "#86efac"],
  barren: ["#44403c", "#a8a29e", "#e7e5e4"],
  gas: ["#6d28d9", "#c4b5fd", "#f5d0fe"],
  volcanic: ["#7f1d1d", "#f97316", "#fbbf24"],
  unowned: ["#1e293b", "#64748b", "#93c5fd"],
  unknown: ["#0f172a", "#334155", "#94a3b8"],
};

function loadImage(url) {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
  });
}

function makeCanvas(size) {
  const c = document.createElement("canvas");
  c.width = c.height = size;
  return { canvas: c, ctx: c.getContext("2d") };
}

function drawShipFallback(kind, size = 128) {
  const { canvas, ctx } = makeCanvas(size);
  const color = SHIP_COLORS[kind] || "#6ee7ff";
  ctx.translate(size / 2, size / 2);
  ctx.scale(size / 128, size / 128);
  // Vector fallbacks face east in local coords; rotate so the nose points
  // north (up), matching Andy's sprites. Heading 0 = north, clockwise.
  ctx.rotate(-Math.PI / 2);
  // Soft glow
  const g = ctx.createRadialGradient(0, 0, 4, 0, 0, 58);
  g.addColorStop(0, color + "66");
  g.addColorStop(1, "transparent");
  ctx.fillStyle = g;
  ctx.beginPath();
  ctx.arc(0, 0, 58, 0, Math.PI * 2);
  ctx.fill();
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.strokeStyle = color;
  ctx.fillStyle = "#0b1220";
  ctx.lineWidth = 3;

  const hull = (pts) => {
    ctx.beginPath();
    ctx.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1]);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();
  };

  if (kind === "scout") {
    hull([[36, 0], [-18, 14], [-10, 0], [-18, -14]]);
    ctx.beginPath(); ctx.moveTo(-8, 0); ctx.lineTo(-28, 0); ctx.stroke();
  } else if (kind === "destroyer") {
    hull([[42, 0], [-8, 12], [-28, 8], [-22, 0], [-28, -8], [-8, -12]]);
  } else if (kind === "cruiser") {
    hull([[44, 0], [8, 10], [-16, 16], [-36, 8], [-28, 0], [-36, -8], [-16, -16], [8, -10]]);
    ctx.beginPath(); ctx.strokeStyle = "#ffc857"; ctx.moveTo(-8, 10); ctx.lineTo(-8, -10); ctx.stroke();
  } else if (kind === "battleship") {
    hull([[48, 0], [10, 14], [-10, 20], [-40, 12], [-32, 0], [-40, -12], [-10, -20], [10, -14]]);
    ctx.strokeStyle = "#ffc857";
    ctx.beginPath(); ctx.rect(-16, -6, 18, 12); ctx.stroke();
  } else if (kind === "transport") {
    hull([[28, 0], [10, 18], [-30, 16], [-30, -16], [10, -18]]);
    ctx.strokeStyle = "#fde68a";
    for (const x of [-18, -6, 6]) { ctx.beginPath(); ctx.arc(x, 0, 4, 0, Math.PI * 2); ctx.stroke(); }
  } else if (kind === "etac") {
    hull([[30, 0], [0, 16], [-26, 8], [-16, 0], [-26, -8], [0, -16]]);
    ctx.beginPath(); ctx.arc(2, 0, 7, 0, Math.PI * 2); ctx.strokeStyle = "#86efac"; ctx.stroke();
  } else if (kind === "starbase") {
    ctx.rotate(Math.PI / 4);
    ctx.strokeStyle = color;
    ctx.strokeRect(-22, -22, 44, 44);
    ctx.strokeRect(-12, -12, 24, 24);
    ctx.beginPath(); ctx.arc(0, 0, 6, 0, Math.PI * 2); ctx.fillStyle = "#ffc857"; ctx.fill();
  }
  return canvas;
}

function drawPlanetFallback(kind, size = 128) {
  const { canvas, ctx } = makeCanvas(size);
  const [deep, mid, light] = PLANET_PALETTES[kind] || PLANET_PALETTES.terran;
  const r = size * 0.38;
  const cx = size / 2, cy = size / 2;
  const glow = ctx.createRadialGradient(cx, cy, r * 0.2, cx, cy, r * 1.45);
  glow.addColorStop(0, mid + "55");
  glow.addColorStop(1, "transparent");
  ctx.fillStyle = glow;
  ctx.beginPath(); ctx.arc(cx, cy, r * 1.45, 0, Math.PI * 2); ctx.fill();

  const body = ctx.createRadialGradient(cx - r * 0.3, cy - r * 0.35, r * 0.1, cx, cy, r);
  body.addColorStop(0, light);
  body.addColorStop(0.45, mid);
  body.addColorStop(1, deep);
  ctx.fillStyle = body;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();

  if (kind === "unknown") {
    ctx.fillStyle = "rgba(8,12,24,0.55)";
    ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = "#94a3b8";
    ctx.font = `700 ${Math.round(size * 0.36)}px sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "middle";
    ctx.fillText("?", cx, cy + 2);
  } else if (kind !== "gas") {
    ctx.globalAlpha = 0.25;
    ctx.fillStyle = light;
    ctx.beginPath(); ctx.ellipse(cx + r * 0.1, cy + r * 0.05, r * 0.55, r * 0.22, 0.4, 0, Math.PI * 2); ctx.fill();
    ctx.globalAlpha = 1;
  }
  // Terminator shade
  const shade = ctx.createLinearGradient(cx - r, cy, cx + r, cy);
  shade.addColorStop(0, "rgba(0,0,0,0)");
  shade.addColorStop(0.7, "rgba(0,0,0,0)");
  shade.addColorStop(1, "rgba(0,0,0,0.45)");
  ctx.fillStyle = shade;
  ctx.beginPath(); ctx.arc(cx, cy, r, 0, Math.PI * 2); ctx.fill();

  if (kind === "homeworld") {
    ctx.strokeStyle = "#6ee7ff";
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.ellipse(cx, cy, r * 1.15, r * 0.38, -0.3, 0, Math.PI * 2); ctx.stroke();
  }
  return canvas;
}

function drawEmblemFallback(kind, size = 128) {
  const { canvas, ctx } = makeCanvas(size);
  const color = kind === "player" ? "#6ee7ff" : kind === "rogue" ? "#fb7185" : kind === "fleet" ? "#ffc857" : "#c4b5fd";
  ctx.translate(size / 2, size / 2);
  ctx.strokeStyle = color;
  ctx.fillStyle = color + "33";
  ctx.lineWidth = 4;
  ctx.beginPath();
  ctx.moveTo(0, -40); ctx.lineTo(36, 28); ctx.lineTo(0, 14); ctx.lineTo(-36, 28);
  ctx.closePath();
  ctx.fill(); ctx.stroke();
  return canvas;
}


export const SHIP_CLASS_SCALE = {
  scout: 0.6, destroyer: 0.75, cruiser: 0.9, battleship: 1.1,
  transport: 0.9, etac: 0.9, starbase: 1.25,
};

const FLAGSHIP_ORDER = ["battleship", "cruiser", "destroyer", "etac", "transport", "scout"];

/** Dominant ship class for a fleet icon. */
export function flagshipKind(fleet) {
  const ships = fleet?.ships || {};
  for (const k of FLAGSHIP_ORDER) {
    if (ships[k] > 0) return k;
  }
  return "scout";
}

export class AssetLibrary {
  constructor() {
    this.images = {};
    this.fallbacks = {};
    this.present = {};
    this.backdrop = null;
  }

  async load() {
    const jobs = [];
    const register = (key, file, fallback) => {
      if (fallback) this.fallbacks[key] = fallback;
      jobs.push(loadImage(BASE + file).then((img) => {
        if (img) {
          this.images[key] = img;
          this.present[key] = true;
        } else if (fallback) {
          this.images[key] = fallback;
          this.present[key] = false;
        }
      }));
    };
    for (const k of SHIP_KEYS) {
      register(k, SHIP_FILES[k], drawShipFallback(k, 256));
      register(`${k}-64`, `assets/ships/${k}-64.png`, null);
    }
    for (const k of PLANET_KEYS) {
      register(k, PLANET_FILES[k], drawPlanetFallback(k, 256));
      register(`${k}-128`, `assets/planets/${k}-128.png`, null);
    }
    for (const k of EMBLEM_KEYS) {
      register(k, EMBLEM_FILES[k], drawEmblemFallback(k, 128));
      register(`${k}-128`, `assets/emblems/${k}-128.png`, null);
    }
    for (const k of FX_KEYS) {
      register(k, `assets/fx/${k}.png`, null);
    }
    // Web backdrop: prefer the 1920×1080 JPG (~146 KB). PNG / legacy names are optional.
    jobs.push((async () => {
      const candidates = [
        "assets/fx/backdrop.jpg",
        "assets/fx/backdrop.png",
        "assets/fx/starfield.jpg",
        "assets/fx/starfield.png",
        "assets/fx/nebula.png",
        "assets/backdrops/backdrop.jpg",
      ];
      for (const file of candidates) {
        const img = await loadImage(BASE + file);
        if (img) {
          this.backdrop = img;
          this.present.backdrop = true;
          break;
        }
      }
    })());
    await Promise.all(jobs);
    return this;
  }

  get(key) {
    return this.images[key] || this.fallbacks[key] || null;
  }

  /** Map-sized icon: 64px ships, 128px planets, then the 512 master, then fallback. */
  getMap(key) {
    if (!key) return null;
    if (SHIP_KEYS.includes(key)) {
      return this.images[`${key}-64`] || this.images[key] || this.fallbacks[key] || null;
    }
    return this.images[`${key}-128`] || this.images[key] || this.fallbacks[key] || null;
  }

  getPanel(key) {
    return this.images[key] || this.fallbacks[key] || null;
  }

  getBackdrop() {
    return this.backdrop;
  }

  getFx(key) {
    return this.images[key] || null;
  }

  emblemKey(emp, yours = false, name = "") {
    return emblemKeyForEmpire(emp, yours, name);
  }

  planetStyle(planet) {
    if (!planet.explored) return "unknown";
    if (planet.is_home) return "homeworld";
    if (!planet.owner) return "unowned";
    const palettes = ["terran", "desert", "ice", "jungle", "barren", "gas", "volcanic"];
    const n = (planet.x * 17 + planet.y * 31 + (planet.potential || 0) * 13) >>> 0;
    let style = palettes[n % palettes.length];
    // Andy's desert covers "desert / barren". Use it when barren.png is not present.
    if (style === "barren" && !this.present.barren && (this.present.desert || this.fallbacks.desert)) {
      style = "desert";
    }
    return style;
  }
}
