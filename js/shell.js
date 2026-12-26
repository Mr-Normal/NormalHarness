import { $, $$, esc, hashRoute } from "./dom.js";
import {
  S, backend, health, autoInfo, selWorker, selRole, curRole, setCurRole,
  ensureSel, setOnChange, setReconnect, worker, load, bootState, rerender,
  setS, setBackend,
} from "./state.js";
import { getState } from "./api.js";
import * as actions from "./actions.js";
import { renderFlow, isHumanQuestion } from "./ui/flow.js";
import { renderBoard } from "./ui/board.js";
import { renderTicket } from "./ui/ticket.js";
import { renderNewTicket } from "./ui/new-ticket.js";
import { renderRoles } from "./ui/roles.js";
import { renderWorkers } from "./ui/workers.js";
import { renderMcp } from "./ui/mcp.js";

export function route() {
  if (!S) return;
  ensureSel();
  const h = hashRoute();
  let lastScreen = null;
  const dirtyScreen = h => {
    const box = h.screen === "roles" ? $("#role-editor") : h.screen === "workers" ? $("#worker-editor") : null;
    return !!(box && box.dataset.dirty === "1");
  };
  if (h.screen === lastScreen && dirtyScreen(h)) { renderSide(); return; }
  lastScreen = h.screen;
  $$(".screen").forEach(s => s.classList.toggle("active", s.dataset.screen === h.screen));
  $$("[data-nav]").forEach(a => a.classList.toggle("active", a.dataset.nav === h.screen));
  if (h.screen === "board") {
    setCurRole(roleExists(h.role) ? h.role : curRole);
    renderBoard(curRole);    $("#crumb").textContent = "Доска · " + ((roleOf(curRole) || {}).name || "?");
  } else if (h.screen === "ticket") {
    renderTicket(h.id); $("#crumb").textContent = "Тикет #" + h.id;
  } else if (h.screen === "new") {
    renderNewTicket(); $("#crumb").textContent = "Новый тикет";
  } else if (h.screen === "roles") {
    renderRoles(); $("#crumb").textContent = "Роли";
  } else if (h.screen === "workers") {
    renderWorkers(); $("#crumb").textContent = "Воркеры";
    if (!health) actions.loadHealth();
  } else if (h.screen === "mcp") {
    renderMcp(); $("#crumb").textContent = "MCP";
    if (!autoInfo.ok) actions.autoLoadMcp(false);
  } else {
    renderFlow(); $("#crumb").textContent = "Поток человека";
  }
  renderSide();
}

function roleOf(id) { return S.roles.find(r => r.id === id); }
function roleExists(id) { return !!S.roles.find(r => r.id === id); }

function renderSide() {
  const bc = $("#boards"); bc.replaceChildren();
  S.roles.forEach(r => {
    const a = document.createElement("a");
    a.className = "b-link" + (hashRoute().screen === "board" && curRole === r.id ? " active" : "");
    a.href = "#board/" + r.id;
    const n = S.tickets.filter(t => t.role === r.id && t.status !== "done").length;
    a.innerHTML = '<span class="dot" style="--c:' + r.color + '"></span><span>' + esc(r.name) + '</span><span class="cnt">' + n + "</span>";
    bc.appendChild(a);
  });
  const p = S.questions.filter(q => !q.answer && isHumanQuestion(q)).length;
  const c = $("#flow-cnt"); c.textContent = p; c.className = "cnt" + (p ? "" : " zero");
  const be = $("#be"); be.textContent = "бэкенд: " + (backend ? "вкл" : "выкл"); be.className = "be " + (backend ? "on" : "off");
  const working = S.tickets.filter(t => t.status === "work");
  const w = worker(selWorker) || S.workers[0];
  $("#pill").innerHTML = working.length
    ? "<b>воркер работает · " + working.length + " тикет(а)</b>"
    : (w ? esc(w.name) + " · <b>свободен " + load(w.id) + "/" + w.max + "</b>" : "нет воркеров");
  const ap = $("#runner-on"); if (ap) ap.checked = !!(S.settings && S.settings.runner);
}

export function bindShellEvents() {
  const addRole = actions.addRole;
  $("#add-role").onclick = addRole;
  $("#roles-add").onclick = addRole;
  $("#workers-add").onclick = actions.addWorker;
  $("#mcp-refresh").onclick = () => actions.autoLoadMcp(true);
  $("#w-check").onclick = actions.loadHealth;
  $("#runner-on").onchange = e => actions.toggleRunner(e.target.checked, e.target);
  $("#add-ticket").onclick = () => { location.hash = "#ticket-new"; };
}

function startIntervals() {
  setInterval(() => {
    $$("[data-start]").forEach(el => {
      const s = Number(el.getAttribute("data-start"));
      if (s > 0) el.textContent = Math.max(0, Math.round(Date.now() / 1000 - s)) + "s";
    });
  }, 1000);

  let lastPoll = 0;
  setInterval(() => {
    if (!S) return;
    const focus = document.activeElement;
    if (focus && (focus.tagName === "INPUT" || focus.tagName === "TEXTAREA" || focus.tagName === "SELECT")) return;
    const nowMs = Date.now();
    if (nowMs - lastPoll < 1500) return;
    lastPoll = nowMs;
    const h = hashRoute();
    const liveScreen = h.screen === "board" || h.screen === "ticket" || h.screen === "flow";
    const want = !backend || liveScreen;
    if (!want) return;
    const wasOff = !backend;
    getState().then(d => {
      if (d && d.state) {
        const changed = JSON.stringify(d.state) !== JSON.stringify(S);
        if (!wasOff) {
          setBackend(true);
          setS(d.state);
          if (changed) rerender();
        }
      }
    }).catch(() => {});
  }, 2000);
}

function boot() {
  setOnChange(route);
  setReconnect(() => bootState(true).then(off => {
    if (off) { actions.loadHealth(); actions.autoLoadMcp(false); }
    rerender();
  }));
  bootState(false).then(() => {
    if (!S) return;
    ensureSel();
    setCurRole(selRole);
    route(); actions.loadHealth(); actions.autoLoadMcp(false);
  });
  bindShellEvents();
  startIntervals();
  window.addEventListener("hashchange", route);
}

boot();
