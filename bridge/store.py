"""ЦЕХ — состояние, вложения, тикеты и вопросы (state.json)."""
import base64
import json
import mimetypes
import os
import re
import time
import urllib.parse

from .config import (
    ATTACH_DIR, ATTACH_KEEP, LOCK, MAX_ATTACH_BYTES, RUN_BASE, RUN_KEY, RUN_MODEL,
    STATE_FILE, TEXT_EXT, TEXT_MIME, now,
)
from . import runs
from . import logs

RANK = {"P0": 0, "P1": 1, "P2": 2}

DEFAULT_STATE = {
    "settings": {"runner": False},
    "workers": [
        {"id": "w-anymodel", "name": "AnyModel · nemotron-3.5", "provider": "custom",
         "url": RUN_BASE, "key": RUN_KEY, "model": RUN_MODEL, "max": 2, "color": "#6CE0D5",
         "params": {"mode": "api"}},
        {"id": "w-local", "name": "Локальная модель (llama.cpp)", "provider": "local",
         "url": "http://127.0.0.1:8080/v1", "key": "", "model": "qwen2.5-coder-32b", "max": 1, "color": "#9DBA80",
         "params": {"mode": "api"}}
    ],
    "roles": [
        {"id": "architect", "name": "Архитектор", "color": "#6CE0D5", "workerIds": ["w-anymodel"], "ask": True,
         "askInstr": "Дай 2–3 варианта с ценой, риском и обратимостью. Приложи связанное решение.",
         "instr": "Ты — архитектор. Прими решение, не пиши реализацию: собери 2–3 варианта (цена, риск, обратимость), выбери один, зафиксируй в тикете. Нужна реализация — создай дочерний тикет.",
         "tools": {}},
        {"id": "developer", "name": "Разработчик", "color": "#EE8C41", "workerIds": ["w-anymodel"], "ask": False, "askInstr": "",
         "instr": "Ты — разработчик. Воспроизведи проблему тестом, чини строго в рамках тикета, в конце перечисли изменённые файлы и команды проверки.",
         "tools": {}},
        {"id": "analyst", "name": "Аналитик", "color": "#9DBA80", "workerIds": ["w-anymodel"], "ask": True,
         "askInstr": "Отдели факт от гипотезы, приложи источники и воспроизведение, укажи уверенность.",
         "instr": "Ты — аналитик. Отдели наблюдение от гипотезы, найди минимальное воспроизведение, сформулируй вывод и следующий шаг.",
         "tools": {}},
        {"id": "writer", "name": "Техписатель", "color": "#F7E8AF", "workerIds": ["w-anymodel"], "ask": False, "askInstr": "",
         "instr": "Ты — техписатель. Описывай только подтверждённое решением или кодом, не дублируй, проверяй команды и ссылки.",
         "tools": {}}
    ],
    "tickets": [],
    "questions": [],
    "nextTicketId": 101
}


_last_backup = 0.0
BACKUP_EVERY = 60.0


def _backup_state_locked():
    """Ротация бэкапов state.json (не чаще раза в минуту, 3 копии)."""
    global _last_backup
    nowts = time.time()
    if nowts - _last_backup < BACKUP_EVERY or not os.path.exists(STATE_FILE):
        return
    _last_backup = nowts
    try:
        for src, dst in ((STATE_FILE + ".bak.2", STATE_FILE + ".bak.3"),
                         (STATE_FILE + ".bak", STATE_FILE + ".bak.2"),
                         (STATE_FILE, STATE_FILE + ".bak")):
            if os.path.exists(src):
                os.replace(src, dst)
    except OSError as e:
        logs.error("_backup_state_locked", e)


def _write_state(st):
    _backup_state_locked()
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE_FILE)


def normalize(st):
    """Достраивает поля, появившиеся в новых версиях (старые state.json тоже ок)."""
    for r in st.get("roles") or []:
        r.setdefault("childRoleIds", [])
        r.setdefault("maxTools", None)
    for w in st.get("workers") or []:
        w.setdefault("paused", False)
    for t in st.get("tickets") or []:
        t.setdefault("childIds", [])
        t.setdefault("parentId", None)
        t.setdefault("movedAt", None)


def _stamp_moves(before, st):
    """Новый тикет или смена колонки — помечаем movedAt, чтобы доска ставила его сверху."""
    nowts = time.time()
    prev = before or {}
    for t in st.get("tickets") or []:
        tid = t.get("id")
        if tid not in prev:
            t["movedAt"] = nowts                 # только что создан
        elif prev.get(tid) != t.get("status"):
            t["movedAt"] = nowts                 # переехал между колонками


def _read_state_locked():
    """Читает state.json. Вызывать только под LOCK."""
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, encoding="utf-8") as fh:
                st = json.load(fh)
            if isinstance(st, dict) and {"workers", "roles", "tickets"} <= set(st):
                st.setdefault("questions", [])
                st.setdefault("nextTicketId", 1000)
                st.setdefault("settings", {"runner": False})
                normalize(st)
                return st
        except Exception as e:
            logs.error("_read_state_locked", e, note="state.json не прочитан, беру DEFAULT_STATE")
    st = json.loads(json.dumps(DEFAULT_STATE))
    _write_state(st)
    return st


def get_state():
    with LOCK:
        return _read_state_locked()


def _mutate(fn):
    """Атомарная операция чтение-изменение-запись под общим LOCK."""
    with LOCK:
        st = _read_state_locked()
        before = {t.get("id"): t.get("status") for t in st.get("tickets") or []}
        res = fn(st)
        _stamp_moves(before, st)
        _write_state(st)
        try:
            after = {t.get("id"): t.get("status") for t in st.get("tickets") or []}
            added = [i for i in after if i not in before]
            removed = [i for i in before if i not in after]
            moved = {str(i): "%s->%s" % (before[i], after[i])
                     for i in after if i in before and before[i] != after[i]}
            if added or removed or moved:
                logs.event("state", op=getattr(fn, "__name__", "mutate"),
                           added=added, removed=removed, moved=moved, total=len(after))
            probs = invariant_problems(st)
            if probs:
                logs.event("invariant", op=getattr(fn, "__name__", "mutate"),
                           problems=probs[:20])
        except Exception as e:
            logs.error("_mutate", e)
        return res


def set_state(st):
    if not isinstance(st, dict) or not {"workers", "roles", "tickets"} <= set(st):
        return False
    st.setdefault("questions", [])
    st.setdefault("nextTicketId", 1000)
    st.setdefault("settings", {"runner": False})
    with LOCK:
        try:
            onDisk = json.load(open(STATE_FILE, encoding="utf-8"))
        except Exception:
            onDisk = {}
        # страницы не должны выключать флаг автопилота устаревшей копией
        st["settings"]["runner"] = (onDisk.get("settings") or {}).get("runner", False)
        # тикеты — серверные целиком: создаются и меняются только через API.
        # Устаревшая вкладка (persist при сохранении ролей/воркеров) не должна
        # терять тикеты, созданные после того, как она загрузила состояние,
        # и откатывать их поля.
        if isinstance(onDisk.get("tickets"), list) and onDisk["tickets"]:
            st["tickets"] = onDisk["tickets"]
        # вопросы и счётчик тикетов тоже серверные
        if isinstance(onDisk.get("questions"), list):
            st["questions"] = onDisk["questions"]
        if onDisk.get("nextTicketId"):
            try:
                st["nextTicketId"] = max(int(st.get("nextTicketId") or 0), int(onDisk["nextTicketId"]))
            except (TypeError, ValueError):
                st["nextTicketId"] = onDisk["nextTicketId"]
        _write_state(st)
    return True


def _find(st, tid):
    return next((x for x in st["tickets"] if x["id"] == int(tid)), None)


def _ticket_log(t, who, text):
    t.setdefault("log", []).append({"t": now(), "who": who, "text": text})


# ─────────────────────────── вложения ───────────────────────────

def _safe_name(name):
    base = os.path.basename(str(name or "file"))
    base = re.sub(r"[^A-Za-z0-9._\-\u0400-\u04FF]+", "_", base).strip("._") or "file"
    return base[:120]


def save_attachment(name, data_url, mime=""):
    """Принимает data:URL (или сырой base64) и кладёт файл в attachments/."""
    s = str(data_url or "")
    m = re.match(r"^data:([^;,]+)?;base64,(.*)$", s, re.S)
    if m:
        mime = m.group(1) or mime or ""
        b64 = m.group(2)
    else:
        b64 = s
    try:
        raw = base64.b64decode(b64, validate=True)
    except Exception:
        return None
    if len(raw) > MAX_ATTACH_BYTES:
        return None
    os.makedirs(ATTACH_DIR, exist_ok=True)
    safe = _safe_name(name)
    kind = "image" if mime.startswith("image/") else ("text" if (TEXT_MIME.search(mime) or TEXT_EXT.search(safe)) else "file")
    disk = str(int(time.time() * 1000)) + "_" + safe
    with open(os.path.join(ATTACH_DIR, disk), "wb") as fh:
        fh.write(raw)
    return {"name": safe, "type": mime or (mimetypes.guess_type(safe)[0] or "application/octet-stream"),
            "size": len(raw), "kind": kind, "path": disk,
            "url": "/attachments/" + urllib.parse.quote(disk)}


def attachment_prompt(t):
    """Текст для модели: список вложений + содержимое текстовых/JSON/CSV."""
    atts = t.get("attachments") or []
    if not atts:
        return ""
    lines = ["\n\nВложения тикета (" + str(len(atts)) + "):"]
    for a in atts:
        lines.append(f"- {a.get('name')} ({a.get('type')}, {a.get('size')} байт)")
        if a.get("kind") == "text":
            p = os.path.join(ATTACH_DIR, os.path.basename(str(a.get("path") or "")))
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    txt = fh.read(ATTACH_KEEP)
                lines.append("  ```" + "\n  " + txt.replace("\n", "\n  ") + "\n  ```")
            except OSError:
                lines.append("  (файл недоступен)")
    return "\n".join(lines)


# ─────────────────────────── вопросы и тикеты ───────────────────────────

def new_question(st, ticket, kind, text, options, by=None, extra=None):
    q = {"id": "q" + str(int(time.time() * 1000)),
         "ticket": ticket["id"], "role": ticket.get("role"), "by": by, "kind": kind,
         "text": text, "options": options, "answer": None}
    if extra:
        q.update(extra)
    st.setdefault("questions", []).append(q)
    # вопрос человеку (не подзадаче) — уведомляем Windows, чтобы не пропустить
    if kind in ("approval", "question") and ticket.get("parentId") is None:
        try:
            from .notify import toast
            toast("ЦЕХ · тикет #%s" % ticket.get("id"), text)
        except Exception:
            pass
    return q


def close_pending_questions(st, tid, option="superseded", text="Заменено новым прогоном"):
    for q in st.get("questions") or []:
        if str(q.get("ticket")) == str(tid) and not q.get("answer"):
            q["answer"] = {"option": option, "text": text, "attachments": []}


def build_ticket(st, body, who="человек"):
    """Создаёт тикет в уже открытом состоянии st. Возвращает (ok, ticket|error)."""
    body = body or {}
    title = str(body.get("title") or "").strip()
    if not title:
        return {"ok": False, "error": "нужно название тикета"}
    role_id = str(body.get("role") or "").strip()
    p = str(body.get("p") or "P1").upper()
    if p not in RANK:
        p = "P1"
    atts = []
    for a in body.get("attachments") or []:
        if isinstance(a, dict) and a.get("path") and a.get("name"):
            atts.append({"name": a["name"], "type": a.get("type") or "",
                         "size": int(a.get("size") or 0), "kind": a.get("kind") or "file",
                         "path": a["path"], "url": a.get("url") or ("/attachments/" + a["path"])})
        elif isinstance(a, dict) and (a.get("dataUrl") or a.get("data")):
            saved = save_attachment(a.get("name"), a.get("dataUrl") or a.get("data"), a.get("mime") or a.get("type") or "")
            if saved:
                atts.append(saved)
    roles = st.get("roles") or []
    rid = role_id if any(r["id"] == role_id for r in roles) else (roles[0]["id"] if roles else "")
    parent_id = body.get("parentId")
    parent = None
    if parent_id is not None:
        parent = _find(st, parent_id)
        if not parent:
            return {"ok": False, "error": "родительский тикет не найден"}
        prole = next((r for r in roles if r["id"] == parent.get("role")), None)
        allowed = {parent.get("role")} | set((prole or {}).get("childRoleIds") or [])
        if rid not in allowed:
            return {"ok": False, "error": "роль " + rid + " не является подчинённой (или своей) для этой роли"}
        depth, cur = 0, parent
        while cur is not None:
            depth += 1
            if depth > 8:
                return {"ok": False, "error": "слишком глубокая вложенность подзадач"}
            cur = _find(st, cur.get("parentId")) if cur.get("parentId") is not None else None
    tid = int(st.get("nextTicketId") or 101)
    st["nextTicketId"] = tid + 1
    sub = str(body.get("sub") or "").strip()
    t = {"id": tid, "role": rid, "p": p, "title": title,
         "sub": sub or ("Создан " + who + "." + (f" Вложений: {len(atts)}." if atts else "")),
         "status": "queue", "by": None, "from": who,
         "fromRole": body.get("fromRole"), "fromWorker": body.get("fromWorker"),
         "why": str(body.get("why") or title).strip() or title,
         "done": str(body.get("done") or "Критерий готовности уточняется.").strip(),
         "attachments": atts, "parentId": parent["id"] if parent else None,
         "childIds": [], "epic": False, "waitReason": None,
         "log": [{"t": now(), "who": who,
                  "text": "Создал тикет " + p + (" с вложениями: " + ", ".join(a["name"] for a in atts) if atts else "")
                          + ((" (подзадача #" + str(parent["id"]) + ")") if parent else "")}],
         "result": None, "startedAt": None, "checks": [],
         "genTokens": 0, "genSec": 0.0, "genCalls": 0, "genSpeed": None}
    st["tickets"].append(t)
    if parent:
        parent.setdefault("childIds", []).append(t["id"])
        parent["epic"] = True
        parent["status"] = "wait"
        parent["waitReason"] = "children"
        _ticket_log(parent, who, "➕ Создана подзадача #%s для роли %s: «%s»" % (tid, rid, title))
    return {"ok": True, "ticket": t, "parent": parent}


def create_ticket(body):
    """Создаёт тикет со всеми полями формы и вложениями (data:URL → файл на диске)."""
    def fn(st):
        return build_ticket(st, body, who="человек")
    return _mutate(fn)


def _has_open_children(st, t):
    for cid in t.get("childIds") or []:
        child = _find(st, cid)
        if child and child.get("status") != "done":
            return True
    return False


def invariant_problems(st):
    """Проверка инвариантов состояния. Возвращает список текстовых нарушений."""
    tickets = st.get("tickets") or []
    ids = {t.get("id") for t in tickets}
    by_id = {t.get("id"): t for t in tickets}
    probs = []
    for t in tickets:
        tid = t.get("id")
        if t.get("status") == "work" and not t.get("by"):
            probs.append("#%s: work без воркера" % tid)
        if t.get("status") == "queue" and t.get("by"):
            probs.append("#%s: queue, но закреплён за %s" % (tid, t.get("by")))
        open_kids = []
        for cid in t.get("childIds") or []:
            c = by_id.get(cid)
            if c is None:
                probs.append("#%s: childIds ссылается на несуществующий #%s" % (tid, cid))
            elif c.get("status") != "done":
                open_kids.append(cid)
        pid = t.get("parentId")
        if pid is not None and pid not in ids:
            probs.append("#%s: parentId ссылается на несуществующий #%s" % (tid, pid))
        if t.get("status") == "queue" and open_kids and not (t.get("childQuestions") or []):
            probs.append("#%s: queue с открытыми подзадачами %s" % (tid, open_kids))
        if t.get("status") == "wait" and t.get("waitReason") == "children" and not open_kids:
            probs.append("#%s: wait/children без открытых подзадач" % tid)
    return probs


def _approve_ticket_locked(st, t, action, text=""):
    """Утверждение или возврат на доработку. Вызывать под _mutate/LOCK."""
    if t.get("status") != "review":
        return {"ok": False, "error": "Тикет не находится на утверждении"}
    if action == "approve":
        if _has_open_children(st, t):
            return {"ok": False, "error": "Нельзя закрыть эпик: сначала завершите дочерние тикеты"}
        t["status"] = "done"
        t["finishedAt"] = now()
        runs.drop(t["id"])          # контекст прогона больше не нужен
        if t.get("errorText"):
            _ticket_log(t, "Человек", "✗ Постановщик закрыл тикет несмотря на ошибку." + ((" Комментарий: " + text[:500]) if text else ""))
        else:
            _ticket_log(t, "Человек", "✓ Постановщик утвердил результат." + ((" Комментарий: " + text[:500]) if text else ""))
        from .children import settle_parent
        settle_parent(st, t)
    elif action == "rework":
        from .children import requeue_ticket
        requeue_ticket(st, t)
        _ticket_log(t, "Человек", "↺ Постановщик вернул на доработку." + ((" Комментарий: " + text[:1000]) if text else ""))
    else:
        return {"ok": False, "error": "Неизвестное действие"}
    return {"ok": True, "ticket": t}
