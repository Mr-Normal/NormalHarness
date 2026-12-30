import { $, esc, fmtSize, ticketFileUrl } from "../dom.js";
import { S, role, creatorLabel } from "../state.js";
import { doRun, retry, decide, abortRun, resumeRun, restartRun, emergencyClose } from "../actions.js";
import { addChatCard, resultPanel, questionPanel, journalPanel } from "./ticket-parts.js";
import { childrenPanel } from "./children.js";
import { BRIDGE } from "../config.js";
import { getModelDefaults } from "../api.js";
import { patchChildren, sigKey } from "../patch.js";

/* лимиты контекста по воркеру — тянем из API один раз и кэшируем */
const ctxLimits = {};
function ctxLimit(t) {
  const wid = (t.ctx || {}).worker;
  if (!wid) return Promise.resolve(null);
  if (wid in ctxLimits) return Promise.resolve(ctxLimits[wid]);
  return getModelDefaults(wid).then(d => {
    ctxLimits[wid] = (d && d.contextLength) || null;
    return ctxLimits[wid];
  }).catch(() => null);
}

function renderCtx(box, t) {
  const c = t.ctx || {};
  const hasSpeed = t.genSpeed != null;
  const cap = c.used ? ("Контекст модели" + (c.model ? " · " + c.model : "")) : "Скорость генерации";
  const card = addChatCard(box, "", cap, c.at || "", b => {
    if (c.used) {
      const bar = document.createElement("div"); bar.className = "ctx-bar";
      const fill = document.createElement("div"); fill.className = "ctx-fill";
      bar.appendChild(fill);
      const lbl = document.createElement("div"); lbl.className = "ctx-label";
      b.appendChild(bar); b.appendChild(lbl);
      const paint = lim => {
        const used = c.used || 0;
        const pct = lim ? Math.min(100, Math.round(used * 100 / lim)) : null;
        fill.style.width = (pct == null ? 100 : pct) + "%";
        fill.style.background = pct == null ? "var(--bl-b)" : pct > 90 ? "var(--r-s)" : pct > 70 ? "#EE8C41" : "var(--bl-b)";
        lbl.textContent = lim
          ? used.toLocaleString("ru-RU") + " / " + lim.toLocaleString("ru-RU") + " токенов · " + pct + "%"
          : used.toLocaleString("ru-RU") + " токенов занято · лимит окна неизвестен";
      };
      paint(ctxLimits[c.worker] || null);
      ctxLimit(t).then(lim => { if (lim) paint(lim); });
    }
    if (hasSpeed) {
      const spd = document.createElement("div");
      spd.className = "ctx-label";
      if (c.used) spd.style.marginTop = "6px";
      spd.textContent = "⚡ Средняя скорость: " + Number(t.genSpeed).toFixed(1) + " ток/с · " +
        Number(t.genTokens || 0).toLocaleString("ru-RU") + " выходных токенов за " +
        Number(t.genSec || 0).toFixed(1) + " с" +
        (t.genCalls ? " · " + t.genCalls + " выз." : "");
      b.appendChild(spd);
    } else {
      const spd = document.createElement("div");
      spd.className = "ctx-label";
      if (c.used) spd.style.marginTop = "6px";
      spd.style.opacity = "0.65";
      spd.textContent = "⚡ Средняя скорость: пока нет данных — появится после прогона с usage";
      b.appendChild(spd);
    }
  }, sigKey("ctx", [t.ctx || {}, t.genSpeed, t.genTokens, t.genSec, t.genCalls]));
  card.classList.add("tk-ctx-card");
}

export function renderTicket(id) {
  const tid = String(id);
  const t = S.tickets.find(x => String(x.id) === tid);
  const box = $("#tk-chat");
  if (!t) {
    $("#tk-title").textContent = "Тикет #" + tid + " не найден";
    $("#tk-eyebrow").textContent = "Тикет";
    $("#tk-actions").replaceChildren();
    box.innerHTML = '<div class="empty">Такого тикета нет — возможно, его удалили или состояние ещё не загрузилось.</div>';
    return;
  }
  const r = role(t.role) || { name: "?" };
  const eyebrow = "Тикет #" + t.id + " · " + (r.name || "?") +
    (t.genSpeed != null ? " · ⚡ " + Number(t.genSpeed).toFixed(1) + " ток/с" : "");
  const eyebrowEl = $("#tk-eyebrow");
  if (eyebrowEl.textContent !== eyebrow) eyebrowEl.textContent = eyebrow;
  const titleEl = $("#tk-title");
  if (titleEl.textContent !== (t.title || "Без названия")) titleEl.textContent = t.title || "Без названия";
  const work = t.status === "work";
  const showThink = work;   // готовые мысли уже целиком лежат в «Шагах прогона»

  /* если пользователь читает размышление — не дёргаем прокрутку вниз */
  const prevThink = $("#tk-think");
  const prevScroll = prevThink ? {
    top: prevThink.scrollTop,
    bottom: prevThink.scrollHeight - prevThink.scrollTop - prevThink.clientHeight,
  } : null;

  renderActions(t, work);
  /* Собираем новые карточки в стороне и точечно применяем к чату: неизменившиеся
     карточки (с полями ввода, выделением, открытыми спойлерами) остаются теми же
     DOM-узлами. */
  const next = document.createElement("div");
  renderBanner(next, t);
  renderCtx(next, t);
  renderSetup(next, t, r);
  childrenPanel(next, t, r);
  renderTrace(next, t);
  if (showThink) {
    addChatCard(next, "", work ? "Размышление модели · печатается" : "Размышление модели",
      (t.thinking ? t.thinking.length + " симв." : "ждём…"), b => {
        const th = document.createElement("div"); th.className = "tk-think-box"; th.id = "tk-think";
        th.textContent = t.thinking || "";
        b.appendChild(th);
      }, sigKey("think", [work ? 1 : 0, t.thinking || ""]));
  }
  if (work && t.draft) {
    addChatCard(next, "", "Ответ печатается…", t.draft.length + " симв.", b => {
      const d = document.createElement("div"); d.className = "tk-result"; d.id = "tk-draft";
      d.textContent = t.draft;
      b.appendChild(d);
    }, sigKey("draft", t.draft || ""));
  }
  resultPanel(next, t);
  questionPanel(next, t, tid);
  journalPanel(next, t);
  patchChildren(box, Array.from(next.children));

  if (work && prevScroll) {
    const th = $("#tk-think");
    if (th) {
      if (prevScroll.bottom > 60 && prevScroll.top > 0) th.scrollTop = prevScroll.top;
      else th.scrollTop = th.scrollHeight;
    }
  }
}

function renderActions(t, work) {
  const acts = document.createElement("div"); acts.className = "tk-actions";
  if (t.status === "queue") {
    const b = document.createElement("button"); b.type = "button"; b.className = "btn pri";
    b.textContent = "▶ Модель"; b.onclick = () => doRun(t.id); acts.appendChild(b);
  }
  if (t.status === "review" && t.errorText) {
    const b = document.createElement("button"); b.type = "button"; b.className = "btn pri";
    b.textContent = "↻ Повторить"; b.onclick = () => retry(t.id); acts.appendChild(b);
    const c = document.createElement("button"); c.type = "button"; c.className = "btn";
    c.textContent = "Закрыть тикет"; c.onclick = () => decide(t.id, "approve", ""); acts.appendChild(c);
  } else if (t.status === "review") {
    const openKids = (t.childIds || []).some(cid => {
      const k = S.tickets.find(x => x.id === cid); return k && k.status !== "done";
    });
    if (openKids) {
      const s = document.createElement("span"); s.className = "tk-footline";
      s.textContent = "Эпик ждёт завершения подзадач — закрыть пока нельзя.";
      acts.appendChild(s);
    } else {
      const ok = document.createElement("button"); ok.type = "button"; ok.className = "btn pri";
      ok.textContent = "✓ Утвердить"; ok.onclick = () => decide(t.id, "approve", "");
      acts.appendChild(ok);
    }
  }
  if (t.status === "wait") {
    if (t.waitReason === "paused") {
      const go = document.createElement("button"); go.type = "button"; go.className = "btn pri";
      go.textContent = "▶ Продолжить"; go.id = "tk-resume";
      go.title = "Продолжит с того же места: прошлый диалог и вызовы тулзов сохранены";
      go.onclick = () => resumeRun(t.id); acts.appendChild(go);
      const rs = document.createElement("button"); rs.type = "button"; rs.className = "btn"; rs.id = "tk-restart";
      rs.textContent = "↺ С чистого листа";
      rs.title = "Забыть прошлый диалог и начать задачу заново";
      rs.onclick = () => {
        if (confirm("Начать тикет #" + t.id + " с чистого листа? Прошлый контекст прогона будет забыт.")) restartRun(t.id);
      };
      acts.appendChild(rs);
    } else {
      const b = document.createElement("button"); b.type = "button"; b.className = "btn";
      b.textContent = t.waitReason === "children" ? "→ К подзадачам" : "→ К вопросу в Потоке";
      b.onclick = () => {
        if (t.waitReason === "children") { const el = document.querySelector(".tk-kids"); if (el) el.scrollIntoView({ behavior: "smooth" }); }
        else location.hash = "#flow";
      };
      acts.appendChild(b);
    }
  }
  if (work) {
    const st = document.createElement("button"); st.type = "button"; st.className = "btn"; st.id = "tk-abort";
    st.textContent = "⏸ Прервать"; st.onclick = () => abortRun(t.id); acts.appendChild(st);
    const s = document.createElement("span"); s.className = "tk-footline";
    s.innerHTML = 'прогон идёт · <span class="tmr" data-start="' + esc(t.startedAt || "") + '">…</span>';
    acts.appendChild(s);
  }
  if (t.status !== "done") {
    const em = document.createElement("button"); em.type = "button"; em.className = "btn del"; em.id = "tk-emergency";
    em.textContent = "⛔ Аварийно закрыть";
    em.onclick = () => {
      if (!confirm("Аварийно закрыть тикет #" + t.id + "? Он и все его подзадачи будут закрыты со статусом «готово».")) return;
      emergencyClose(t.id, "аварийное завершение человеком");
    };
    acts.appendChild(em);
  }
  const back = document.createElement("span"); back.className = "tk-back"; back.style.margin = "0";
  back.textContent = "← Доска"; back.onclick = () => { location.hash = "#board/" + encodeURIComponent(t.role); };
  acts.appendChild(back);
  const a = $("#tk-actions");
  const sig = sigKey("acts", [t.status, t.waitReason || "", work ? 1 : 0, t.errorText ? 1 : 0,
    (t.childIds || []).map(cid => {
      const k = S.tickets.find(x => x.id === cid);
      return cid + ":" + (k ? k.status : "");
    }).join(",")]);
  if (a.dataset.key === sig) return;
  a.dataset.key = sig;
  a.replaceChildren(acts);
}

function renderBanner(box, t) {
  let b = null;
  if (t.status === "done" && t.aborted) {
    b = document.createElement("div"); b.className = "tk-banner err";
    b.textContent = "⛔ Тикет закрыт аварийно" + (t.abortReason ? ": " + t.abortReason : "") + ".";
  } else if (t.status === "review" && t.errorText) {
    b = document.createElement("div"); b.className = "tk-banner err";
    b.textContent = "Прогон завершился ошибкой. Тикет ждёт вашего решения: повторить запуск или закрыть.";
  } else if (t.status === "review") {
    b = document.createElement("div"); b.className = "tk-banner warn";
    b.textContent = "Результат ждёт вашего утверждения. Тикет закроется только после кнопки «Утвердить» — или вернётся на доработку с комментарием.";
  } else if (t.status === "wait" && t.waitReason === "paused") {
    b = document.createElement("div"); b.className = "tk-banner warn";
    b.textContent = "Прогон прерван человеком. «Продолжить» вернёт модель к тому же месту (контекст прогона сохранён), «С чистого листа» — начнёт задачу заново.";
  } else if (t.status === "wait" && t.waitReason === "children") {
    b = document.createElement("div"); b.className = "tk-banner warn";
    b.textContent = "Эпик ждёт завершения подзадач. Когда все они будут готовы, тикет вернётся в очередь — можно будет подвести итог.";
  } else if (t.status === "wait") {
    b = document.createElement("div"); b.className = "tk-banner warn";
    b.textContent = "Тикет ждёт ответа постановщика на вопрос — ответьте в «Потоке человека».";
  }
  if (b) {
    b.dataset.key = sigKey("banner", [t.status, t.waitReason || "", t.aborted ? 1 : 0,
      t.abortReason || "", t.errorText ? 1 : 0].join("|"));
    box.appendChild(b);
  }
}

function renderSetup(box, t, r) {
  addChatCard(box, "", "Постановка", creatorLabel(t), b => {    const m = document.createElement("div"); m.className = "tk-msg"; m.innerHTML = "<b>" + esc(t.title || "") + "</b>";
    b.appendChild(m);
    if (t.sub) {
      const s = document.createElement("div"); s.className = "tk-muted"; s.style.marginTop = "8px";
      s.textContent = t.sub; b.appendChild(s);
    }
    const meta = document.createElement("div"); meta.className = "tk-meta";
    meta.innerHTML = '<span class="ch">статус: ' + esc(t.status) + "</span>" +
      '<span class="ch">приоритет: ' + esc(t.p || "P1") + "</span>" +
      '<span class="ch">роль: ' + esc(r.name || "?") + "</span>" +
      (t.why ? '<span class="ch">зачем: ' + esc(t.why) + "</span>" : "") +
      (t.done ? '<span class="ch">готовность: ' + esc(t.done) + "</span>" : "");
    b.appendChild(meta);
    if ((t.attachments || []).length) b.appendChild(attachmentsList(t.attachments));
  }, sigKey("setup", [t.id, t.title || "", t.sub || "", t.status, t.p || "", t.role,
    t.why || "", t.done || "", t.attachments || [], creatorLabel(t)].join("|")));
}

function attachmentsList(atts) {
  const fl = document.createElement("div"); fl.className = "tk-files";
  atts.forEach(a => {
    const u = ticketFileUrl(a, BRIDGE);
    const el = document.createElement("a"); el.className = "tk-file"; el.href = u || "#";
    el.target = "_blank"; el.rel = "noopener";
    if (a.kind === "image" && u) {
      const img = document.createElement("img"); img.src = u; img.alt = a.name; el.appendChild(img);
    }
    const met = document.createElement("span"); met.className = "meta";
    met.innerHTML = "<span>" + esc(a.name) + "</span><small>" + esc(a.type || "") + " · " + fmtSize(a.size || 0) + "</small>";
    el.appendChild(met); fl.appendChild(el);
  });
  return fl;
}

function renderTrace(box, t) {
  const tr = t.trace || [];
  if (!tr.length) return;
  const legacy = tr.some(s => (s.kind === "think" || s.kind === "result") && !s.output);
  addChatCard(box, "", "Шаги прогона", tr.length + " шаг.", b => {
    if (legacy) {
      const n = document.createElement("div"); n.className = "tk-muted"; n.style.marginBottom = "10px";
      n.textContent = "Часть шагов выполнена до сохранения полных текстов — видны только фрагменты. " +
        "Перезапустите тикет, чтобы мысли и ответы тулзов сохранялись целиком.";
      b.appendChild(n);
    }
    const ul = document.createElement("ul"); ul.className = "tk-steps";
    tr.forEach((s, i) => {
      const key = stepKey(t, s, i);
      const li = document.createElement("li"); li.className = "tk-step " + esc(s.kind || "");
      li.dataset.key = key;
      const head = document.createElement("div"); head.className = "tk-step-head";
      head.innerHTML = '<span class="tm">' + esc(s.t) + '</span><span>' + esc(s.text) + "</span>";
      li.appendChild(head);
      if (s.kind === "think" && s.output) {
        const label = "показать мысли (" + (s.chars || s.output.length) + " симв." +
          (s.tokens != null ? " · " + s.tokens + " ток." : "") + ")" +
          (s.truncated ? " — сохранены первые " + s.output.length : "");
        spoiler(li, label, s.output, false, key);
      } else if (s.kind === "call" && s.args) {
        const n = s.argsLen != null ? s.argsLen : s.args.length;
        spoiler(li, "аргументы вызова (" + n + " симв.)" +
          (s.argsTruncated ? " — показаны первые " + s.args.length : ""), s.args, false, key);
      } else if (s.kind === "result" && s.output) {
        const label = s.truncated
          ? "ответ тулза — первые " + s.output.length + " из " + (s.fullLen || s.output.length) + " симв."
          : "полный ответ тулза (" + s.output.length + " симв.)";
        spoiler(li, label, s.output, !s.ok, key);
      } else if (s.kind === "result") {
        const n = document.createElement("div"); n.className = "tk-muted";
        n.textContent = "полный ответ не сохранён (старый прогон)";
        li.appendChild(n);
      }
      ul.appendChild(li);
    });
    b.appendChild(ul);
  }, sigKey("trace", tr));
}

/* Открытые спойлеры переживают перерисовку чата во время прогона. */
const spoilerState = new Map();

function stepKey(t, s, i) {
  return [t.id, i, s.kind || "", s.t || "", s.tool || "", String(s.text || "").slice(0, 80)].join("|");
}

function spoiler(li, label, text, openByDefault, key) {
  const d = document.createElement("details"); d.className = "tk-tool-out";
  const saved = key ? spoilerState.get(key) : undefined;
  d.open = saved !== undefined ? saved : !!openByDefault;
  d.ontoggle = () => { if (key) spoilerState.set(key, d.open); };
  const sum = document.createElement("summary"); sum.textContent = label;
  const pre = document.createElement("pre"); pre.textContent = text;
  d.appendChild(sum); d.appendChild(pre); li.appendChild(d);
}
