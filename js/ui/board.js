import { S, role, creatorLabel } from "../state.js";
import { $, esc } from "../dom.js";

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

export function renderBoard(roleId) {
  const r = role(roleId); if (!r) return;
  $("#b-eyebrow").textContent = "Доска · " + r.name;
  $("#b-title").textContent = "Очередь «" + r.name + "»";
  const ts = S.tickets.filter(t => t.role === r.id);
  const q = newestFirst(ts.filter(t => t.status === "queue")), w = newestFirst(ts.filter(t => t.status === "work")),
        wait = newestFirst(ts.filter(t => WAITING.includes(t.status))),
        d = newestFirst(ts.filter(t => t.status === "done"));
  const apOn = !!(S.settings && S.settings.runner);
  $("#b-counts").innerHTML = "<span>очередь <b>" + q.length + "</b></span><span>в работе <b>" + w.length +
    "</b></span><span>в ожидании <b>" + wait.length +
    "</b></span><span>готово <b>" + d.length + "</b></span><span>автопилот <b>" + (apOn ? "вкл" : "выкл") + "</b></span>";
  const box = $("#b-cols"); box.replaceChildren();
  box.appendChild(col("Очередь", q.length, "", q.map(card), "Пусто: задачу создаёте вы"));
  box.appendChild(col("В работе", w.length, "live", w.map(card), "Пусто: воркер не занят"));
  box.appendChild(col("В ожидании", wait.length, "live", wait.map(card), "Пусто: нет тикетов, ждущих решения"));
  box.appendChild(col("Готово", d.length, "", d.map(card), "Пусто", DONE_VISIBLE, "done:" + r.id));
}

function col(title, n, live, cards, emptyText, collapseAfter, key) {
  const s = document.createElement("section");
  s.innerHTML = '<div class="col-head"><strong>' + title + '</strong><span class="n ' + live + '">' + n + "</span></div>";
  const b = document.createElement("div"); b.className = "col-body";
  const head = cards.slice(0, collapseAfter == null ? cards.length : collapseAfter);
  const tail = collapseAfter == null ? [] : cards.slice(collapseAfter);
  if (cards.length) head.forEach(c => b.appendChild(c));
  else b.innerHTML = '<div class="empty">' + esc(emptyText || "Пусто") + "</div>";
  if (tail.length) {
    const d = document.createElement("details"); d.className = "col-more";
    if (key) {
      d.open = openMore.has(key);
      d.addEventListener("toggle", () => {
        if (d.open) openMore.add(key); else openMore.delete(key);
      });
    }
    const sum = document.createElement("summary");
    sum.textContent = "ещё " + tail.length + " готов" + (tail.length === 1 ? "ый" : "ых");
    d.appendChild(sum);
    const more = document.createElement("div"); more.className = "col-more-body";
    tail.forEach(c => more.appendChild(c));
    d.appendChild(more);
    b.appendChild(d);
  }
  s.appendChild(b); return s;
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
    esc(creatorLabel(t)) + badge + "</div>";
  return e;
}
