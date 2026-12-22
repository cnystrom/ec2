// Side command drawer: planet and fleet panels.

import * as api from "./api.js";
import { flagshipKind } from "./assets.js";
import { isFleetIdle, objectsInSector, shipEntries, shipSummary } from "./roster.js";

const UNIT_ORDER = ["scout", "destroyer", "cruiser", "battleship", "transport", "etac", "starbase", "army", "battery"];

export class CommandPanel {
  constructor({ root, onOrderMode, onToast, onRefresh, onSelectFleet, onOpenRoster, assets }) {
    this.root = root;
    this.assets = assets;
    this.onOrderMode = onOrderMode;
    this.onToast = onToast;
    this.onRefresh = onRefresh;
    this.onSelectFleet = onSelectFleet;
    this.onOpenRoster = onOpenRoster;
    this.state = null;
    this.selection = null;
    this.root.addEventListener("input", (e) => this._onInput(e));
    this.root.addEventListener("click", (e) => this._onClick(e));
    this.root.addEventListener("change", (e) => this._onInput(e));
    this.root.addEventListener("submit", (e) => this._onSubmit(e));
  }

  setState(state) {
    this.state = state;
    this.render();
  }

  setSelection(sel) {
    this.selection = sel;
    this.render();
  }

  render() {
    const st = this.state;
    const sel = this.selection;
    if (!st) {
      this.root.innerHTML = `<p class="muted">Loading the galaxy…</p>`;
      return;
    }
    if (!sel) {
      this.root.innerHTML = this._empireSummary(st);
      return;
    }
    if (sel.type === "fleet") {
      const f = st.fleets.find((x) => x.number === sel.number);
      this.root.innerHTML = this._withStrip(st, sel, f ? this._fleetHTML(st, f) : `<p class="muted">Fleet not found.</p>`);
      return;
    }
    if (sel.type === "starbase") {
      const b = (st.bases || []).find((x) => x.number === sel.number);
      this.root.innerHTML = this._withStrip(st, sel, b ? this._starbaseHTML(st, b) : `<p class="muted">Starbase not found.</p>`);
      return;
    }
    const planet = st.planets.find((p) => p.x === sel.x && p.y === sel.y);
    if (planet) {
      this.root.innerHTML = this._withStrip(st, sel, this._planetHTML(st, planet));
      return;
    }
    this.root.innerHTML = this._withStrip(st, sel, this._sectorHTML(st, sel));
  }

  _withStrip(st, sel, html) {
    return (this._sectorStrip(st, sel) || "") + html;
  }

  _sectorStrip(st, sel) {
    if (!sel || sel.x == null || sel.y == null) return "";
    const items = objectsInSector(st, sel.x, sel.y);
    if (items.length < 2) return "";
    const pills = items.map((it) => {
      const active = it.type === sel.type && (it.type === "planet" || Number(it.number) === Number(sel.number));
      let data = `data-jump="${it.x},${it.y}"`;
      if (it.type === "fleet") data = `data-act="select-fleet" data-fleet="${it.number}" data-x="${it.x}" data-y="${it.y}"`;
      if (it.type === "starbase") data = `data-act="select-base" data-base="${it.number}" data-x="${it.x}" data-y="${it.y}"`;
      return `<button type="button" class="btn slim sector-pill${active ? " active" : ""}" ${data}>${esc(it.label)}</button>`;
    }).join("");
    return `<div class="sector-switcher"><div class="kicker">In Sector (${sel.x},${sel.y})</div><div class="row">${pills}</div></div>`;
  }

  _empireSummary(st) {
    const e = st.empire;
    const worlds = st.planets.filter((p) => p.yours);
    return `
      <div class="kicker">Empire</div>
      <img class="emblem" src="./assets/emblems/player.png" alt="" width="64" height="64">
      <h2>${esc(e.name)}</h2>
      <p class="coords">Year ${st.year} · ${st.size}×${st.size} galaxy</p>
      <div class="kv" style="margin-top:12px">
        <span>Worlds</span><span>${e.planets}</span>
        <span>Production</span><span>${Math.round(e.production)}</span>
        <span>Fleets</span><span>${e.fleets}</span>
        <span>Starbases</span><span>${e.bases}</span>
        <span>Tax</span><span>${e.tax}%</span>
      </div>
      <hr class="divider">
      <h3>Your worlds</h3>
      ${worlds.map((p) => `
        <button type="button" class="btn wide roster-item" data-jump="${p.x},${p.y}">
          ${esc(p.name)} <span class="coords">(${p.x},${p.y})</span>
        </button>`).join("") || `<p class="muted">You own no worlds.</p>`}
      <h3>Your fleets</h3>
      ${(st.fleets || []).map((f) => {
        const idle = isFleetIdle(f);
        const summary = f.ship_summary || shipSummary(f.ships);
        const mission = idle ? "Idle" : (f.order_text || f.mission_name || "On mission");
        return `
        <button type="button" class="btn wide roster-item" data-act="select-fleet" data-fleet="${f.number}" data-x="${f.x}" data-y="${f.y}">
          <span>Fleet ${f.number} <span class="coords">(${f.x},${f.y})</span></span>
          <span class="muted">${esc(summary)}</span>
          <span class="${idle ? "idle-badge" : "muted"}">${esc(mission)}</span>
        </button>`;
      }).join("") || `<p class="muted">No fleets in commission.</p>`}
      ${(st.bases || []).length ? `<h3>Your starbases</h3>` + (st.bases || []).map((b) => `
        <button type="button" class="btn wide roster-item" data-act="select-base" data-base="${b.number}" data-x="${b.x}" data-y="${b.y}">
          Starbase ${b.number} <span class="coords">(${b.x},${b.y})</span>
          <span class="muted">${esc(b.order_text || "")}</span>
        </button>`).join("") : ""}
      <button type="button" class="btn primary wide" data-act="open-roster" style="margin-top:12px">Open Full Roster</button>
      <p class="muted">Or select a sector, world, or fleet badge on the map.</p>
    `;
  }

  _sectorHTML(st, sel) {
    const off = sel.x < 1 || sel.y < 1 || sel.x > st.size || sel.y > st.size;
    return `
      <div class="kicker">Sector</div>
      <h2 class="coords">(${sel.x},${sel.y})</h2>
      <p>${off ? "Unknown Space — off the galactic map." : "Empty space. No solar system here."}</p>
    `;
  }

  _planetHTML(st, p) {
    if (!p.yours) {
      const style = this.assets ? this.assets.planetStyle(p) : (p.explored ? (p.owner ? "terran" : "unowned") : "unknown");
      return `
        <div class="kicker">${p.explored ? (p.owner ? "Alien world" : "Unowned world") : "Unexplored system"}</div>
        <img class="portrait" src="./assets/planets/${style}.png" alt="" width="160" height="160" onerror="this.style.display='none'">
        <h2>${esc(p.name || "Unknown")}</h2>
        <p class="coords">Sector (${p.x},${p.y})</p>
        <div class="kv" style="margin-top:12px">
          <span>Owner</span><span>${esc(p.owner_name || (p.explored ? "Unowned" : "Unknown"))}</span>
          <span>Potential</span><span>${p.potential == null ? "?" : p.potential}</span>
          <span>Production</span><span>${p.production == null ? "?" : p.production}</span>
        </div>
        <p class="muted">${p.explored ? "Order a fleet to this system to scout, colonize, or invade." : "A system is here, but you have not scouted it yet."}</p>
      `;
    }
    const units = indexUnits(st);
    const queueRows = UNIT_ORDER.map((key) => {
      const u = units[key];
      if (!u) return "";
      const qty = p.queue?.[key] || 0;
      const icon = u.is_ship || key === "starbase" ? `./assets/ships/${key === "starbase" ? "starbase" : key}-64.png` : "";
      return `<div class="build-row" data-unit="${key}">
        <div class="name-cell">${icon ? `<img class="unit-icon" src="${icon}" alt="" width="28" height="28" onerror="this.style.display='none'">` : ""}<div><div class="name">${esc(u.plural)}</div><div class="cost">${u.cost} pts</div></div></div>
        <div class="stepper">
          <button type="button" data-act="build-dec" data-unit="${key}">−</button>
          <span class="qty">${qty}</span>
          <button type="button" data-act="build-inc" data-unit="${key}">+</button>
        </div>
      </div>`;
    }).join("");
    const dock = p.stardock || {};
    const dockChips = shipEntries(dock, st).filter(([, n]) => n > 0)
      .map(([k, n]) => `<label class="chip"><input type="checkbox" data-dock="${k}" data-max="${n}" checked> <img class="unit-icon" src="./assets/ships/${k}-64.png" alt="" width="20" height="20" onerror="this.style.display='none'"> ${n} ${esc(labelUnit(st, k, n))}</label>`)
      .join("");
    const roes = (st.catalog?.roe || []).map((r) => `<option value="${r.value}">${r.value} — ${esc(r.label)}</option>`).join("");
    const style = this.assets ? this.assets.planetStyle(p) : (p.is_home ? "homeworld" : "terran");
    return `
      <div class="kicker">${p.is_home ? "Homeworld" : "Colony"}</div>
      <img class="portrait" src="./assets/planets/${style}.png" alt="" width="160" height="160" onerror="this.style.display='none'">
      <h2>${esc(p.name)}</h2>
      <p class="coords">Sector (${p.x},${p.y})</p>
      ${this.state?.planet_names || this.state?.empire?.planet_names ? `
      <details class="rename-world">
        <summary>Rename world</summary>
        <form class="name-prompt rename-form" data-x="${p.x}" data-y="${p.y}">
          <label class="visually-hidden" for="rename-input">World name</label>
          <input id="rename-input" name="name" maxlength="20" required value="${esc(p.name)}">
          <button type="submit" class="btn slim primary">Rename</button>
        </form>
      </details>` : ""}
      <div class="kv" style="margin-top:10px">
        <span>Production</span><span>${fmt(p.production)} / ${p.potential}</span>
        <span>Stored points</span><span>${fmt(p.stored)}</span>
        <span>Armies on world</span><span class="emphasis">${p.armies}</span>
        <span>Ground batteries</span><span class="emphasis">${p.batteries}</span>
        <span>Starbase in orbit</span><span>${p.has_base ? "Yes" : "No"}</span>
      </div>
      <hr class="divider">
      <h3>Empire tax rate</h3>
      <div class="roe-box">
        <label for="tax-slider" class="visually-hidden">Empire tax rate</label>
        <input type="range" min="0" max="100" value="${st.empire.tax}" data-act="tax" id="tax-slider">
        <div class="roe-label"><span id="tax-val">${st.empire.tax}%</span></div>
        <p class="fineprint">Tax is empire-wide. Production grows at or below 65% (70% with a starbase) and declines above it.</p>
      </div>
      <hr class="divider">
      <h3>Build queue</h3>
      <div class="budget"><span>Spend cap ${p.spend_cap}</span><span class="left">${p.left} left</span></div>
      <div class="build-list">${queueRows}</div>
      <hr class="divider">
      <h3>Stardock</h3>
      ${dockChips || '<p class="muted">No completed ships waiting. Ordered ships arrive after you end the turn.</p>'}
      ${Object.values(dock).some((n) => n > 0 && /* ships */ true) ? `
        <div class="roe-box" style="margin-top:10px">
          <label>Rules of engagement
            <select id="commission-roe">${roes.replace('value="6"', 'value="6" selected')}</select>
          </label>
          <p class="fineprint roe-live" id="commission-roe-label">${roeLabel(st, 6)}</p>
          <button type="button" class="btn primary wide" data-act="commission" data-x="${p.x}" data-y="${p.y}">Commission fleet</button>
          ${dock.starbase > 0 ? `<button type="button" class="btn wide" data-act="commission-base" data-x="${p.x}" data-y="${p.y}">Commission starbase (${dock.starbase})</button>` : ""}
        </div>` : ""}
      ${this._planetBasesHTML(st, p)}
    `;
  }

  _planetBasesHTML(st, p) {
    const bases = (st.bases || []).filter((b) => b.x === p.x && b.y === p.y);
    if (!bases.length) return "";
    return `<hr class="divider"><h3>Starbases in orbit</h3>` + bases.map((b) => `
      <div class="row" style="margin-top:6px">
        <button type="button" class="btn slim" data-act="select-base" data-base="${b.number}" data-x="${b.x}" data-y="${b.y}">Starbase ${b.number}</button>
        <span class="fineprint">${esc(b.order_text)}</span>
      </div>`).join("");
  }

  _fleetHTML(st, f) {
    const ships = shipEntries(f.ships, st).filter(([, n]) => n > 0)
      .map(([k, n]) => `<span class="chip"><img class="unit-icon" src="./assets/ships/${k}-64.png" alt="" width="20" height="20" onerror="this.style.display='none'"> ${n} ${esc(labelUnit(st, k, n))}</span>`).join("") || "<span class='muted'>No ships</span>";
    const flag = flagshipKind(f);
    const roeOpts = (st.catalog?.roe || []).map((r) =>
      `<option value="${r.value}" ${r.value === f.roe ? "selected" : ""}>${r.value} — ${esc(r.label)}</option>`
    ).join("");
    const missions = (st.catalog?.missions || []).filter((m) => f.allowed_missions?.includes(m.id));
    const missionBtns = missions.map((m) => `
      <button type="button" class="btn ${f.mission === m.id ? "active" : ""}"
        data-act="mission" data-mission="${m.id}" data-fleet="${f.number}"
        data-needs-target="${m.needs_target ? "1" : "0"}" data-needs-world="${m.needs_world ? "1" : "0"}"
        data-name="${esc(m.name)}">${esc(shortMission(m.name))}</button>
    `).join("");
    return `
      <div class="kicker">Fleet</div>
      <img class="portrait ship-portrait" src="./assets/ships/${flag}.png" alt="" width="160" height="160" onerror="this.style.display='none'">
      <h2>Fleet ${f.number}</h2>
      <p class="coords">Sector (${f.x},${f.y}) · speed ${f.speed || 0}/${f.max_speed}</p>
      <div class="ships">${ships}</div>
      <p class="fineprint">
        ${f.armies || f.tt_loaded ? `<strong>${f.tt_loaded}</strong> troop transport${f.tt_loaded === 1 ? "" : "s"} loaded with <strong>${f.armies || f.tt_loaded}</strong> arm${(f.armies || f.tt_loaded) === 1 ? "y" : "ies"}. ${f.tt_empty ? f.tt_empty + " empty." : ""}` : (f.tt_empty ? `${f.tt_empty} empty troop transport${f.tt_empty === 1 ? "" : "s"} (no armies loaded).` : "")}
        ${f.mixed_bonus ? `<span class="mixed-badge">${esc(f.mixed_bonus_label)} mixed fleet</span>` : ""}
      </p>
      <div class="kv">
        <span>Current order</span><span>${esc(f.order_text)}</span>
        <span>ETA</span><span>${f.eta ? f.eta + " year" + (f.eta === 1 ? "" : "s") : "—"}</span>
        <span>Combat strength</span><span>${f.strength != null ? fmt(f.strength) : "—"}${f.mixed_bonus ? " (" + esc(f.mixed_bonus_label) + ")" : ""}</span>
      </div>
      <hr class="divider">
      <h3>Rules of engagement</h3>
      <div class="roe-box">
        <label for="fleet-roe" class="visually-hidden">Rules of engagement</label>
        <input type="range" min="0" max="10" value="${f.roe}" data-act="fleet-roe" data-fleet="${f.number}" id="fleet-roe" ${f.combat ? "" : "disabled"}>
        <div class="roe-label" id="fleet-roe-label">${f.roe} — ${esc(f.roe_label)}</div>
        <p class="fineprint">${esc(st.catalog?.roe_note || "")}</p>
      </div>
      <div style="display:none"><select id="roe-ref">${roeOpts}</select></div>
      <hr class="divider">
      <h3>Orders</h3>
      <p class="fineprint">Choose a mission, then click a sector on the map. You can change or cancel before ending the turn.</p>
      <div class="mission-grid">${missionBtns}</div>
      ${f.mission ? `
        <div class="roe-box" style="margin-top:10px">
          <label>Cruise speed
            <input type="range" min="1" max="${f.max_speed}" value="${f.speed || f.max_speed}" data-act="fleet-speed" data-fleet="${f.number}">
          </label>
          <div class="roe-label" id="fleet-speed-label">${f.speed || f.max_speed} / ${f.max_speed}</div>
        </div>` : ""}
      <div class="row" style="margin-top:10px">
        <button type="button" class="btn danger wide" data-act="cancel-order" data-fleet="${f.number}">Cancel order</button>
      </div>
      ${this._groundHTML(st, f)}
      ${this._manageHTML(st, f)}
    `;
  }

  _groundHTML(st, f) {
    const planet = (st.planets || []).find((p) => p.x === f.x && p.y === f.y && p.yours);
    if (!planet) return "";
    const canLoad = (f.tt_empty || 0) > 0 && (planet.armies || 0) > 0;
    const canUnload = (f.tt_loaded || 0) > 0;
    if (!canLoad && !canUnload) {
      return `<hr class="divider"><h3>Ground operations</h3>
        <p class="fineprint">This world has <strong>${planet.armies}</strong> armies and <strong>${planet.batteries}</strong> ground batteries. ${f.ships?.transport ? "Load armies onto empty transports, or unload here." : "Bring troop transports to load or unload armies."}</p>`;
    }
    return `
      <hr class="divider">
      <h3>Ground operations</h3>
      <p class="fineprint">World armies: <strong>${planet.armies}</strong> · Ground batteries: <strong>${planet.batteries}</strong> · Loaded on this fleet: <strong>${f.tt_loaded || 0}</strong> · Empty transports: <strong>${f.tt_empty || 0}</strong></p>
      <div class="ground-box">
        ${canLoad ? `<button type="button" class="btn primary" data-act="load" data-fleet="${f.number}">Load armies (${Math.min(f.tt_empty, planet.armies)})</button>` : ""}
        ${canUnload ? `<button type="button" class="btn" data-act="unload" data-fleet="${f.number}">Unload armies (${f.tt_loaded})</button>` : ""}
      </div>`;
  }

  _manageHTML(st, f) {
    const here = (st.fleets || []).filter((o) => o.number !== f.number && o.x === f.x && o.y === f.y);
    const others = (st.fleets || []).filter((o) => o.number !== f.number);
    const merge = here.map((o) =>
      `<button type="button" class="btn slim" data-act="merge" data-fleet="${f.number}" data-host="${o.number}">Merge into Fleet ${o.number}</button>`
    ).join("");
    const shipInputs = shipEntries(f.ships, st).filter(([, n]) => n > 0).map(([k, n]) =>
      `<label class="chip">${n} ${esc(labelUnit(st, k, n))}
        <input type="number" inputmode="numeric" min="0" max="${k === "transport" ? (f.tt_empty || n) : n}" value="0" data-split="${k}" style="width:3.5em" aria-label="Detach ${k}">
      </label>`
    ).join("");
    const loadedInput = (f.tt_loaded || 0) > 0
      ? `<label class="chip">${f.tt_loaded} loaded transports <input type="number" inputmode="numeric" min="0" max="${f.tt_loaded}" value="0" data-split="tt_loaded" style="width:3.5em" aria-label="Detach loaded transports"></label>`
      : "";
    return `
      <hr class="divider">
      <h3>Fleet management</h3>
      ${merge ? `<div class="mgmt-box">${merge}</div>` : `<p class="fineprint">Another fleet in this sector can merge or receive a transfer. Use Join to rendezvous with a distant fleet.</p>`}
      <p class="fineprint">Detach some ships into a new fleet (leave at least one behind):</p>
      <div class="mgmt-box">${shipInputs} ${loadedInput}</div>
      <button type="button" class="btn wide" data-act="split" data-fleet="${f.number}">Detach into new fleet</button>
      ${here.length ? `<p class="fineprint" style="margin-top:8px">Or transfer the selected ships into:</p>
        <div class="mgmt-box">${here.map((o) => `<button type="button" class="btn slim" data-act="transfer" data-fleet="${f.number}" data-host="${o.number}">Transfer to Fleet ${o.number}</button>`).join("")}</div>` : ""}
    `;
  }

  _starbaseHTML(st, b) {
    const planet = (st.planets || []).find((p) => p.x === b.x && p.y === b.y);
    return `
      <div class="kicker">Starbase</div>
      <img class="portrait ship-portrait" src="./assets/ships/starbase.png" alt="" width="160" height="160" onerror="this.style.display='none'">
      <h2>Starbase ${b.number}</h2>
      <p class="coords">Sector (${b.x},${b.y})${b.in_orbit ? " · in orbit" : ""}</p>
      <div class="kv">
        <span>Current order</span><span>${esc(b.order_text)}</span>
        <span>ETA</span><span>${b.eta ? b.eta + " year" + (b.eta === 1 ? "" : "s") : "—"}</span>
        <span>World</span><span>${planet ? esc(planet.name) : "Open space"}</span>
      </div>
      <hr class="divider">
      <h3>Orders</h3>
      <p class="fineprint">Starbases move one sector per year. Guard a sector by moving there — they defend whatever world they orbit.</p>
      <div class="mission-grid">
        <button type="button" class="btn" data-act="base-move" data-base="${b.number}" data-name="Move Starbase">Move / Guard Sector</button>
        ${b.moving ? `<button type="button" class="btn danger" data-act="base-halt" data-base="${b.number}">Halt</button>` : ""}
      </div>
    `;
  }

  async _onInput(e) {
    const t = e.target;
    const act = t.dataset.act;
    try {
      if (act === "tax") {
        const val = Number(t.value);
        const label = this.root.querySelector("#tax-val");
        if (label) label.textContent = val + "%";
        if (e.type === "change" || e.type === "input" && this._taxWait) {
          clearTimeout(this._taxWait);
        }
        this._taxWait = setTimeout(async () => {
          await api.setTax(val);
          await this.onRefresh();
        }, e.type === "change" ? 0 : 200);
      } else if (act === "fleet-speed") {
        const fleet = Number(t.dataset.fleet);
        const speed = Number(t.value);
        const label = this.root.querySelector("#fleet-speed-label");
        if (label) label.textContent = `${speed} / ${t.max}`;
        clearTimeout(this._spdWait);
        this._spdWait = setTimeout(async () => {
          await api.setSpeed(fleet, speed);
          await this.onRefresh();
        }, e.type === "change" ? 0 : 200);
      } else if (act === "fleet-roe") {
        const fleet = Number(t.dataset.fleet);
        const roe = Number(t.value);
        const label = this.root.querySelector("#fleet-roe-label");
        if (label) label.textContent = `${roe} — ${roeLabel(this.state, roe)}`;
        clearTimeout(this._roeWait);
        this._roeWait = setTimeout(async () => {
          await api.setRoe(fleet, roe);
          await this.onRefresh();
        }, e.type === "change" ? 0 : 200);
      }
      if (t.id === "commission-roe") {
        const lab = this.root.querySelector("#commission-roe-label");
        if (lab) lab.textContent = roeLabel(this.state, Number(t.value));
      }
    } catch (err) {
      this.onToast(err.message);
    }
  }

  async _onSubmit(e) {
    const form = e.target.closest("form.rename-form");
    if (!form) return;
    e.preventDefault();
    const name = String(new FormData(form).get("name") || "").trim();
    try {
      const r = await api.nameWorld(Number(form.dataset.x), Number(form.dataset.y), name);
      this.onToast(`${r.previous || "The world"} is now called ${r.name}.`);
      await this.onRefresh();
    } catch (err) {
      this.onToast(err.message);
    }
  }

  async _onClick(e) {
    const btn = e.target.closest("[data-act], [data-jump]");
    if (!btn) return;
    if (btn.dataset.jump) {
      const [x, y] = btn.dataset.jump.split(",").map(Number);
      this.onSelectFleet?.({ type: "planet", x, y });
      return;
    }
    const act = btn.dataset.act;
    try {
      if (act === "build-inc" || act === "build-dec") {
        const planet = this._selectedPlanet();
        if (!planet) return;
        const key = btn.dataset.unit;
        const cur = planet.queue?.[key] || 0;
        const next = act === "build-inc" ? cur + 1 : Math.max(0, cur - 1);
        await api.setBuild(planet.x, planet.y, key, next);
        await this.onRefresh();
      } else if (act === "commission") {
        const ships = {};
        this.root.querySelectorAll("[data-dock]").forEach((el) => {
          if (el.dataset.dock === "starbase") return;
          if (el.checked) ships[el.dataset.dock] = Number(el.dataset.max);
        });
        const roe = Number(this.root.querySelector("#commission-roe")?.value ?? 6);
        const f = await api.commission(Number(btn.dataset.x), Number(btn.dataset.y), ships, roe);
        this.onToast(`The ${ord(f.number)} Fleet has been commissioned.`);
        await this.onRefresh();
        this.onSelectFleet?.({ type: "fleet", number: f.number, x: f.x, y: f.y });
      } else if (act === "commission-base") {
        await api.commissionBase(Number(btn.dataset.x), Number(btn.dataset.y), 1);
        this.onToast("Starbase commissioned.");
        await this.onRefresh();
      } else if (act === "mission") {
        const fleet = Number(btn.dataset.fleet);
        const mission = Number(btn.dataset.mission);
        const needs = btn.dataset.needsTarget === "1";
        if (!needs) {
          await api.setOrder({ fleet, mission });
          this.onToast("Orders received.");
          await this.onRefresh();
        } else {
          this.onOrderMode({
            fleet,
            mission,
            name: btn.dataset.name,
            needsWorld: btn.dataset.needsWorld === "1",
          });
        }
      } else if (act === "cancel-order") {
        await api.cancelOrder(Number(btn.dataset.fleet));
        this.onToast("Orders cancelled.");
        await this.onRefresh();
      } else if (act === "load") {
        await api.loadArmies(Number(btn.dataset.fleet));
        this.onToast("Armies loaded onto troop transports.");
        await this.onRefresh();
      } else if (act === "unload") {
        await api.unloadArmies(Number(btn.dataset.fleet));
        this.onToast("Armies unloaded onto the world.");
        await this.onRefresh();
      } else if (act === "merge") {
        const result = await api.mergeFleets(Number(btn.dataset.fleet), Number(btn.dataset.host));
        this.onToast("Fleets merged.");
        await this.onRefresh();
        this.onSelectFleet?.({ type: "fleet", number: result.number, x: result.x, y: result.y });
      } else if (act === "split") {
        const ships = {};
        for (const input of this.root.querySelectorAll("[data-split]")) {
          const n = Number(input.value);
          if (n > 0) ships[input.dataset.split] = n;
        }
        const result = await api.splitFleet(Number(btn.dataset.fleet), ships);
        this.onToast(`The ${result.fleet?.number ?? "new"} Fleet has been formed.`);
        await this.onRefresh();
        if (result.fleet) this.onSelectFleet?.({ type: "fleet", number: result.fleet.number, x: result.fleet.x, y: result.fleet.y });
      } else if (act === "transfer") {
        const ships = {};
        for (const input of this.root.querySelectorAll("[data-split]")) {
          const n = Number(input.value);
          if (n > 0) ships[input.dataset.split] = n;
        }
        await api.transferShips(Number(btn.dataset.fleet), Number(btn.dataset.host), ships);
        this.onToast("Ships transferred.");
        await this.onRefresh();
      } else if (act === "select-fleet") {
        this.onSelectFleet?.({ type: "fleet", number: Number(btn.dataset.fleet), x: Number(btn.dataset.x), y: Number(btn.dataset.y) });
      } else if (act === "open-roster") {
        this.onOpenRoster?.();
      } else if (act === "select-base") {
        this.onSelectFleet?.({ type: "starbase", number: Number(btn.dataset.base), x: Number(btn.dataset.x), y: Number(btn.dataset.y) });
      } else if (act === "base-move") {
        this.onOrderMode({
          starbase: Number(btn.dataset.base),
          name: btn.dataset.name || "Move Starbase",
          needsTarget: true,
        });
      } else if (act === "base-halt") {
        await api.haltStarbase(Number(btn.dataset.base));
        this.onToast("Starbase holding position.");
        await this.onRefresh();
      }
    } catch (err) {
      this.onToast(err.message);
    }
  }

  _selectedPlanet() {
    const sel = this.selection;
    if (!sel || !this.state) return null;
    return this.state.planets.find((p) => p.x === sel.x && p.y === sel.y && p.yours);
  }
}

function indexUnits(st) {
  const out = {};
  for (const u of st.catalog?.units || []) out[u.key] = u;
  return out;
}
function labelUnit(st, key, n) {
  const u = indexUnits(st)[key];
  if (!u) return key;
  return n === 1 ? u.name : u.plural;
}
function roeLabel(st, v) {
  const r = (st.catalog?.roe || []).find((x) => x.value === Number(v));
  return r ? `${r.value} — ${r.label}` : String(v);
}
function shortMission(name) {
  return name.replace(" a World", "").replace(" a Sector", "").replace(" a Solar System", "")
    .replace(" (only)", "").replace("Another ", "").replace(" at Sector", "");
}
function fmt(n) {
  if (n == null) return "—";
  const x = Number(n);
  return Number.isInteger(x) ? String(x) : x.toFixed(1);
}
function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function ord(n) {
  const m = n % 100;
  if (m >= 11 && m <= 13) return n + "th";
  return n + ({ 1: "st", 2: "nd", 3: "rd" }[n % 10] || "th");
}
