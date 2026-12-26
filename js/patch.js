/* Точечное обновление DOM по ключам.

   Раньше каждый опрос состояния перерисовывал экран целиком (replaceChildren
   + заново все карточки). Из-за этого слетал фокус в полях, пропадало
   выделение текста, а страница «мигала» каждые 2 секунды, хотя менялась одна
   карточка. Теперь у каждой карточки/панели есть data-key; при обновлении
   существующие DOM-узлы с тем же ключом не трогаются вообще, добавляются
   только новые, а удаляются только исчезнувшие/изменившиеся. */

export function hashStr(s) {
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h) ^ s.charCodeAt(i);
  return (h >>> 0).toString(36);
}

export function sigKey(prefix, value) {
  const s = typeof value === "string" ? value : JSON.stringify(value);
  return prefix + ":" + hashStr(s == null ? "" : s);
}

/* nodes — массив элементов с data-key (без дублей ключей) в нужном порядке.
   Возвращает true, если DOM изменился. */
export function patchChildren(box, nodes) {
  const old = new Map();
  for (const ch of Array.from(box.children)) {
    const k = ch.dataset ? ch.dataset.key : null;
    if (k) old.set(k, ch); else ch.remove();
  }
  let prev = null;
  let changed = old.size !== nodes.length;
  for (const node of nodes) {
    const k = node.dataset && node.dataset.key;
    let use = k ? old.get(k) : null;
    if (use) old.delete(k);
    else use = node;
    const ref = prev ? prev.nextSibling : box.firstChild;
    if (use !== ref) { box.insertBefore(use, ref); changed = true; }
    prev = use;
  }
  for (const n of old.values()) { n.remove(); changed = true; }
  return changed;
}
