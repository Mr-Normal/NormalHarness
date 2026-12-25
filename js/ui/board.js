import { S, role } from "../state.js";
import { $, esc } from "../dom.js";

const WAITING = ["review", "wait", "hold"];

export function renderBoard(roleId) {
  const r = role(roleId); if (!r) return;
  $("#b-eyebrow").textContent = "Доска · " + r.name;
  $("#b-title").textContent = "Очередь «" + r.name + "»";
  const ts = S.tickets.filter(t => t.role === r.id);
  const q = ts.filter(t => t.status === "queue"), w = ts.filter(t => t.status === "work"),
        wait = ts.filter(t => WAITING.includes(t.status)),
        d = ts.filter(t => t.status === "done");
  const apOn = !!(S.settings && S.settings.runner);
  $("#b-counts").innerHTML = "<span>очередь <b>" + q.length + "</b></span><span>в работе <b>" + w.length +
    "</b></span><span>в ожидании <b>" + wait.length +
    "</b></span><span>готово <b>" + d.length + "</b></span><span>автопилот <b>" + (apOn ? "вкл" : "выкл") + "</b></span>";
  const box = $("#b-cols"); box.replaceChildren();
  box.appendChild(col("Очередь", q.length, "", q.map(card), "Пусто: задачу создаёте вы"));
  box.appendChild(col("В работе", w.length, "live", w.map(card), "Пусто: воркер не занят"));
  box.appendChild(col("В ожидании", wait.length, "live", wait.map(card), "Пусто: нет тикетов, ждущих решения"));
  box.appendChild(col("Готово", d.length, "", d.map(card), "Пусто"));
}

function col(title, n, live, cards, emptyText) {
  const s = document.createElement("section");
  s.innerHTML = '<div class="col-head"><strong>' + title + '</strong><span class="n ' + live + '">' + n + "</span></div>";
  const b = document.createElement("div"); b.className = "col-body";
  if (cards.length) cards.forEach(c => b.appendChild(c));
  else b.innerHTML = '<div class="empty">' + esc(emptyText || "Пусто") + "</div>";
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
  e.innerHTML = "<h3>" + esc(t.title) + "</h3><p>" + esc(t.sub || "") + "</p>" +
    '<div class="who"><span class="dot" style="--c:' + esc(r.color || "#9A9A9A") + '"></span>создал: ' +
    esc(t.from || "человек") + "</div>";
  return e;
}
