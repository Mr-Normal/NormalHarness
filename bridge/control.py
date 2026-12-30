"""ЦЕХ — управление прогоном человеком: прервать, продолжить, аварийно закрыть."""
from .config import now
from .children import children_of
from .store import (
    _find, _mutate, _ticket_log, build_ticket, close_pending_questions, get_state,
)
from . import runs


def _subtree(st, root):
    """Тикет и все его потомки (дети, внуки …)."""
    out, stack = [], [root]
    while stack:
        t = stack.pop()
        if not t or any(x["id"] == t["id"] for x in out):
            continue
        out.append(t)
        for cid in t.get("childIds") or []:
            stack.append(_find(st, cid))
    return out


def _pause_still_work(st, tid, who="Человек"):
    t = _find(st, tid)
    if not t or t.get("status") != "work":
        return False
    t["status"] = "wait"
    t["waitReason"] = "paused"
    t["by"] = None
    t["startedAt"] = None
    t["draft"] = ""
    _ticket_log(t, who, "⏸ Прогон прерван. Тикет ждёт: «Продолжить» или аварийное закрытие.")
    t.setdefault("trace", []).append({"t": now(), "kind": "limit", "text": "⏸ Прогон прерван человеком"})
    return True


def abort_ticket(tid):
    """Прерывает активный прогон. Тикет остаётся в «В ожидании» и его можно продолжить."""
    t = _find(get_state(), tid)
    if not t:
        return {"ok": False, "error": "Тикет не найден"}
    if t.get("status") != "work":
        return {"ok": False, "error": "Тикет сейчас не в работе"}
    if runs.cancel(tid):
        _mutate(lambda st: _ticket_log(_find(st, tid), "Человек",
                                       "⏸ Запрошено прерывание прогона — останавливаю…"))
        return {"ok": True, "stopping": True, "ticketId": int(tid)}
    # потока уже нет — просто фиксируем паузу
    done = _mutate(lambda st: _pause_still_work(st, tid))
    return {"ok": bool(done), "ticketId": int(tid)} if done else {"ok": False, "error": "Тикет не в работе"}


def resume_ticket(tid):
    """Возвращает прерванный тикет в очередь и запускает его заново."""
    if runs.active(tid):
        return {"ok": False, "error": "Прогон ещё останавливается — подождите пару секунд"}
    t = _find(get_state(), tid)
    if not t:
        return {"ok": False, "error": "Тикет не найден"}
    if t.get("status") != "wait" or t.get("waitReason") != "paused":
        return {"ok": False, "error": "Тикет не на паузе"}

    def fn(st):
        x = _find(st, tid)
        x["status"] = "queue"
        x["waitReason"] = None
        x["by"] = None
        x["startedAt"] = None
        x["errorText"] = None
        _ticket_log(x, "Человек", "▶ Продолжил прерванный тикет.")
        return {"ok": True, "ticketId": x["id"]}
    r = _mutate(fn)
    if not r.get("ok"):
        return r
    from .runner import start_run
    started = start_run(tid, cont=True)
    if not started.get("ok"):
        return started
    return {"ok": True, "started": True, "ticketId": int(tid)}


def restart_ticket(tid):
    """Перезапуск с чистого листа: контекст прошлого прогона сбрасывается."""
    if runs.active(tid):
        return {"ok": False, "error": "Прогон ещё идёт — сначала прервите его"}
    t = _find(get_state(), tid)
    if not t:
        return {"ok": False, "error": "Тикет не найден"}
    if t.get("status") not in ("wait", "review", "queue"):
        return {"ok": False, "error": "Перезапустить можно тикет в очереди, на паузе или на проверке"}
    runs.drop(tid)                      # главное: забыть прошлый диалог

    def fn(st):
        x = _find(st, tid)
        x["status"] = "queue"
        x["by"] = None
        x["startedAt"] = None
        x["waitReason"] = None
        x["runDigest"] = None           # иначе свежий прогон подхватит выжимку
        x["result"] = None
        x["errorText"] = None
        x["genTokens"] = 0
        x["genSec"] = 0.0
        x["genCalls"] = 0
        x["genSpeed"] = None
        close_pending_questions(st, x["id"], option="restarted", text="Тикет перезапущен с чистого листа")
        _ticket_log(x, "Человек", "↺ Перезапуск с чистого листа: контекст прогона сброшен.")
        return {"ok": True, "ticketId": x["id"]}
    r = _mutate(fn)
    if not r.get("ok"):
        return r
    from .runner import start_run
    started = start_run(tid)
    if not started.get("ok"):
        return started
    return {"ok": True, "started": True, "ticketId": int(tid)}


def emergency_close(tid, reason=""):
    """Аварийное завершение: закрыть тикет и всё его поддерево со статусом done.

    Если у тикета есть родитель (и он не закрывается вместе с нами), для родителя
    создаётся новый тикет с теми же заданиями — работа не теряется.
    """
    t = _find(get_state(), tid)
    if not t:
        return {"ok": False, "error": "Тикет не найден"}
    if t.get("status") == "done":
        return {"ok": False, "error": "Тикет уже завершён"}
    for x in _subtree(get_state(), t):
        runs.cancel(x["id"])
    reason = (reason or "").strip() or "аварийное завершение человеком"
    result = {}

    def fn(st):
        root = _find(st, tid)
        if not root:
            return {"ok": False, "error": "Тикет исчез"}
        nodes = _subtree(st, root)
        ids = {x["id"] for x in nodes}
        closed = []
        for x in nodes:
            if x.get("status") == "done":
                continue
            x["status"] = "done"
            x["finishedAt"] = now()
            x["aborted"] = True
            x["abortReason"] = reason
            x["by"] = None
            x["startedAt"] = None
            x["draft"] = ""
            x["waitReason"] = None
            x["result"] = "⛔ Тикет закрыт аварийно. Причина: " + reason
            x["errorText"] = None
            close_pending_questions(st, x["id"], option="aborted", text="Закрыто аварийно")
            who = "Человек" if x["id"] == root["id"] else "Человек (с #%s)" % root["id"]
            _ticket_log(x, who, "⛔ Аварийное завершение: " + reason)
            x.setdefault("trace", []).append({"t": now(), "kind": "limit", "text": "⛔ Аварийное завершение: " + reason})
            closed.append(x["id"])
        replaced = None
        pid = root.get("parentId")
        parent = _find(st, pid) if pid is not None else None
        if parent and parent["id"] not in ids and parent.get("status") != "done":
            res = build_ticket(st, {
                "title": root.get("title") or "Замена закрытого тикета",
                "role": root.get("role"), "p": root.get("p") or "P1",
                "sub": root.get("sub") or "", "why": root.get("why") or "",
                "done": root.get("done") or "", "attachments": root.get("attachments") or [],
                "parentId": parent["id"],
            }, who="Система (замена #%s)" % root["id"])
            if res.get("ok"):
                replaced = res["ticket"]["id"]
                _ticket_log(parent, "Система",
                            "♻ Аварийно закрытый тикет #%s заменён новым #%s с теми же заданиями." % (root["id"], replaced))
        return {"ok": True, "ticketId": root["id"], "closed": closed, "replacement": replaced}
    result = _mutate(fn)
    return result
