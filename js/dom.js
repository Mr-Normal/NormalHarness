export const $ = (s, r) => (r || document).querySelector(s);
export const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

export const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
));

export const fmtSize = n => n > 1048576 ? (n / 1048576).toFixed(1) + " MB"
  : n > 1024 ? (n / 1024).toFixed(1) + " KB" : n + " B";

export const now = () => new Date().toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

export const clone = o => JSON.parse(JSON.stringify(o));

export function field(label, inner, full) {
  return '<div class="field' + (full ? " full" : "") + '"><label>' + label + "</label>" + inner + "</div>";
}

export function readonlyField(label, val, full) {
  return '<div class="field' + (full ? " full" : "") + '"><label>' + label + '</label><div class="tool-tag" style="display:block">' + val + "</div></div>";
}

/* мягкое уведомление вместо alert */
let toastEl = null;
export function toast(msg, err) {
  if (!toastEl) {
    toastEl = document.createElement("div");
    toastEl.id = "toast";
    toastEl.style.cssText = "position:fixed;right:18px;bottom:18px;z-index:99;max-width:420px;padding:11px 14px;border:1px solid var(--m-b);border-radius:8px;background:var(--w-l);box-shadow:3px 3px 0 var(--w-b);font:13px/1.5 monospace;color:var(--g-b)";
    document.body.appendChild(toastEl);
  }
  toastEl.textContent = msg;
  toastEl.style.borderColor = err ? "var(--r-s)" : "var(--gr-s)";
  toastEl.style.display = "block";
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { toastEl.style.display = "none"; }, 3500);
}

/* безопасный мини-рендер markdown-подобного текста */
export function mdHtml(s) {
  let h = esc(String(s == null ? "" : s));
  h = h.replace(/```[a-zA-Z0-9_-]*\n([\s\S]*?)```/g, (m, code) => '<pre class="tk-code">' + code + "</pre>");
  h = h.replace(/`([^`\n]+)`/g, '<code class="tk-inline">$1</code>');
  h = h.replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>");
  h = h.replace(/^#{1,4}\s*(.+)$/gm, "<strong>$1</strong>");
  h = h.replace(/^\s*[-*]\s+(.+)$/gm, "• $1");
  return h;
}

/* текст с кликабельными ссылками: всё экранируется, ссылки открываются в новой вкладке */
const LINK_RE = /\[([^\]\n]{1,200})\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>"'`]+|www\.[^\s<>"'`]+)/g;

export function linkify(s) {
  const raw = String(s == null ? "" : s);
  let out = "", last = 0, m;
  LINK_RE.lastIndex = 0;
  while ((m = LINK_RE.exec(raw))) {
    out += esc(raw.slice(last, m.index));
    if (m[1] != null) {
      // markdown-ссылка [текст](url)
      out += '<a href="' + esc(m[2]) + '" target="_blank" rel="noopener noreferrer">' + esc(m[1]) + "</a>";
    } else {
      let url = m[3], tail = "";
      const t = url.match(/[.,;:!?)\]»"']+$/);   // хвостовая пунктуация не часть ссылки
      if (t) { tail = t[0]; url = url.slice(0, -tail.length); }
      const href = /^www\./i.test(url) ? "https://" + url : url;
      out += '<a href="' + esc(href) + '" target="_blank" rel="noopener noreferrer">' + esc(url) + "</a>" + esc(tail);
    }
    last = m.index + m[0].length;
  }
  return out + esc(raw.slice(last));
}

export function hashRoute() {
  const h = (location.hash || "#flow").slice(1);
  if (h.indexOf("board/") === 0) return { screen: "board", role: h.slice(6) };
  if (h.indexOf("ticket/") === 0) return { screen: "ticket", id: h.slice(7) };
  if (h === "ticket-new") return { screen: "new" };
  if (h === "roles" || h === "workers" || h === "mcp") return { screen: h };
  return { screen: "flow" };
}

export function ticketFileUrl(a, bridge) {
  if (a.url) return a.url.indexOf("http") === 0 ? a.url : bridge + a.url;
  return "";
}
