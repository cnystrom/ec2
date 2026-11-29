// Diplomacy & Intel drawer: standings, enemy toggle, inter-empire mail.

import * as api from "./api.js";
import { emblemKeyForEmpire } from "./assets.js";

export class DiplomacyPanel {
  constructor({ root, body, onToast, onRefresh, onJump, onToggle }) {
    this.root = root;
    this.body = body;
    this.onToast = onToast;
    this.onRefresh = onRefresh;
    this.onJump = onJump;
    this.onToggle = onToggle;
    this.state = null;
    this.tab = "standings";
    this.root.addEventListener("click", (e) => this._onClick(e));
    this.body.addEventListener("submit", (e) => this._onSubmit(e));
  }

  setState(state) {
    this.state = state;
    if (!this.root.hidden) this.render();
  }

  open(state) {
    this.state = state || this.state;
    this.root.hidden = false;
    this.onToggle?.(true);
    this.render();
  }

  close() {
    this.root.hidden = true;
    this.onToggle?.(false);
  }

  toggle(state) {
    if (!this.root.hidden) this.close();
    else this.open(state);
  }

  render() {
    const diplo = this.state?.diplomacy || { standings: [], messages: [], unread: 0, sent: [] };
    const year = diplo.year || this.state?.year || "—";
    const standings = diplo.standings || [];
    const mail = diplo.messages || [];
    const sent = diplo.sent || [];
    const unread = diplo.unread || 0;
    const others = standings.filter((s) => !s.yours);

    const tabs = `
      <div class="tab-row">
        <button type="button" class="btn slim ${this.tab === "standings" ? "active" : ""}" data-tab="standings">Standings</button>
        <button type="button" class="btn slim ${this.tab === "mail" ? "active" : ""}" data-tab="mail">
          Messages${unread ? ` <span class="badge">${unread}</span>` : ""}
        </button>
      </div>`;

    let main = "";
    if (this.tab === "standings") {
      const rows = standings.map((s) => {
        const emblem = s.emblem || emblemKeyForEmpire(s.id, s.yours, s.name);
        const rel = s.yours ? "—" : (s.relation === "enemy"
          ? `<span class="rel enemy">Enemy</span>`
          : `<span class="rel neutral">Neutral</span>`);
        const toggle = s.yours ? "" : `<button type="button" class="btn slim" data-act="enemy" data-empire="${s.id}" data-enemy="${s.relation === "enemy" ? "0" : "1"}">${s.relation === "enemy" ? "Set Neutral" : "Declare Enemy"}</button>`;
        const status = s.yours ? "You" : s.status;
        return `<tr class="${s.yours ? "yours" : ""} ${s.status === "Defeated" ? "dead" : ""}">
          <td class="emblem-cell"><img src="./assets/emblems/${esc(emblem)}-128.png" alt="" width="28" height="28" onerror="this.style.display='none'"></td>
          <td>${esc(s.name)}${s.rogue && !s.yours ? ' <span class="muted">Rogues</span>' : ""}</td>
          <td>${s.planets}</td>
          <td>${s.production}</td>
          <td>${esc(status)}</td>
          <td>${rel}</td>
          <td>${toggle}</td>
        </tr>`;
      }).join("");
      main = `
        <p class="fineprint">Year ${year}. Declaring an empire an Enemy wires into the EC1 enemy list, so ROE and combat treat them as hostile.</p>
        <div class="table-wrap">
          <table class="standings">
            <thead>
              <tr>
                <th></th><th>Empire</th><th>Planets</th><th>Production</th><th>Status</th><th>Relation</th><th></th>
              </tr>
            </thead>
            <tbody>${rows}</tbody>
          </table>
        </div>`;
    } else {
      const letters = mail.length ? mail.map((m) => `
        <article class="mail-card ${m.unread ? "unread" : ""}" data-mail="${m.id}">
          <div class="kind">${m.unread ? "Unread · " : ""}Year ${m.year} · From ${esc(m.sender_name)}</div>
          <p>${esc((m.lines || []).join("\n"))}</p>
        </article>`).join("") : `<p class="muted">No incoming messages yet.</p>`;
      const options = others.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
      const outbox = sent.length ? `<h3>Sent</h3>` + sent.slice().reverse().slice(0, 8).map((m) => `
        <article class="mail-card sent">
          <div class="kind">Year ${m.year} · To ${esc(m.to_name)}</div>
          <p>${esc((m.lines || []).join("\n"))}</p>
        </article>`).join("") : "";
      main = `
        <div class="row" style="margin-bottom:10px">
          <button type="button" class="btn slim" data-act="read-all" ${unread ? "" : "disabled"}>Mark all read</button>
        </div>
        ${letters}
        <hr class="divider">
        <h3>Compose</h3>
        <form class="stack compose-form">
          <label>To
            <select name="to" required>${options || "<option value=''>No other empires</option>"}</select>
          </label>
          <label>Message
            <textarea name="text" rows="4" maxlength="2000" required placeholder="Transmit a message…"></textarea>
          </label>
          <button type="submit" class="btn primary">Send message</button>
        </form>
        ${outbox}`;
    }

    this.body.innerHTML = tabs + main;
  }

  async _onClick(e) {
    const tab = e.target.closest("[data-tab]");
    if (tab) {
      this.tab = tab.dataset.tab;
      this.render();
      return;
    }
    const btn = e.target.closest("[data-act]");
    if (!btn) return;
    try {
      if (btn.dataset.act === "enemy") {
        const diplo = await api.setEnemy(Number(btn.dataset.empire), btn.dataset.enemy === "1");
        if (this.state) this.state.diplomacy = diplo;
        this.onToast(btn.dataset.enemy === "1" ? "Empire marked as Enemy." : "Empire set to Neutral.");
        await this.onRefresh?.();
        this.render();
      } else if (btn.dataset.act === "read-all") {
        const diplo = await api.readMail();
        if (this.state) this.state.diplomacy = diplo;
        await this.onRefresh?.();
        this.render();
      }
    } catch (err) {
      this.onToast(err.message);
    }
  }

  async _onSubmit(e) {
    const form = e.target.closest(".compose-form");
    if (!form) return;
    e.preventDefault();
    const data = new FormData(form);
    try {
      const result = await api.sendMail(Number(data.get("to")), data.get("text"));
      if (this.state && result.diplomacy) this.state.diplomacy = result.diplomacy;
      this.onToast("Message transmitted.");
      form.reset();
      await this.onRefresh?.();
      this.render();
    } catch (err) {
      this.onToast(err.message);
    }
  }
}

function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
