// Multiplayer lobby UI: list, create, join, and sign back in.

import * as api from "./api.js";

export class LobbyBrowser {
  constructor({ root, onToast, onEnterGame, onPlay }) {
    this.root = root;
    this.onToast = onToast;
    this.onEnterGame = onEnterGame;
    this.onPlay = onPlay;
    this.lobbies = [];
    this.selected = null;
    this.tab = "list";
    this.disabled = false;
    this.root.addEventListener("click", (e) => this._onClick(e));
    this.root.addEventListener("submit", (e) => this._onSubmit(e));
  }

  async refresh() {
    if (this.disabled) return;
    try {
      const data = await api.listLobbies();
      this.lobbies = data.lobbies || [];
      this.render();
    } catch (err) {
      this.onToast(err.message);
    }
  }

  render() {
    const list = this.lobbies.filter((g) => g.kind !== "solo");
    const cards = list.length ? list.map((g) => {
      const open = (g.seats || []).filter((s) => s.open).length;
      const claimed = (g.seats || []).filter((s) => s.claimed).length;
      const status = g.status === "lobby" ? `${claimed} claimed · ${open} open` : (g.status === "playing" ? "In play" : g.status);
      const mode = g.mode === "daily" ? "Daily-Turn" : "Ready-Up";
      return `
        <article class="lobby-card ${g.status}">
          <div class="lobby-head">
            <h3>${esc(g.name)}</h3>
            <span class="muted">${esc(mode)} · ${g.players} empires${g.size ? ` · ${g.size}×${g.size}` : ""} · ${esc(status)}</span>
          </div>
          <div class="seat-row">
            ${(g.seats || []).map((s) => `
              <button type="button" class="btn slim seat-chip ${s.claimed ? "claimed" : ""} ${s.rogue ? "rogue" : ""} ${s.open ? "open" : ""}"
                data-act="pick-seat" data-game="${esc(g.id)}" data-seat="${s.id}"
                ${s.rogue || (g.status !== "lobby" && !s.claimed) ? "disabled" : ""}
                aria-label="${s.rogue ? "Computer seat" : (s.claimed ? `Sign in as ${s.empire_name || "seat " + s.id}` : `Claim seat ${s.id}`)}">
                ${s.rogue ? "AI" : (s.claimed ? esc(s.empire_name || "Seat " + s.id) : "Open " + s.id)}
              </button>`).join("")}
          </div>
        </article>`;
    }).join("") : `<p class="muted">No multiplayer lobbies yet. Create one below — solo games stay in their own save and will not be overwritten.</p>`;

    this.root.innerHTML = `
      <form id="create-lobby-form" class="stack">
        <h2>Create a lobby</h2>
        <label for="lobby-name">Game name
          <input id="lobby-name" name="name" maxlength="40" required placeholder="Weekend Campaign" autocomplete="off" spellcheck="false">
        </label>
        <div class="field-row">
          <label for="lobby-players">Number of Empires
            <select id="lobby-players" name="players">
              <option value="2">2</option>
              <option value="4" selected>4</option>
              <option value="6">6</option>
              <option value="9">9</option>
              <option value="12">12</option>
              <option value="16">16</option>
              <option value="20">20</option>
              <option value="25">25</option>
            </select>
          </label>
          <label for="lobby-galaxy">Galaxy Size
            <select id="lobby-galaxy" name="galaxy_size">
              <option value="18" selected>18×18 (Small)</option>
              <option value="27">27×27 (Medium)</option>
              <option value="36">36×36 (Large)</option>
              <option value="45">45×45 (Huge)</option>
            </select>
          </label>
        </div>
        <label for="lobby-difficulty">Difficulty
          <select id="lobby-difficulty" name="difficulty">
            <option value="classic" selected>Classic</option>
            <option value="easy">Easy</option>
            <option value="normal">Normal</option>
            <option value="hard">Hard</option>
          </select>
        </label>
        <label for="lobby-classic" id="lobby-classic-wrap">Classic rules
          <select id="lobby-classic" name="classic">
            <option value="original" selected>Original (as the BBS game played)</option>
            <option value="improved">Improved (empires name their planets)</option>
          </select>
        </label>
        <label for="lobby-mode">Turn mode
          <select id="lobby-mode" name="mode">
            <option value="ready" selected>Ready-Up — play when every human is ready</option>
            <option value="daily">Daily-Turn — one year at a set time</option>
          </select>
        </label>
        <label for="lobby-time" id="lobby-time-wrap" hidden>Daily turn time
          <input id="lobby-time" name="daily_time" value="18:00" inputmode="numeric" autocomplete="off" spellcheck="false">
        </label>
        <label for="lobby-empire">Your empire name
          <input id="lobby-empire" name="empire_name" maxlength="20" required placeholder="Crayon Empire" autocomplete="off" spellcheck="false">
        </label>
        <label for="lobby-home">Your homeworld
          <input id="lobby-home" name="homeworld_name" maxlength="20" placeholder="Homeworld" autocomplete="off" spellcheck="false">
        </label>
        <label for="lobby-pin">Seat PIN / passcode
          <input id="lobby-pin" name="pin" type="password" minlength="4" maxlength="64" required autocomplete="new-password" spellcheck="false">
        </label>
        <label for="lobby-seed">Seed <span class="optional">(optional)</span>
          <input id="lobby-seed" name="seed" inputmode="numeric" placeholder="Leave blank for a random galaxy" autocomplete="off" spellcheck="false">
        </label>
        <button type="submit" class="btn primary wide">Create lobby</button>
        <p class="fineprint">Unclaimed seats become computer Rogues when you start the game. PINs are stored hashed, never as plain text.</p>
      </form>
      <hr class="divider">
      <div class="row" style="justify-content:space-between;align-items:center">
        <h2>Open lobbies</h2>
        <button type="button" class="btn slim" data-act="refresh">Refresh</button>
      </div>
      <div class="lobby-list">${cards}</div>
      <form id="join-lobby-form" class="stack" hidden>
        <h2 id="join-title">Join a seat</h2>
        <input type="hidden" name="game_id" id="join-game">
        <input type="hidden" name="seat" id="join-seat">
        <p class="muted" id="join-meta"></p>
        <label for="join-empire" id="join-empire-wrap">Empire name
          <input id="join-empire" name="empire_name" maxlength="20" placeholder="Your empire" autocomplete="off" spellcheck="false">
        </label>
        <label for="join-home" id="join-home-wrap">Homeworld
          <input id="join-home" name="homeworld_name" maxlength="20" placeholder="Homeworld" autocomplete="off" spellcheck="false">
        </label>
        <label for="join-pin">Seat PIN / passcode
          <input id="join-pin" name="pin" type="password" minlength="4" maxlength="64" required autocomplete="current-password" spellcheck="false">
        </label>
        <div class="row">
          <button type="submit" class="btn primary" id="join-submit">Claim seat</button>
          <button type="button" class="btn ghost" data-act="cancel-join">Cancel</button>
        </div>
      </form>
    `;
    const mode = this.root.querySelector("#lobby-mode");
    const timeWrap = this.root.querySelector("#lobby-time-wrap");
    if (mode && timeWrap) {
      const sync = () => { timeWrap.hidden = mode.value !== "daily"; };
      mode.addEventListener("change", sync);
      sync();
    }
    const diff = this.root.querySelector("#lobby-difficulty");
    const classicWrap = this.root.querySelector("#lobby-classic-wrap");
    if (diff && classicWrap) {
      const syncC = () => { classicWrap.hidden = diff.value !== "classic"; };
      diff.addEventListener("change", syncC);
      syncC();
    }
  }

  _showJoin(game, seat, claiming) {
    const form = this.root.querySelector("#join-lobby-form");
    if (!form) return;
    form.hidden = false;
    this.root.querySelector("#join-game").value = game.id;
    this.root.querySelector("#join-seat").value = String(seat.id);
    this.root.querySelector("#join-title").textContent = claiming
      ? `Claim seat ${seat.id} in ${game.name}`
      : `Sign back into ${seat.empire_name || "your seat"}`;
    this.root.querySelector("#join-meta").textContent = claiming
      ? "Choose an empire name and a PIN you can use to sign back in."
      : "Enter the PIN for this seat.";
    this.root.querySelector("#join-empire-wrap").hidden = !claiming;
    this.root.querySelector("#join-home-wrap").hidden = !claiming;
    this.root.querySelector("#join-submit").textContent = claiming ? "Claim seat" : "Sign in";
    this.root.querySelector("#join-empire").required = claiming;
    form.scrollIntoView({ block: "nearest" });
  }

  async _onClick(e) {
    const btn = e.target.closest("[data-act]");
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === "refresh") {
      await this.refresh();
      return;
    }
    if (act === "cancel-join") {
      const form = this.root.querySelector("#join-lobby-form");
      if (form) form.hidden = true;
      return;
    }
    if (act === "pick-seat") {
      const game = this.lobbies.find((g) => g.id === btn.dataset.game);
      const seat = (game?.seats || []).find((s) => String(s.id) === btn.dataset.seat);
      if (!game || !seat) return;
      this._showJoin(game, seat, !!seat.open);
    }
  }

  async _onSubmit(e) {
    const form = e.target.closest("form");
    if (!form) return;
    e.preventDefault();
    const data = new FormData(form);
    try {
      if (form.id === "create-lobby-form") {
        const body = {
          name: data.get("name"),
          players: Number(data.get("players")),
          galaxy_size: Number(data.get("galaxy_size") || 18),
          mode: data.get("mode"),
          daily_time: data.get("daily_time"),
          empire_name: data.get("empire_name"),
          homeworld_name: data.get("homeworld_name"),
          pin: data.get("pin"),
          seed: data.get("seed") || undefined,
          difficulty: data.get("difficulty") || "classic",
          classic: data.get("classic") || "original",
        };
        const result = await api.createLobby(body);
        this.onToast("Lobby created. Invite others, then start when you're ready.");
        await this.refresh();
        this.onEnterGame?.(result.lobby, result.lobby?.host_seat || 1);
        return;
      }
      if (form.id === "join-lobby-form") {
        const result = await api.joinLobby({
          game_id: data.get("game_id"),
          seat: Number(data.get("seat")),
          pin: data.get("pin"),
          empire_name: data.get("empire_name"),
          homeworld_name: data.get("homeworld_name"),
        });
        this.onToast("Seat confirmed.");
        this.onEnterGame?.(result.lobby, result.seat);
      }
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
