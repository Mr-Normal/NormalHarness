import { BRIDGE, PROVIDERS, ACCENTS } from "../config.js";
import { $, $$, esc, field, toast } from "../dom.js";
import {
  S, health, selWorker, setSelWorker, worker, backend, persist, load, rerender,
  setHealth,
} from "../state.js";
import { loadHealth } from "../actions.js";
import { getModels } from "../api.js";

function hb(id) {
  const h = health && health[id];
  if (!h) return '<span class="hb">статус: не проверен</span>';
  if (h.status === "online") return '<span class="hb on">онлайн' + (h.latency != null ? " · " + h.latency + "s" : "") + (h.models != null ? " · " + h.models + " моделей" : "") + "</span>";
  if (h.status === "offline") return '<span class="hb off">офлайн · ' + esc(h.note || "") + "</span>";
  return '<span class="hb">' + esc(h.note || "нет данных") + "</span>";
}

export function renderWorkers() {
  const list = $("#workers-list"); list.replaceChildren();
  S.workers.forEach(w => {
    const b = document.createElement("button"); b.type = "button";
    b.className = "item" + (w.id === selWorker ? " active" : "");
    const hs = health && health[w.id] ? health[w.id].status : "не проверен";
    b.innerHTML = '<span class="dot" style="--c:' + w.color + '"></span><span><strong>' + esc(w.name) +
      (w.paused ? ' <span class="hb off">⏸ остановлен</span>' : "") + "</strong><small>" +
      esc(w.provider) + " · занято " + load(w.id) + "/" + w.max + " · " + esc(hs) + "</small></span>";
    b.onclick = () => { setSelWorker(w.id); renderWorkers(); };
    list.appendChild(b);
  });
  const w = worker(selWorker) || S.workers[0];
  if (!w) { $("#worker-editor").innerHTML = '<div class="empty">Нет воркеров. Создайте первого.</div>'; return; }
  if (selWorker !== w.id) setSelWorker(w.id);
  const P = Object.assign({ mode: "custom", contextLength: null, maxTokens: null, temperature: null,
    reasoningEffort: "auto", topP: null, presencePenalty: null, frequencyPenalty: null, timeoutSec: null }, w.params || {});
  const ph = t => t == null ? "" : t;
  const effortOpts = ["auto", "none", "low", "medium", "high"].map(x => '<option value="' + x + '"' + (P.reasoningEffort === x ? " selected" : "") + ">" + x + "</option>").join("");
  const apiMode = P.mode === "api";
  $("#worker-editor").innerHTML =
    '<h2><span class="dot" style="--c:' + w.color + '"></span>' + esc(w.name) + " " + hb(w.id) +
      (w.paused ? ' <span class="hb off">⏸ остановлен</span>' : ' <span class="hb on">▶ работает</span>') + "</h2>" +
    '<p class="sub">Статус проверяется реально: HTTPS /models с ключом либо TCP-проба порта (локальная).</p>' +
    '<div class="chips" style="margin-bottom:14px">' +
      '<button class="btn ' + (w.paused ? "pri" : "") + '" id="wtoggle" type="button">' +
        (w.paused ? "▶ Запустить воркера" : "⏸ Остановить воркера") + "</button>" +
      '<span class="note" style="margin:0">Остановленный воркер не берёт новые тикеты; состояние сохраняется в state.json.</span>' +
    "</div>" +
    '<div class="grid">' +
      field("Название", '<input id="wn" value="' + esc(w.name) + '">') +
      field("Провайдер", '<select id="wp">' + PROVIDERS.map(p => "<option" + (p === w.provider ? " selected" : "") + ">" + p + "</option>").join("") + "</select>") +
      field("Base URL (OpenAI-совместимый)", '<input id="wu" value="' + esc(w.url) + '">', true) +
      field("Модель", '<div class="pick-row"><input id="wm" value="' + esc(w.model) + '">' +
        '<button class="btn sm" id="wmodels" type="button" title="Список моделей из API воркера">⇣ Список</button></div>', true) +
      '<div id="wmodel-pick" class="model-pick" hidden></div>' +
      field("API ключ", '<input id="wk" type="password" value="' + esc(w.key) + '">') +
      field("Макс. параллельных запросов", '<input id="wx" type="number" min="1" value="' + w.max + '">') +
      field("Цвет", '<select id="wc">' + ACCENTS.map(c => '<option value="' + c + '"' + (c === w.color ? " selected" : "") + ">" + c + "</option>").join("") + "</select>") +
    "</div>" +
    '<p class="sub" style="margin:22px 0 12px">Параметры запроса к модели</p>' +
    '<div class="chips" style="margin-bottom:14px">' +
      '<label class="chip"><input type="checkbox" id="wapid"' + (apiMode ? " checked" : "") + "> Не передавать параметры — использовать умолчания API</label>" +
      '<button class="btn sm" id="wfetch" type="button">⇩ Подтянуть лимиты из API</button>' +
    "</div>" +
    '<div class="grid" id="wparam-grid">' +
      field("Окно контекста, токенов", '<input id="wctx" type="number" min="0" step="1024" placeholder="по умолчанию API" value="' + ph(P.contextLength) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Макс. токенов ответа", '<input id="wmaxt" type="number" min="0" step="64" placeholder="по умолчанию API" value="' + ph(P.maxTokens) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Уровень рассуждения", '<select id="weff"' + (apiMode ? " disabled" : "") + ">" + effortOpts + "</select>") +
      field("Температура", '<input id="wtmp" type="number" min="0" max="2" step="0.05" placeholder="по умолчанию API" value="' + ph(P.temperature) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Top-p", '<input id="wtopp" type="number" min="0" max="1" step="0.05" placeholder="по умолчанию API" value="' + ph(P.topP) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Presence penalty", '<input id="wpp" type="number" min="-2" max="2" step="0.1" placeholder="по умолчанию API" value="' + ph(P.presencePenalty) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Frequency penalty", '<input id="wfp" type="number" min="-2" max="2" step="0.1" placeholder="по умолчанию API" value="' + ph(P.frequencyPenalty) + '"' + (apiMode ? " disabled" : "") + ">") +
      field("Таймаут запроса, сек", '<input id="wto" type="number" min="10" max="900" step="10" placeholder="180" value="' + ph(P.timeoutSec) + '">') +
    "</div>" +
    '<p class="note" id="wparam-note">' + (apiMode ? "Параметры не отправляются: модель применит свои значения по умолчанию." : "Пустые поля не отправляются — сервер применит свои значения по умолчанию.") + "</p>" +
    '<p class="note" style="margin-top:6px">Лимиты модели: <span id="wmodel-lim">нажмите «Подтянуть лимиты из API»</span></p>' +
    '<div class="foot"><span>В ролях: ' + esc(S.roles.filter(r => r.workerIds.includes(w.id)).map(r => r.name).join(", ") || "—") + "</span>" +
    '<div class="btns"><button class="btn del" id="wdel" type="button">Удалить</button><button class="btn" id="wcheck1" type="button">⚡ Проверить</button><button class="btn pri" id="wsave" type="button">Сохранить</button></div></div>';
  const editor = $("#worker-editor");
  const markDirty = () => { editor.dataset.dirty = "1"; };
  editor.oninput = markDirty;
  editor.onchange = markDirty;
  editor.dataset.dirty = "0";
  bindWorkerEditor(w);
}

function bindWorkerEditor(w) {
  $("#wcheck1").onclick = loadHealth;
  $("#wmodels").onclick = () => toggleModelPicker(w);

  $("#wtoggle").onclick = () => {
    const cur = worker(w.id) || w;
    cur.paused = !cur.paused;
    persist();
    toast(cur.paused ? "Воркер остановлен — новые тикеты не берёт." : "Воркер запущен.", false);
    rerender();
  };
  $("#wapid").onchange = e => {
    $$("#wparam-grid input, #wparam-grid select").forEach(el => { if (el.id !== "wto") el.disabled = e.target.checked; });
    $("#wparam-note").textContent = e.target.checked
      ? "Параметры не отправляются: модель применит свои значения по умолчанию."
      : "Пустые поля не отправляются — сервер применит свои значения по умолчанию.";
  };
  $("#wfetch").onclick = () => {
    if (!backend) { toast("Бэкенд не запущен", true); return; }
    const btn = $("#wfetch"); btn.disabled = true; btn.textContent = "⇩ запрос…";
    fetch(BRIDGE + "/api/model-defaults?worker=" + encodeURIComponent(w.id)).then(r => r.json()).then(d => {
      btn.disabled = false; btn.textContent = "⇩ Подтянуть лимиты из API";
      if (!d || !d.ok) { toast("Не удалось: " + ((d && d.error) || "нет ответа"), true); return; }
      if (d.contextLength) $("#wctx").value = d.contextLength;
      if (d.maxTokens) $("#wmaxt").value = d.maxTokens;
      const lim = $("#wmodel-lim");
      if (lim) lim.textContent = (d.name || w.model) + " · контекст " + (d.contextLength || "?") + " · выход " + (d.maxTokens || "?") + (d.reasoning ? " · reasoning" : " · без reasoning");
      $("#wparam-note").textContent = "Из API: " + (d.name || w.model) + " · контекст " + (d.contextLength || "?") + " · выход " + (d.maxTokens || "?") + (d.reasoning ? " · reasoning" : "");
    }).catch(() => { btn.disabled = false; btn.textContent = "⇩ Подтянуть лимиты из API"; toast("Бэкенд недоступен", true); });
  };
  $("#wsave").onclick = () => {
    // актуальный объект воркера: S мог быть заменён опросом, пока форма открыта
    const cur = worker(w.id) || w;
    cur.name = $("#wn").value.trim() || cur.name; cur.provider = $("#wp").value; cur.url = $("#wu").value.trim();
    cur.model = $("#wm").value.trim(); cur.key = $("#wk").value;
    cur.max = Math.max(1, parseInt($("#wx").value, 10) || 1); cur.color = $("#wc").value;
    const numv = id => $(id).value.trim() === "" ? null : parseFloat($(id).value);
    cur.params = {
      mode: $("#wapid").checked ? "api" : "custom",
      contextLength: numv("#wctx"), maxTokens: numv("#wmaxt"),
      temperature: numv("#wtmp"), reasoningEffort: $("#weff").value === "auto" ? null : $("#weff").value,
      topP: numv("#wtopp"), presencePenalty: numv("#wpp"), frequencyPenalty: numv("#wfp"),
      timeoutSec: numv("#wto"),
    };
    const ed = $("#worker-editor"); if (ed) ed.dataset.dirty = "0";
    persist(); loadHealth(); rerender();
  };
  $("#wdel").onclick = () => {
    const cur = worker(w.id) || w;
    if (!confirm("Удалить воркера «" + cur.name + "»?")) return;
    S.workers = S.workers.filter(x => x.id !== cur.id);
    S.roles.forEach(r => { r.workerIds = r.workerIds.filter(id => id !== cur.id); });
    S.tickets.forEach(t => { if (t.by === cur.id) { t.by = null; if (t.status === "work") t.status = "queue"; } });
    setSelWorker(S.workers[0] ? S.workers[0].id : null);
    persist(); rerender();
  };
}

/* ????? ?????? ?? ?????? GET /models ??????? */
function toggleModelPicker(w) {
  const box = $("#wmodel-pick");
  if (!box) return;
  if (box.dataset.open === "1") { box.hidden = true; box.dataset.open = "0"; return; }
  box.hidden = false; box.dataset.open = "1";
  if (!backend) { box.innerHTML = '<div class="model-pick-head">?????? ?? ??????? � ?????? ??????? ??????????.</div>'; return; }
  box.innerHTML = '<div class="model-pick-head"><span>???????? ?????? ???????�</span></div>';
  const url = $("#wu").value.trim(), key = $("#wk").value;
  getModels(w.id, url, key).then(d => {
    if (!d || !d.ok) {
      box.innerHTML = '<div class="model-pick-head">?? ??????? ???????? ??????: ' + esc((d && d.error) || "??? ??????") + "</div>";
      return;
    }
    renderModelPicker(d.models || []);
  }).catch(() => { box.innerHTML = '<div class="model-pick-head">?????? ??????????</div>'; });
}

function renderModelPicker(models) {
  const box = $("#wmodel-pick");
  if (!box) return;
  if (!models.length) { box.innerHTML = '<div class="model-pick-head">?????? ???? � API ?? ?????? ?? ????? ??????.</div>'; return; }
  box.innerHTML =
    '<div class="model-pick-head"><input id="wmodel-q" type="search" placeholder="????? ?? ???????? ??? id�" autocomplete="off">' +
    '<span id="wmodel-cnt" class="note" style="margin:0"></span></div>' +
    '<div class="model-pick-list" id="wmodel-list"></div>';
  const q = $("#wmodel-q"), list = $("#wmodel-list"), cnt = $("#wmodel-cnt");
  const paint = () => {
    const s = q.value.trim().toLowerCase();
    const hits = s ? models.filter(m => m.id.toLowerCase().indexOf(s) >= 0 || (m.name || "").toLowerCase().indexOf(s) >= 0) : models;
    list.innerHTML = hits.length ? hits.map(m =>
      '<button type="button" class="model-pick-item" data-mid="' + esc(m.id) + '">' +
      "<b>" + esc(m.id) + "</b>" +
      (m.name && m.name !== m.id ? "<small>" + esc(m.name) + "</small>" : "") +
      (m.context ? '<span class="ch">' + Number(m.context).toLocaleString("ru-RU") + " ctx</span>" : "") +
      "</button>").join("") : '<div class="model-pick-empty">?????? ?? ???????</div>';
    cnt.textContent = hits.length + " ?? " + models.length;
    list.querySelectorAll(".model-pick-item").forEach(b => { b.onclick = () => pickModel(b.dataset.mid); });
  };
  q.oninput = paint;
  q.onkeydown = e => {
    if (e.key === "Enter") { const first = list.querySelector(".model-pick-item"); if (first) pickModel(first.dataset.mid); }
    if (e.key === "Escape") { box.hidden = true; box.dataset.open = "0"; }
  };
  paint();
  q.focus();
}

function pickModel(id) {
  const inp = $("#wm"), box = $("#wmodel-pick");
  if (inp) { inp.value = id; inp.dispatchEvent(new Event("input", { bubbles: true })); }
  if (box) { box.hidden = true; box.dataset.open = "0"; }
  toast("?????? ???????: " + id, false);
}
