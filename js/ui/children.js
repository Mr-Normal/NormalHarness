import { $, esc } from "../dom.js";
import { S, role } from "../state.js";
import { addSubtask } from "../actions.js";
import { sigKey } from "../patch.js";

const ST_LABEL = { queue: "в очереди", work: "в работе", review: "на проверке", wait: "ждёт", done: "готово" };

function childTicket(t) { return S.tickets.find(x => x.id === t); }

/* Эпик и его подзадачи: связи, прогресс, форма добавления подзадачи. */
export function childrenPanel(box, t, r) {
  const parent = t.parentId != null ? childTicket(t.parentId) : null;
  const kids = (t.childIds || []).map(childTicket).filter(Boolean);
  if (!parent && !kids.length && !subRoles(r).length) return;
  const card = document.createElement("section"); card.className = "tk-card";
  card.dataset.key = sigKey("kids", [t.id, t.parentId, kids.map(k => [k.id, k.status, k.title, k.role, k.result || ""]),
    subRoles(r).map(x => x.id)].join("|"));
  const cap = document.createElement("div"); cap.className = "tk-cap2";
  cap.innerHTML = "<span>Подзадачи</span>" + (kids.length ? '<span class="st">' + kids.filter(k => k.status === "done").length + " / " + kids.length + " готово</span>" : "");
  const body = document.createElement("div"); body.className = "tk-body";
  card.appendChild(cap); card.appendChild(body);

  if (parent) {
    const p = document.createElement("div"); p.className = "tk-muted"; p.style.marginBottom = "10px";
    p.innerHTML = 'Это подзадача тикета <a href="#ticket/' + parent.id + '">#' + parent.id + " «" + esc(parent.title) + "»</a>. " +
      "Её результат уйдёт в родителя; закрывать вручную не нужно.";
    body.appendChild(p);
  }

  if (kids.length) {
    const ul = document.createElement("ul"); ul.className = "tk-kids";
    kids.forEach(k => {
      const kr = role(k.role) || {};
      const li = document.createElement("li"); li.className = "tk-kid " + esc(k.status);
      li.innerHTML = '<a href="#ticket/' + k.id + '"><b>#' + k.id + "</b> " + esc(k.title) + "</a>" +
        '<span class="ch">' + esc(kr.name || k.role || "?") + " · " + esc(ST_LABEL[k.status] || k.status) + "</span>" +
        (k.result ? '<p class="sub">' + esc(String(k.result).slice(0, 300)) + "</p>" : "");
      ul.appendChild(li);
    });
    body.appendChild(ul);
  }

  const allowed = subRoles(r);
  if (allowed.length) {
    const form = document.createElement("details"); form.className = "tk-kid-form";
    form.innerHTML = "<summary>＋ Добавить подзадачу</summary>";
    const f = document.createElement("div"); f.className = "grid";
    const sel = document.createElement("select"); sel.id = "kid-role";
    sel.innerHTML = allowed.map(x => '<option value="' + x.id + '">' + esc(x.name) + (x.id === r.id ? " (себе)" : "") + "</option>").join("");
    const title = document.createElement("input"); title.id = "kid-title"; title.placeholder = "Что сделать";
    const sub = document.createElement("input"); sub.id = "kid-sub"; sub.placeholder = "Контекст / детали";
    const done = document.createElement("input"); done.id = "kid-done"; done.placeholder = "Критерий готовности";
    const addBtn = document.createElement("button"); addBtn.type = "button"; addBtn.className = "btn pri"; addBtn.id = "kid-add";
    addBtn.textContent = "Создать подзадачу";
    addBtn.onclick = () => {
      const titleV = title.value.trim();
      if (!titleV) { title.focus(); return; }
      addSubtask(t.id, { role: sel.value, title: titleV, sub: sub.value.trim(),
        why: "Подзадача эпика #" + t.id, done: done.value.trim() || undefined });
      form.open = false; title.value = ""; sub.value = ""; done.value = "";
    };
    [title, sub, done, addBtn].forEach(el => f.appendChild(el));
    f.insertBefore(sel, title);
    form.appendChild(f);
    body.appendChild(form);
  }
  box.appendChild(card);
}

function subRoles(r) {
  const ids = [r.id].concat(r.childRoleIds || []);
  return ids.map(role).filter(Boolean);
}
