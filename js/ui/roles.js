import { ACCENTS } from "../config.js";
import { $, $$, esc, field } from "../dom.js";
import { S, mcp, selRole, setSelRole, role, persist, rerender } from "../state.js";

export function renderRoles() {
  const list = $("#roles-list"); list.replaceChildren();
  S.roles.forEach(r => {
    const b = document.createElement("button"); b.type = "button";
    b.className = "item" + (r.id === selRole ? " active" : "");
    const toolCount = Object.values(r.tools || {}).reduce((a, v) => a + v.length, 0);
    b.innerHTML = '<span class="dot" style="--c:' + r.color + '"></span><span><strong>' + esc(r.name) + "</strong><small>" +
      r.workerIds.length + " воркер(а/ов) · " + toolCount + " тулз(ов) · " + (r.ask ? "спрашивает" : "не спрашивает") + "</small></span>";
    b.onclick = () => { setSelRole(r.id); renderRoles(); };
    list.appendChild(b);
  });
  const r = role(selRole) || S.roles[0];
  if (!r) { $("#role-editor").innerHTML = '<div class="empty">Нет ролей. Создайте первую.</div>'; return; }
  if (selRole !== r.id) setSelRole(r.id);

  const checks = S.workers.map(w => '<label class="chip" style="--c:' + w.color + '"><input type="checkbox" data-w="' + w.id + '"' +
    (r.workerIds.includes(w.id) ? " checked" : "") + '><span class="dot"></span>' + esc(w.name) + "</label>").join("");
  const children = (r.childRoleIds || []);
  const subChecks = S.roles.filter(x => x.id !== r.id).map(x =>
    '<label class="chip" style="--c:' + x.color + '"><input type="checkbox" data-child="' + x.id + '"' +
    (children.includes(x.id) ? " checked" : "") + '><span class="dot"></span>' + esc(x.name) + "</label>").join("");
  const connected = mcp.filter(s => s.connected);
  const mcpBlock = s => {
    const allowed = (r.tools || {})[s.id] || [];
    const rows = s.tools.map(t => '<tr><td class="chk"><input type="checkbox" data-tool="' + esc(s.id) + "::" + esc(t.id) + '"' +
      (allowed.includes(t.id) ? " checked" : "") + "></td>" +
      '<td class="id">' + esc(t.id) + '</td><td class="desc">' + esc(t.desc ? (t.desc.length > 700 ? t.desc.slice(0, 700) + " …" : t.desc) : "—") + "</td></tr>").join("");
    const sel = allowed.filter(id => s.tools.some(t => t.id === id)).length;
    return '<details class="tools" data-srv="' + esc(s.id) + '"><summary><span>' + esc(s.name) + "</span>" +
      '<span class="tcnt" data-cnt="' + esc(s.id) + '">' + sel + " / " + s.tools.length + "</span></summary>" +
      '<div class="tools-bar"><button class="btn sm" type="button" data-all="' + esc(s.id) + '">Выбрать все</button>' +
      '<button class="btn sm" type="button" data-none="' + esc(s.id) + '">Снять все</button></div>' +
      '<table class="tools-tbl"><thead><tr><th></th><th>Тулз</th><th>Описание от сервера</th></tr></thead><tbody>' +
      (rows || '<tr><td></td><td class="id">—</td><td class="desc">сервер не отдал список тулзов</td></tr>') +
      "</tbody></table></details>";
  };
  const mcpGroups = [
    { title: "Установлены в ЦЕХе", hint: "свои, из html/mcp", items: connected.filter(s => s.installed) },
    { title: "Видны в системе", hint: "обнаружены у других клиентов", items: connected.filter(s => !s.installed) },
  ];
  const mcpBlocks = mcpGroups.map(g => g.items.length
    ? '<div class="mcp-group mcp-group-sec"><span>' + esc(g.title) + " · " + g.items.length + "</span><small>" + esc(g.hint) + "</small></div>" +
      g.items.map(mcpBlock).join("")
    : "").join("");

  $("#role-editor").innerHTML =
    '<h2><span class="dot" style="--c:' + r.color + '"></span>' + esc(r.name) + "</h2>" +
    '<p class="sub">Изменения сохраняются в state.json на диске. Инструкция видна только этой роли.</p>' +
    '<div class="grid">' +
      field("Название", '<input id="rn" value="' + esc(r.name) + '">') +
      field("Цвет", '<select id="rc">' + ACCENTS.map(c => '<option value="' + c + '"' + (c === r.color ? " selected" : "") + ">" + c + "</option>").join("") + "</select>") +
      field("Воркеры роли", '<div class="chips">' + (checks || '<span class="sub">нет воркеров</span>') + "</div>", true) +
      field("Подчинённые роли (можно давать им подзадачи)", '<div class="chips">' +
        (subChecks || '<span class="sub">других ролей нет</span>') +
        '</div><p class="note" style="margin-top:8px">Роль может создавать подзадачи для себя и этих ролей. ' +
        'Подзадача привязывается к тикету-родителю, а её результат возвращается в родителя.</p>', true) +
      field("Лимит вызовов тулзов за прогон",
        '<input id="rmt" type="number" min="0" max="999" step="1" placeholder="50" value="' +
        (r.maxTools == null ? 50 : esc(String(r.maxTools))) + '">' +
        '<p class="note" style="margin-top:6px">По умолчанию 50. Больше — для ролей с ресёрчем, меньше — для простых. ' +
        '0 — без вызовов тулзов.</p>', true) +
      field("Инструкция (приватная)", '<textarea id="ri">' + esc(r.instr) + "</textarea>", true) +
      field("Вопросы человеку", '<div class="chips"><label class="chip"><input type="checkbox" id="ra"' + (r.ask ? " checked" : "") + "> может отправлять вопросы</label></div>", true) +
      field("Как составлять вопрос", '<textarea id="rq">' + esc(r.askInstr || "") + "</textarea>", true) +
      (mcpBlocks || field("MCP-тулзы", '<span class="sub">Нет подключённых MCP-серверов. Обновите список на экране MCP.</span>', true)) +
    "</div>" +
    '<div class="foot"><span>Атомарный захват тикетов</span><div class="btns"><button class="btn del" id="rdel" type="button">Удалить</button><button class="btn pri" id="rsave" type="button">Сохранить</button></div></div>';
  const editor = $("#role-editor");
  const markDirty = () => { editor.dataset.dirty = "1"; };
  editor.oninput = markDirty;
  editor.onchange = markDirty;
  editor.dataset.dirty = "0";
  bindRoleEditor(r);
  bindAutoGrow();
}

/* Инструкции роли растягиваются по содержимому, чтобы был виден весь текст. */
function autoGrow(ta) {
  if (!ta) return;
  ta.style.height = "auto";
  ta.style.height = Math.max(ta.scrollHeight + 2, 110) + "px";
}

function bindAutoGrow() {
  ["#ri", "#rq"].forEach(sel => {
    const ta = $(sel);
    if (!ta) return;
    ta.style.overflowY = "hidden";
    ta.addEventListener("input", () => autoGrow(ta));
    autoGrow(ta);
  });
}

window.addEventListener("resize", () => {
  if (!$("#role-editor")) return;
  ["#ri", "#rq"].forEach(sel => autoGrow($(sel)));
});

function bindRoleEditor(r) {
  const updCnt = sid => {
    const all = $$('#role-editor [data-tool^="' + sid + '::"]');
    const on = all.filter(x => x.checked).length;
    const lab = $('#role-editor [data-cnt="' + sid + '"]');
    if (lab) lab.textContent = on + " / " + all.length;
  };
  $$("#role-editor [data-tool]").forEach(cb => {
    cb.addEventListener("change", () => updCnt(cb.dataset.tool.split("::")[0]));
  });
  $$("#role-editor [data-all]").forEach(b => {
    b.onclick = () => { const sid = b.dataset.all; $$('#role-editor [data-tool^="' + sid + '::"]').forEach(x => { x.checked = true; }); updCnt(sid); };
  });
  $$("#role-editor [data-none]").forEach(b => {
    b.onclick = () => { const sid = b.dataset.none; $$('#role-editor [data-tool^="' + sid + '::"]').forEach(x => { x.checked = false; }); updCnt(sid); };
  });
  $("#rsave").onclick = () => {
    // берём актуальный объект роли из S: за время редактирования опрос мог
    // заменить S свежей копией с диска, и старый r указывал бы в никуда
    const cur = role(r.id) || r;
    const name = $("#rn").value.trim() || cur.name;
    cur.name = name;
    cur.color = $("#rc").value;
    cur.instr = $("#ri").value;
    cur.ask = $("#ra").checked;
    cur.askInstr = $("#rq").value;
    cur.workerIds = $$("[data-w]").filter(c => c.checked).map(c => c.dataset.w);
    cur.childRoleIds = $$("[data-child]").filter(c => c.checked).map(c => c.dataset.child);
    const mt = $("#rmt").value.trim();
    cur.maxTools = mt === "" ? null : Math.max(0, Math.min(999, parseInt(mt, 10) || 0));
    const tools = {};
    $$("[data-tool]").filter(c => c.checked).forEach(c => {
      const parts = c.dataset.tool.split("::");
      (tools[parts[0]] = tools[parts[0]] || []).push(parts[1]);
    });
    cur.tools = tools;
    const ed = $("#role-editor"); if (ed) ed.dataset.dirty = "0";
    persist(); rerender();
  };
  $("#rdel").onclick = () => {
    const cur = role(r.id) || r;
    if (!confirm("Удалить роль «" + cur.name + "»?")) return;
    S.roles = S.roles.filter(x => x.id !== cur.id);
    setSelRole(S.roles[0] ? S.roles[0].id : null);
    persist(); rerender();
  };
}
