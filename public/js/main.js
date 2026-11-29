import * as api from "./api.js";
import { AssetLibrary } from "./assets.js";
import { StarMap, drawMinimap } from "./map.js";
import { CommandPanel } from "./panel.js";
import { TurnReport } from "./report.js";
import { DiplomacyPanel } from "./diplomacy.js";
import { BattleReplay } from "./battle.js";

const $ = (id) => document.getElementById(id);

const ui = {
  app: $("app"),
  year: $("hud-year"),
  empire: $("hud-empire"),
  worlds: $("hud-worlds"),
  tax: $("hud-tax"),
  start: $("start-screen"),
  toast: $("toast"),
  target: $("target-banner"),
  tooltip: $("tooltip"),
  minimap: $("minimap"),
  endTurn: $("btn-end-turn"),
  mail: $("hud-mail"),
  mailBadge: $("mail-badge"),
};

let state = null;
let map = null;
let panel = null;
let report = null;
let diplomacy = null;
let battle = null;
let assets = null;
let targeting = null;
let etaTimer = 0;

function toast(msg) {
  ui.toast.hidden = false;
  ui.toast.textContent = msg;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { ui.toast.hidden = true; }, 3200);
}

function showStart(status) {
  ui.start.hidden = false;
  ui.app.classList.add("boot");
  const wrap = $("continue-wrap");
  if (status?.exists) {
    wrap.hidden = false;
    $("continue-meta").textContent =
      `${status.empire_name || "Saved empire"} · Year ${status.year} · ${status.size}×${status.size}`;
  } else {
    wrap.hidden = true;
  }
}

function hideStart() {
  ui.start.hidden = true;
  ui.app.classList.remove("boot");
}

function renderHud() {
  if (!state) return;
  ui.year.textContent = String(state.year);
  ui.empire.textContent = state.empire.name;
  ui.worlds.textContent = String(state.empire.planets);
  ui.tax.textContent = state.empire.tax + "%";
  ui.endTurn.textContent = `End Turn (Year ${state.year})`;
  const unread = state.mail_unread || state.diplomacy?.unread || 0;
  if (ui.mail) ui.mail.textContent = unread ? `${unread} unread` : "Clear";
  if (ui.mailBadge) {
    ui.mailBadge.hidden = !unread;
    ui.mailBadge.textContent = unread ? String(unread) : "";
  }
}

function tooltipHTML(hit) {
  if (!hit) return "";
  if (hit.type === "fleet") {
    const f = hit.fleet || state.fleets.find((x) => x.number === hit.number);
    if (!f) return "";
    const ships = Object.entries(f.ships || {}).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(", ");
    const extra = f.tt_loaded ? ` · ${f.tt_loaded} armies aboard` : "";
    const mixed = f.mixed_bonus ? ` · ${f.mixed_bonus_label} mixed` : "";
    return `<b>Fleet ${f.number}</b><div class="sub">(${f.x},${f.y}) · ${ships}${extra}${mixed}</div><div>${esc(f.order_text)}</div>`;
  }
  if (hit.type === "starbase") {
    const b = hit.base || state.bases?.find((x) => x.number === hit.number);
    if (!b) return "";
    return `<b>Starbase ${b.number}</b><div class="sub">(${b.x},${b.y})${b.in_orbit ? " · in orbit" : ""}</div><div>${esc(b.order_text || "")}</div>`;
  }
  if (hit.type === "planet") {
    const p = hit.planet || state.planets.find((x) => x.x === hit.x && x.y === hit.y);
    if (!p) return "";
    const owner = p.yours ? "Yours" : p.explored ? (p.owner_name || "Unowned") : "Unexplored";
    return `<b>${esc(p.name)}</b><div class="sub">Sector (${p.x},${p.y}) · ${esc(owner)}</div>` +
      (p.potential != null ? `<div>Potential ${p.potential}${p.production != null ? " · Prod " + p.production : ""}</div>` : "");
  }
  if (hit.x < 1 || hit.y < 1 || hit.x > state.size || hit.y > state.size) {
    return `<b>Unknown Space</b><div class="sub">(${hit.x},${hit.y}) — off the map</div>`;
  }
  return `<b>Sector (${hit.x},${hit.y})</b><div class="sub">Empty space</div>`;
}

function placeTooltip(sx, sy, html) {
  const el = ui.tooltip;
  if (!html) { el.hidden = true; return; }
  el.hidden = false;
  el.innerHTML = html;
  const wrap = $("map-wrap").getBoundingClientRect();
  el.style.left = Math.min(sx + 14, wrap.width - 200) + "px";
  el.style.top = Math.min(sy + 14, wrap.height - 80) + "px";
}

async function refresh(sel) {
  state = await api.gameState();
  map.setState(state);
  if (sel) panel.setSelection(sel);
  panel.setState(state);
  diplomacy?.setState(state);
  if (report) report.battles = state.battles || report.battles;
  renderHud();
  drawMinimap(ui.minimap, map);
  return state;
}

function enterTargeting(info) {
  targeting = info;
  map.setTargeting(info);
  ui.target.hidden = false;
  const hint = info.starbase
    ? "click a sector to move or guard"
    : (Number(info.mission) === 13 ? "click a fleet to join" : "click a sector");
  ui.target.textContent = `${info.name}: ${hint}  ·  Esc to cancel`;
}

function leaveTargeting() {
  targeting = null;
  map.setTargeting(null);
  map.setPreview(null);
  ui.target.hidden = true;
}

async function boot() {
  assets = await new AssetLibrary().load();
  map = new StarMap($("starmap"), assets);
  panel = new CommandPanel({
    root: $("drawer-body"),
    assets,
    onToast: toast,
    onRefresh: () => refresh(panel.selection),
    onOrderMode: (info) => enterTargeting(info),
    onSelectFleet: (sel) => {
      map.select(sel);
      if (sel.x != null) map.jumpTo(sel.x, sel.y);
    },
  });
  report = new TurnReport({
    root: $("report-drawer"),
    body: $("report-body"),
    onJump: (x, y) => {
      map.jumpTo(x, y);
      const planet = state?.planets.find((p) => p.x === x && p.y === y);
      map.select(planet ? { type: "planet", x, y, planet } : { type: "sector", x, y });
    },
    onRefresh: () => refresh(panel.selection),
    onToast: toast,
    onWatch: (id) => watchBattle(id),
  });
  report.bindForms();
  diplomacy = new DiplomacyPanel({
    root: $("diplomacy-drawer"),
    body: $("diplomacy-body"),
    onToast: toast,
    onRefresh: () => refresh(panel.selection),
  });
  battle = new BattleReplay({ root: $("battle-modal"), assets });

  map.onSelect = (sel) => panel.setSelection(sel);
  map.onHover = (hit, sx, sy) => placeTooltip(sx, sy, tooltipHTML(hit));
  map.onTarget = async (hit) => {
    if (!targeting) return;
    const x = hit.x, y = hit.y;
    if (hit.preview) {
      clearTimeout(etaTimer);
      etaTimer = setTimeout(async () => {
        try {
          const info = await api.eta({ fleet: targeting.fleet, mission: targeting.mission, x, y, into_system: true });
          map.setPreview(info);
          ui.target.textContent = `${targeting.name} → (${x},${y})  ·  ETA ${info.eta ?? "?"} yr  ·  click to confirm`;
        } catch {
          map.setPreview({ x, y });
        }
      }, 60);
      return;
    }
    try {
      if (targeting.starbase) {
        await api.orderStarbase(targeting.starbase, x, y);
        toast("Starbase orders received.");
        leaveTargeting();
        await refresh({ type: "starbase", number: targeting.starbase, x, y });
        map.select({ type: "starbase", number: targeting.starbase, x, y });
        return;
      }
      const fleetNo = targeting.fleet;
      let into;
      if (Number(targeting.mission) === 1) {
        const planet = state.planets.find((p) => p.x === x && p.y === y);
        if (planet) into = confirm(`There's a solar system at (${x},${y}). Order the fleet into the system?`);
      }
      let join_fleet;
      if (Number(targeting.mission) === 13) {
        if (hit.type !== "fleet" || hit.number === fleetNo) {
          toast("Click a different fleet to join.");
          return;
        }
        join_fleet = hit.number;
      }
      await api.setOrder({
        fleet: fleetNo,
        mission: targeting.mission,
        x, y,
        into_system: into,
        join_fleet,
        speed: targeting.speed,
      });
      toast("Orders received.");
      leaveTargeting();
      await refresh({ type: "fleet", number: fleetNo, x, y });
      map.select({ type: "fleet", number: fleetNo, x, y });
    } catch (err) {
      toast(err.message);
    }
  };

  $("btn-zoom-in").onclick = () => map.zoomBy(1.2);
  $("btn-zoom-out").onclick = () => map.zoomBy(1 / 1.2);
  $("btn-center-home").onclick = () => map.centerHome();
  $("btn-reports").onclick = () => report.toggle(state?.reports, state?.unnamed_worlds, state?.battles);
  $("btn-close-report").onclick = () => report.close();
  $("btn-diplomacy").onclick = () => {
    report.close();
    diplomacy.toggle(state);
  };
  $("btn-close-diplomacy").onclick = () => diplomacy.close();
  $("btn-end-turn").onclick = async () => {
    if (!state) return;
    ui.endTurn.disabled = true;
    ui.endTurn.textContent = "Resolving year…";
    try {
      const result = await api.endTurn();
      state = result.state;
      map.setState(state);
      panel.setState(state);
      renderHud();
      drawMinimap(ui.minimap, map);
      report.battles = result.battles || state.battles || [];
      report.open(result.reports || state.reports, result.unnamed_worlds || state.unnamed_worlds, report.battles);
      toast(`Year ${result.year_before} is over. Welcome to ${result.year}.`);
    } catch (err) {
      toast(err.message);
    } finally {
      ui.endTurn.disabled = false;
      if (state) ui.endTurn.textContent = `End Turn (Year ${state.year})`;
    }
  };

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") leaveTargeting();
    if (e.key === "+" || e.key === "=") map.zoomBy(1.15);
    if (e.key === "-" || e.key === "_") map.zoomBy(1 / 1.15);
    if (e.key === "h" || e.key === "H") map.centerHome();
  });

  ui.minimap.addEventListener("click", (e) => {
    if (!state) return;
    const rect = ui.minimap.getBoundingClientRect();
    const pad = 8 * (ui.minimap.width / rect.width);
    // Use bitmap space
    const scaleX = ui.minimap.width / rect.width;
    const scaleY = ui.minimap.height / rect.height;
    const mx = (e.clientX - rect.left) * scaleX;
    const my = (e.clientY - rect.top) * scaleY;
    const n = state.size;
    const s = Math.min(ui.minimap.width, ui.minimap.height) - 16;
    const ox = (ui.minimap.width - s) / 2, oy = (ui.minimap.height - s) / 2;
    const x = ((mx - ox) / s) * n + 0.5;
    const y = n + 0.5 - ((my - oy) / s) * n;
    map.jumpTo(x, y);
  });

  $("btn-continue").onclick = async () => {
    try {
      await refresh();
      hideStart();
      map.centerHome();
    } catch (err) {
      toast(err.message);
    }
  };

  $("new-game-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const seedRaw = String(fd.get("seed") || "").trim();
    const body = {
      empire_name: String(fd.get("empire_name") || "").trim(),
      homeworld_name: String(fd.get("homeworld_name") || "").trim() || "Homeworld",
      players: Number(fd.get("players") || 4),
      difficulty: String(fd.get("difficulty") || "classic"),
    };
    if (seedRaw) body.seed = Number(seedRaw);
    const btn = $("btn-new-game");
    btn.disabled = true;
    btn.textContent = "Seeding the galaxy…";
    try {
      state = await api.newGame(body);
      map._framed = false;
      map.setState(state);
      panel.setState(state);
      panel.setSelection(null);
      renderHud();
      drawMinimap(ui.minimap, map);
      hideStart();
      map.centerHome();
      toast(`${state.empire.name} takes the field in year ${state.year}.`);
    } catch (err) {
      toast(err.message);
    } finally {
      btn.disabled = false;
      btn.textContent = "Launch New Game";
    }
  });

  try {
    const status = await api.status();
    showStart(status);
  } catch (err) {
    showStart({ exists: false });
    toast(err.message);
  }
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

boot();


async function watchBattle(id) {
  if (!id) return;
  try {
    const local = (state?.battles || []).find((b) => b.id === id);
    const ev = local || await api.battle(id);
    battle.open(ev);
  } catch (err) {
    toast(err.message);
  }
}
