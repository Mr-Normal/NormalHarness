import { S, role, creatorLabel } from "../state.js";
import { $, esc } from "../dom.js";
import { patchChildren, sigKey } from "../patch.js";

const WAITING = ["review", "wait", "hold"];
const DONE_VISIBLE = 5;     // сколько готовых показываем всегда, остальные — под спойлером
/* Спойлер «ещё N готовых» должен оставаться открытым при перерисовке доски
   по опросу состояния (иначе он схлопывается каждые ~2 секунды). */
const openMore = new Set();

/* Новые и только что перемещённые тикеты должны быть сверху:
   сортируем по времени последнего события (createdAt/updatedAt/movedAt). */
function stamp(t) {
  const keys = ["movedAt", "updatedAt", "createdAt", "finishedAt", "startedAt"];
  for (const k of keys) {
    const v = t[k];
    if (v == null || v === "") continue;
    if (typeof v === "number") return v < 1e11 ? v * 1000 : v;
    const s = String(v);
    if (/^\d+(\.\d+)?$/.test(s)) { const n = Number(s); return n < 1e11 ? n * 1000 : n; }
    const n = Date.parse(s);
    if (!Number.isNaN(n)) return n;
    const hm = s.match(/^(\d{1,2}):(\d{2})$/);   // время "ЧЧ:ММ" без даты
    if (hm) return (Number(hm[1]) * 60 + Number(hm[2])) * 1000;
  }
  return 0;
}

function newestFirst(arr) {
  return arr.slice().sort((a, b) => (stamp(b) - stamp(a)) || (Number(b.id) - Number(a.id)));
}

/* Постоянный скелет колонок и карточек: при опросе состояния обновляются
   только изменившиеся карточки и счётчики, остальной DOM не трогается. */
let boardRole = null;
let colRefs = null;
const boardCards = new Map();   // key -> el (только текущая доска)

const EMPTY = {
  queue: "Пусто: задачу создаёте вы",
  work: "Пусто: воркер не занят",
  wait: "Пусто: нет тикетов, ждущих решения",
  done: "Пусто",
};

function emptyEl(text) {
  const e = document.createElement("div");
  e.className = "empty"; e.dataset.key = "empty"; e.textContent = text;
  return e;
}

function ensureCols(roleId) {
  const box = $("#b-cols");
  if (colRefs && boardRole === roleId && box.querySelector(".col")) return;
  boardRole = roleId; boardCards.clear(); colRefs = {};
  box.replaceChildren();
  [["queue", "Очередь", ""], ["work", "В работе", "live"],
   ["wait", "В ожидании", "live"], ["done", "Готово", ""]].forEach(([key, title, live]) => {
    const sec = document.createElement("section"); sec.className = "col"; sec.dataset.col = key;
    const head = document.createElement("div"); head.className = "col-head";
    const strong = document.createElement("strong"); strong.textContent = title;
    const cnt = document.createElement("span"); cnt.className = "n " + live;
    head.appendChild(strong); head.appendChild(cnt);
    const body = document.createElement("div"); body.className = "col-body";
    sec.appendChild(head); sec.appendChild(body); box.appendChild(sec);
    colRefs[key] = { sec, cnt, body, details: null, sum: null, more: null, headBox: null };
  });
}

function ensureDone(c, key) {
  if (c.details) return;
  c.headBox = document.createElement("div"); c.body.appendChild(c.headBox);
  const d = document.createElement("details"); d.className = "col-more";
  const sum = document.createElement("summary"); d.appendChild(sum);
  const more = document.createElement("div"); more.className = "col-more-body"; d.appendChild(more);
  d.open = openMore.has(key);
  d.addEventListener("toggle", () => {
    if (d.open) openMore.add(key); else openMore.delete(key);
  });
  c.body.appendChild(d);
  c.details = d; c.sum = sum; c.more = more;
}

function cardNode(t) {
  const kids = (t.childIds || []).map(id => {
    const k = S.tickets.find(x => x.id === id);
    return id + ":" + (k ? (k.status || "") + ":" + (k.title || "") : "");
  }).join(",");
  const rr = role(t.role) || {};
  const key = sigKey("card", [t.id, t.role, t.p, t.title, t.sub, t.status, t.waitReason || "",
    t.by || "", t.movedAt || "", creatorLabel(t), rr.name || "", rr.color || "", kids,
    t.genSpeed == null ? "" : t.genSpeed].join("|"));
  const hit = boardCards.get(key);
  if (hit) return hit;
  const el = card(t);
  el.dataset.key = key;
  boardCards.set(key, el);
  return el;
}

export function renderBoard(roleId) {
  const r = role(roleId); if (!r) return;
  const eyebrow = $("#b-eyebrow"), title = $("#b-title");
  if (eyebrow.textContent !== "Доска · " + r.name) eyebrow.textContent = "Доска · " + r.name;
  if (title.textContent !== "Очередь «" + r.name + "»") title.textContent = "Очередь «" + r.name + "»";
  const ts = S.tickets.filter(t => t.role === r.id);
  const q = newestFirst(ts.filter(t => t.status === "queue")), w = newestFirst(ts.filter(t => t.status === "work")),
        wait = newestFirst(ts.filter(t => WAITING.includes(t.status))),
        d = newestFirst(ts.filter(t => t.status === "done"));
  const apOn = !!(S.settings && S.settings.runner);
  const countsHtml = "<span>очередь <b>" + q.length + "</b></span><span>в работе <b>" + w.length +
    "</b></span><span>в ожидании <b>" + wait.length +
    "</b></span><span>готово <b>" + d.length + "</b></span><span>автопилот <b>" + (apOn ? "вкл" : "выкл") + "</b></span>";
  const counts = $("#b-counts");
  if (counts.dataset.sig !== countsHtml) { counts.innerHTML = countsHtml; counts.dataset.sig = countsHtml; }

  ensureCols(r.id);
  const lists = { queue: q, work: w, wait, done: d };
  const keep = new Set();
  for (const key of ["queue", "work", "wait"]) {
    const c = colRefs[key];
    const list = lists[key];
    if (c.cnt.textContent !== String(list.length)) c.cnt.textContent = String(list.length);
    const nodes = list.length ? list.map(t => { const el = cardNode(t); keep.add(el.dataset.key); return el; })
      : [emptyEl(EMPTY[key])];
    patchChildren(c.body, nodes);
  }
  const c = colRefs.done;
  if (c.cnt.textContent !== String(d.length)) c.cnt.textContent = String(d.length);
  ensureDone(c, "done:" + r.id);
  const nodes = d.map(t => { const el = cardNode(t); keep.add(el.dataset.key); return el; });
  const head = nodes.slice(0, DONE_VISIBLE), tail = nodes.slice(DONE_VISIBLE);
  patchChildren(c.headBox, head.length ? head : [emptyEl(EMPTY.done)]);
  if (c.details.hidden !== (tail.length === 0)) c.details.hidden = tail.length === 0;
  const sumText = "ещё " + tail.length + " готов" + (tail.length === 1 ? "ый" : "ых");
  if (c.sum.textContent !== sumText) c.sum.textContent = sumText;
  if (tail.length) patchChildren(c.more, tail); else c.more.replaceChildren();
  for (const k of Array.from(boardCards.keys())) if (!keep.has(k)) boardCards.delete(k);
}

/* Карточка доски — только название, краткое описание и автор.
   Всё остальное (статус, шаги, результат, действия) живёт в чате тикета. */
function card(t) {
  const e = document.createElement("article");
  const work = t.status === "work";
  e.className = "ticket " + t.p.toLowerCase() + (work ? " work" : "") +
    (t.status === "review" ? " review" : "") + (t.status === "done" ? " done" : "") +
    (WAITING.includes(t.status) ? " wait" : "") + (t.status === "hold" ? " hold" : "");
  e.title = "Открыть чат тикета #" + t.id;
  e.onclick = () => { location.hash = "#ticket/" + t.id; };
  const r = role(t.role) || {};
  let badge = "";
  if (t.status === "wait") {
    if (t.waitReason === "children") {
      const kids = (t.childIds || []).map(id => S.tickets.find(x => x.id === id)).filter(Boolean);
      const done = kids.filter(k => k.status === "done").length;
      badge = '<span class="st-badge">ждёт подзадачи' + (kids.length ? " " + done + "/" + kids.length : "") + "</span>";
    } else if (t.waitReason === "question") badge = '<span class="st-badge">ждёт ответа</span>';
    else if (t.waitReason === "parent_question") badge = '<span class="st-badge">ждёт родителя</span>';
    else if (t.waitReason === "paused") badge = '<span class="st-badge">на паузе</span>';
  } else if (t.status === "review") badge = '<span class="st-badge">ждёт решения</span>';
  e.innerHTML = "<h3>" + esc(t.title) + "</h3><p>" + esc(t.sub || "") + "</p>" +
    '<div class="who"><span class="dot" style="--c:' + esc(r.color || "#9A9A9A") + '"></span>создал: ' +
    esc(creatorLabel(t)) +
    (t.genSpeed != null ? '<span class="ch">⚡ ' + Number(t.genSpeed).toFixed(1) + " ток/с</span>" : "") +
    badge + "</div>";
  return e;
}
