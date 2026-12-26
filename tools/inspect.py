"""ЦЕХ — быстрая диагностика состояния и журнала без запуска бэкенда.

Использование (из папки html):
    python tools/inspect.py summary
    python tools/inspect.py broken
    python tools/inspect.py ticket 195
    python tools/inspect.py events 50
    python tools/inspect.py events 200 --filter state,invariant
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(HERE, "state.json")
LOG_FILE = os.path.join(HERE, "logs", "bridge.jsonl")


def load_state():
    with open(STATE_FILE, encoding="utf-8") as fh:
        return json.load(fh)


def cmd_summary(st):
    tickets = st.get("tickets") or []
    from collections import Counter
    c = Counter(t.get("status") for t in tickets)
    print("Тикетов:", len(tickets), "| статусы:", dict(c))
    with open(STATE_FILE, "rb") as fh:
        print("state.json:", round(os.path.getsize(STATE_FILE) / 1024), "KB")
    print("Автопилот:", (st.get("settings") or {}).get("runner"))
    print("Воркеры:")
    for w in st.get("workers") or []:
        print("  %-18s paused=%-5s max=%-2s %-18s %s" % (
            w.get("id"), w.get("paused"), w.get("max"), w.get("name"), w.get("model")))
    roles = {r["id"]: r for r in st.get("roles") or []}
    print("Активные тикеты:")
    for t in tickets:
        if t.get("status") == "done":
            continue
        print("  #%-4s %-7s wait=%-9s by=%-16s [%s] %s" % (
            t.get("id"), t.get("status"), t.get("waitReason") or "-", t.get("by") or "-",
            (roles.get(t.get("role")) or {}).get("name", t.get("role")), (t.get("title") or "")[:60]))


def cmd_broken(st):
    ids = {t.get("id") for t in st.get("tickets") or []}
    by_id = {t.get("id"): t for t in st.get("tickets") or []}
    bad = []
    for t in st.get("tickets") or []:
        tid = t.get("id")
        for cid in t.get("childIds") or []:
            if cid not in ids:
                bad.append("#%s: childIds → несуществующий #%s" % (tid, cid))
            elif by_id[cid].get("status") != "done":
                if t.get("status") == "queue" and not (t.get("childQuestions") or []):
                    bad.append("#%s: queue с открытой подзадачей #%s" % (tid, cid))
        pid = t.get("parentId")
        if pid is not None and pid not in ids:
            bad.append("#%s: parentId → несуществующий #%s" % (tid, pid))
        if t.get("status") == "work" and not t.get("by"):
            bad.append("#%s: work без воркера" % tid)
        if t.get("status") == "wait" and t.get("waitReason") == "children":
            live = [c for c in (by_id.get(cid) for cid in t.get("childIds") or [])
                    if c and c.get("status") != "done"]
            if not live:
                bad.append("#%s: wait/children без открытых подзадач" % tid)
    print("Нарушений:", len(bad))
    for x in bad:
        print(" ", x)


def cmd_ticket(st, arg):
    tid = int(arg)
    t = next((x for x in st.get("tickets") or [] if x.get("id") == tid), None)
    if not t:
        print("Тикет #%s не найден" % tid)
        return
    roles = {r["id"]: r.get("name") for r in st.get("roles") or []}
    for k in ("status", "waitReason", "by", "role", "p", "title", "from", "fromRole",
              "fromWorker", "parentId", "childIds", "epic", "errorText", "startedAt", "finishedAt"):
        print("  %-12s %s" % (k, t.get(k)))
    print("  роль:        ", roles.get(t.get("role")))
    print("  sub:         ", (t.get("sub") or "")[:200])
    print("  log (последние 12):")
    for l in (t.get("log") or [])[-12:]:
        print("   %-6s %-38s %s" % (l.get("t"), l.get("who"), (l.get("text") or "")[:140].replace("\n", " ")))
    print("  trace (последние 5):")
    for tr in (t.get("trace") or [])[-5:]:
        print("   %-6s %-10s %s" % (tr.get("t"), tr.get("kind"), (tr.get("text") or "")[:140].replace("\n", " ")))


def cmd_events(arg, filt=None):
    n = int(arg) if arg else 100
    try:
        with open(LOG_FILE, encoding="utf-8") as fh:
            lines = fh.readlines()[-n:]
    except OSError:
        print("Журнал пуст:", LOG_FILE)
        return
    fl = set(filt.split(",")) if filt else None
    for line in lines:
        try:
            rec = json.loads(line)
        except Exception:
            continue
        if fl and rec.get("kind") not in fl:
            continue
        print(json.dumps(rec, ensure_ascii=False))


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    st = load_state() if argv[1] in ("summary", "broken", "ticket") else None
    if argv[1] == "summary":
        cmd_summary(st)
    elif argv[1] == "broken":
        cmd_broken(st)
    elif argv[1] == "ticket":
        cmd_ticket(st, argv[2] if len(argv) > 2 else "")
    elif argv[1] == "events":
        filt = None
        if "--filter" in argv:
            filt = argv[argv.index("--filter") + 1]
        cmd_events(argv[2] if len(argv) > 2 and not argv[2].startswith("--") else "", filt)
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
