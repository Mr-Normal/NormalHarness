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
    # если у тикета есть сохранённый контекст прогона (в памяти или на диске) —
    # это продолжение, и стирать показанные шаги нельзя
    def fn(st):
        t = _find(st, tid)
        if not t:
            return {"ok": False, "error": "Тикет не найден"}
        keep_steps = bool(cont or runs.history(tid) or t.get("runDigest"))
        from .children import open_children
        if open_children(st, t) and not (t.get("childQuestions") or []):
            return {"ok": False, "error": "Эпик ждёт завершения подзадач"}
        w = runner_worker(st, t)
        if not w:
            return {"ok": False, "error": "Нет доступного воркера: все остановлены или без ключа/url"}
        model = w.get("model") or RUN_MODEL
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
        if keep_steps:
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
             "text": ("▶ Продолжил работу над тикетом (атомарно)." if keep_steps
                      else "▶ Захватил тикет (атомарно).")
                     + " Запрос модели " + model + " отправлен (поток)…"})
        return {"ok": True, "ticketId": t["id"], "role": role, "worker": w}
    return _mutate(fn)


def answer_question(body):
    """Ответ на вопрос/утверждение из «Потока человека». Меняет статус тикета."""
    qid = str((body or {}).get("questionId") or "")
    option = (body or {}).get("option")
    text = str((body or {}).get("text") or "").strip()
    atts = (body or {}).get("attachments") or []
    raw_answers = (body or {}).get("answers")

    def fn(st):
        q = next((x for x in (st.get("questions") or []) if str(x.get("id")) == qid), None)
        if not q:
            return {"ok": False, "error": "Вопрос не найден"}
        if q.get("answer"):
            return {"ok": False, "error": "На этот вопрос уже ответили"}
        if q.get("kind") == "approval":
            q["answer"] = {"option": option, "text": text, "attachments": atts}
            t = _find(st, q.get("ticket"))
            if not t:
                return {"ok": False, "error": "Тикет вопроса не найден"}
            return _approve_ticket_locked(st, t, "approve" if option == "approve" else "rework", text)
        from .protocol import q_items
        items = q_items(q)
        norm = []
        if isinstance(raw_answers, list) and raw_answers:
            for x in raw_answers:
                if not isinstance(x, dict):
                    x = {"text": str(x)}
                sel = x.get("selected") or x.get("options") or []
                if isinstance(sel, str):
                    sel = [sel]
                norm.append({"selected": [str(s) for s in sel],
                             "text": str(x.get("text") or "").strip()})
        else:
            sel = [str(option)] if option else []
            norm = [{"selected": sel, "text": ""} for _ in items]
            if norm:
                norm[0]["text"] = text
        while len(norm) < len(items):
            norm.append({"selected": [], "text": ""})
        norm = norm[:len(items)]
        if not any(x["selected"] or x["text"] for x in norm) and not atts and not text:
            return {"ok": False, "error": "Пустой ответ"}
        flat = norm[0]["selected"] if norm else []
        first_opt = flat[0] if (len(norm) == 1 and len(flat) == 1) else None
        q["answer"] = {"option": first_opt, "selected": flat, "items": norm,
                       "text": text or "\n".join(x["text"] for x in norm if x["text"]),
                       "attachments": atts}
        t = _find(st, q.get("ticket"))
        if t and t.get("status") == "wait":
            from .children import requeue_ticket
            requeue_ticket(st, t)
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
