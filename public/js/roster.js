// Command Reports drawer: EC1-matching reports with click-to-command rows.

export const SHIP_ABBR = {
  battleship: "BB", cruiser: "CA", destroyer: "DD",
  scout: "SC", transport: "TT", etac: "ET", starbase: "SB",
};
export const SHIP_ORDER = ["battleship", "cruiser", "destroyer", "scout", "transport", "etac"];

export function shipSummary(ships) {
  if (!ships) return "";
  if (typeof ships === "string") return ships;
  const parts = [];
  for (const key of SHIP_ORDER) {
    const n = Number(ships[key] || 0);
    if (n) parts.push(`${n} ${SHIP_ABBR[key]}`);
  }
  return parts.join(" · ");
}

// EC1 v2.3.1 ship-list parity: the improved game lists warships largest first
// (BB, CA, DD, then scouts, transports, ETACs). The original game keeps the
// order the ships arrive in (destroyer first), as EC2 always showed it.
export const SHIP_ORDER_IMPROVED = ["battleship", "cruiser", "destroyer", "scout", "transport", "etac", "starbase"];

export function isImprovedRules(state) {
  return !!state && (state.classic === "improved" || (state.classic == null && state.planet_names === true));
}

/** [key, count] pairs of a ships/stardock object in the display order for this game's rules. */
export function shipEntries(ships, state) {
  const entries = Object.entries(ships || {});
  if (!isImprovedRules(state)) return entries;
  const rank = (k) => {
    const i = SHIP_ORDER_IMPROVED.indexOf(k);
    return i < 0 ? SHIP_ORDER_IMPROVED.length : i;
  };
  return entries
    .map((e, i) => [e, i])
    .sort((a, b) => rank(a[0][0]) - rank(b[0][0]) || a[1] - b[1])
    .map(([e]) => e);
}

export function isFleetIdle(f) {
  return !f || !f.mission || f.idle === true;
}

export function objectsInSector(state, x, y) {
  if (!state || x == null || y == null) return [];
  const out = [];
  const planet = (state.planets || []).find((p) => p.x === x && p.y === y);
  if (planet) {
    out.push({
      type: "planet", x, y,
      label: planet.name || `System (${x},${y})`,
      yours: !!planet.yours,
    });
  }
  for (const f of state.fleets || []) {
    if (f.x === x && f.y === y) {
      out.push({ type: "fleet", number: f.number, x, y, label: `Fleet ${f.number}` });
    }
  }
  for (const b of state.bases || []) {
    if (b.x === x && b.y === y) {
      out.push({ type: "starbase", number: b.number, x, y, label: `Starbase ${b.number}` });
    }
  }
  return out;
}

export class CommandRoster {
  constructor({ root, body, onJump, onToggle }) {
    this.root = root;
    this.body = body;
    this.onJump = onJump;
    this.onToggle = onToggle;
    this.state = null;
    this.tab = "fleets";
    this.fleetFilter = "all";
    this.fleetView = "brief";
    this.worldView = "brief";
    this.dbFilter = "all";
    this.dbSort = "location";
    this.dbEmpire = "";
    this.rankSort = "id";
    this.root.addEventListener("click", (e) => this._onClick(e));
    this.root.addEventListener("change", (e) => this._onChange(e));
  }

  setState(state) {
    this.state = state;
    if (!this.root.hidden) this.render();
  }

  open(state, tab) {
    this.state = state || this.state;
    if (tab) this.tab = tab;
    this.root.hidden = false;
    this.onToggle?.(true);
    this.render();
  }

  close() {
    this.root.hidden = true;
    this.onToggle?.(false);
  }

  toggle(state, tab) {
    if (!this.root.hidden && (!tab || tab === this.tab)) this.close();
    else this.open(state, tab);
  }

  render() {
    const st = this.state;
    if (!st) {
      this.body.innerHTML = `<p class="muted">Load or start a campaign to open command reports.</p>`;
      return;
    }
    const fleets = st.fleets || [];
    const worlds = (st.planets || []).filter((p) => p.yours);
    const bases = st.bases || [];
    const known = (st.planets || []).filter((p) => p.explored);
    const tabs = `
      <div class="tab-row roster-tabs" role="tablist" aria-label="Command reports">
        ${this._tabBtn("empire", "Empire")}
        ${this._tabBtn("fleets", `Fleets (${fleets.length})`)}
        ${this._tabBtn("worlds", `Worlds (${worlds.length})`)}
        ${this._tabBtn("starbases", `Starbases (${bases.length})`)}
        ${this._tabBtn("database", `Planet Database (${known.length})`)}
        ${this._tabBtn("rankings", "Rankings")}
      </div>`;
    let main = "";
    if (this.tab === "empire") main = this._empireHTML(st);
    else if (this.tab === "fleets") main = this._fleetsHTML(st, fleets);
    else if (this.tab === "worlds") main = this._worldsHTML(st, worlds);
    else if (this.tab === "starbases") main = this._starbasesHTML(bases);
    else if (this.tab === "database") main = this._databaseHTML(st);
    else main = this._rankingsHTML(st);
    this.body.innerHTML = tabs + main;
  }

  _tabBtn(id, label) {
    const on = this.tab === id;
    return `<button type="button" class="btn slim${on ? " active" : ""}" data-tab="${id}" role="tab" aria-selected="${on ? "true" : "false"}">${label}</button>`;
  }

  _pill(group, value, label) {
    const cur = this[group];
    return `<button type="button" class="btn slim${cur === value ? " active" : ""}" data-pill="${group}" data-value="${value}">${label}</button>`;
  }

  _empireHTML(st) {
    const e = st.empire || {};
    const ships = e.ships_active || {};
    const dock = e.ships_dock || {};
    const row = (key, label) => {
      const a = ships[key] || 0;
      const d = dock[key] || 0;
      return `<tr><td>${label}</td><td>${a}</td><td>${d}</td></tr>`;
    };
    return `
      <h3>General Info / Empire Summary</h3>
      <p class="fineprint">EC1 Detailed Empire Report, Status, and Profile. Turn results stay in Turn Report; messages stay in Diplomacy &amp; Intel.</p>
      <div class="kv">
        <span>Empire</span><span>${esc(e.name)}</span>
        <span>Year</span><span>${st.year}</span>
        <span>Galaxy</span><span>${st.size}×${st.size} · ${st.players} empires</span>
        <span>Worlds</span><span>${e.planets ?? "—"} (${esc(e.rank_planets_label || "")})</span>
        <span>Present production</span><span>${fmt(e.production)} (${esc(e.rank_production_label || "")})</span>
        <span>Potential production</span><span>${fmt(e.potential)}</span>
        <span>Efficiency</span><span>${e.efficiency != null ? e.efficiency + "%" : "—"}</span>
        <span>Available points</span><span>${fmt(e.stored)}</span>
        <span>Tax rate</span><span>${e.tax ?? "—"}%</span>
        <span>Fleets &amp; starbases</span><span>${e.fleet_base_count ?? "—"} / ${e.max_fleets ?? 500}</span>
        <span>Armies</span><span>${e.armies ?? 0}</span>
        <span>Ground batteries</span><span>${e.batteries ?? 0}</span>
        <span>Autopilot</span><span>${e.autopilot ? "ON" : "OFF"}</span>
      </div>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead><tr><th>Unit</th><th>Active duty</th><th>In stardock</th></tr></thead>
          <tbody>
            ${isImprovedRules(st) ? `${row("battleship", "Battleships")}
            ${row("cruiser", "Cruisers")}
            ${row("destroyer", "Destroyers")}` : `${row("destroyer", "Destroyers")}
            ${row("cruiser", "Cruisers")}
            ${row("battleship", "Battleships")}`}
            ${row("scout", "Scouts")}
            ${row("transport", "Transports")}
            ${row("etac", "ETACs")}
            ${row("starbase", "Starbases")}
          </tbody>
        </table>
      </div>`;
  }

  _fleetsHTML(st, fleets) {
    const idle = fleets.filter(isFleetIdle);
    const transit = fleets.filter((f) => f.in_transit);
    let rows = fleets;
    if (this.fleetFilter === "idle") rows = idle;
    if (this.fleetFilter === "transit") rows = transit;
    const detailed = this.fleetView !== "brief";
    const body = rows.length ? rows.map((f) => {
      const summary = f.ship_summary || shipSummary(f.ships);
      const idleNow = isFleetIdle(f);
      const mission = idleNow ? "Hold / Idle" : (f.order_text || f.mission_name || "—");
      const dest = idleNow ? "—" : `(${f.tx},${f.ty})`;
      const eta = f.eta == null || idleNow ? "—" : `${f.eta} yr`;
      return `<tr class="roster-row${idleNow ? " is-idle" : ""}" data-jump-fleet="${f.number}" data-x="${f.x}" data-y="${f.y}">
        <td>Fleet ${f.number}</td>
        <td class="coords">(${f.x},${f.y})</td>
        <td>${esc(summary) || "—"}</td>
        <td class="${idleNow ? "mission-idle" : ""}">${esc(mission)}</td>
        <td>${dest}</td>
        <td>${eta}</td>
        ${detailed ? `<td>${f.speed ?? "—"}/${f.max_speed ?? "—"}</td><td>${f.roe ?? "—"}</td><td>${f.tt_loaded ? f.tt_loaded + " armies" : "—"}</td>` : `<td>${f.roe ?? "—"}</td>`}
      </tr>`;
    }).join("") : `<tr><td colspan="9" class="muted">No fleets match this filter.</td></tr>`;
    return `
      <h3>${this.fleetView === "location" ? "Fleet Location / ETA Report" : (detailed ? "Detailed / Full Fleet Report" : "Brief Fleet Report")}</h3>
      <div class="filter-pills">
        ${this._pill("fleetFilter", "all", `All (${fleets.length})`)}
        ${this._pill("fleetFilter", "idle", `Idle (${idle.length})`)}
        ${this._pill("fleetFilter", "transit", `In Transit (${transit.length})`)}
        ${this._pill("fleetView", "brief", "Brief")}
        ${this._pill("fleetView", "detailed", "Detailed / Full")}
        ${this._pill("fleetView", "location", "Location &amp; ETA")}
      </div>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead>
            <tr>
              <th>Fleet</th><th>Sector</th><th>Ships</th><th>Mission</th><th>Dest</th><th>ETA</th>
              ${detailed ? "<th>Spd/Max</th><th>ROE</th><th>Aboard</th>" : "<th>ROE</th>"}
            </tr>
          </thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  _worldsHTML(st, worlds) {
    const view = this.worldView;
    const body = worlds.length ? worlds.map((p) => {
      const dockN = p.stardock_count || 0;
      const dockBadge = dockN ? `<span class="dock-badge">${dockN} in dock</span>` : "";
      if (view === "brief") {
        return `<tr class="roster-row" data-jump-world="${p.x},${p.y}">
          <td>${esc(p.name)}</td><td class="coords">(${p.x},${p.y})</td>
          <td>${fmt(p.production)}</td><td>${p.potential ?? "—"}</td>
          <td>${fmt(p.stored)}</td><td>${p.armies ?? 0}</td><td>${p.batteries ?? 0}</td>
        </tr>`;
      }
      if (view === "build") {
        return `<tr class="roster-row" data-jump-world="${p.x},${p.y}">
          <td>${esc(p.name)} ${dockBadge}</td>
          <td class="coords">(${p.x},${p.y})</td>
          <td>${p.left ?? 0} / ${p.spend_cap ?? 0} pts</td>
          <td>${esc(p.queue_summary || "nothing")}</td>
          <td>${esc(p.stardock_summary || "empty")}</td>
        </tr>`;
      }
      return `<tr class="roster-row" data-jump-world="${p.x},${p.y}">
        <td>${esc(p.name)} ${dockBadge}</td>
        <td class="coords">(${p.x},${p.y})</td>
        <td>${fmt(p.production)} / ${p.potential ?? "—"} (${p.efficiency ?? "—"}%)</td>
        <td>${fmt(p.stored)}</td>
        <td>${p.armies ?? 0}</td><td>${p.batteries ?? 0}</td>
        <td>${esc(p.stardock_summary || "empty")}</td>
        <td>${esc(p.queue_summary || "nothing")}${p.queue_count ? ` (${p.queue_count})` : ""}</td>
        <td>${p.has_base ? "Yes" : "No"}</td>
      </tr>`;
    }).join("") : `<tr><td colspan="9" class="muted">You own no worlds.</td></tr>`;
    const heads = {
      brief: "<th>Planet</th><th>Loc</th><th>Cur</th><th>Max</th><th>Points</th><th>Arm</th><th>GB</th>",
      build: "<th>Planet</th><th>Loc</th><th>Spend</th><th>Building</th><th>Stardock</th>",
      detailed: "<th>Planet</th><th>Loc</th><th>Production</th><th>Stored</th><th>Arm</th><th>GB</th><th>Stardock</th><th>Building</th><th>Base</th>",
    };
    const title = view === "build"
      ? "Planet Build / Commission / Stardock Report"
      : (view === "detailed" ? "Detailed Planet Report" : "Brief Planet Report");
    return `
      <h3>${title}</h3>
      <div class="filter-pills">
        ${this._pill("worldView", "brief", "Brief")}
        ${this._pill("worldView", "detailed", "Detailed")}
        ${this._pill("worldView", "build", "Build &amp; Stardock")}
      </div>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead><tr>${heads[view]}</tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  _starbasesHTML(bases) {
    const body = bases.length ? bases.map((b) => {
      const dest = b.moving && (b.tx !== b.x || b.ty !== b.y) ? `(${b.tx},${b.ty})` : "—";
      const eta = b.eta == null ? "—" : `${b.eta} yr`;
      return `<tr class="roster-row" data-jump-base="${b.number}" data-x="${b.x}" data-y="${b.y}">
        <td>Starbase ${b.number}</td>
        <td class="coords">(${b.x},${b.y})</td>
        <td>${dest}</td>
        <td>${esc(b.order_text || (b.moving ? "Moving" : "Holding"))}</td>
        <td>${b.in_orbit ? (b.planet ? "Orbiting " + esc(b.planet) : "In orbit") : "—"}</td>
        <td>${eta}</td>
      </tr>`;
    }).join("") : `<tr><td colspan="6" class="muted">You have no commissioned starbases.</td></tr>`;
    return `
      <h3>Starbase Report</h3>
      <p class="fineprint">EC1 Starbase Menu — list and review. Click a row to open its command panel.</p>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead><tr><th>Base</th><th>Location</th><th>Destination</th><th>Orders</th><th>Orbit</th><th>ETA</th></tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  _databaseHTML(st) {
    const planets = st.planets || [];
    let rows = planets.slice();
    const filter = this.dbFilter;
    if (filter === "yours") rows = rows.filter((p) => p.relation === "yours");
    else if (filter === "enemy") rows = rows.filter((p) => p.relation === "enemy");
    else if (filter === "neutral") rows = rows.filter((p) => p.relation === "neutral");
    else if (filter === "unowned") rows = rows.filter((p) => p.relation === "unowned");
    else if (filter === "unexplored") rows = rows.filter((p) => p.relation === "unexplored" || !p.explored);
    else if (filter === "empire" && this.dbEmpire) {
      const id = Number(this.dbEmpire);
      rows = rows.filter((p) => p.owner === id);
    }
    const sort = this.dbSort;
    if (sort === "empire") rows.sort((a, b) => (a.owner || 0) - (b.owner || 0) || a.x - b.x);
    else if (sort === "potential") rows.sort((a, b) => (b.potential ?? -1) - (a.potential ?? -1));
    else if (sort === "range") rows.sort((a, b) => (a.range_from_home ?? 0) - (b.range_from_home ?? 0));
    else rows.sort((a, b) => a.y - b.y || a.x - b.x);
    const others = (st.empires || st.diplomacy?.standings || []).filter((s) => !s.yours);
    const options = [`<option value="">Specific empire…</option>`]
      .concat(others.map((s) => `<option value="${s.id}"${String(s.id) === String(this.dbEmpire) ? " selected" : ""}>${esc(s.name)}</option>`))
      .join("");
    const body = rows.length ? rows.map((p) => {
      const rel = p.relation || (p.yours ? "yours" : (p.explored ? "unknown" : "unexplored"));
      return `<tr class="roster-row" data-jump-world="${p.x},${p.y}">
        <td class="coords">(${p.x},${p.y})</td>
        <td>${esc(p.explored ? (p.name || "Unknown") : "unexplored")}</td>
        <td>${esc(rel)}</td>
        <td>${esc(p.owner_name || (p.explored ? "—" : "—"))}</td>
        <td>${p.potential == null ? "?" : p.potential}</td>
        <td>${p.production == null ? (p.explored ? "?" : "—") : fmt(p.production)}</td>
        <td>${p.seen_year || "—"}</td>
        <td>${p.range_from_home ?? "—"}</td>
      </tr>`;
    }).join("") : `<tr><td colspan="8" class="muted">No planets match.</td></tr>`;
    const counts = {
      all: planets.length,
      yours: planets.filter((p) => p.relation === "yours").length,
      enemy: planets.filter((p) => p.relation === "enemy").length,
      neutral: planets.filter((p) => p.relation === "neutral").length,
      unowned: planets.filter((p) => p.relation === "unowned").length,
      unexplored: planets.filter((p) => p.relation === "unexplored" || !p.explored).length,
    };
    return `
      <h3>Total Planet Database</h3>
      <p class="fineprint">EC1 Main Menu T — every system your fleets have reported, plus unexplored markers. Fog of war still hides unseen details.</p>
      <div class="filter-pills">
        ${this._pill("dbFilter", "all", `All (${counts.all})`)}
        ${this._pill("dbFilter", "yours", `Yours (${counts.yours})`)}
        ${this._pill("dbFilter", "enemy", `Enemy (${counts.enemy})`)}
        ${this._pill("dbFilter", "neutral", `Neutral (${counts.neutral})`)}
        ${this._pill("dbFilter", "unowned", `Unowned (${counts.unowned})`)}
        ${this._pill("dbFilter", "unexplored", `Unexplored (${counts.unexplored})`)}
        ${this._pill("dbSort", "location", "Sort: Location")}
        ${this._pill("dbSort", "range", "Range")}
        ${this._pill("dbSort", "empire", "Empire")}
        ${this._pill("dbSort", "potential", "Max production")}
      </div>
      <label class="db-empire-filter">Specific empire
        <select data-db-empire>${options}</select>
      </label>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead><tr><th>Loc</th><th>Name</th><th>Relation</th><th>Owner</th><th>Pot</th><th>Prod</th><th>Seen</th><th>Range</th></tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  _rankingsHTML(st) {
    const rows = (st.empires || st.diplomacy?.standings || []).slice();
    const sort = this.rankSort;
    if (sort === "planets") rows.sort((a, b) => (b.planets || 0) - (a.planets || 0) || a.id - b.id);
    else if (sort === "production") rows.sort((a, b) => (b.production || 0) - (a.production || 0) || a.id - b.id);
    else rows.sort((a, b) => a.id - b.id);
    const body = rows.map((s) => {
      const rel = s.yours || s.relation === "you" ? "You" : (s.relation || "—");
      return `<tr class="roster-row ${s.yours ? "yours" : ""} ${s.status === "Defeated" || s.status === "idle" ? "dead" : ""}" data-filter-empire="${s.id}">
        <td>${s.id}</td>
        <td>${esc(s.name)}${s.rogue && !s.yours ? ' <span class="muted">Rogues</span>' : ""}</td>
        ${st.planet_names || st.empire?.planet_names ? `<td>${s.capital ? esc(s.capital) : '<span class="muted">—</span>'}</td>` : ""}
        <td>${s.planets ?? "—"} <span class="muted">(${s.planets_prev ?? s.planets ?? "—"})</span></td>
        <td>${fmt(s.production)} <span class="muted">(${s.production_prev ?? fmt(s.production)})</span></td>
        <td>${esc(s.status || "—")}</td>
        <td>${esc(rel)}</td>
      </tr>`;
    }).join("");
    return `
      <h3>Rankings / Other Empires</h3>
      <p class="fineprint">EC1 General Menu O. Previous year's figures are in parentheses. Declare enemies or send mail from Diplomacy &amp; Intel.</p>
      <div class="filter-pills">
        ${this._pill("rankSort", "id", "Sort: ID")}
        ${this._pill("rankSort", "planets", "Planets")}
        ${this._pill("rankSort", "production", "Production")}
      </div>
      <div class="table-wrap">
        <table class="standings roster-table">
          <thead><tr><th>ID</th><th>Empire</th>${st.planet_names || st.empire?.planet_names ? '<th>Capital</th>' : ''}<th>Planets</th><th>Production</th><th>Status</th><th>Relation</th></tr></thead>
          <tbody>${body}</tbody>
        </table>
      </div>`;
  }

  _jump(sel) {
    this.onJump?.(sel);
  }

  _onChange(e) {
    const sel = e.target.closest("[data-db-empire]");
    if (!sel) return;
    this.dbEmpire = sel.value;
    if (this.dbEmpire) this.dbFilter = "empire";
    else if (this.dbFilter === "empire") this.dbFilter = "all";
    this.render();
  }

  _onClick(e) {
    const tab = e.target.closest("[data-tab]");
    if (tab) {
      this.tab = tab.dataset.tab;
      this.render();
      return;
    }
    const pill = e.target.closest("[data-pill]");
    if (pill) {
      this[pill.dataset.pill] = pill.dataset.value;
      this.render();
      return;
    }
    const fleet = e.target.closest("[data-jump-fleet]");
    if (fleet) {
      this._jump({ type: "fleet", number: Number(fleet.dataset.jumpFleet), x: Number(fleet.dataset.x), y: Number(fleet.dataset.y) });
      return;
    }
    const base = e.target.closest("[data-jump-base]");
    if (base) {
      this._jump({ type: "starbase", number: Number(base.dataset.jumpBase), x: Number(base.dataset.x), y: Number(base.dataset.y) });
      return;
    }
    const world = e.target.closest("[data-jump-world]");
    if (world) {
      const [x, y] = world.dataset.jumpWorld.split(",").map(Number);
      this._jump({ type: "planet", x, y });
      return;
    }
    const emp = e.target.closest("[data-filter-empire]");
    if (emp) {
      this.tab = "database";
      this.dbFilter = "empire";
      this.dbEmpire = emp.dataset.filterEmpire;
      this.render();
    }
  }
}

function fmt(n) {
  if (n == null || n === "") return "—";
  const x = Number(n);
  if (Number.isNaN(x)) return "—";
  return Number.isInteger(x) ? String(x) : x.toFixed(1);
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
