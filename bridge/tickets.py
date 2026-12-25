"""ЦЕХ — жизненный цикл тикета: mark_run, вопросы, решения постановщика."""
import time

from .config import RUN_MODEL, now
from .store import (
    _find, _mutate, _ticket_log, _approve_ticket_locked, close_pending_questions,
)
from .workers import runner_worker, worker_busy, role_allows
from . import runs


def mark_run(tid, cont=False):
    """Атомарно берёт queued-тикет в работу. Один тикет — один воркер.

    cont=True — продолжение прерванного прогона: шаги и результат прошлого
    прогона сохраняются, к ним дописывается отметка о продолжении.
    """
    # если у тикета есть сохранённый контекст прогона — это продолжение,
    # и стирать показанные шаги нельзя
    cont = bool(cont or runs.history(tid))
    def fn(st):
        t = _find(st, tid)
        if not t:
            return {"ok": False, "error": "Тикет не найден"}
        from .children import open_children
        if open_children(st, t):
            return {"ok": False, "error": "Эпик ждёт завершения подзадач"}
        w = runner_worker(st)
        if not w:
            any_w = next((x for x in st["workers"] if x["url"] == RUN_BASE and x.get("key")), None)
            if any_w and any_w.get("paused"):
                return {"ok": False, "error": "Воркер остановлен — запустите его на экране «Воркеры»"}
            return {"ok": False, "error": "Нет AnyModel-воркера в состоянии"}
        if t["status"] == "work":
            return {"ok": False, "error": "Тикет уже в работе"}
        if t["status"] != "queue":
            return {"ok": False, "error": f"Тикет в статусе «{t['status']}», брать в работу нельзя"}
        if t.get("by"):
            return {"ok": False, "error": "Тикет уже закреплён за воркером"}
        if not role_allows(st, t, w["id"]):
            return {"ok": False, "error": "Роль этой доски не назначена ни одному воркеру"}
        if worker_busy(st, w["id"]) >= int(w.get("max", 1)):
            return {"ok": False, "error": "Все слоты AnyModel-воркера заняты"}
        role = next((r for r in st["roles"] if r["id"] == t["role"]), None)
        t["status"] = "work"
        t["by"] = w["id"]
        t["startedAt"] = int(time.time())
        t["errorText"] = None
        t["draft"] = ""
        if cont:
            # продолжаем: не стираем то, что уже было сделано в этом тикете
            t.setdefault("trace", []).append(
                {"t": now(), "kind": "limit", "text": "▶ Продолжение прогона: контекст прошлого сохранён"})
        else:
            t["result"] = None
            t["checks"] = []
            t["trace"] = []
            t["thinking"] = ""
            t.pop("ctx", None)
        t.setdefault("log", []).append(
            {"t": now(), "who": "Воркер · " + w["name"],
             "text": ("▶ Продолжил работу над тикетом (атомарно)." if cont
                      else "▶ Захватил тикет (атомарно).")
                     + " Запрос модели " + RUN_MODEL + " отправлен (поток)…"})
        return {"ok": True, "ticketId": t["id"], "role": role, "worker": w}
    return _mutate(fn)


def answer_question(body):
    """Ответ на вопрос/утверждение из «Потока человека». Меняет статус тикета."""
    qid = str((body or {}).get("questionId") or "")
    option = (body or {}).get("option")
    text = str((body or {}).get("text") or "").strip()
    atts = (body or {}).get("attachments") or []

    def fn(st):
        q = next((x for x in (st.get("questions") or []) if str(x.get("id")) == qid), None)
        if not q:
            return {"ok": False, "error": "Вопрос не найден"}
        if q.get("answer"):
            return {"ok": False, "error": "На этот вопрос уже ответили"}
        q["answer"] = {"option": option, "text": text, "attachments": atts}
        t = _find(st, q.get("ticket"))
        if q.get("kind") == "approval":
            if not t:
                return {"ok": False, "error": "Тикет вопроса не найден"}
            return _approve_ticket_locked(st, t, "approve" if option == "approve" else "rework", text)
        if t and t.get("status") == "wait":
            t["status"] = "queue"
            t["by"] = None
            t["startedAt"] = None
            _ticket_log(t, "Человек", "Ответил по тикету, тикет вернулся в очередь." + ((" " + text[:500]) if text else ""))
        return {"ok": True, "question": q, "ticket": t}
    return _mutate(fn)


def ticket_decision(body):
    """Кнопки «Утвердить» / «На доработку» из чата тикета."""
    tid = (body or {}).get("ticketId")
    action = (body or {}).get("action")
    text = str((body or {}).get("text") or "").strip()

    def fn(st):
        t = _find(st, tid)
        if not t:
            return {"ok": False, "error": "Тикет не найден"}
        for q in st.get("questions") or []:
            if str(q.get("ticket")) == str(tid) and not q.get("answer") and q.get("kind") == "approval":
                q["answer"] = {"option": action, "text": text, "attachments": []}
        return _approve_ticket_locked(st, t, action, text)
    return _mutate(fn)
