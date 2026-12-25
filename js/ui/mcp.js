import { $, esc, field, readonlyField } from "../dom.js";
import { S, mcp, autoInfo, selMcp, setSelMcp, srv } from "../state.js";
import { autoLoadMcp } from "../actions.js";

export function renderMcp() {
  const list = $("#mcp-list"); list.replaceChildren();
  const groups = [
    { title: "Установлены в ЦЕХе", hint: "свои, из html/mcp", items: mcp.filter(s => s.installed) },
    { title: "Видны в системе", hint: "обнаружены у других клиентов", items: mcp.filter(s => !s.installed) },
  ];
  for (const g of groups) {
    if (!g.items.length) continue;
    const h = document.createElement("div"); h.className = "mcp-group";
    h.innerHTML = "<span>" + esc(g.title) + " · " + g.items.length + "</span><small>" + esc(g.hint) + "</small>";
    list.appendChild(h);
    for (const s of g.items) {
      const b = document.createElement("button"); b.type = "button";
      b.className = "item" + (s.id === selMcp ? " active" : "");
      b.innerHTML = '<span class="dot" style="--c:' + (s.connected ? "#88A473" : "#9A9A9A") + '"></span><span><strong>' +
        esc(s.name) + "</strong><small>" + esc(s.transport) + " · " + s.tools.length + " тулз(ов) · " +
        (s.connected ? "подключён" : "не подключён") + (s.toolsSource === "live" ? " · live" : "") + "</small></span>";
      b.onclick = () => { setSelMcp(s.id); renderMcp(); };
      list.appendChild(b);
    }
  }
  const st = $("#mcp-status");
  if (autoInfo.ok) {
    st.textContent = "Автообнаружение: " + mcp.length + " серверов, live tools/list: " +
      mcp.filter(x => x.toolsSource === "live").length + ". Обновлено " +
      new Date(autoInfo.ts * 1000).toLocaleTimeString("ru-RU") + ".";
  } else {
    st.textContent = "Бэкенд недоступен — показан встроенный список. Запустите: python mcp-bridge.py, затем «Обновить».";
  }
  const s = srv(selMcp) || mcp[0];
  if (!s) { $("#mcp-editor").innerHTML = '<div class="empty">Нет серверов</div>'; return; }
  if (selMcp !== s.id) setSelMcp(s.id);
  $("#mcp-editor").innerHTML =
    "<h2>" + esc(s.name) + ' <span class="srv-st' + (s.connected ? " on" : "") + '">' + (s.connected ? "подключён" : "не подключён") + "</span></h2>" +
    '<p class="sub">Сервер и тулзы подтянуты автоматически; редактирование не требуется.</p>' +
    '<div class="grid">' +
      readonlyField("Транспорт", esc(s.transport)) +
      readonlyField("Принадлежность", s.installed ? "установлен и управляется ЦЕХом" : "обнаружен в системе") +
      readonlyField("Источник тулзов", s.toolsSource === "live" ? "live tools/list" : "каталог (fallback)") +
      readonlyField("Команда / URL", esc(s.endpoint), true) +
      readonlyField("Запущен на машине", s.running ? "да" : "нет") +
      field("Предоставленные тулзы (" + s.tools.length + ")", '<div class="tools-ro">' +
        (s.tools.map(t => '<span class="tool-tag" title="' + esc(t.desc) + '">' + esc(t.id) + "</span>").join("") ||
          '<span class="sub">пусто</span>') + "</div>", true) +
    "</div>" +
    '<div class="foot"><span>Используется в ролях: ' +
    esc(S.roles.filter(r => (r.tools || {})[s.id]).map(r => r.name).join(", ") || "—") + "</span>" +
    '<div class="btns"><button class="btn" id="mcp-refresh2" type="button">⟳ Обновить</button></div></div>';
  $("#mcp-refresh2").onclick = () => autoLoadMcp(true);
}
