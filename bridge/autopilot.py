"""ЦЕХ — автопилот (по умолчанию выключен) и повтор прогона."""
import time

from .config import now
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
            t["status"] = "queue"
            t["by"] = None
            t["startedAt"] = None
            _ticket_log(t, "Человек", "↻ Повторный запуск.")
        return {"ok": True, "ticketId": t["id"]}
    r = _mutate(fn)
    if not r.get("ok"):
        return r
    return start_run(tid)


def runner_loop():
    while True:
        time.sleep(3)
        try:
            st = get_state()
            if not (st.get("settings") or {}).get("runner"):
                continue
            w = runner_worker(st)
            if not w or worker_busy(st, w["id"]) >= int(w.get("max", 1)):
                continue
            ready = [t for t in st["tickets"]
                     if t["status"] == "queue" and not t.get("by") and role_allows(st, t, w["id"])]
            if not ready:
                continue
            ready.sort(key=lambda t: (RANK.get(t["p"], 3), t["id"]))
            m = mark_run(ready[0]["id"])
            if m.get("ok"):
                execute_run(ready[0]["id"])
        except Exception:
            pass
