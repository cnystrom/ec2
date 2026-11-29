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

async function request(method, route, body) {
  const opts = {
    method,
    headers: { Accept: "application/json" },
    cache: "no-store",
  };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`${API}${route}`, opts);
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
