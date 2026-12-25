import { $, esc, hashRoute } from "../dom.js";
import { S, curRole, refreshState, setCurRole } from "../state.js";
import { createTicket } from "../api.js";
import { attachZone } from "../attachments.js";
import { PRIO } from "../config.js";

export function renderNewTicket() {
  const box = $("#new-ticket-wrap");
  const rolesOpt = S.roles.map(r => '<option value="' + esc(r.id) + '"' + (r.id === curRole ? " selected" : "") + ">" + esc(r.name) + "</option>").join("");
  const prioOpt = PRIO.map(p => '<option value="' + esc(p) + '"' + (p === "P1" ? " selected" : "") + ">" + esc(p) + "</option>").join("");
  const wrap = document.createElement("div"); wrap.className = "tk-form";
  wrap.innerHTML =
    '<div class="grid">' +
      '<div class="field full"><label>Название *</label><input id="nt-title" placeholder="Что нужно сделать"></div>' +
      '<div class="field"><label>Доска / роль</label><select id="nt-role">' + rolesOpt + "</select></div>" +
      '<div class="field"><label>Приоритет</label><select id="nt-p">' + prioOpt + "</select></div>" +
      '<div class="field full"><label>Контекст</label><textarea id="nt-sub" placeholder="Описание, что уже известно…"></textarea></div>' +
      '<div class="field"><label>Зачем / цель</label><textarea id="nt-why" placeholder="Какую задачу решаем"></textarea></div>' +
      '<div class="field"><label>Критерий готовности</label><textarea id="nt-done" placeholder="Как поймём, что сделано"></textarea></div>' +
      '<div class="field full"><label>Вложения</label><div id="nt-zone"></div><div class="hintline">Перетащите файлы, Ctrl+V из буфера или нажмите, чтобы выбрать. Файлы сохранятся на диск и попадут модели в промпт.</div></div>' +
    "</div>" +
    '<div class="foot"><span class="err" id="nt-err"></span><div class="btns">' +
    '<button class="btn del" type="button" id="nt-cancel">Отмена</button>' +
    '<button class="btn pri" type="button" id="nt-create">Создать тикет</button></div></div>';
  box.replaceChildren(wrap);
  const zone = attachZone();
  $("#nt-zone", wrap).appendChild(zone.el);

  /* Ctrl+V пока открыта форма */
  const pasteHandler = e => {
    if (hashRoute().screen !== "new") return;
    const items = e.clipboardData && e.clipboardData.items ? Array.from(e.clipboardData.items) : [];
    const files = items.filter(i => i.kind === "file").map(i => i.getAsFile()).filter(Boolean);
    if (!files.length) return;
    e.preventDefault();
    zone.addFiles(files);
  };
  document.addEventListener("paste", pasteHandler);
  const cleanup = () => {
    document.removeEventListener("paste", pasteHandler);
    window.removeEventListener("hashchange", cleanup);
  };
  window.addEventListener("hashchange", cleanup);
  $("#nt-cancel", wrap).onclick = () => { cleanup(); location.hash = "#board/" + encodeURIComponent(curRole); };
  $("#nt-create", wrap).onclick = () => {
    const title = $("#nt-title", wrap).value.trim();
    if (!title) { $("#nt-err", wrap).textContent = "Введите название тикета."; $("#nt-title", wrap).focus(); return; }
    const btn = $("#nt-create", wrap); btn.disabled = true; btn.textContent = "Сохраняю…";
    const attachments = zone.files.map(f => ({
      name: f.name, type: f.type, size: f.size,
      kind: f.isImage ? "image" : (f.isText ? "text" : "file"), dataUrl: f.dataUrl || null,
    }));
    const payload = {
      title, role: $("#nt-role", wrap).value, p: $("#nt-p", wrap).value,
      sub: $("#nt-sub", wrap).value.trim(), why: $("#nt-why", wrap).value.trim(),
      done: $("#nt-done", wrap).value.trim(), attachments,
    };
    createTicket(payload).then(d => {
      if (!d || !d.ok) throw new Error((d && d.error) || "сервер не создал тикет");
      return refreshState().then(() => { cleanup(); location.hash = "#ticket/" + d.ticket.id; });
    }).catch(e => {
      btn.disabled = false; btn.textContent = "Создать тикет";
      $("#nt-err", wrap).textContent = "Ошибка: " + (e.message || e);
    });
  };
}
