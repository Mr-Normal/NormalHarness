import { ACCENTS } from "./config.js";
import { toast, hashRoute } from "./dom.js";
import * as api from "./api.js";
import {
  S, backend, setHealth, setMcp, setAutoInfo, setSelRole, setSelWorker,
  persist, refreshState, rerender, requestReconnect, role, worker,
} from "./state.js";

export function doRun(id) {
  if (!backend) { toast("Бэкенд офлайн — переподключаюсь…", true); requestReconnect(); return; }
  api.runTicket(id).then(d => {
    if (d && !d.ok) toast("Не удалось взять тикет: " + (d.error || "нет ответа"), true);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function retry(id) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.retryTicket(id).then(d => {
    if (d && !d.ok) toast("Не удалось повторить: " + (d.error || "нет ответа"), true);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function decide(ticketId, action, text) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.decideTicket(ticketId, action, text).then(d => {
    if (!d || !d.ok) toast("Не удалось: " + ((d && d.error) || "нет ответа"), true);
    else toast(action === "approve" ? "Результат утверждён — тикет завершён." : "Тикет возвращён на доработку.", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function answer(qid, option, text, attachments, answers) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.answerQuestion({ questionId: qid, option, text, attachments: attachments || [],
    answers: answers || null }).then(d => {
    if (!d || !d.ok) toast("Не удалось: " + ((d && d.error) || "нет ответа"), true);
    else toast("Ответ сохранён.", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function loadHealth() {
  if (!backend) return;
  api.getHealth().then(d => {
    const h = {};
    (d.workers || []).forEach(x => { h[x.id] = x; });
    setHealth(h);
    // не перерисовываем чужие экраны: иначе несохранённая форма теряет ввод
    if (hashRoute().screen === "workers") rerender();
  }).catch(() => {});
}

export function autoLoadMcp(refresh) {
  api.getMcp(refresh).then(d => {
    if (d && Array.isArray(d.servers) && d.servers.length) {
      setMcp(d.servers.map(s => ({
        id: s.id, name: s.name, transport: s.transport, endpoint: s.endpoint,
        connected: !!s.connected, running: !!s.running, toolsSource: s.toolsSource || "catalog",
        installed: !!s.installed, source: s.source || "external",
        tools: (s.tools || []).map(t => ({ id: t.id, desc: t.desc || "" })),
      })));
      setAutoInfo({ ok: true, ts: d.ts || Date.now() / 1000 });
    } else {
      setAutoInfo({ ok: false, ts: 0 });
    }
    if (hashRoute().screen === "mcp") rerender();
  }).catch(() => { setAutoInfo({ ok: false, ts: 0 }); if (hashRoute().screen === "mcp") rerender(); });
}

export function toggleRunner(on, checkbox) {
  if (!backend) { toast("Бэкенд не запущен", true); if (checkbox) checkbox.checked = false; return; }
  api.setRunner(on).then(() => {
    S.settings = S.settings || {};
    S.settings.runner = on;
    refreshState();
  }).catch(() => { if (checkbox) checkbox.checked = !on; });
}

export function addRole() {
  const id = "r" + Date.now();
  S.roles.push({ id, name: "Новая роль", color: ACCENTS[S.roles.length % ACCENTS.length],
    workerIds: [], childRoleIds: [], maxTools: null, ask: false, askInstr: "", instr: "Инструкция новой роли.", tools: {} });
  setSelRole(id);
  location.hash = "#roles";
  persist();
  rerender();
}

export function addWorker() {
  const id = "w" + Date.now();
  S.workers.push({ id, name: "Новый воркер", provider: "custom", url: "", key: "", model: "",
    max: 1, color: ACCENTS[S.workers.length % ACCENTS.length], paused: false, params: { mode: "api" } });
  setSelWorker(id);
  location.hash = "#workers";
  persist();
  rerender();
}

export function abortRun(id) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.abortTicket(id).then(d => {
    if (!d || !d.ok) toast("Не удалось прервать: " + ((d && d.error) || "нет ответа"), true);
    else toast("Останавливаю прогон…", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function resumeRun(id) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.resumeTicket(id).then(d => {
    if (!d || !d.ok) toast("Не удалось продолжить: " + ((d && d.error) || "нет ответа"), true);
    else toast("Тикет продолжен.", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function restartRun(id) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.restartTicket(id).then(d => {
    if (!d || !d.ok) toast("Не удалось перезапустить: " + ((d && d.error) || "нет ответа"), true);
    else toast("Тикет перезапущен с чистого листа.", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function emergencyClose(id, text) {
  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.emergencyClose(id, text || "").then(d => {
    if (!d || !d.ok) toast("Не удалось закрыть: " + ((d && d.error) || "нет ответа"), true);
    else {
      let msg = "Закрыто аварийно: тикетов " + (d.closed || []).length;
      if (d.replacement) msg += ", родителю создана замена #" + d.replacement;
      toast(msg, false);
    }
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function addSubtask(parentId, payload) {  if (!backend) { toast("Бэкенд офлайн", true); return; }
  api.createTicket(Object.assign({}, payload, { parentId })).then(d => {
    if (!d || !d.ok) toast("Не удалось создать подзадачу: " + ((d && d.error) || "нет ответа"), true);
    else toast("Подзадача #" + d.ticket.id + " создана.", false);
    refreshState();
  }).catch(() => toast("Бэкенд недоступен", true));
}

export function workerStatus(id) {
  if (health && health[id]) return health[id].status;
  return "не проверен";
}

export function workerRoles(id) {
  return (S.roles || []).filter(r => r.workerIds.includes(id)).map(r => r.name).join(", ") || "—";
}

export function roleName(id) {
  const r = role(id);
  return r ? r.name : "?";
}

export function ticketWorkerName(id) {
  const w = worker(id);
  return w ? w.name : "";
}
