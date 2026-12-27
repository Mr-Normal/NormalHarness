import { S, role, worker } from "../state.js";
import { $, $$, esc, toast, hashRoute, linkify } from "../dom.js";
import { attachZone, filesReadOnly, uploadZoneFiles } from "../attachments.js";
import { answer } from "../actions.js";
import { patchChildren, sigKey } from "../patch.js";

/* ── flow ── */
const flowZones = new Map();
/* Опрос состояния перерисовывает экран каждые ~2 секунды. Чтобы не терять
   выбор пользователя, черновик и прикреплённые файлы, держим их вне DOM. */
const picked = new Map();      // q.id -> массив выбранных id по пунктам (approval: строка)
const drafts = new Map();      // q.id -> массив текстов по пунктам
const keptFiles = new Map();   // q.id -> уже выбранные вложения
/* key -> { el, qid }: карточки переживают опрос и перерисовываются только при
   изменении самого вопроса (ответ, текст, опции), а не всей страницы. */
const flowCards = new Map();

/* Пункты вопроса: [{text, options:[{id,label}], multi}].
   Поддерживает новый формат (q.items) и старый (q.text + q.options). */
export function qItems(q) {
  const normOpts = opts => (opts || []).map(o => typeof o === "string"
    ? { id: o, label: o }
    : { id: String(o.id || o.label || ""), label: String(o.label || o.id || "") })
    .filter(o => o.label);
  if (Array.isArray(q.items) && q.items.length) {
    return q.items.map(it => ({
      text: it.text || "",
      options: normOpts(it.options),
      multi: !!it.multi,
    }));
  }
  return [{ text: q.text || "", options: normOpts(q.options), multi: !!q.multi }];
}

/* Вопрос человека виден в «Потоке человека», если:
   - это вопрос корневого тикета (parentId == None), или
   - это approval (решение «утвердить/на доработку»), даже если тикет — подзадача.
   Вопросы подзадач (kind=question, parentId != null) адресованы родителю и скрыты. */
export function isHumanQuestion(q) {
  const t = S && S.tickets ? S.tickets.find(x => x.id === q.ticket) : null;
  if (!t) return true;
  if (t.parentId != null && q.kind !== "approval") return false;
  return true;
}

/* Время вопроса: id вида q<мс-эпоха>, иначе answer.at / q.t. */
function questionTime(q) {
  const m = String(q.id || "").match(/\d{10,}/);
  if (m) return Number(m[0]);
  const a = q.answer && (q.answer.at || q.answer.t);
  if (typeof a === "number") return a;
  return Date.parse(a || q.t || "") || 0;
}

export function renderFlow() {
  const box = $("#flow-list");
  const visible = S.questions.filter(isHumanQuestion);
  /* История (отвеченные, в т.ч. утверждения результата) — самые новые сверху. */
  const answered = visible.filter(q => q.answer).sort((a, b) => questionTime(b) - questionTime(a));
  const qs = visible.filter(q => !q.answer).concat(answered);
  if (!qs.length) {
    const e = document.createElement("div");
    e.className = "empty";
    e.dataset.key = "empty";
    e.textContent = "Вопросов пока нет. Воркер задаст вопрос, когда упрётся в решение которое может принять только человек.";
    patchChildren(box, [e]);
    flowCards.clear();
    flowZones.clear();
    return;
  }
  const keep = new Set();
  const nodes = qs.map(q => {
    const ticket = S.tickets.find(x => x.id === q.ticket);
    const key = sigKey("q", {
      q,
      roleName: (role(q.role) || {}).name || "",
      workerName: (worker(q.by) || {}).name || "",
      ticketTitle: ticket ? (ticket.title || "") : "",
    });
    keep.add(key);
    const hit = flowCards.get(key);
    if (hit) return hit.el;
    const el = flowCard(q);
    el.dataset.key = key;
    flowCards.set(key, { el, qid: q.id });
    return el;
  });
  for (const [k, v] of Array.from(flowCards)) {
    if (keep.has(k)) continue;
    flowCards.delete(k);
  }
  const alive = new Set(Array.from(flowCards.values()).map(v => v.qid));
  for (const qid of Array.from(flowZones.keys())) if (!alive.has(qid)) flowZones.delete(qid);
  patchChildren(box, nodes);
  // текстовые поля в карточках растягиваются по содержимому, чтобы был виден весь текст
  box.querySelectorAll("textarea").forEach(autoGrow);
}

function autoGrow(ta) {
  if (!ta) return;
  ta.style.overflowY = "hidden";
  ta.style.height = "auto";
  ta.style.height = Math.max(ta.scrollHeight + 2, 76) + "px";
}

window.addEventListener("resize", () => {
  const box = document.getElementById("flow-list");
  if (box) box.querySelectorAll("textarea").forEach(autoGrow);
});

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

function optLabel(q, id) {
  for (const it of qItems(q)) {
    const hit = it.options.find(o => o.id === id);
    if (hit) return hit.label;
  }
  if (id === "approve") return "Утвердить";
  if (id === "rework") return "На доработку";
  return id;
}

function answerBlock(q) {
  const a = document.createElement("div"); a.className = "q-answ";
  const ans = q.answer || {};
  const items = qItems(q);
  const rendered = [];
  if (Array.isArray(ans.items) && ans.items.length) {
    items.forEach((it, idx) => {
      const ai = ans.items[idx] || {};
      const sel = Array.isArray(ai.selected) ? ai.selected : (ai.selected ? [ai.selected] : []);
      const labels = sel.map(s => optLabel(q, s));
      const txt = String(ai.text || "").trim();
      if (!labels.length && !txt) return;
      const line = document.createElement("div"); line.className = "line";
      if (items.length > 1) {
        const b = document.createElement("b"); b.textContent = it.text || ("Пункт " + (idx + 1));
        line.appendChild(b); line.appendChild(document.createElement("br"));
      }
      if (labels.length) {
        const b = document.createElement("b"); b.textContent = "Выбрано: ";
        line.appendChild(b); line.appendChild(document.createTextNode(labels.join(", ")));
        if (txt) line.appendChild(document.createElement("br"));
      }
      if (txt) {
        const b = document.createElement("b"); b.textContent = "Ответ: ";
        line.appendChild(b);
        const span = document.createElement("span"); span.innerHTML = linkify(txt); line.appendChild(span);
      }
      a.appendChild(line); rendered.push(line);
    });
  } else if (ans.items === undefined || !Array.isArray(ans.items)) {
    // старый формат: один option / selected / text
    const opt = ans.option || "";
    const selected = Array.isArray(ans.selected) ? ans.selected : [];
    if (opt) {
      const l = document.createElement("div"); l.className = "line";
      l.innerHTML = "<b>Ответ:</b> " + esc(optLabel(q, opt)); a.appendChild(l);
    }
    if (selected.length) {
      const l = document.createElement("div"); l.className = "line";
      l.innerHTML = "<b>Выбрано:</b> " + esc(selected.map(s => optLabel(q, s)).join(", ")); a.appendChild(l);
    }
    if (ans.text && !rendered.length) {
      const l = document.createElement("div"); l.className = "line";
      l.innerHTML = "<b>Комментарий:</b> " + linkify(ans.text); a.appendChild(l);
    }
  }
  if (ans.attachments && ans.attachments.length) {
    const l = document.createElement("div"); l.className = "line"; l.innerHTML = "<b>Файлы:</b>";
    a.appendChild(l); a.appendChild(filesReadOnly(ans.attachments));
  }
  return a;
}

function answerForm(q, isAppr, card, body) {
  const items = qItems(q);
  /* approval — один выбор (approve/rework), обычный вопрос — по каждому пункту свой выбор */
  let sel;
  let texts;
  if (isAppr) {
    sel = typeof picked.get(q.id) === "string" ? picked.get(q.id) : null;
    texts = typeof drafts.get(q.id) === "string" ? drafts.get(q.id) : "";
  } else {
    let s = picked.get(q.id);
    if (!Array.isArray(s)) s = [];
    sel = items.map((_, i) => Array.isArray(s[i]) ? s[i].slice() : []);
    let t = drafts.get(q.id);
    if (typeof t === "string") t = [t];
    if (!Array.isArray(t)) t = [];
    texts = items.map((_, i) => t[i] || "");
  }

  if (isAppr) {
    const opts = [{ id: "approve", label: "Утвердить" }, { id: "rework", label: "На доработку" }];
    const o = document.createElement("div"); o.className = "q-opts";
    opts.forEach(v => {
      const b = document.createElement("button"); b.type = "button"; b.className = "opt";
      if (sel === v.id) b.classList.add("selected");
      b.innerHTML = '<span class="k">' + esc(String(v.label).charAt(0).toUpperCase()) + "</span><span>" + esc(v.label) + "</span>";
      b.onclick = () => {
        sel = (sel === v.id ? null : v.id);
        picked.set(q.id, sel);
        $$(".opt", o).forEach(x => x.classList.remove("selected"));
        if (sel) b.classList.add("selected");
      };
      o.appendChild(b);
    });
    body.appendChild(o);
  } else {
    items.forEach((it, idx) => {
      if (items.length > 1) {
        const lab = document.createElement("div"); lab.className = "q-label";
        lab.textContent = (idx + 1) + ". " + (it.text || ("Пункт " + (idx + 1)));
        body.appendChild(lab);
      } else if (it.text && it.text !== q.text) {
        const lab = document.createElement("div"); lab.className = "q-label";
        lab.textContent = it.text;
        body.appendChild(lab);
      }
      if (it.options.length) {
        const o = document.createElement("div"); o.className = "q-opts";
        it.options.forEach(v => {
          const b = document.createElement("button"); b.type = "button"; b.className = "opt";
          if (sel[idx].includes(v.id)) b.classList.add("selected");
          b.innerHTML = '<span class="k">' + esc(String(v.label).charAt(0).toUpperCase()) + "</span><span>" +
            esc(String(v.label).replace(/^\s*\d+[.)]\s*/, "")) + "</span>";
          b.onclick = () => {
            if (it.multi) {
              sel[idx] = sel[idx].includes(v.id) ? sel[idx].filter(x => x !== v.id) : sel[idx].concat(v.id);
            } else {
              sel[idx] = sel[idx].length === 1 && sel[idx][0] === v.id ? [] : [v.id];
            }
            picked.set(q.id, sel);
            $$(".opt", o).forEach((x, j) => {
              if (sel[idx].includes(it.options[j].id)) x.classList.add("selected"); else x.classList.remove("selected");
            });
          };
          o.appendChild(b);
        });
        body.appendChild(o);
      }
      const ans = document.createElement("div"); ans.className = "q-ans";
      const ta = document.createElement("textarea");
      ta.placeholder = isAppr ? "Что не так / что доделать…"
        : (items.length > 1 ? "Ответ / комментарий по этому пункту…" : "Можно добавить свой текст вместе с вариантом…");
      ta.value = texts[idx] || "";
      ta.addEventListener("input", () => {
        texts[idx] = ta.value;
        drafts.set(q.id, texts);
        autoGrow(ta);
      });
      autoGrow(ta);
      ans.appendChild(ta); body.appendChild(ans);
    });
  }

  if (isAppr) {
    const lab = document.createElement("div"); lab.className = "q-label";
    lab.textContent = "Комментарий (обязателен для доработки)";
    body.appendChild(lab);
    const ans = document.createElement("div"); ans.className = "q-ans";
    const ta = document.createElement("textarea");
    ta.placeholder = "Что не так / что доделать…";
    ta.value = texts || "";
    ta.addEventListener("input", () => { drafts.set(q.id, ta.value); texts = ta.value; autoGrow(ta); });
    autoGrow(ta);
    ans.appendChild(ta); body.appendChild(ans);
  }

  const zone = attachZone(() => keptFiles.set(q.id, zone.items()));
  body.appendChild(zone.el);
  const kept = keptFiles.get(q.id);
  if (kept && kept.length) zone.restore(kept);
  flowZones.set(q.id, zone);

  const sub = document.createElement("div"); sub.className = "q-submit";
  const send = document.createElement("button"); send.type = "button"; send.className = "btn pri";
  send.textContent = isAppr ? "Отправить решение" : "Ответить";
  send.onclick = () => {
    if (isAppr) {
      if (!sel) { toast("Выберите: утвердить или на доработку.", true); return; }
      const text = String(texts || "").trim();
      if (sel === "rework" && !text) {
        const ta = $("textarea", $(".q-ans", body)); if (ta) ta.focus();
        return;
      }
      send.disabled = true;
      uploadZoneFiles(zone).then(({ ats }) => {
        picked.delete(q.id); drafts.delete(q.id); keptFiles.delete(q.id);
        answer(q.id, sel, text, ats);
        send.disabled = false;
      });
      return;
    }
    const anySel = sel.some(a => a && a.length);
    const anyText = texts.some(t => String(t || "").trim());
    if (!anySel && !anyText && !zone.files.length) {
      toast("Выберите вариант или напишите ответ.", true); return;
    }
    const answers = items.map((_, i) => ({ selected: sel[i] || [], text: String(texts[i] || "").trim() }));
    const whole = texts.map(t => String(t || "").trim()).filter(Boolean).join("\n");
    send.disabled = true;
    uploadZoneFiles(zone).then(({ ats }) => {
      picked.delete(q.id); drafts.delete(q.id); keptFiles.delete(q.id);
      answer(q.id, null, whole, ats, answers);
      send.disabled = false;
    });
  };
  sub.appendChild(send);
  const hint = document.createElement("span"); hint.className = "hint";
  hint.textContent = isAppr ? "решение постановщика закрывает тикет или вернёт на доработку"
    : (items.length > 1 ? "можно выбрать варианты в каждом пункте и добавить текст" : "вариант + свой текст + файлы");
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
