import * as api from "./api.js";
import { AssetLibrary } from "./assets.js";
import { StarMap, drawMinimap } from "./map.js";
import { CommandPanel } from "./panel.js";
import { TurnReport } from "./report.js";
import { DiplomacyPanel } from "./diplomacy.js";
import { CommandRoster, shipEntries } from "./roster.js";
import { BattleReplay } from "./battle.js";
import * as audio from "./audio.js";
import { LobbyBrowser } from "./lobby.js";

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
  mute: $("btn-mute"),
  readyWrap: $("ready-wrap"),
  readyHud: $("hud-ready"),
  readyBtn: $("btn-ready"),
  runTurn: $("btn-run-turn"),
};

let state = null;
let map = null;
let panel = null;
let report = null;
let diplomacy = null;
let roster = null;
let battle = null;
let assets = null;
let targeting = null;
let etaTimer = 0;
let lobbyBrowser = null;
let lobbyMeta = null; // public lobby payload when in a multiplayer game
let localMode = false;

function toast(msg) {
  ui.toast.hidden = false;
  ui.toast.textContent = msg;
  clearTimeout(toast._t);
  toast._t = setTimeout(() => { ui.toast.hidden = true; }, 3200);
}

function typingTarget(el) {
  if (!el) return false;
  const tag = (el.tagName || "").toLowerCase();
  return tag === "input" || tag === "textarea" || tag === "select" || !!el.isContentEditable;
}

function setStartInert(open) {
  if (open) {
    ui.app.setAttribute("inert", "");
    ui.start.removeAttribute("inert");
  } else {
    ui.app.removeAttribute("inert");
  }
}

function showStart(status) {
  ui.start.hidden = false;
  ui.app.classList.add("boot");
  setStartInert(true);
  const wrap = $("continue-wrap");
  if (status?.exists) {
    wrap.hidden = false;
    $("continue-meta").textContent =
      `${status.empire_name || "Saved empire"} · Year ${status.year} · ${status.size}×${status.size}`;
  } else if (wrap) {
    wrap.hidden = true;
  }
}

function hideStart() {
  ui.start.hidden = true;
  ui.app.classList.remove("boot");
  setStartInert(false);
}

function syncMuteButton() {
  if (!ui.mute) return;
  const muted = audio.isMuted();
  ui.mute.textContent = muted ? "Unmute" : "Mute";
  ui.mute.setAttribute("aria-pressed", muted ? "true" : "false");
  ui.mute.setAttribute("aria-label", muted ? "Unmute sound" : "Mute sound");
}

function syncSheets() {
  const reportOpen = report && !report.root.hidden;
  const dipOpen = diplomacy && !diplomacy.root.hidden;
  const rosterOpen = roster && !roster.root.hidden;
  ui.app.classList.toggle("sheet-open", !!(reportOpen || dipOpen || rosterOpen));
  const rb = $("btn-reports");
  const db = $("btn-diplomacy");
  const ro = $("btn-roster");
  if (rb) rb.setAttribute("aria-expanded", reportOpen ? "true" : "false");
  if (db) db.setAttribute("aria-expanded", dipOpen ? "true" : "false");
  if (ro) ro.setAttribute("aria-expanded", rosterOpen ? "true" : "false");
}

function closeSheets() {
  report?.close();
  diplomacy?.close();
  roster?.close();
  syncSheets();
}

function renderLobbyHud() {
  const mp = !!api.getActiveGame();
  const turn = state?.turn || lobbyMeta || {};
  if (ui.endTurn) ui.endTurn.hidden = mp;
  if (ui.readyWrap) ui.readyWrap.hidden = !mp;
  if (ui.readyBtn) {
    const readyMode = mp && (turn.mode === "ready" || lobbyMeta?.mode === "ready");
    const playing = (lobbyMeta?.status || turn.status || "playing") !== "lobby";
    ui.readyBtn.hidden = !(readyMode && playing);
    const iAmReady = !!(turn.you_ready || (lobbyMeta?.seats || []).find((s) => s.id === turn.seat)?.ready);
    ui.readyBtn.textContent = iAmReady ? "Unready" : "Ready Up";
    ui.readyBtn.setAttribute("aria-pressed", iAmReady ? "true" : "false");
  }
  if (ui.runTurn) {
    const host = !!(turn.is_host || lobbyMeta?.host_seat && state?.empire?.id === lobbyMeta.host_seat);
    const daily = mp && (turn.mode === "daily" || lobbyMeta?.mode === "daily");
    const started = (lobbyMeta?.status || "playing") !== "lobby";
    ui.runTurn.hidden = !(mp && host && (daily || started));
    ui.runTurn.textContent = (lobbyMeta?.status === "lobby") ? "Start Game" : "Run Turn Now";
  }
  if (ui.readyHud) {
    const have = turn.ready ?? lobbyMeta?.ready;
    const need = turn.need ?? lobbyMeta?.need;
    if (have != null && need != null) ui.readyHud.textContent = `${have}/${need}`;
    else if (turn.next_turn_at) {
      const when = String(turn.next_turn_at).replace("T", " ").slice(0, 16);
      ui.readyHud.textContent = when;
    } else {
      ui.readyHud.textContent = mp ? "—" : "";
    }
  }
}

function renderHud() {
  if (!state) return;
  ui.year.textContent = String(state.year);
  ui.empire.textContent = state.empire.name;
  ui.worlds.textContent = String(state.empire.planets);
  ui.tax.textContent = state.empire.tax + "%";
  if (!api.getActiveGame()) {
    ui.endTurn.textContent = `End Turn (Year ${state.year})`;
  }
  const unread = state.mail_unread || state.diplomacy?.unread || 0;
  if (ui.mail) ui.mail.textContent = unread ? `${unread} unread` : "Clear";
  if (ui.mailBadge) {
    ui.mailBadge.hidden = !unread;
    ui.mailBadge.textContent = unread ? String(unread) : "";
  }
  renderLobbyHud();
}

function tooltipHTML(hit) {
  if (!hit) return "";
  if (hit.type === "fleet") {
    const f = hit.fleet || state.fleets.find((x) => x.number === hit.number);
    if (!f) return "";
    const ships = shipEntries(f.ships, state).filter(([, n]) => n).map(([k, n]) => `${n} ${k}`).join(", ");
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

async function refreshLobby() {
  const id = api.getActiveGame();
  if (!id) {
    lobbyMeta = null;
    return;
  }
  try {
    const data = await api.getLobby(id);
    lobbyMeta = data.lobby || data;
  } catch {
    /* still playable from game state */
  }
}

async function refresh(sel) {
  state = await api.gameState();
  map.setState(state);
  if (sel) panel.setSelection(sel);
  panel.setState(state);
  diplomacy?.setState(state);
  roster?.setState(state);
  if (report) report.battles = state.battles || report.battles;
  await refreshLobby();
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

function applyLocalMode(enabled) {
  localMode = !!enabled;
  const tabs = $("start-tabs") || document.querySelector(".start-tabs");
  if (tabs) tabs.hidden = localMode;
  const tabMulti = $("tab-multi");
  if (tabMulti) tabMulti.hidden = localMode;
  if (localMode) {
    if ($("solo-pane")) $("solo-pane").hidden = false;
    if ($("multi-pane")) $("multi-pane").hidden = true;
    const lobbyRoot = $("lobby-root");
    if (lobbyRoot) lobbyRoot.hidden = true;
    if (lobbyBrowser) lobbyBrowser.disabled = true;
  } else if (lobbyBrowser) {
    lobbyBrowser.disabled = false;
  }
}

function setPlayTab(which) {
  if (localMode) which = "solo";
  const solo = which !== "multi";
  $("tab-solo")?.setAttribute("aria-selected", solo ? "true" : "false");
  $("tab-multi")?.setAttribute("aria-selected", solo ? "false" : "true");
  if ($("solo-pane")) $("solo-pane").hidden = !solo;
  if ($("multi-pane")) $("multi-pane").hidden = solo;
  if (!solo && !localMode) lobbyBrowser?.refresh();
}

async function enterMultiplayer(lobby, seat) {
  const id = lobby?.id || lobby?.game_id;
  if (!id) return;
  api.setActiveGame(id);
  lobbyMeta = lobby;
  if (window.history?.replaceState) {
    const url = new URL(window.location.href);
    url.searchParams.set("game", id);
    if (seat) url.searchParams.set("seat", String(seat));
    window.history.replaceState({}, "", url);
  }
  if (lobby.status === "lobby") {
    hideStart();
    // Stay on a waiting view: reopen start on the multi tab with a host start affordance.
    showStart({ exists: false });
    setPlayTab("multi");
    await lobbyBrowser?.refresh();
    if (lobby.host_seat === seat || lobby.is_host) {
      toast("Lobby is waiting. Start the game when seats are how you want them.");
    } else {
      toast("Seat claimed. Waiting for the host to start.");
    }
    renderLobbyHud();
    ui.runTurn.hidden = !(lobby.host_seat === seat);
    ui.runTurn.textContent = "Start Game";
    return;
  }
  try {
    await refresh();
    hideStart();
    map.centerHome();
    toast(`${state.empire.name} is at the helm in ${lobby.name || "the campaign"}.`);
  } catch (err) {
    toast(err.message);
  }
}

async function hostStartOrRun() {
  const id = api.getActiveGame();
  if (!id) return;
  try {
    if ((lobbyMeta?.status || "lobby") === "lobby") {
      const result = await api.startLobby(id);
      lobbyMeta = result.lobby || result;
      audio.play("turn");
      await refresh();
      hideStart();
      map.centerHome();
      toast("The campaign is under way.");
      return;
    }
    const result = await api.runTurn(id, true);
    state = result.state || state;
    if (result.state) {
      map.setState(state);
      panel.setState(state);
    }
    await refreshLobby();
    renderHud();
    audio.play("turn");
    const reports = result.reports || state?.reports;
    report.battles = result.battles || state?.battles || [];
    if (reports) report.open(reports, result.unnamed_worlds || state?.unnamed_worlds, report.battles);
    toast(result.year ? `Year ${result.year} begins.` : "Turn advanced.");
  } catch (err) {
    toast(err.message);
  }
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
    onOpenRoster: () => {
      report?.close();
      diplomacy?.close();
      roster?.open(state, "fleets");
      syncSheets();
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
    onToggle: () => syncSheets(),
  });
  report.bindForms();
  diplomacy = new DiplomacyPanel({
    root: $("diplomacy-drawer"),
    body: $("diplomacy-body"),
    onToast: toast,
    onRefresh: () => refresh(panel.selection),
    onToggle: () => syncSheets(),
  });
  roster = new CommandRoster({
    root: $("roster-drawer"),
    body: $("roster-body"),
    onJump: (sel) => {
      if (!sel) return;
      map.select(sel);
      if (sel.x != null) map.jumpTo(sel.x, sel.y);
    },
    onToggle: () => syncSheets(),
  });
  battle = new BattleReplay({ root: $("battle-modal"), assets });

  lobbyBrowser = new LobbyBrowser({
    root: $("lobby-root"),
    onToast: toast,
    onEnterGame: enterMultiplayer,
  });

  map.onSelect = (sel) => {
    audio.play("select");
    panel.setSelection(sel);
  };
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
        audio.play("launch");
        toast("Starbase orders received.");
        const num = targeting.starbase;
        leaveTargeting();
        await refresh({ type: "starbase", number: num, x, y });
        map.select({ type: "starbase", number: num, x, y });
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
      audio.play("launch");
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
  $("btn-reports").onclick = () => {
    diplomacy.close();
    roster?.close();
    report.toggle(state?.reports, state?.unnamed_worlds, state?.battles);
    syncSheets();
  };
  $("btn-close-report").onclick = () => { report.close(); syncSheets(); };
  $("btn-diplomacy").onclick = () => {
    report.close();
    roster?.close();
    diplomacy.toggle(state);
    syncSheets();
  };
  $("btn-close-diplomacy").onclick = () => { diplomacy.close(); syncSheets(); };
  if ($("btn-roster")) {
    $("btn-roster").onclick = () => {
      report.close();
      diplomacy.close();
      roster.toggle(state);
      syncSheets();
    };
  }
  if ($("btn-close-roster")) $("btn-close-roster").onclick = () => { roster.close(); syncSheets(); };
  if ($("btn-hud-empire")) {
    $("btn-hud-empire").onclick = () => {
      if (!state) return;
      map.clearSelection();
      panel.setSelection(null);
    };
  }
  if ($("btn-hud-worlds")) {
    $("btn-hud-worlds").onclick = () => {
      if (!state) return;
      report.close();
      diplomacy.close();
      roster.open(state, "worlds");
      syncSheets();
    };
  }
  $("btn-end-turn").onclick = async () => {
    if (!state || api.getActiveGame()) return;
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
      audio.play("turn");
      toast(`Year ${result.year_before} is over. Welcome to ${result.year}.`);
    } catch (err) {
      toast(err.message);
    } finally {
      ui.endTurn.disabled = false;
      if (state) ui.endTurn.textContent = `End Turn (Year ${state.year})`;
    }
  };

  if (ui.mute) {
    syncMuteButton();
    audio.onMuteChange(syncMuteButton);
    ui.mute.onclick = () => { audio.toggleMute(); };
  }
  if (ui.readyBtn) {
    ui.readyBtn.onclick = async () => {
      const id = api.getActiveGame();
      if (!id) return;
      try {
        const pressed = ui.readyBtn.getAttribute("aria-pressed") === "true";
        const result = await api.readyUp(id, !pressed);
        lobbyMeta = result.lobby || lobbyMeta;
        if (result.state) {
          state = result.state;
          map.setState(state);
          panel.setState(state);
          audio.play("turn");
          report.battles = result.battles || state.battles || [];
          if (result.reports) report.open(result.reports, result.unnamed_worlds, report.battles);
        }
        await refreshLobby();
        renderHud();
      } catch (err) {
        toast(err.message);
      }
    };
  }
  if (ui.runTurn) ui.runTurn.onclick = hostStartOrRun;

  $("tab-solo")?.addEventListener("click", () => setPlayTab("solo"));
  $("tab-multi")?.addEventListener("click", () => setPlayTab("multi"));

  document.addEventListener("click", (e) => {
    const btn = e.target.closest("button, .btn, .icon-btn, .seat-chip");
    if (btn) {
      audio.unlock();
      audio.play("click");
    }
  }, true);

  document.addEventListener("keydown", (e) => {
    if (typingTarget(e.target)) return;
    if (e.key === "Escape") {
      if (battle && !battle.root.hidden) { battle.close(); return; }
      if (report && !report.root.hidden) { report.close(); syncSheets(); return; }
      if (diplomacy && !diplomacy.root.hidden) { diplomacy.close(); syncSheets(); return; }
      if (roster && !roster.root.hidden) { roster.close(); syncSheets(); return; }
      if (targeting) { leaveTargeting(); return; }
      if (ui.start && !ui.start.hidden) return;
      return;
    }
    if ((e.key === "r" || e.key === "R") && state && !(ui.start && !ui.start.hidden)) {
      report?.close();
      diplomacy?.close();
      roster?.toggle(state);
      syncSheets();
      return;
    }
    if (e.key === "+" || e.key === "=") map.zoomBy(1.15);
    if (e.key === "-" || e.key === "_") map.zoomBy(1 / 1.15);
    if (e.key === "h" || e.key === "H") map.centerHome();
  });

  ui.minimap.addEventListener("click", (e) => {
    if (!state) return;
    const rect = ui.minimap.getBoundingClientRect();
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
      api.setActiveGame(null);
      await refresh();
      hideStart();
      map.centerHome();
    } catch (err) {
      toast(err.message);
    }
  };

  const soloDiff = $("solo-difficulty");
  const soloClassicWrap = $("solo-classic-wrap");
  const syncClassic = () => {
    if (soloClassicWrap) soloClassicWrap.hidden = (soloDiff?.value || "classic") !== "classic";
  };
  soloDiff?.addEventListener("change", syncClassic);
  syncClassic();

  $("new-game-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const seedRaw = String(fd.get("seed") || "").trim();
    const body = {
      empire_name: String(fd.get("empire_name") || "").trim(),
      homeworld_name: String(fd.get("homeworld_name") || "").trim() || "Homeworld",
      players: Number(fd.get("players") || 4),
      galaxy_size: Number(fd.get("galaxy_size") || fd.get("map_size") || 18),
      difficulty: String(fd.get("difficulty") || "classic"),
      classic: String(fd.get("classic") || "original"),
    };
    if (seedRaw) body.seed = Number(seedRaw);
    const btn = $("btn-new-game");
    btn.disabled = true;
    btn.textContent = "Seeding the galaxy…";
    try {
      api.setActiveGame(null);
      state = await api.newGame(body);
      map._framed = false;
      map.setState(state);
      panel.setState(state);
      panel.setSelection(null);
      roster?.setState(state);
      renderHud();
      drawMinimap(ui.minimap, map);
      hideStart();
      map.centerHome();
      audio.play("turn");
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
    applyLocalMode(!!status.local_mode);
    const params = new URLSearchParams(window.location.search);
    const gameQ = params.get("game");
    showStart(status);
    if (localMode) {
      setPlayTab("solo");
    } else if (gameQ) {
      setPlayTab("multi");
      await lobbyBrowser.refresh();
    } else {
      lobbyBrowser.render();
    }
  } catch (err) {
    showStart({ exists: false });
    if (!localMode) lobbyBrowser?.render();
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
