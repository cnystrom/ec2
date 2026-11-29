// 2D tactical battle replay viewer. Uses Andy's ship sprites and emissive FX.
// FX compositing (from the art pack): un-premultiplied additive (`lighter`),
// beams fire from A to B with the emitter at x≈70, y=64 of the 512×128 sprite,
// scale x by dist/400 (y stays 1). Shield impact is ~20 px left of centre;
// rotate so the arc faces the incoming shot. Explosion/shield/warp scale and fade.

import { play as playSfx } from "./audio.js";
import { SHIP_CLASS_SCALE, emblemKeyForEmpire } from "./assets.js";

const SHIP_ORDER = ["scout", "destroyer", "cruiser", "battleship", "transport", "etac", "starbase"];
const CLASS_SCALE = { ...SHIP_CLASS_SCALE, army: 0.7, battery: 0.7 };
const MAX_ICONS = 8;

export class BattleReplay {
  constructor({ root, assets }) {
    this.root = root;
    this.assets = assets;
    this.battle = null;
    this.playing = false;
    this.speed = 1;
    this.raf = 0;
    this.t0 = 0;
    this.clock = 0;       // ms of timeline
    this.events = [];     // baked animation events
    this.duration = 0;
    this.ships = { attacker: [], defender: [] };
    this.particles = [];
    this.flashes = [];
    this.beams = [];
    this.outcomeAt = 0;
    this.shownOutcome = false;
    this._buildShell();
    this._bind();
  }

  _buildShell() {
    this.root.classList.add("battle-modal");
    this.root.hidden = true;
    this.root.setAttribute("role", "dialog");
    this.root.setAttribute("aria-modal", "true");
    this.root.setAttribute("aria-label", "Tactical battle replay");
    this.root.innerHTML = `
      <div class="battle-card panel">
        <header class="battle-head">
          <div class="battle-title">
            <h2 id="battle-heading">Tactical Replay</h2>
            <p class="muted" id="battle-sub"></p>
          </div>
          <button type="button" class="icon-btn" data-act="close" title="Close" aria-label="Close battle replay">×</button>
        </header>
        <canvas id="battle-canvas" width="960" height="540" aria-label="Battle animation"></canvas>
        <div class="battle-hud" id="battle-hud"></div>
        <div class="battle-controls">
          <button type="button" class="btn" data-act="play" id="btn-battle-play">Pause</button>
          <button type="button" class="btn" data-act="step">Step</button>
          <button type="button" class="btn" data-act="speed" id="btn-battle-speed">1x</button>
          <button type="button" class="btn" data-act="replay">Replay</button>
          <button type="button" class="btn ghost" data-act="close">Close</button>
        </div>
      </div>`;
    this.canvas = this.root.querySelector("#battle-canvas");
    this.ctx = this.canvas.getContext("2d");
    this.hud = this.root.querySelector("#battle-hud");
    this.heading = this.root.querySelector("#battle-heading");
    this.sub = this.root.querySelector("#battle-sub");
    this.playBtn = this.root.querySelector("#btn-battle-play");
    this.speedBtn = this.root.querySelector("#btn-battle-speed");
  }

  _bind() {
    this.root.addEventListener("click", (e) => {
      if (e.target === this.root) this.close();
      const btn = e.target.closest("[data-act]");
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === "close") this.close();
      else if (act === "play") this.toggle();
      else if (act === "step") this.step();
      else if (act === "speed") this.cycleSpeed();
      else if (act === "replay") this.rewind(true);
    });
    this._onKey = (e) => {
      if (this.root.hidden) return;
      const tag = (e.target && e.target.tagName || "").toLowerCase();
      const typing = tag === "input" || tag === "textarea" || tag === "select" || e.target?.isContentEditable;
      if (e.key === "Escape") { this.close(); return; }
      if (e.key === " " && !typing) { e.preventDefault(); this.toggle(); }
      if (e.key === "Tab") this._cycleFocus(e);
    };
    document.addEventListener("keydown", this._onKey);
    window.addEventListener("resize", () => this._resize());
  }

  open(battle) {
    if (!battle) return;
    this.battle = battle;
    this.root.hidden = false;
    const year = battle.year ?? "";
    const kind = (battle.kind || "battle").replace(/_/g, " ");
    const sec = battle.sector || {};
    this.heading.textContent = `${titleCase(kind)} Replay`;
    this.sub.textContent = `Year ${year}  ·  Sector (${sec.x ?? "?"},${sec.y ?? "?"})`;
    this._resize();
    const reduce = (() => { try { return window.matchMedia("(prefers-reduced-motion: reduce)").matches; } catch { return false; } })();
    this.rewind(false, { quiet: reduce });
    if (reduce) {
      this._quiet = true;
      this.clock = this.outcomeAt || this.duration || 0;
      this._apply(this.clock);
      this._quiet = false;
      this.playing = false;
      this._draw();
      this._renderHud?.();
    } else {
      this.playing = true;
      this.playBtn.textContent = "Pause";
      this.t0 = 0;
      this._loop();
    }
    this._trapFocus();
  }

  close() {
    this.playing = false;
    if (this.raf) cancelAnimationFrame(this.raf);
    this.raf = 0;
    this.root.hidden = true;
    this._releaseFocus();
  }

  _focusables() {
    return [...this.root.querySelectorAll("button, [href], input, select, textarea, [tabindex]:not([tabindex='-1'])")]
      .filter((el) => !el.disabled && !el.hidden && el.offsetParent !== null);
  }

  _trapFocus() {
    const list = this._focusables();
    (list[0] || this.root).focus?.();
  }

  _releaseFocus() {
    document.getElementById("btn-reports")?.focus?.();
  }

  _cycleFocus(e) {
    const list = this._focusables();
    if (!list.length) return;
    const first = list[0], last = list[list.length - 1];
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault(); last.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault(); first.focus();
    }
  }

  toggle() {
    if (this.clock >= this.duration) {
      this.rewind(true);
      return;
    }
    this.playing = !this.playing;
    this.playBtn.textContent = this.playing ? "Pause" : "Play";
    if (this.playing) {
      this.t0 = 0;
      this._loop();
    }
  }

  cycleSpeed() {
    this.speed = this.speed === 1 ? 2 : 1;
    this.speedBtn.textContent = `${this.speed}x`;
  }

  step() {
    this.playing = false;
    this.playBtn.textContent = "Play";
    const next = this.events.find((ev) => ev.t > this.clock + 16);
    this.clock = next ? next.t : this.duration;
    this._apply(this.clock);
    this._draw();
    this._renderHud();
  }

  rewind(autoplay = false, { quiet = false } = {}) {
    this._quiet = quiet;
    this._layout();
    this._bake();
    this.clock = 0;
    this.shownOutcome = false;
    this.particles = [];
    this.flashes = [];
    this.beams = [];
    this._lastClock = -1;
    this._apply(0);
    this._quiet = false;
    this.playing = !!autoplay;
    this.playBtn.textContent = this.playing ? "Pause" : "Play";
    this.t0 = 0;
    this._draw();
    this._renderHud();
    if (this.playing) this._loop();
  }

  _resize() {
    const card = this.root.querySelector(".battle-card");
    if (!card) return;
    const w = Math.max(320, Math.min(card.clientWidth - 8, 1100));
    const h = Math.max(220, Math.round(w * 0.56));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.canvas.style.width = w + "px";
    this.canvas.style.height = h + "px";
    this.canvas.width = Math.round(w * dpr);
    this.canvas.height = Math.round(h * dpr);
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    this.cssW = w;
    this.cssH = h;
    if (this.battle) {
      this._layout();
      this._draw();
    }
  }

  _layout() {
    const b = this.battle;
    const w = this.cssW || 960;
    const h = this.cssH || 540;
    this.ships.attacker = layoutSide(b.attacker?.ships || {}, "attacker", w, h);
    this.ships.defender = layoutSide(b.defender?.ships || {}, "defender", w, h);
    // Snapshot initial counts for HUD interpolation
    this.initial = {
      attacker: { ...(b.attacker?.ships || {}) },
      defender: { ...(b.defender?.ships || {}) },
    };
  }

  _bake() {
    const rounds = this.battle.rounds || [];
    const events = [];
    let t = 400; // warp-in
    events.push({ t: 0, type: "warp" });
    const volleyMs = 900;
    for (const [i, round] of rounds.entries()) {
      events.push({ t, type: "round-start", round, i });
      // Attacker volley then defender, unless scatter / ground
      const kind = round.kind || "volley";
      if (kind === "scatter") {
        events.push({ t: t + 200, type: "scatter", round });
        t += 700;
      } else {
        events.push({ t: t + 80, type: "volley", side: "attacker", round });
        events.push({ t: t + 280, type: "impact", side: "defender", round });
        events.push({ t: t + 420, type: "volley", side: "defender", round });
        events.push({ t: t + 620, type: "impact", side: "attacker", round });
        events.push({ t: t + volleyMs - 80, type: "losses", round });
        t += volleyMs;
      }
    }
    this.outcomeAt = t + 200;
    events.push({ t: this.outcomeAt, type: "outcome" });
    this.duration = this.outcomeAt + 1600;
    this.events = events;
  }

  _loop = (now) => {
    if (!this.playing) return;
    if (!this.t0) this.t0 = now;
    const dt = Math.min(48, (now - this.t0));
    this.t0 = now;
    this.clock = Math.min(this.duration, this.clock + dt * this.speed);
    this._apply(this.clock);
    this._draw();
    this._renderHud();
    if (this.clock >= this.duration) {
      this.playing = false;
      this.playBtn.textContent = "Play";
      return;
    }
    this.raf = requestAnimationFrame(this._loop);
  };

  _apply(clock) {
    // Reset ship aliveness from initial, then apply losses up to clock
    resetShips(this.ships.attacker, this.battle.attacker?.ships || {});
    resetShips(this.ships.defender, this.battle.defender?.ships || {});
    this.beams = this.beams.filter((b) => clock - b.start < b.life);
    this.flashes = this.flashes.filter((f) => clock - f.start < f.life);
    this.particles = this.particles.filter((p) => clock - p.start < p.life);

    let applied = -1;
    for (const ev of this.events) {
      if (ev.t > clock) break;
      if (ev.type === "volley" && ev._fired !== clock) {
        // spawn beams once per unique event time; use a mark
      }
      if (ev.type === "losses" || ev.type === "scatter") {
        applyRoundLosses(this.ships.attacker, ev.round.losses_attacker || ev.round.attacker_ships, ev.type === "scatter");
        applyRoundLosses(this.ships.defender, ev.round.losses_defender || ev.round.defender_ships, ev.type === "scatter");
        // Prefer explicit remaining counts when present
        if (ev.round.attacker_ships) setRemaining(this.ships.attacker, ev.round.attacker_ships);
        if (ev.round.defender_ships) setRemaining(this.ships.defender, ev.round.defender_ships);
        applied = ev.round.n;
      }
    }
    this.currentRound = applied;

    // Spawn one-shot FX for events that just crossed the clock since last frame
    const prev = this._lastClock ?? -1;
    for (const ev of this.events) {
      if (ev.t > prev && ev.t <= clock) {
        if (ev.type === "volley") {
          this._spawnVolley(ev.side, ev.round, ev.t);
          (!this._quiet) && playSfx(ev.side === "attacker" ? "laser-cyan" : "laser-crimson");
        }
        if (ev.type === "impact") {
          this._spawnImpact(ev.side, ev.round, ev.t);
          (!this._quiet) && playSfx("shield");
        }
        if (ev.type === "losses" || ev.type === "scatter") {
          this._spawnExplosions(ev.round, ev.t);
          (!this._quiet) && playSfx("explosion");
        }
        if (ev.type === "outcome") {
          this.shownOutcome = true;
          const label = String(this.battle?.outcome || this.battle?.outcome_label || "").toLowerCase();
          const lost = /defeat|destroyed|lost|defeat/.test(label);
          (!this._quiet) && playSfx(lost ? "defeat" : "victory");
        }
        if (ev.type === "warp") {
          this._spawnWarp(ev.t);
          (!this._quiet) && playSfx("warp");
        }
      }
    }
    this._lastClock = clock;
  }

  _spawnVolley(side, round, t) {
    const from = this.ships[side];
    const to = this.ships[side === "attacker" ? "defender" : "attacker"];
    const liveFrom = from.filter((s) => s.alive);
    const liveTo = to.filter((s) => s.alive);
    if (!liveFrom.length || !liveTo.length) return;
    const hits = side === "attacker" ? (round.attacker_hits || liveFrom.length) : (round.defender_hits || liveFrom.length);
    const n = Math.max(1, Math.min(12, hits || liveFrom.length));
    const fxKey = side === "attacker" ? "beam-friendly" : "beam-hostile";
    for (let i = 0; i < n; i++) {
      const a = liveFrom[i % liveFrom.length];
      const b = liveTo[(i * 3 + 1) % liveTo.length];
      const muzzle = muzzleOf(a);
      this.beams.push({
        ax: muzzle.x, ay: muzzle.y, bx: b.x, by: b.y,
        key: fxKey, start: t, life: 280, side,
      });
    }
  }

  _spawnImpact(side, round, t) {
    const target = this.ships[side].filter((s) => s.alive);
    const losses = side === "attacker" ? (round.losses_attacker || {}) : (round.losses_defender || {});
    const hits = side === "defender" ? (round.attacker_hits || 3) : (round.defender_hits || 3);
    const n = Math.max(1, Math.min(target.length, hits || 3));
    for (let i = 0; i < n; i++) {
      const s = target[i % target.length];
      // Incoming from the opposite side
      const fromX = side === "defender" ? s.x - 80 : s.x + 80;
      const angle = Math.atan2(s.y - s.y, s.x - fromX); // along +x or -x
      this.flashes.push({
        x: s.x, y: s.y, start: t, life: 520,
        incoming: side === "defender" ? 0 : Math.PI, // arc faces incoming: from left => 0
        kind: "shield",
      });
    }
  }

  _spawnExplosions(round, t) {
    for (const [side, losses] of [
      ["attacker", round.losses_attacker || {}],
      ["defender", round.losses_defender || {}],
    ]) {
      const lostKinds = Object.entries(losses).filter(([, n]) => n > 0);
      const pool = this.ships[side];
      let idx = 0;
      for (const [kind, n] of lostKinds) {
        const victims = pool.filter((s) => s.kind === kind || (kind === "army" && s.kind === "army"));
        for (let i = 0; i < n; i++) {
          const s = victims[victims.length - 1 - i] || pool[idx++ % Math.max(1, pool.length)];
          if (!s) continue;
          this.flashes.push({ x: s.x, y: s.y, start: t, life: 650, kind: "explosion" });
          // hull particles
          for (let p = 0; p < 10; p++) {
            const a = Math.random() * Math.PI * 2;
            const sp = 40 + Math.random() * 80;
            this.particles.push({
              x: s.x, y: s.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp,
              start: t, life: 400 + Math.random() * 300,
              color: p % 2 ? "#ffc857" : "#ff6b6b",
            });
          }
        }
      }
    }
  }

  _spawnWarp(t) {
    for (const side of ["attacker", "defender"]) {
      const mid = centroid(this.ships[side]);
      if (mid) this.flashes.push({ x: mid.x, y: mid.y, start: t, life: 700, kind: "warp" });
    }
  }

  _draw() {
    const ctx = this.ctx;
    const w = this.cssW || this.canvas.width;
    const h = this.cssH || this.canvas.height;
    ctx.clearRect(0, 0, w, h);

    // Backdrop
    const bg = this.assets.getBackdrop?.();
    if (bg) {
      const scale = Math.max(w / bg.width, h / bg.height);
      const bw = bg.width * scale, bh = bg.height * scale;
      ctx.globalAlpha = 0.85;
      ctx.drawImage(bg, (w - bw) / 2, (h - bh) / 2, bw, bh);
      ctx.globalAlpha = 1;
    } else {
      const g = ctx.createLinearGradient(0, 0, 0, h);
      g.addColorStop(0, "#070b16");
      g.addColorStop(1, "#10192e");
      ctx.fillStyle = g;
      ctx.fillRect(0, 0, w, h);
    }
    // Vignette
    const vg = ctx.createRadialGradient(w / 2, h / 2, h * 0.2, w / 2, h / 2, h * 0.75);
    vg.addColorStop(0, "rgba(0,0,0,0)");
    vg.addColorStop(1, "rgba(3,6,14,0.65)");
    ctx.fillStyle = vg;
    ctx.fillRect(0, 0, w, h);

    // Planet in the background when fighting over a world
    const planet = this.battle.planet;
    if (planet && (planet.name || planet.x != null)) {
      const style = this.battle.kind === "battle" && !planet.name ? "unowned" : (
        this.assets.planetStyle?.({
          explored: true,
          owner: planet.owner_before || 1,
          x: planet.x || 0,
          y: planet.y || 0,
          potential: 50,
        }) || "terran"
      );
      const img = this.assets.get(style) || this.assets.get("terran") || this.assets.get("unowned");
      if (img) {
        const size = Math.min(w, h) * 0.62;
        ctx.globalAlpha = 0.38;
        ctx.drawImage(img, (w - size) / 2, (h - size) / 2, size, size);
        ctx.globalAlpha = 1;
      }
    }

    // Warp-in fade for ships
    const warpT = Math.min(1, this.clock / 400);

    // Ships — attacker faces right (east = +π/2 from north), defender faces left (-π/2)
    drawSide(ctx, this.assets, this.ships.attacker, Math.PI / 2, warpT, this.clock);
    drawSide(ctx, this.assets, this.ships.defender, -Math.PI / 2, warpT, this.clock);

    // Beams (Andy's compositing)
    for (const beam of this.beams) {
      const age = this.clock - beam.start;
      if (age < 0 || age > beam.life) continue;
      const alpha = 1 - age / beam.life;
      drawBeam(ctx, this.assets.getFx?.(beam.key) || this.assets.get(beam.key), beam, alpha);
    }

    // Shield / explosion / warp flashes
    for (const f of this.flashes) {
      const age = this.clock - f.start;
      if (age < 0 || age > f.life) continue;
      const p = age / f.life;
      if (f.kind === "explosion") drawCenteredFx(ctx, this.assets.getFx?.("explosion") || this.assets.get("explosion"), f.x, f.y, 0.6 + 0.5 * p, 1 - p, 90);
      else if (f.kind === "warp") drawCenteredFx(ctx, this.assets.getFx?.("warp-arrival") || this.assets.get("warp-arrival"), f.x, f.y, 1.3 - 0.4 * p, 1 - p, 140);
      else drawShield(ctx, this.assets.getFx?.("shield-impact") || this.assets.get("shield-impact"), f, p);
    }

    // Particles
    ctx.save();
    ctx.globalCompositeOperation = "lighter";
    for (const p of this.particles) {
      const age = this.clock - p.start;
      if (age < 0 || age > p.life) continue;
      const u = age / p.life;
      ctx.globalAlpha = 1 - u;
      ctx.fillStyle = p.color;
      ctx.beginPath();
      ctx.arc(p.x + p.vx * (age / 1000), p.y + p.vy * (age / 1000), 2.2 * (1 - u * 0.5), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();

    // Outcome banner
    if (this.shownOutcome || this.clock >= this.outcomeAt) {
      drawBanner(ctx, w, h, this.battle.outcome_label || this.battle.outcome || "Resolved");
    }
  }

  _renderHud() {
    const b = this.battle;
    const a = b.attacker || {};
    const d = b.defender || {};
    const aCount = countShips(aliveRoster(this.ships.attacker), a.ships_after && this.shownOutcome ? a.ships_after : null);
    const dCount = countShips(aliveRoster(this.ships.defender), d.ships_after && this.shownOutcome ? d.ships_after : null);
    this.hud.innerHTML = `
      <div class="side left">
        ${emblemHTML(this.assets, a.emblem, a.empire_id, a.empire_name, true)}
        <div>
          <div class="who">${esc(a.empire_name || "Attacker")}</div>
          <div class="meta">ROE ${a.roe ?? "—"} ${mixedBadge(a)} · ${shipSummary(aCount)}</div>
        </div>
      </div>
      <div class="mid">${esc((b.kind || "battle").replace(/_/g, " "))} · ${this.currentRound > 0 ? "Exchange " + this.currentRound : "Contact"}</div>
      <div class="side right">
        <div>
          <div class="who">${esc(d.empire_name || "Defender")}</div>
          <div class="meta">ROE ${d.roe ?? "—"} ${mixedBadge(d)} · ${shipSummary(dCount)}</div>
        </div>
        ${emblemHTML(this.assets, d.emblem, d.empire_id, d.empire_name, false)}
      </div>`;
  }
}

function layoutSide(ships, side, w, h) {
  const left = side === "attacker";
  const colX = left ? w * 0.22 : w * 0.78;
  const entries = SHIP_ORDER
    .map((k) => [k, ships[k] || 0])
    .concat(Object.entries(ships).filter(([k]) => !SHIP_ORDER.includes(k) && k !== "armies" && (ships[k] || 0) > 0))
    .filter(([, n]) => n > 0);
  if (ships.army) entries.push(["army", ships.army]);
  if (ships.battery) entries.push(["battery", ships.battery]);
  const rows = [];
  for (const [kind, n] of entries) {
    const show = Math.min(MAX_ICONS, n);
    for (let i = 0; i < show; i++) rows.push({ kind, n, index: i, of: show, total: n });
  }
  if (ships.starbase && !entries.find(([k]) => k === "starbase")) {
    // already included via SHIP_ORDER
  }
  const out = [];
  const gap = Math.min(46, (h * 0.72) / Math.max(1, rows.length));
  const top = (h - gap * (rows.length - 1)) / 2;
  rows.forEach((row, i) => {
    const jitter = ((row.index % 2) ? 1 : -1) * (left ? -14 : 14);
    out.push({
      kind: row.kind,
      x: colX + jitter,
      y: top + i * gap,
      alive: true,
      fade: 1,
      heading: left ? Math.PI / 2 : -Math.PI / 2,
      total: row.total,
      index: row.index,
      of: row.of,
    });
  });
  return out;
}

function resetShips(list, initial) {
  for (const s of list) {
    s.alive = true;
    s.fade = 1;
  }
}

function setRemaining(list, roster) {
  const remain = { ...roster };
  // Keep the first N of each kind alive
  const used = {};
  for (const s of list) {
    const have = remain[s.kind] ?? 0;
    used[s.kind] = used[s.kind] || 0;
    if (used[s.kind] < have) {
      s.alive = true;
      used[s.kind]++;
    } else {
      s.alive = false;
    }
  }
}

function applyRoundLosses(list, losses, _scatter) {
  // If losses is a remaining roster (has same keys as ships), setRemaining handles it.
  // If it's a lost-count dict, mark that many dead from the end of each class.
  if (!losses) return;
}

function aliveRoster(list) {
  const out = {};
  for (const s of list) {
    if (!s.alive) continue;
    out[s.kind] = (out[s.kind] || 0) + 1;
    // last icon of a class may represent many
    if (s.index === s.of - 1 && s.total > s.of) {
      out[s.kind] += s.total - s.of;
    }
  }
  return out;
}

function countShips(roster) {
  return roster;
}

function shipSummary(roster) {
  const parts = SHIP_ORDER.filter((k) => roster[k]).map((k) => `${roster[k]} ${shortName(k)}`);
  for (const [k, n] of Object.entries(roster)) {
    if (!SHIP_ORDER.includes(k) && n) parts.push(`${n} ${shortName(k)}`);
  }
  return parts.join(", ") || "none";
}

function shortName(k) {
  return ({
    destroyer: "DD", cruiser: "CA", battleship: "BB", scout: "SC",
    transport: "TT", etac: "ET", starbase: "SB", army: "AR", battery: "GB",
  })[k] || k;
}

function mixedBadge(side) {
  if (side.mixed_bonus && side.mixed_bonus > 0) {
    return `<span class="mixed-badge">${esc(side.mixed_bonus_label || "+10%")} mixed</span>`;
  }
  return "";
}

function emblemHTML(assets, key, emp, name, left) {
  const slot = key || emblemKeyForEmpire(emp, emp === 1, name);
  const src = `./assets/emblems/${slot}-128.png`;
  return `<img class="emblem" src="${src}" alt="" width="36" height="36" onerror="this.style.display='none'">`;
}

function muzzleOf(ship) {
  // Nose points along heading (clockwise from north). Forward is (sin h, -cos h) in screen space.
  const dist = 18;
  return { x: ship.x + Math.sin(ship.heading) * dist, y: ship.y - Math.cos(ship.heading) * dist };
}

function drawSide(ctx, assets, ships, heading, warpT, clock) {
  for (const s of ships) {
    const img = assets.getMap?.(s.kind) || assets.get?.(s.kind);
    const size = 36 * (CLASS_SCALE[s.kind] || 0.9);
    let alpha = s.alive ? 1 : 0;
    // fade-out after death is handled by remaining=false immediately; soft fade via particles
    if (!s.alive) continue;
    const appear = Math.min(1, warpT);
    ctx.save();
    ctx.globalAlpha = appear;
    ctx.translate(s.x, s.y);
    ctx.rotate(heading);
    if (img) ctx.drawImage(img, -size / 2, -size / 2, size, size);
    else {
      ctx.fillStyle = "#6ee7ff";
      ctx.beginPath();
      ctx.moveTo(0, -size / 2);
      ctx.lineTo(size / 3, size / 2);
      ctx.lineTo(-size / 3, size / 2);
      ctx.closePath();
      ctx.fill();
    }
    ctx.restore();
    if (s.of === 1 && s.total > 1) {
      ctx.save();
      ctx.font = "700 11px Rajdhani, sans-serif";
      ctx.fillStyle = "#ffc857";
      ctx.textAlign = "center";
      ctx.fillText("×" + s.total, s.x, s.y + size * 0.55);
      ctx.restore();
    }
  }
}

function drawBeam(ctx, img, beam, alpha) {
  const dx = beam.bx - beam.ax;
  const dy = beam.by - beam.ay;
  const dist = Math.hypot(dx, dy) || 1;
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.globalAlpha = Math.max(0, alpha);
  ctx.translate(beam.ax, beam.ay);
  ctx.rotate(Math.atan2(dy, dx));
  if (img) {
    // Emitter at (70, 64) of the 512×128 sprite; visible length ≈ 400 px at 1×.
    const sx = dist / 400;
    ctx.scale(sx, 1);
    ctx.drawImage(img, -70, -64);
  } else {
    const grad = ctx.createLinearGradient(0, 0, dist, 0);
    grad.addColorStop(0, beam.side === "attacker" ? "rgba(110,231,255,0.95)" : "rgba(255,200,87,0.95)");
    grad.addColorStop(1, "rgba(255,255,255,0)");
    ctx.strokeStyle = grad;
    ctx.lineWidth = 2.4;
    ctx.beginPath();
    ctx.moveTo(0, 0);
    ctx.lineTo(dist, 0);
    ctx.stroke();
  }
  ctx.restore();
}

function drawCenteredFx(ctx, img, x, y, scale, alpha, size) {
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.globalAlpha = Math.max(0, alpha);
  const s = size * scale;
  if (img) ctx.drawImage(img, x - s / 2, y - s / 2, s, s);
  else {
    ctx.fillStyle = "rgba(255,200,87,0.8)";
    ctx.beginPath();
    ctx.arc(x, y, s / 3, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function drawShield(ctx, img, f, p) {
  ctx.save();
  ctx.globalCompositeOperation = "lighter";
  ctx.globalAlpha = Math.max(0, 1 - p);
  const s = 70 * (0.6 + 0.5 * p);
  ctx.translate(f.x, f.y);
  // Arc curves away to the right; rotate so the arc faces the incoming shot.
  ctx.rotate(f.incoming || 0);
  // Sprite flash sits ~20 px left of centre on a 512 canvas.
  const off = (20 / 512) * s;
  if (img) ctx.drawImage(img, -s / 2 - off, -s / 2, s, s);
  else {
    ctx.strokeStyle = "rgba(110,231,255,0.9)";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.arc(-off, 0, s / 3, -Math.PI / 2, Math.PI / 2);
    ctx.stroke();
  }
  ctx.restore();
}

function drawBanner(ctx, w, h, label) {
  ctx.save();
  ctx.fillStyle = "rgba(7,11,22,0.72)";
  const bw = Math.min(420, w * 0.7);
  const bh = 48;
  roundRect(ctx, (w - bw) / 2, h * 0.46 - bh / 2, bw, bh, 8);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,200,87,0.85)";
  ctx.lineWidth = 1.4;
  ctx.stroke();
  ctx.fillStyle = "#ffc857";
  ctx.font = "700 22px Rajdhani, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(String(label).toUpperCase(), w / 2, h * 0.46);
  ctx.restore();
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function centroid(ships) {
  const live = ships.filter((s) => s.alive);
  if (!live.length) return null;
  return {
    x: live.reduce((a, s) => a + s.x, 0) / live.length,
    y: live.reduce((a, s) => a + s.y, 0) / live.length,
  };
}

function titleCase(s) {
  return String(s || "").replace(/\b\w/g, (c) => c.toUpperCase());
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
