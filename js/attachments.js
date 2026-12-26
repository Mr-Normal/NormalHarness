import { BRIDGE } from "./config.js";
import { esc, fmtSize } from "./dom.js";

/* Зона вложений: перетаскивание, выбор файлов, Ctrl+V (через addFiles).
   onChange нужен экранам, которые перерисовываются по опросу состояния:
   чтобы не терять уже выбранные файлы. */
export function attachZone(onChange) {
  const files = [];
  const wrap = document.createElement("div"); wrap.className = "az";
  const drop = document.createElement("div"); drop.className = "az-drop"; drop.tabIndex = 0;
  drop.innerHTML = 'Перетащите файлы или скриншот сюда, <b>Ctrl+V</b> — вставить из буфера, или <b>выберите файлы</b>';
  const input = document.createElement("input"); input.type = "file"; input.multiple = true; input.hidden = true;
  const list = document.createElement("div"); list.className = "az-list";
  wrap.append(drop, input, list);

  function refresh() {
    list.replaceChildren();
    files.forEach((f, i) => {
      const e = document.createElement("div"); e.className = "az-file";
      if (f.isImage && f.url) {
        const img = document.createElement("img"); img.src = f.url; img.alt = f.name; e.appendChild(img);
      }
      const meta = document.createElement("div"); meta.className = "meta";
      meta.innerHTML = "<span>" + esc(f.name) + "</span><small>" + fmtSize(f.size) + "</small>";
      e.appendChild(meta);
      const rm = document.createElement("button"); rm.type = "button"; rm.className = "rm"; rm.textContent = "×"; rm.title = "Убрать";
      rm.onclick = () => { files.splice(i, 1); refresh(); };
      e.appendChild(rm);
      list.appendChild(e);
    });
    if (onChange) { try { onChange(); } catch (e) { /* noop */ } }
  }

  function readFile(f, item) {
    item.isImage = !!f.type && /^image\//.test(f.type);
    item.isText = /^(text\/|application\/(json|xml|javascript|markdown|csv|yaml))/i.test(f.type || "") ||
      /\.(txt|md|json|xml|csv|yaml|yml|py|js|ts|tsx|jsx|html?|css|log|ini|cfg|toml|sh|ps1|java|c|cpp|h|cs|go|rs|sql)$/i.test(f.name || "");
    const r = new FileReader();
    r.onload = () => { item.dataUrl = r.result; if (item.isImage) item.url = r.result; refresh(); };
    r.onerror = () => { item.dataUrl = null; refresh(); };
    r.readAsDataURL(f);
  }

  function addFiles(fl) {
    Array.from(fl || []).forEach(f => {
      const item = { name: f.name || ("clipboard-" + Date.now() + ".png"), type: f.type || "", size: f.size || 0,
        url: null, dataUrl: null, isImage: false, isText: false };
      files.push(item);
      readFile(f, item);
    });
    refresh();
  }

  drop.addEventListener("click", () => input.click());
  drop.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); input.click(); } });
  input.addEventListener("change", () => { addFiles(input.files); input.value = ""; });
  ["dragenter", "dragover"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add("over"); }));
  ["dragleave", "drop"].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove("over"); }));
  drop.addEventListener("drop", e => { e.stopPropagation(); addFiles(e.dataTransfer.files); });
  return {
    el: wrap, files, addFiles,
    items: () => files.slice(),
    restore: list => { (list || []).forEach(x => files.push(x)); refresh(); },
  };
}

export function filesReadOnly(files) {
  const list = document.createElement("div"); list.className = "az-list";
  (files || []).forEach(f => {
    const e = document.createElement("div"); e.className = "az-file";
    if (f.isImage && f.url) {
      const img = document.createElement("img"); img.src = f.url; img.alt = f.name; e.appendChild(img);
    }
    const meta = document.createElement("div"); meta.className = "meta";
    meta.innerHTML = "<span>" + esc(f.name) + "</span><small>" + fmtSize(f.size) + "</small>";
    e.appendChild(meta); list.appendChild(e);
  });
  return list;
}

/* Загружает файлы зоны на диск; возвращает метаданные с url для state */
export function uploadZoneFiles(zone) {
  const sendAtt = (zone.files || []).map(f => ({ name: f.name, type: f.type, size: f.size,
    isImage: !!f.isImage, isText: !!f.isText, url: f.url || null }));
  const uploads = (zone.files || []).filter(f => f.dataUrl).map(f =>
    fetch(BRIDGE + "/api/upload", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: f.name, mime: f.type, dataUrl: f.dataUrl }),
    }).then(r => r.json()).then(d => d && d.ok ? d.attachment : null).catch(() => null));
  return Promise.all(uploads).then(saved => {
    const byName = {}; saved.forEach(a => { if (a) byName[a.name] = a; });
    return { sendAtt, ats: sendAtt.map(a => { const s = byName[a.name]; return s ? Object.assign({}, a, s) : a; }) };
  });
}
