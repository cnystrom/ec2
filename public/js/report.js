import * as api from "./api.js";

export class TurnReport {
  constructor({ root, body, onJump, onRefresh, onToast, onWatch, onToggle }) {
    this.root = root;
    this.body = body;
    this.onJump = onJump;
    this.onRefresh = onRefresh;
    this.onToast = onToast;
    this.onWatch = onWatch;
    this.onToggle = onToggle;
    this.items = [];
    this.unnamed = [];
    this.battles = [];
    this.body.addEventListener("click", (e) => this._onClick(e));
  }

  open(items, unnamed = [], battles = null) {
    this.items = items || [];
    this.unnamed = unnamed || [];
    if (battles) this.battles = battles;
    this.render();
    this.root.hidden = false;
    this.onToggle?.(true);
  }

  close() {
    this.root.hidden = true;
    this.onToggle?.(false);
  }

  toggle(items, unnamed) {
    if (!this.root.hidden) this.close();
    else this.open(items ?? this.items, unnamed ?? this.unnamed, this.battles);
  }

  render() {
    const parts = [];
    if (this.unnamed?.length) {
      for (const w of this.unnamed) {
        parts.push(`
          <div class="report-card colony">
            <div class="kind">New colony</div>
            <p>You have a world in the solar system at <b>(${w.x},${w.y})</b>.
              Its current production is ${Math.round(w.production)} of a possible ${w.potential} points.</p>
            <form class="name-prompt" data-x="${w.x}" data-y="${w.y}">
              <label>Name this world
                <input name="name" maxlength="20" required placeholder="New Hope">
              </label>
              <button type="submit" class="btn primary">Name world</button>
            </form>
          </div>`);
      }
    }
    if (!this.items?.length && !this.unnamed?.length) {
      parts.push(`<p class="muted">No turn reports yet. End a turn to see scout findings, arrivals, battles and new colonies.</p>`);
    }
    const watchable = new Set(["combat", "bombard", "invasion", "battle"]);
    const recent = (this.battles || []).slice().reverse().slice(0, 12);
    if (recent.length) {
      const btns = recent.map((b) => {
        const sec = b.sector || {};
        const label = `${(b.kind || "battle")} · Year ${b.year} · (${sec.x},${sec.y}) · ${b.outcome_label || b.outcome || ""}`;
        return `<button type="button" class="btn slim" data-watch="${esc(b.id)}">${esc(label)}</button>`;
      }).join(" ");
      parts.push(`
        <article class="report-card combat">
          <div class="kind">Recent Battles</div>
          <div class="row" style="flex-wrap:wrap;gap:8px">${btns}</div>
        </article>`);
    }
    for (const r of this.items || []) {
      const jumps = (r.sectors || []).map((s) =>
        `<button type="button" class="btn slim" data-jump="${s.x},${s.y}">Jump to (${s.x},${s.y})</button>`
      ).join(" ");
      const watch = r.battle_id || (watchable.has(r.kind_name) && recent.find((b) =>
        (b.year === r.year) && (r.sectors || []).some((s) => s.x === b.sector?.x && s.y === b.sector?.y)
      )?.id);
      const watchBtn = watch
        ? `<button type="button" class="btn primary slim" data-watch="${esc(watch)}">Watch Battle</button>`
        : "";
      parts.push(`
        <article class="report-card ${esc(r.kind_name)}">
          <div class="kind">${esc(r.kind_name)} · Year ${r.year}</div>
          <p>${esc((r.lines || []).join("\n"))}</p>
          ${(jumps || watchBtn) ? `<div class="row">${jumps} ${watchBtn}</div>` : ""}
        </article>`);
    }
    this.body.innerHTML = parts.join("");
  }

  async _onClick(e) {
    const jump = e.target.closest("[data-jump]");
    if (jump) {
      const [x, y] = jump.dataset.jump.split(",").map(Number);
      this.onJump(x, y);
      return;
    }
    const watch = e.target.closest("[data-watch]");
    if (watch) {
      this.onWatch?.(watch.dataset.watch);
    }
  }

  bindForms() {
    this.body.addEventListener("submit", async (e) => {
      const form = e.target.closest("form.name-prompt");
      if (!form) return;
      e.preventDefault();
      const name = new FormData(form).get("name");
      try {
        await api.nameWorld(Number(form.dataset.x), Number(form.dataset.y), name);
        this.onToast(`World named ${name}.`);
        this.unnamed = this.unnamed.filter((w) => !(w.x === Number(form.dataset.x) && w.y === Number(form.dataset.y)));
        await this.onRefresh();
        this.render();
      } catch (err) {
        this.onToast(err.message);
      }
    });
  }
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
