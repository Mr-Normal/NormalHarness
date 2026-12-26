import { S, role, worker } from "../state.js";
import { $, $$, esc, toast, hashRoute, linkify } from "../dom.js";
import { attachZone, filesReadOnly, uploadZoneFiles } from "../attachments.js";
import { answer } from "../actions.js";

/* ── flow ── */
const flowZones = new Map();
/* Опрос состояния перерисовывает экран каждые ~2 секунды. Чтобы не терять
   выбор пользователя, черновик и прикреплённые файлы, держим их вне DOM. */
const picked = new Map();      // q.id -> выбранный вариант
const drafts = new Map();      // q.id -> текст комментария
const keptFiles = new Map();   // q.id -> уже выбранные вложения

export function renderFlow() {
  const box = $("#flow-list"); box.replaceChildren(); flowZones.clear();
  /* Вопросы подзадач (у тикета есть parentId) адресованы родителю, а не человеку:
     они не показываются в «Потоке человека» (старые записи без поля to — тоже скрываем). */
  const human = q => {
    const t = S.tickets.find(x => x.id === q.ticket);
    return !(t && t.parentId != null);
  };
  const visible = S.questions.filter(human);
  const qs = visible.filter(q => !q.answer).concat(visible.filter(q => q.answer));
  if (!qs.length) {
    box.innerHTML = '<div class="empty">Вопросов пока нет. Воркер задаст вопрос, когда упрётся в решение которое может принять только человек.</div>';
    return;
  }
  qs.forEach(q => box.appendChild(flowCard(q)));
}

function flowCard(q) {
  const r = role(q.role), w = worker(q.by), t = S.tickets.find(x => x.id === q.ticket);
  const isAppr = q.kind === "approval";
  const card = document.createElement("div");
  card.className = "q-card" + (q.answer ? " answered" : "") + (isAppr ? " approval" : "");
  card.dataset.q = q.id;
  card.innerHTML = '<div class="q-head"><span class="dot" style="--c:' + (r ? r.color : "#9A9A9A") + '"></span>' +
    (isAppr ? "Утверждение результата" : "Вопрос") + " · " + esc(r ? r.name : "?") +
    (w ? " · " + esc(w.name) : "") + (t ? " · #" + t.id : "") +
    '<span class="st">' + (q.answer ? "отвечено" : isAppr ? "ждёт утверждения" : "ждёт ответа") + "</span></div><div class=\"q-body\"></div>";
  const body = $(".q-body", card);

  if (q.ticketTitle) {
    const tt = document.createElement("div"); tt.className = "q-label"; tt.textContent = "Тикет: " + q.ticketTitle; body.appendChild(tt);
  }
  const p = document.createElement("p"); p.className = "q-text"; p.innerHTML = linkify(q.text); body.appendChild(p);
  if (q.summary) {
    const sm = document.createElement("div"); sm.className = "q-summary"; sm.textContent = q.summary; body.appendChild(sm);
  }
  if (q.checks && q.checks.length) body.appendChild(checksList(q.checks));

  if (q.answer) body.appendChild(answerBlock(q));
  else answerForm(q, isAppr, card, body);
  return card;
}

function checksList(checks) {
  const ul = document.createElement("ul"); ul.className = "tk-checks";
  checks.forEach(c => {
    const li = document.createElement("li");
    li.innerHTML = '<span class="' + (c.ok ? "ok" : "bad") + '">' + (c.ok ? "✓" : "✗") + "</span><span><b>" +
      esc(c.name) + "</b>" + (c.details ? " — " + esc(c.details) : "") + "</span>";
    ul.appendChild(li);
  });
  return ul;
}

function answerBlock(q) {
  const a = document.createElement("div"); a.className = "q-answ";
  let optLabel = q.answer.option || "";
  const hit = (q.options || []).find(o => typeof o === "object" && o.id === q.answer.option);
  if (hit) optLabel = hit.label || hit.id;
  else if (q.answer.option === "approve") optLabel = "Утвердить";
  else if (q.answer.option === "rework") optLabel = "На доработку";
  if (q.answer.option) { const l = document.createElement("div"); l.className = "line"; l.innerHTML = "<b>Ответ:</b> " + esc(optLabel); a.appendChild(l); }
  if (q.answer.text) { const l = document.createElement("div"); l.className = "line"; l.innerHTML = "<b>Комментарий:</b> " + linkify(q.answer.text); a.appendChild(l); }
  if (q.answer.attachments && q.answer.attachments.length) {
    const l = document.createElement("div"); l.className = "line"; l.innerHTML = "<b>Файлы:</b>";
    a.appendChild(l); a.appendChild(filesReadOnly(q.answer.attachments));
  }
  return a;
}

function answerForm(q, isAppr, card, body) {
  let selected = picked.get(q.id) || null;
  const opts = (q.options || []).map(o => typeof o === "string" ? { id: o, label: o } : { id: o.id || o.label, label: o.label || o.id });
  if (opts.length) {
    const o = document.createElement("div"); o.className = "q-opts";
    opts.forEach(v => {
      const b = document.createElement("button"); b.type = "button"; b.className = "opt";
      if (selected === v.id) b.classList.add("selected");
      b.innerHTML = '<span class="k">' + esc(String(v.label).charAt(0).toUpperCase()) + "</span><span>" +
        esc(String(v.label).replace(/^\s*\d+[.)]\s*/, "")) + "</span>";
      b.onclick = () => {
        selected = (selected === v.id ? null : v.id);
        if (selected) picked.set(q.id, selected); else picked.delete(q.id);
        $$(".opt", o).forEach(x => x.classList.remove("selected"));
        if (selected) b.classList.add("selected");
      };
      o.appendChild(b);
    });
    body.appendChild(o);
  }
  const lab = document.createElement("div"); lab.className = "q-label";
  lab.textContent = isAppr ? "Комментарий (обязателен для доработки)" : "Свой текст / комментарий";
  body.appendChild(lab);
  const ans = document.createElement("div"); ans.className = "q-ans";
  const ta = document.createElement("textarea");
  ta.placeholder = isAppr ? "Что не так / что доделать…" : "Можно добавить свой текст вместе с вариантом…";
  ta.value = drafts.get(q.id) || "";
  ta.addEventListener("input", () => {
    if (ta.value) drafts.set(q.id, ta.value); else drafts.delete(q.id);
  });
  ans.appendChild(ta); body.appendChild(ans);
  const zone = attachZone(() => keptFiles.set(q.id, zone.items()));
  body.appendChild(zone.el);
  const kept = keptFiles.get(q.id);
  if (kept && kept.length) zone.restore(kept);
  flowZones.set(q.id, zone);
  const sub = document.createElement("div"); sub.className = "q-submit";
  const send = document.createElement("button"); send.type = "button"; send.className = "btn pri";
  send.textContent = isAppr ? "Отправить решение" : "Ответить";
  send.onclick = () => {
    const text = ta.value.trim();
    if (isAppr) {
      if (!selected) { toast("Выберите: утвердить или на доработку.", true); return; }
      if (selected === "rework" && !text) { ta.focus(); ta.style.borderColor = "var(--r-s)"; return; }
    } else if (!selected && !text && !zone.files.length) { ta.focus(); return; }
    send.disabled = true;
    uploadZoneFiles(zone).then(({ ats }) => {
      picked.delete(q.id); drafts.delete(q.id); keptFiles.delete(q.id);
      answer(q.id, selected, text, ats);
      send.disabled = false;
    });
  };
  sub.appendChild(send);
  const hint = document.createElement("span"); hint.className = "hint";
  hint.textContent = isAppr ? "решение постановщика закрывает тикет или вернёт на доработку" : "вариант + свой текст + файлы";
  sub.appendChild(hint); body.appendChild(sub);
  card.addEventListener("drop", e => { e.preventDefault(); zone.addFiles(e.dataTransfer.files); });
  card.addEventListener("dragover", e => e.preventDefault());
}

document.addEventListener("paste", e => {
  if (hashRoute().screen !== "flow") return;
  const items = e.clipboardData && e.clipboardData.items ? Array.from(e.clipboardData.items) : [];
  const files = items.filter(i => i.kind === "file").map(i => i.getAsFile()).filter(Boolean);
  if (!files.length) return;
  e.preventDefault();
  const cardEl = (document.activeElement && document.activeElement.closest) ? document.activeElement.closest(".q-card") : null;
  const target = cardEl || $(".q-card:not(.answered)");
  if (!target) return;
  const zone = flowZones.get(target.dataset.q);
  if (zone) zone.addFiles(files);
});
