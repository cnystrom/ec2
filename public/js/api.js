// EC2 API client. Relative URLs so the app works at both `/` and `/ec2/`.

function baseDir() {
  let path = window.location.pathname || "/";
  if (path.endsWith("index.html")) path = path.slice(0, -10);
  if (path === "/ec2") path = "/ec2/";
  if (!path.endsWith("/")) path += "/";
  return path;
}

export const BASE = baseDir();
export const API = `${BASE}api`;

let activeGame = null; // multiplayer game id, or null for solo
export function setActiveGame(id) { activeGame = id || null; }
export function getActiveGame() { return activeGame; }
export function gameRoute(route) {
  if (activeGame && route.startsWith("/game")) {
    return `/lobbies/${encodeURIComponent(activeGame)}${route}`;
  }
  return route;
}

async function request(method, route, body) {
  const opts = {
    method,
    headers: { Accept: "application/json" },
    cache: "no-store",
    credentials: "same-origin",
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${API}${gameRoute(route)}`, opts);
  let data = null;
  const text = await res.text();
  if (text) {
    try { data = JSON.parse(text); }
    catch { data = { error: text }; }
  }
  if (!res.ok) {
    const err = new Error((data && data.error) || res.statusText || "Request failed");
    err.status = res.status;
    err.data = data;
    throw err;
  }
  return data;
}

export const get = (route) => request("GET", route);
export const post = (route, body = {}) => request("POST", route, body);

export const health = () => get("/health");
export const status = () => get("/status");
export const catalog = () => get("/catalog");
export const gameState = () => get("/game");
export const newGame = (body) => post("/game/new", body);
export const setTax = (tax) => post("/game/tax", { tax: Number(tax) });
export const setBuild = (x, y, unit, quantity) => post("/game/build", { x, y, unit, quantity });
export const commission = (x, y, ships, roe) => post("/game/commission", { x, y, ships, roe });
export const commissionBase = (x, y, count = 1) => post("/game/commission-base", { x, y, count });
export const setRoe = (fleet, roe) => post("/game/fleet/roe", { fleet, roe });
export const setOrder = (body) => post("/game/fleet/order", body);
export const cancelOrder = (fleet) => post("/game/fleet/cancel", { fleet });
export const eta = (body) => post("/game/eta", body);
export const nameWorld = (x, y, name) => post("/game/name-world", { x, y, name });
export const endTurn = (seed) => post("/game/end-turn", seed != null ? { seed } : {});

export const loadArmies = (fleet, count) => post("/game/fleet/load", { fleet, count });
export const unloadArmies = (fleet, count) => post("/game/fleet/unload", { fleet, count });
export const mergeFleets = (source, host) => post("/game/fleet/merge", { source, host });
export const splitFleet = (fleet, ships) => post("/game/fleet/split", { fleet, ships });
export const transferShips = (source, host, ships) => post("/game/fleet/transfer", { source, host, ships });
export const setSpeed = (fleet, speed) => post("/game/fleet/speed", { fleet, speed });
export const orderStarbase = (number, x, y) => post("/game/starbase/order", { number, x, y });
export const haltStarbase = (number) => post("/game/starbase/halt", { number });
export const diplomacy = () => get("/game/diplomacy");
export const setEnemy = (empire, enemy) => post("/game/diplomacy/enemy", { empire, enemy });
export const sendMail = (to, text) => post("/game/mail/send", { to, text });
export const readMail = (ids) => post("/game/mail/read", { ids });
export const battles = () => get("/game/battles");
export const battle = (id) => get(`/game/battles/${encodeURIComponent(id)}`);

export const listLobbies = () => get("/lobbies");
export const createLobby = (body) => post("/lobbies", body);
export const getLobby = (id) => get(`/lobbies/${encodeURIComponent(id)}`);
export const joinLobby = (body) => post(`/lobbies/${encodeURIComponent(body.game_id)}/join`, body);
export const loginLobby = (body) => post(`/lobbies/${encodeURIComponent(body.game_id)}/login`, body);
export const logoutLobby = (id) => post(`/lobbies/${encodeURIComponent(id)}/logout`, {});
export const startLobby = (id) => post(`/lobbies/${encodeURIComponent(id)}/start`, {});
export const readyUp = (id, ready = true) => post(`/lobbies/${encodeURIComponent(id)}/${ready ? "ready" : "unready"}`, { ready });
export const runTurn = (id, force = true) => post(`/lobbies/${encodeURIComponent(id)}/run-turn`, { force });
