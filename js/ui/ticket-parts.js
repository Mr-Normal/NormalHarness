import { $, $$, esc, mdHtml, linkify } from "../dom.js";
import { S } from "../state.js";
import { doRun, retry, decide, answer, restartRun } from "../actions.js";
import { sigKey } from "../patch.js";

/* общий конструктор карточки чата; key обязателен для точечного патча */
export function addChatCard(box, cls, cap, st, fill, key) {
  const c = document.createElement("section"); c.className = "tk-card " + cls;
  if (key) c.dataset.key = key;
  const capEl = document.createElement("div"); capEl.className = "tk-cap2";
  capEl.innerHTML = "<span>" + cap + "</span>" + (st ? '<span class="st">' + esc(st) + "</span>" : "");
  const bodyEl = document.createElement("div"); bodyEl.className = "tk-body";
  fill(bodyEl);
  c.appendChild(capEl); c.appendChild(bodyEl); box.appendChild(c);
  return c;
}

/* блок «Результат / ошибка / проверки / решение постановщика» */
export function resultPanel(box, t) {
  const work = t.status === "work";
  if (work || !t.result) return;
  const isErr = !!t.errorText;
  const cap = isErr ? "Ошибка прогона"
    : t.status === "review" ? "Результат · на утверждении"
    : t.status === "wait" ? "Вопрос / сообщение модели" : "Результат · утверждено";
  const cls = t.status === "done" ? "done" : "";
  addChatCard(box, cls, cap + (t.sec ? " · " + t.sec + "s" : ""), t.finishedAt || "", b => {
    if (isErr) {
      const eb = document.createElement("div"); eb.className = "tk-banner err"; eb.style.marginBottom = "10px";
      eb.textContent = "Модель не смогла выполнить задачу. Ниже — причина и что можно сделать.";
      b.appendChild(eb);
    }
    const res = document.createElement("div"); res.className = "tk-result"; res.id = "tk-result";
    res.innerHTML = mdHtml(t.result);
    b.appendChild(res);
    if ((t.checks || []).length) {
      const cap2 = document.createElement("div"); cap2.className = "t-cap"; cap2.style.marginTop = "12px";
      cap2.textContent = "Проверки модели"; b.appendChild(cap2);
      const ul = document.createElement("ul"); ul.className = "tk-checks";
      t.checks.forEach(c => {
        const li = document.createElement("li");
        li.innerHTML = '<span class="' + (c.ok ? "ok" : "bad") + '">' + (c.ok ? "✓" : "✗") +
          "</span><span><b>" + esc(c.name) + "</b>" + (c.details ? " — " + esc(c.details) : "") + "</span>";
        ul.appendChild(li);
      });
      b.appendChild(ul);
    }
    if (t.status === "review" && isErr) errorDecision(b, t);
    else if (t.status === "review") reviewDecision(b, t);
    else copyButton(b, t);
  }, sigKey("result", [t.status, t.result || "", t.errorText || "", t.checks || [],
    t.sec || "", t.finishedAt || "", t.aborted ? 1 : 0].join("|")));
}

function errorDecision(b, t) {
  const d = document.createElement("div"); d.className = "tk-decision";
  const row = document.createElement("div"); row.className = "row";
  const rp = document.createElement("button"); rp.type = "button"; rp.className = "btn pri"; rp.id = "tk-retry";
  rp.textContent = "↻ Повторить прогон"; rp.onclick = () => retry(t.id);
  const cl = document.createElement("button"); cl.type = "button"; cl.className = "btn"; cl.id = "tk-close";
  cl.textContent = "Закрыть тикет"; cl.onclick = () => decide(t.id, "approve", "");
  const hint = document.createElement("span"); hint.className = "hint"; hint.textContent = "решение принимает постановщик";
  row.appendChild(rp); row.appendChild(cl); row.appendChild(hint);
  d.appendChild(row); b.appendChild(d);
}

function reviewDecision(b, t) {
  const d = document.createElement("div"); d.className = "tk-decision";
  const lab = document.createElement("label");
  lab.style.cssText = "font:700 12px monospace;letter-spacing:.08em;text-transform:uppercase;color:var(--m-b)";
  lab.textContent = "Комментарий постановщика (для доработки обязателен)";
  const ta = document.createElement("textarea"); ta.id = "tk-decision-text"; ta.placeholder = "Что не так / что доделать…";
  const row = document.createElement("div"); row.className = "row";
  const ok = document.createElement("button"); ok.type = "button"; ok.className = "btn pri"; ok.id = "tk-approve";
  ok.textContent = "✓ Утвердить"; ok.onclick = () => decide(t.id, "approve", ta.value.trim());
  const rw = document.createElement("button"); rw.type = "button"; rw.className = "btn"; rw.id = "tk-rework";
  rw.textContent = "↺ На доработку";
  rw.title = "Модель продолжит с того места, где остановилась, и учтёт комментарий";
  rw.onclick = () => {
    if (!ta.value.trim()) { ta.focus(); ta.style.borderColor = "var(--r-s)"; return; }
    decide(t.id, "rework", ta.value.trim());
  };
  const fresh = document.createElement("button"); fresh.type = "button"; fresh.className = "btn"; fresh.id = "tk-restart";
  fresh.textContent = "↺ С чистого листа";
  fresh.title = "Забыть прошлый диалог и выполнить тикет заново";
  fresh.onclick = () => {
    if (confirm("Перезапустить тикет #" + t.id + " с чистого листа? Прошлый контекст прогона будет забыт.")) restartRun(t.id);
  };
  const hint = document.createElement("span"); hint.className = "hint"; hint.textContent = "закрывает только постановщик";
  row.appendChild(ok); row.appendChild(rw); row.appendChild(fresh); row.appendChild(hint);
  d.appendChild(lab); d.appendChild(ta); d.appendChild(row);
  b.appendChild(d);
}

function copyButton(b, t) {
  const copy = document.createElement("button"); copy.type = "button"; copy.className = "btn sm copy-btn"; copy.style.marginTop = "10px";
  copy.textContent = "⧉ Копировать текст";
  copy.onclick = () => {
    try {
      navigator.clipboard.writeText(String(t.result || ""));
      copy.textContent = "✓ Скопировано";
      setTimeout(() => copy.textContent = "⧉ Копировать текст", 1200);
    } catch (e) { /* clipboard недоступен */ }
  };
  b.appendChild(copy);
}

/* вопрос модели — можно ответить прямо в чате */
const qPanelSel = new Map();    // q.id -> массив выбранных id по пунктам
const qPanelText = new Map();   // q.id -> массив текстов по пунктам

export function questionPanel(box, t, tid) {
  if (t.status !== "wait") return;
  const q = (S.questions || []).find(x => String(x.ticket) === tid && !x.answer && x.kind !== "approval");
  if (!q) return;
  addChatCard(box, "", "Вопрос от агента", q.t || "ждёт ответа", b => {
    if (q.text) { const p = document.createElement("div"); p.className = "tk-msg"; p.innerHTML = linkify(q.text); b.appendChild(p); }
    const normOpts = opts => (opts || []).map(o => typeof o === "string"
      ? { id: o, label: o }
      : { id: String(o.id || o.label || ""), label: String(o.label || o.id || "") }).filter(o => o.label);
    const items = (Array.isArray(q.items) && q.items.length)
      ? q.items.map(it => ({ text: it.text || "", options: normOpts(it.options), multi: !!it.multi }))
      : [{ text: q.text || "", options: normOpts(q.options), multi: !!q.multi }];
    const prevSel = qPanelSel.get(q.id);
    const prevText = qPanelText.get(q.id);
    const sel = items.map((_, i) => Array.isArray(prevSel && prevSel[i]) ? prevSel[i].slice() : []);
    const texts = items.map((_, i) => (prevText && prevText[i]) || "");
    items.forEach((it, idx) => {
      if (it.text && items.length > 1) {
        const lab = document.createElement("div"); lab.className = "q-label";
        lab.style.margin = "10px 0 4px"; lab.textContent = (idx + 1) + ". " + it.text;
        b.appendChild(lab);
      }
      if (it.options.length) {
        const o = document.createElement("div"); o.className = "q-opts";
        it.options.forEach(v => {
          const btn = document.createElement("button"); btn.type = "button"; btn.className = "opt";
          if (sel[idx].includes(v.id)) btn.classList.add("selected");
          btn.innerHTML = '<span class="k">' + esc(String(v.label).charAt(0).toUpperCase()) + "</span><span>" + esc(v.label) + "</span>";
          btn.onclick = () => {
            if (it.multi) {
              sel[idx] = sel[idx].includes(v.id) ? sel[idx].filter(x => x !== v.id) : sel[idx].concat(v.id);
            } else {
              sel[idx] = sel[idx].length === 1 && sel[idx][0] === v.id ? [] : [v.id];
            }
            qPanelSel.set(q.id, sel.map(a => a.slice()));
            $$(".opt", o).forEach((x, j) => {
              if (sel[idx].includes(it.options[j].id)) x.classList.add("selected"); else x.classList.remove("selected");
            });
          };
          o.appendChild(btn);
        });
        b.appendChild(o);
      }
      const ta = document.createElement("textarea");
      ta.placeholder = it.options.length ? "Комментарий к пункту (необязательно)…" : "Ответ / комментарий…";
      ta.style.cssText = "width:100%;min-height:60px;margin-top:8px;padding:10px 12px;border:1px solid var(--m-b);border-radius:7px;background:var(--w-b);font:13px/1.55 monospace";
      ta.value = texts[idx] || "";
      ta.addEventListener("input", () => { texts[idx] = ta.value; qPanelText.set(q.id, texts.slice()); });
      b.appendChild(ta);
    });
    const snd = document.createElement("button"); snd.type = "button"; snd.className = "btn pri"; snd.style.marginTop = "8px";
    snd.textContent = "Ответить";
    snd.onclick = () => {
      const answers = items.map((_, i) => ({ selected: sel[i], text: texts[i].trim() }));
      if (!answers.some(a => a.selected.length || a.text)) { b.querySelector("textarea").focus(); return; }
      const whole = texts.map(x => x.trim()).filter(Boolean).join("\n");
      qPanelSel.delete(q.id); qPanelText.delete(q.id);
      answer(q.id, null, whole, [], answers);
    };
    b.appendChild(snd);
  }, sigKey("question", [q.id, q.text || "", q.options || [], q.items || [],
    q.multi ? 1 : 0, q.t || "", q.summary || ""].join("|")));
}

/* журнал тикета */
export function journalPanel(box, t) {
  if (!(t.log || []).length) return;
  addChatCard(box, "", "Журнал", t.log.length + " запис.", b => {
    const ul = document.createElement("ul"); ul.className = "tk-steps";
    t.log.slice(-12).forEach(l => {
      const li = document.createElement("li"); li.className = "tk-step tools";
      li.innerHTML = '<span class="tm">' + esc(l.t) + " " + esc(l.who) + "</span><span>" + esc(l.text) + "</span>";
      ul.appendChild(li);
    });
    b.appendChild(ul);
  }, sigKey("journal", t.log.slice(-12)));
}
