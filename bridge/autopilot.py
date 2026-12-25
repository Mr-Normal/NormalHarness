"""ЦЕХ — автопилот (по умолчанию выключен) и повтор прогона."""
import time

from .config import now
from . import logs
from .children import open_children, reconcile_waiting
from .mcp import CACHE
from .runner import execute_run, start_run
from .store import RANK, _find, _mutate, _ticket_log, get_state
from .tickets import mark_run
from .workers import role_allows, runner_worker, worker_busy


def retry_ticket(tid):
    """Повтор прогона: ошибка/ожидание возвращаются в очередь и запускаются заново."""
    def fn(st):
        t = _find(st, tid)
        if not t:
            return {"ok": False, "error": "Тикет не найден"}
        if t.get("status") not in ("error", "wait", "queue", "review"):
            return {"ok": False, "error": f"Тикет в статусе «{t.get('status')}», повторить нельзя"}
        if t.get("status") == "review" and not t.get("errorText"):
            return {"ok": False, "error": "Тикет на утверждении: выберите «Утвердить» или «На доработку»"}
        if t.get("status") in ("error", "wait", "review", "queue"):
            from .children import requeue_ticket
            requeue_ticket(st, t)
            _ticket_log(t, "Человек", "↻ Повторный запуск.")
        return {"ok": True, "ticketId": t["id"]}
    r = _mutate(fn)
    if not r.get("ok"):
        return r
    return start_run(tid)


def _stuck_epics(st):
    """Эпики, у которых статус не согласован с подзадачами (в любую сторону)."""
    out = []
    for t in st.get("tickets") or []:
        if t.get("status") == "wait" and t.get("waitReason") == "children":
            live = [c for c in (_find(st, cid) for cid in t.get("childIds") or [])
                    if c and c.get("status") != "done"]
            if not live:
                out.append(t["id"])
        elif t.get("status") == "queue" and open_children(st, t):
            out.append(t["id"])
    return out


def runner_loop():
    while True:
        time.sleep(3)
        try:
            st = get_state()
            if not (st.get("settings") or {}).get("runner"):
                continue
            # сторож: эпик, потерявший подзадачи, не должен висеть в ожидании вечно
            if _stuck_epics(st):
                _mutate(lambda s: {"ok": True, "n": reconcile_waiting(s)})
                st = get_state()
            w = runner_worker(st)
            if not w:
                continue
            if not CACHE.get("ready"):      # ждём сборку списка MCP-тулзов
                continue
            ready = []
            for t in st["tickets"]:
                if t["status"] != "queue" or t.get("by"):
                    continue
                if open_children(st, t):    # эпик ждёт подзадачи — берём другие
                    continue
                tw = runner_worker(st, t)      # воркер, назначенный роли тикета
                if not tw or worker_busy(st, tw["id"]) >= int(tw.get("max", 1)):
                    continue
                ready.append(t)
            if not ready:
                continue
            ready.sort(key=lambda t: (RANK.get(t["p"], 3), t["id"]))
            for cand in ready:
                m = mark_run(cand["id"])
                if m.get("ok"):
                    logs.event("take", ticket=cand["id"])
                    execute_run(cand["id"])
                    break
        except Exception as e:
            logs.error("runner_loop", e)
            time.sleep(1)
