import { SEED } from "./config.js";
import { clone } from "./dom.js";
import { getState, saveState } from "./api.js";

export let S = null;
export let backend = false;
export let health = null;
export let autoInfo = { ok: false, ts: 0 };
export let mcp = [];

export let selRole = "architect";
export let selWorker = "w-anymodel";
export let selMcp = "playwright";
export let curRole = "architect";

let onChange = () => {};
let reconnect = () => {};
export function setOnChange(fn) { onChange = fn; }
export function setReconnect(fn) { reconnect = fn; }
export function rerender() { onChange(); }
export function requestReconnect() { reconnect(); }

export const setBackend = v => { backend = v; };
export const setHealth = h => { health = h; };
export const setMcp = list => { mcp = list; };
export const setAutoInfo = v => { autoInfo = v; };
export const setSelRole = id => { selRole = id; };
export const setSelWorker = id => { selWorker = id; };
export const setSelMcp = id => { selMcp = id; };
export const setCurRole = id => { curRole = id; };

export const role = id => S && S.roles.find(r => r.id === id);
export const worker = id => S && S.workers.find(w => w.id === id);
export const srv = id => mcp.find(s => s.id === id);
export const load = id => S.tickets.filter(t => t.by === id && t.status === "work").length;

/* кто создал тикет: роль + воркер (а если это человек — «человек») */
export function creatorLabel(t) {
  if (!t) return "человек";
  const parts = [];
  if (t.fromRole) parts.push(t.fromRole);
  if (t.fromWorker) parts.push(t.fromWorker);
  if (parts.length) return parts.join(" · ");
  return t.from || "человек";
}

export function ensureSel() {
  if (!role(selRole) && S.roles[0]) selRole = S.roles[0].id;
  if (!worker(selWorker) && S.workers[0]) selWorker = S.workers[0].id;
  if (!srv(selMcp) && mcp[0]) selMcp = mcp[0].id;
}

/* Значения, изменённые внутри модуля, доступны импортёрам как live bindings. */
export function setS(next) { S = next; }

export function persist() {
  if (!backend || !S) return;
  saveState(S).catch(() => {});
}

export function refreshState() {
  return getState().then(d => {
    if (d.state) { backend = true; S = d.state; onChange(); }
    return d;
  }).catch(() => {});
}

/* загрузка с бэкенда; если он недоступен — пустой SEED */
export function bootState(force) {
  return getState().then(d => {
    if (d && d.state) {
      const wasOff = !backend;
      backend = true; S = d.state;
      if (wasOff && force) return true;
    } else if (!S) {
      backend = false; S = clone(SEED);
    }
    return false;
  }).catch(() => {
    if (!S) { backend = false; S = clone(SEED); }
    return false;
  });
}
