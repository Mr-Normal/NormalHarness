import { $, esc, mdHtml, linkify } from "../dom.js";
import { S } from "../state.js";
import { doRun, retry, decide, answer, restartRun } from "../actions.js";

/* общий конструктор карточки чата */
export function addChatCard(box, cls, cap, st, fill) {
  const c = document.createElement("section"); c.className = "tk-card " + cls;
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
  });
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
export function questionPanel(box, t, tid) {
  if (t.status !== "wait") return;
  const q = (S.questions || []).find(x => String(x.ticket) === tid && !x.answer && x.kind !== "approval");
  if (!q) return;
  addChatCard(box, "", "Вопрос от агента", q.t || "ждёт ответа", b => {
    const p = document.createElement("div"); p.className = "tk-msg"; p.innerHTML = linkify(q.text || ""); b.appendChild(p);
    (q.options || []).forEach(o => {
      const id = typeof o === "string" ? o : (o.id || o.label);
      const label = typeof o === "string" ? o : (o.label || o.id);
      const btn = document.createElement("button"); btn.type = "button"; btn.className = "btn sm";
      btn.style.marginRight = "8px"; btn.style.marginTop = "8px"; btn.textContent = label;
      btn.onclick = () => answer(q.id, id, "", []);
      b.appendChild(btn);
    });
    const ta = document.createElement("textarea"); ta.id = "tk-answer-text"; ta.placeholder = "Ответ / комментарий постановщика…";
    ta.style.cssText = "width:100%;min-height:70px;margin-top:10px;padding:10px 12px;border:1px solid var(--m-b);border-radius:7px;background:var(--w-b);font:13px/1.55 monospace";
    b.appendChild(ta);
    const snd = document.createElement("button"); snd.type = "button"; snd.className = "btn pri"; snd.style.marginTop = "8px";
    snd.textContent = "Ответить";
    snd.onclick = () => {
      const text = ta.value.trim();
      if (!text) { ta.focus(); return; }
      answer(q.id, null, text, []);
    };
    b.appendChild(snd);
  });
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
  });
}
