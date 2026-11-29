// Interactive zoom/pan star map. EC1 coordinates: X right, Y up, origin at (1,1).
// Andy's ship sprites face north (up). Heading is clockwise from north: ctx.rotate(heading).

import { SHIP_CLASS_SCALE, flagshipKind } from "./assets.js";


export class StarMap {
  constructor(canvas, assets) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.assets = assets;
    this.state = null;
    this.selection = null; // {type:'planet'|'fleet'|'sector', x, y, number?}
    this.hover = null;
    this.onSelect = () => {};
    this.onHover = () => {};
    this.onTarget = () => {};
    this.targeting = null; // {mission, fleet, label}
    this.preview = null;   // {x,y,eta,order_text}

    this.cx = 9.5;
    this.cy = 9.5;
    this.scale = 48; // pixels per sector
    this.minScale = 16;
    this.maxScale = 140;

    this.dragging = false;
    this.dragMoved = false;
    this.lastX = 0;
    this.lastY = 0;
    this.pointers = new Map();
    this.pinch = null;

    this._stars = this._makeStars(900);
    this._nebulae = this._makeNebulae(7);
    this._raf = 0;
    this._t0 = performance.now();
    this._needsDraw = true;
    this._resize = this.resize.bind(this);

    this._bind();
    this.resize();
    window.addEventListener("resize", this._resize);
    this.loop = this.loop.bind(this);
    this._reduceMotion = false;
    try {
      this._mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      this._reduceMotion = !!this._mq.matches;
      this._onMq = () => { this._reduceMotion = !!this._mq.matches; this._needsDraw = true; };
      this._mq.addEventListener?.("change", this._onMq);
    } catch { /* ignore */ }
    this._raf = requestAnimationFrame(this.loop);
  }

  destroy() {
    window.removeEventListener("resize", this._resize);
    cancelAnimationFrame(this._raf);
  }

  setState(state) {
    this.state = state;
    if (state && !this._framed) {
      this.centerHome();
      this._framed = true;
    }
    this._needsDraw = true;
  }

  setTargeting(info) {
    this.targeting = info;
    this.preview = null;
    this.canvas.classList.toggle("targeting", !!info);
    this._needsDraw = true;
  }

  setPreview(preview) {
    this.preview = preview;
    this._needsDraw = true;
  }

  clearSelection() {
    this.selection = null;
    this._needsDraw = true;
  }

  select(sel) {
    this.selection = sel;
    this._needsDraw = true;
    this.onSelect(sel);
  }

  centerHome() {
    const home = this._home();
    if (home) {
      this.cx = home.x;
      this.cy = home.y;
    } else if (this.state) {
      this.cx = (this.state.size + 1) / 2;
      this.cy = (this.state.size + 1) / 2;
    }
    this._needsDraw = true;
  }

  zoomBy(factor, sx, sy) {
    const rect = this.canvas.getBoundingClientRect();
    const px = sx == null ? rect.width / 2 : sx;
    const py = sy == null ? rect.height / 2 : sy;
    const before = this.screenToWorld(px, py);
    const next = Math.min(this.maxScale, Math.max(this.minScale, this.scale * factor));
    this.scale = next;
    const after = this.screenToWorld(px, py);
    this.cx += before.x - after.x;
    this.cy += before.y - after.y;
    this._clamp();
    this._needsDraw = true;
  }

  // ------------------------------------------------------------------ coords
  resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const rect = this.canvas.getBoundingClientRect();
    const w = Math.max(1, Math.floor(rect.width * dpr));
    const h = Math.max(1, Math.floor(rect.height * dpr));
    if (this.canvas.width !== w || this.canvas.height !== h) {
      this.canvas.width = w;
      this.canvas.height = h;
    }
    this.dpr = dpr;
    this._needsDraw = true;
  }

  worldToScreen(x, y) {
    const w = this.canvas.width / this.dpr;
    const h = this.canvas.height / this.dpr;
    return {
      x: w / 2 + (x - this.cx) * this.scale,
      y: h / 2 - (y - this.cy) * this.scale, // Y-up
    };
  }

  screenToWorld(sx, sy) {
    const w = this.canvas.width / this.dpr;
    const h = this.canvas.height / this.dpr;
    return {
      x: this.cx + (sx - w / 2) / this.scale,
      y: this.cy - (sy - h / 2) / this.scale,
    };
  }

  sectorAt(sx, sy) {
    const w = this.screenToWorld(sx, sy);
    return { x: Math.round(w.x), y: Math.round(w.y) };
  }

  _clamp() {
    if (!this.state) return;
    const n = this.state.size;
    this.cx = Math.min(n + 1, Math.max(0, this.cx));
    this.cy = Math.min(n + 1, Math.max(0, this.cy));
  }

  _home() {
    return this.state?.planets?.find((p) => p.is_home && p.yours);
  }

  // ------------------------------------------------------------------ input
  _bind() {
    const c = this.canvas;
    c.addEventListener("pointerdown", (e) => this._onDown(e));
    c.addEventListener("pointermove", (e) => this._onMove(e));
    c.addEventListener("pointerup", (e) => this._onUp(e));
    c.addEventListener("pointercancel", (e) => this._onUp(e));
    c.addEventListener("wheel", (e) => {
      e.preventDefault();
      const rect = c.getBoundingClientRect();
      const factor = e.deltaY < 0 ? 1.12 : 1 / 1.12;
      this.zoomBy(factor, e.clientX - rect.left, e.clientY - rect.top);
    }, { passive: false });
    c.addEventListener("contextmenu", (e) => e.preventDefault());
  }

  _onDown(e) {
    this.canvas.setPointerCapture(e.pointerId);
    this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (this.pointers.size === 2) {
      const pts = [...this.pointers.values()];
      const dx = pts[0].x - pts[1].x, dy = pts[0].y - pts[1].y;
      this.pinch = { dist: Math.hypot(dx, dy), scale: this.scale };
      this.dragging = false;
      return;
    }
    this.dragging = true;
    this.dragMoved = false;
    this.lastX = e.clientX;
    this.lastY = e.clientY;
    this.canvas.classList.add("dragging");
  }

  _onMove(e) {
    const rect = this.canvas.getBoundingClientRect();
    const sx = e.clientX - rect.left;
    const sy = e.clientY - rect.top;

    if (this.pointers.has(e.pointerId)) {
      this.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }
    if (this.pinch && this.pointers.size === 2) {
      const pts = [...this.pointers.values()];
      const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
      if (this.pinch.dist > 0) {
        const midX = (pts[0].x + pts[1].x) / 2 - rect.left;
        const midY = (pts[0].y + pts[1].y) / 2 - rect.top;
        const target = this.pinch.scale * (dist / this.pinch.dist);
        const factor = target / this.scale;
        this.zoomBy(factor, midX, midY);
      }
      return;
    }
    if (this.dragging) {
      const dx = e.clientX - this.lastX;
      const dy = e.clientY - this.lastY;
      if (Math.hypot(dx, dy) > 3) this.dragMoved = true;
      this.cx -= dx / this.scale;
      this.cy += dy / this.scale;
      this.lastX = e.clientX;
      this.lastY = e.clientY;
      this._clamp();
      this._needsDraw = true;
      return;
    }
    this._updateHover(sx, sy);
  }

  _onUp(e) {
    const wasDrag = this.dragMoved;
    this.pointers.delete(e.pointerId);
    if (this.pointers.size < 2) this.pinch = null;
    if (this.pointers.size === 0) {
      this.dragging = false;
      this.canvas.classList.remove("dragging");
      if (!wasDrag) {
        const rect = this.canvas.getBoundingClientRect();
        this._click(e.clientX - rect.left, e.clientY - rect.top);
      }
      this.dragMoved = false;
    }
  }

  _hit(sx, sy) {
    if (!this.state) return null;
    for (const f of this.state.fleets) {
      const p = this._fleetAnchor(f);
      const rFleet = Math.max(12, this._fleetSize(f) * 0.55);
      if (Math.hypot(sx - p.x, sy - p.y) <= rFleet) {
        return { type: "fleet", number: f.number, x: f.x, y: f.y, fleet: f };
      }
    }
    for (const b of this.state.bases || []) {
      const p = this._baseAnchor(b);
      const r = Math.max(12, this.scale * 0.35);
      if (Math.hypot(sx - p.x, sy - p.y) <= r) {
        return { type: "starbase", number: b.number, x: b.x, y: b.y, base: b };
      }
    }
    const rPlanet = Math.max(10, this.scale * 0.32);
    for (const planet of this.state.planets) {
      const p = this.worldToScreen(planet.x, planet.y);
      if (Math.hypot(sx - p.x, sy - p.y) <= rPlanet) {
        return { type: "planet", x: planet.x, y: planet.y, planet };
      }
    }
    const s = this.sectorAt(sx, sy);
    return { type: "sector", x: s.x, y: s.y };
  }

  _updateHover(sx, sy) {
    const hit = this._hit(sx, sy);
    this.hover = hit;
    this.onHover(hit, sx, sy);
    if (this.targeting && hit) {
      this.onTarget({ ...hit, preview: true });
    }
    this._needsDraw = true;
  }

  _click(sx, sy) {
    const hit = this._hit(sx, sy);
    if (!hit) return;
    if (this.targeting) {
      this.onTarget({ ...hit, preview: false });
      return;
    }
    this.select(hit);
  }

  // ------------------------------------------------------------------ décor
  _makeStars(n) {
    const stars = [];
    let s = 1337;
    const rnd = () => { s = (s * 16807) % 2147483647; return (s % 10000) / 10000; };
    for (let i = 0; i < n; i++) {
      stars.push({
        x: rnd(), y: rnd(),
        r: rnd() * 1.4 + 0.3,
        a: 0.25 + rnd() * 0.75,
        layer: rnd() < 0.4 ? 0 : rnd() < 0.75 ? 1 : 2,
        tint: rnd() < 0.1 ? "#6ee7ff" : rnd() < 0.15 ? "#ffc857" : "#ffffff",
      });
    }
    return stars;
  }

  _makeNebulae(n) {
    const out = [];
    let s = 4242;
    const rnd = () => { s = (s * 48271) % 2147483647; return (s % 10000) / 10000; };
    const colors = [
      ["rgba(40,70,160,0.18)", "rgba(40,70,160,0)"],
      ["rgba(90,30,120,0.16)", "rgba(90,30,120,0)"],
      ["rgba(20,90,90,0.12)", "rgba(20,90,90,0)"],
      ["rgba(30,50,130,0.14)", "rgba(30,50,130,0)"],
    ];
    for (let i = 0; i < n; i++) {
      out.push({
        x: rnd(), y: rnd(),
        r: 180 + rnd() * 280,
        color: colors[i % colors.length],
      });
    }
    return out;
  }

  // ------------------------------------------------------------------ draw
  loop(now) {
    this._raf = requestAnimationFrame(this.loop);
    if (this._reduceMotion) {
      if (this._needsDraw) {
        this.draw(0);
        this._needsDraw = false;
      }
      return;
    }
    if (this._needsDraw || (now - this._t0) > 80) {
      this._t0 = now;
      this.draw(now);
      this._needsDraw = false;
    }
  }

  draw(now) {
    const ctx = this.ctx;
    const dpr = this.dpr || 1;
    const w = this.canvas.width / dpr;
    const h = this.canvas.height / dpr;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    this._drawBackdrop(ctx, w, h, now);
    if (this.state) {
      this._drawUnknown(ctx);
      this._drawGrid(ctx, w, h);
      this._drawRoutes(ctx, now);
      this._drawPlanets(ctx, now);
      this._drawBases(ctx);
      this._drawFleets(ctx, now);
      this._drawSelection(ctx, now);
      this._drawCoords(ctx, w, h);
    }
  }

  _drawBackdrop(ctx, w, h, now) {
    const img = this.assets?.getBackdrop?.();
    if (img) {
      // Cover the viewport with a slow camera parallax, as Andy recommended.
      const size = this.state?.size || 18;
      const par = 0.08;
      const shiftX = -(this.cx - (size + 1) / 2) * this.scale * par;
      const shiftY = (this.cy - (size + 1) / 2) * this.scale * par;
      const cover = Math.max(w / img.width, h / img.height) * 1.15;
      const dw = img.width * cover, dh = img.height * cover;
      ctx.drawImage(img, (w - dw) / 2 + shiftX, (h - dh) / 2 + shiftY, dw, dh);
      const v = ctx.createRadialGradient(w / 2, h / 2, Math.min(w, h) * 0.25, w / 2, h / 2, Math.max(w, h) * 0.72);
      v.addColorStop(0, "rgba(0,0,0,0)");
      v.addColorStop(1, "rgba(5,8,20,0.38)");
      ctx.fillStyle = v;
      ctx.fillRect(0, 0, w, h);
      return;
    }
    const bg = ctx.createRadialGradient(w * 0.45, h * 0.4, 40, w * 0.5, h * 0.5, Math.max(w, h));
    bg.addColorStop(0, "#0b1428");
    bg.addColorStop(0.55, "#070b16");
    bg.addColorStop(1, "#03050a");
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);
    this._drawNebulae(ctx, w, h);
    this._drawStars(ctx, w, h, now);
  }

  _drawStars(ctx, w, h, now) {
    const twinkle = 0.85 + 0.15 * Math.sin((now || 0) / 700);
    for (const s of this._stars) {
      const par = 0.15 + s.layer * 0.2;
      const x = ((s.x * w) - this.cx * this.scale * par * 0.15) % w;
      const y = ((s.y * h) + this.cy * this.scale * par * 0.15) % h;
      const px = x < 0 ? x + w : x;
      const py = y < 0 ? y + h : y;
      ctx.fillStyle = s.tint;
      ctx.globalAlpha = s.a * (s.layer === 2 ? twinkle : 0.9);
      ctx.beginPath();
      ctx.arc(px, py, s.r * (s.layer === 2 ? 1.3 : 1), 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
  }

  _drawNebulae(ctx, w, h) {
    for (const n of this._nebulae) {
      const x = n.x * w - (this.cx * 0.8);
      const y = n.y * h + (this.cy * 0.8);
      const g = ctx.createRadialGradient(x, y, 10, x, y, n.r);
      g.addColorStop(0, n.color[0]);
      g.addColorStop(1, n.color[1]);
      ctx.fillStyle = g;
      ctx.beginPath();
      ctx.arc(x, y, n.r, 0, Math.PI * 2);
      ctx.fill();
    }
  }

  _drawUnknown(ctx) {
    const n = this.state.size;
    const a = this.worldToScreen(0.5, n + 0.5);
    const b = this.worldToScreen(n + 0.5, 0.5);
    const x = Math.min(a.x, b.x), y = Math.min(a.y, b.y);
    const w = Math.abs(b.x - a.x), h = Math.abs(b.y - a.y);
    // Dim everything outside the galaxy as Unknown Space
    ctx.save();
    ctx.fillStyle = "rgba(2,4,10,0.55)";
    ctx.beginPath();
    ctx.rect(-4000, -4000, 12000, 12000);
    ctx.rect(x, y, w, h);
    ctx.fill("evenodd");
    ctx.restore();
  }

  _drawGrid(ctx, w, h) {
    const n = this.state.size;
    if (this.scale < 22) return;
    ctx.lineWidth = 1;
    ctx.strokeStyle = "rgba(110,231,255,0.10)";
    const start = this.screenToWorld(0, h);
    const end = this.screenToWorld(w, 0);
    const x0 = Math.max(1, Math.floor(start.x));
    const x1 = Math.min(n, Math.ceil(end.x));
    const y0 = Math.max(1, Math.floor(start.y));
    const y1 = Math.min(n, Math.ceil(end.y));
    ctx.beginPath();
    for (let x = x0; x <= x1 + 1; x++) {
      const a = this.worldToScreen(x - 0.5, 0.5);
      const b = this.worldToScreen(x - 0.5, n + 0.5);
      ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
    }
    for (let y = y0; y <= y1 + 1; y++) {
      const a = this.worldToScreen(0.5, y - 0.5);
      const b = this.worldToScreen(n + 0.5, y - 0.5);
      ctx.moveTo(a.x, a.y); ctx.lineTo(b.x, b.y);
    }
    ctx.stroke();
  }

  _drawCoords(ctx, w, h) {
    if (!this.state || this.scale < 26) return;
    const n = this.state.size;
    ctx.fillStyle = "rgba(139,155,180,0.75)";
    ctx.font = "11px Rajdhani, sans-serif";
    ctx.textAlign = "center";
    const start = this.screenToWorld(0, h);
    const end = this.screenToWorld(w, 0);
    for (let x = Math.max(1, Math.floor(start.x)); x <= Math.min(n, Math.ceil(end.x)); x++) {
      const p = this.worldToScreen(x, this.cy - (h / 2) / this.scale + 0.4);
      ctx.fillText(String(x), this.worldToScreen(x, 1).x, h - 6);
    }
    ctx.textAlign = "left";
    for (let y = Math.max(1, Math.floor(start.y)); y <= Math.min(n, Math.ceil(end.y)); y++) {
      const p = this.worldToScreen(1, y);
      ctx.fillText(String(y), 6, p.y + 3);
    }
  }

  _drawPlanets(ctx, now) {
    for (const planet of this.state.planets) {
      const p = this.worldToScreen(planet.x, planet.y);
      const r = Math.max(6, this.scale * 0.28);
      const style = this.assets.planetStyle(planet);
      const img = this.assets.getMap(style) || this.assets.get(style);
      const pulse = planet.yours ? 1 + 0.06 * Math.sin((now || 0) / 400) : 1;
      const ring = (style === "gas" || style === "homeworld") ? 1.08 : 1;

      // Ownership glow
      let glow = "rgba(148,163,184,0.25)";
      if (planet.yours) glow = "rgba(74,222,128,0.45)";
      else if (!planet.explored) glow = "rgba(148,163,184,0.18)";
      else if (!planet.owner) glow = "rgba(110,231,255,0.28)";
      else glow = "rgba(251,113,133,0.4)";
      ctx.beginPath();
      ctx.fillStyle = glow;
      ctx.arc(p.x, p.y, r * 1.55 * pulse, 0, Math.PI * 2);
      ctx.fill();

      if (img) {
        const s = r * 2.2 * ring;
        ctx.drawImage(img, p.x - s / 2, p.y - s / 2, s, s);
      } else {
        ctx.fillStyle = "#88a";
        ctx.beginPath(); ctx.arc(p.x, p.y, r, 0, Math.PI * 2); ctx.fill();
      }

      if (this.scale >= 36) {
        ctx.fillStyle = planet.yours ? "#4ade80" : planet.explored ? "#e8eef8" : "#94a3b8";
        ctx.font = `600 ${Math.max(10, Math.min(14, this.scale * 0.22))}px Source Sans 3, sans-serif`;
        ctx.textAlign = "center";
        const label = planet.explored ? (planet.name || "") : "";
        if (label && label !== "Unexplored System") {
          ctx.fillText(label, p.x, p.y + r + 12);
        }
      }
    }
  }

  _fleetPeers(f) {
    return (this.state.fleets || []).filter((x) => x.x === f.x && x.y === f.y);
  }

  _fleetAnchor(f) {
    const peers = this._fleetPeers(f);
    const i = Math.max(0, peers.findIndex((x) => x.number === f.number));
    const n = peers.length;
    let ox = 0.22, oy = 0.22;
    if (n > 1) {
      const ang = (i / n) * Math.PI * 2 - Math.PI / 2;
      ox = Math.cos(ang) * 0.28;
      oy = Math.sin(ang) * 0.28;
    }
    return this.worldToScreen(f.x + ox, f.y + oy);
  }

  _baseAnchor(b) {
    return this.worldToScreen(b.x - 0.22, b.y - 0.22);
  }

  _fleetSize(f) {
    const kind = flagshipKind(f);
    const ks = SHIP_CLASS_SCALE[kind] || 0.9;
    return Math.max(20, this.scale * 0.7) * ks;
  }

  // Heading clockwise from north (Andy's nose-up sprites). Screen Y is down,
  // so north is decreasing screen Y: atan2(dx, -dy_screen) = atan2(dx, ay-by).
  _fleetHeading(f, ax, ay) {
    if (!f.mission || (f.tx === f.x && f.ty === f.y)) return 0;
    const b = this.worldToScreen(f.tx, f.ty);
    return Math.atan2(b.x - ax, ay - b.y);
  }

  _drawBases(ctx) {
    for (const b of this.state.bases || []) {
      const p = this._baseAnchor(b);
      const img = this.assets.getMap("starbase") || this.assets.get("starbase");
      const size = Math.max(22, this.scale * 0.8) * (SHIP_CLASS_SCALE.starbase || 1.25);
      const selected = this.selection?.type === "starbase" && this.selection.number === b.number;
      if (b.in_orbit) {
        const world = this.worldToScreen(b.x, b.y);
        const radius = Math.max(size * 0.95, this.scale * 0.42);
        ctx.save();
        ctx.strokeStyle = selected ? "rgba(255,200,87,0.85)" : "rgba(110,231,255,0.55)";
        ctx.lineWidth = selected ? 2 : 1.2;
        ctx.setLineDash([4, 5]);
        ctx.beginPath();
        ctx.arc(world.x, world.y, radius, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }
      if (img) ctx.drawImage(img, p.x - size / 2, p.y - size / 2, size, size);
    }
  }

  _drawFleets(ctx, now) {
    for (const f of this.state.fleets) {
      const a = this._fleetAnchor(f);
      const kind = flagshipKind(f);
      const img = this.assets.getMap(kind) || this.assets.get(kind);
      const selected = this.selection?.type === "fleet" && this.selection.number === f.number;
      const size = this._fleetSize(f);
      const heading = this._fleetHeading(f, a.x, a.y);
      ctx.save();
      ctx.translate(a.x, a.y);
      if (img) {
        ctx.save();
        ctx.rotate(heading);
        ctx.drawImage(img, -size / 2, -size / 2, size, size);
        ctx.restore();
      }
      const bw = Math.max(14, this.scale * 0.26);
      const bh = Math.max(12, this.scale * 0.2);
      ctx.translate(0, size / 2 + bh * 0.15);
      ctx.fillStyle = "rgba(7,11,22,0.88)";
      ctx.strokeStyle = selected ? "#ffc857" : "#6ee7ff";
      ctx.lineWidth = selected ? 2 : 1.2;
      roundRect(ctx, -bw / 2, 0, bw, bh, 3);
      ctx.fill(); ctx.stroke();
      ctx.fillStyle = selected ? "#ffc857" : "#6ee7ff";
      ctx.font = `700 ${Math.max(9, bh * 0.75)}px Rajdhani, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(String(f.number), 0, bh / 2 + 0.5);
      ctx.restore();
    }
  }
  _drawRoutes(ctx, now) {
    const dash = ((now || 0) / 30) % 20;
    const drawLine = (f, tx, ty, eta, color) => {
      if (tx === f.x && ty === f.y && !f.mission) return;
      if (f.mission === 0) return;
      const a = this.worldToScreen(f.x, f.y);
      const b = this.worldToScreen(tx, ty);
      ctx.save();
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.6;
      ctx.setLineDash([8, 6]);
      ctx.lineDashOffset = -dash;
      ctx.beginPath();
      ctx.moveTo(a.x, a.y);
      ctx.lineTo(b.x, b.y);
      ctx.stroke();
      ctx.setLineDash([]);
      // Arrow head
      const ang = Math.atan2(b.y - a.y, b.x - a.x);
      ctx.translate(b.x, b.y);
      ctx.rotate(ang);
      ctx.beginPath();
      ctx.moveTo(0, 0); ctx.lineTo(-10, 4); ctx.lineTo(-10, -4);
      ctx.closePath();
      ctx.fillStyle = color;
      ctx.fill();
      ctx.restore();
      if (eta) {
        ctx.fillStyle = color;
        ctx.font = "11px Rajdhani, sans-serif";
        ctx.textAlign = "center";
        ctx.fillText(`${eta} yr`, (a.x + b.x) / 2, (a.y + b.y) / 2 - 8);
      }
    };
    for (const f of this.state.fleets) {
      if (!f.mission) continue;
      const selected = this.selection?.type === "fleet" && this.selection.number === f.number;
      drawLine(f, f.tx, f.ty, f.eta, selected ? "rgba(255,200,87,0.95)" : "rgba(110,231,255,0.7)");
    }
    if (this.preview && this.targeting) {
      const f = this.state.fleets.find((fl) => fl.number === this.targeting.fleet);
      if (f) drawLine(f, this.preview.x, this.preview.y, this.preview.eta, "rgba(255,200,87,0.95)");
      if (this.targeting.starbase) {
        const b = this.state.bases.find((bb) => bb.number === this.targeting.starbase);
        if (b) drawLine({ x: b.x, y: b.y, mission: 1 }, this.preview.x, this.preview.y, this.preview.eta, "rgba(255,200,87,0.95)");
      }
    }
    for (const b of this.state.bases || []) {
      if (!b.moving || (b.tx === b.x && b.ty === b.y)) continue;
      const selected = this.selection?.type === "starbase" && this.selection.number === b.number;
      drawLine({ x: b.x, y: b.y, mission: 1 }, b.tx, b.ty, b.eta, selected ? "rgba(255,200,87,0.95)" : "rgba(167,139,250,0.8)");
    }
  }

  _drawSelection(ctx, now) {
    const sel = this.selection;
    if (!sel) return;
    const p = this.worldToScreen(sel.x, sel.y);
    const r = Math.max(12, this.scale * 0.42);
    ctx.strokeStyle = "#ffc857";
    ctx.lineWidth = 1.5;
    ctx.globalAlpha = 0.55 + 0.35 * Math.sin((now || 0) / 250);
    ctx.beginPath();
    ctx.arc(p.x, p.y, r, 0, Math.PI * 2);
    ctx.stroke();
    ctx.globalAlpha = 1;
  }

  jumpTo(x, y) {
    this.cx = x;
    this.cy = y;
    this._needsDraw = true;
  }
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

export function drawMinimap(canvas, map) {
  const state = map.state;
  if (!state) return;
  const ctx = canvas.getContext("2d");
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  ctx.fillStyle = "#070b16";
  ctx.fillRect(0, 0, w, h);
  const n = state.size;
  const pad = 8;
  const s = Math.min(w, h) - pad * 2;
  const ox = (w - s) / 2, oy = (h - s) / 2;
  const to = (x, y) => ({
    x: ox + ((x - 0.5) / n) * s,
    y: oy + ((n + 0.5 - y) / n) * s,
  });
  ctx.strokeStyle = "rgba(110,231,255,0.25)";
  ctx.strokeRect(ox, oy, s, s);
  for (const p of state.planets) {
    const c = to(p.x, p.y);
    ctx.fillStyle = p.yours ? "#4ade80" : !p.explored ? "#475569" : !p.owner ? "#6ee7ff" : "#fb7185";
    ctx.beginPath();
    ctx.arc(c.x, c.y, p.yours ? 2.6 : 1.8, 0, Math.PI * 2);
    ctx.fill();
  }
  // Viewport
  const a = map.screenToWorld(0, map.canvas.getBoundingClientRect().height);
  const b = map.screenToWorld(map.canvas.getBoundingClientRect().width, 0);
  const p1 = to(a.x, a.y), p2 = to(b.x, b.y);
  ctx.strokeStyle = "rgba(255,200,87,0.8)";
  ctx.strokeRect(p1.x, p2.y, p2.x - p1.x, p1.y - p2.y);
}
