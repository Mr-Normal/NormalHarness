import { BRIDGE } from "./config.js";

function postJson(path, payload) {
  return fetch(BRIDGE + path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  }).then(r => r.json());
}

function postText(path, payload) {
  return fetch(BRIDGE + path, {
    method: "POST",
    headers: { "Content-Type": "text/plain;charset=utf-8" },
    body: JSON.stringify(payload),
  }).then(r => r.json());
}

export const getState = () => fetch(BRIDGE + "/api/state").then(r => r.json());
export const getOverview = focus => fetch(BRIDGE + "/api/overview" +
  (focus != null && focus !== "" ? "?focus=" + encodeURIComponent(focus) : "")).then(r => r.json());
export const saveState = state => postJson("/api/state", state);
export const getHealth = () => fetch(BRIDGE + "/api/workers/health").then(r => r.json());
export const getMcp = refresh => {
  const ctl = new AbortController();
  const to = setTimeout(() => ctl.abort(), 20000);
  return fetch(BRIDGE + "/api/mcp" + (refresh ? "?refresh=1" : ""), { signal: ctl.signal })
    .then(r => r.json()).finally(() => clearTimeout(to));
};
export const getModelDefaults = workerId =>
  fetch(BRIDGE + "/api/model-defaults?worker=" + encodeURIComponent(workerId)).then(r => r.json());
export const getModels = (workerId, url, key) =>
  postJson("/api/models", { workerId, url, key });

export const runTicket = ticketId => postText("/api/run", { ticketId });
export const retryTicket = ticketId => postJson("/api/retry", { ticketId });
export const decideTicket = (ticketId, action, text) => postJson("/api/ticket/decision", { ticketId, action, text });
export const answerQuestion = payload => postJson("/api/answer", payload);
export const uploadFile = payload => postJson("/api/upload", payload);
export const createTicket = payload => postJson("/api/ticket", payload);
export const abortTicket = ticketId => postJson("/api/ticket/abort", { ticketId });
export const resumeTicket = ticketId => postJson("/api/ticket/resume", { ticketId });
export const restartTicket = ticketId => postJson("/api/ticket/restart", { ticketId });
export const emergencyClose = (ticketId, text) => postJson("/api/ticket/emergency", { ticketId, text });
export const setRunner = on => postText("/api/runner", { on });
