"""ЦЕХ — HTTP-сервер: статика страницы и API."""
import json
import mimetypes
import os
import sys
import threading
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from .autopilot import retry_ticket, runner_loop
from .config import ATTACH_DIR, HERE, LOCK, PORT, RUN_MODEL, STATE_FILE, now
from . import logs
from .control import abort_ticket, emergency_close, resume_ticket, restart_ticket
from .mcp import CACHE, READY, build, watch
from .runner import start_run
from .store import (
    _mutate, _write_state, create_ticket, get_state, new_question, save_attachment, set_state,
)
from .tickets import answer_question, ticket_decision
from .workers import check_worker, list_models, model_defaults


# Поля тикетов, которых достаточно доскам/потоку/сайдбару. Тяжёлые поля
# (thinking, trace, draft, log, result, checks, runDigest, attachments, ctx)
# отдаются только в /api/state (полный) и в /api/overview?focus=<id> для чата тикета.
_LIGHT_TICKET_KEYS = (
    "id", "role", "p", "title", "sub", "status", "waitReason", "by",
    "parentId", "childIds", "epic", "movedAt", "from", "fromRole", "fromWorker",
    "errorText", "startedAt", "finishedAt", "sec", "aborted", "abortReason",
    "childQuestions", "parentQuestion",
    "genSpeed", "genTokens", "genSec", "genCalls",
)


def _light_state(st, focus=None):
    """Лёгкая копия состояния для опроса UI (без тяжёлых полей тикетов)."""
    tickets = []
    for t in st.get("tickets") or []:
        tickets.append({k: t[k] for k in _LIGHT_TICKET_KEYS if k in t})
    out = {
        "roles": st.get("roles") or [],
        "workers": st.get("workers") or [],
        "tickets": tickets,
        "questions": st.get("questions") or [],
        "settings": st.get("settings") or {},
        "nextTicketId": st.get("nextTicketId"),
    }
    if focus is not None and str(focus) != "":
        ft = next((t for t in st.get("tickets") or [] if str(t.get("id")) == str(focus)), None)
        if ft is not None:
            out["focus"] = ft
    return out


class Handler(SimpleHTTPRequestHandler):
    # на Windows реестр иногда отдаёт .js как text/plain — браузер откажется
    # грузить ES-модули, поэтому MIME задаём явно
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".css": "text/css",
        ".html": "text/html; charset=utf-8",
        ".json": "application/json",
    }

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=HERE, **kw)

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _redirect(self, target):
        self.send_response(302)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else None

    def _serve_attachment(self, name):
        """Отдаёт файл из attachments/ (только базовое имя, без выхода из папки)."""
        safe = os.path.basename(name)
        full = os.path.join(ATTACH_DIR, safe)
        if not safe or not os.path.isfile(full):
            return self._json({"ok": False, "error": "файл не найден"}, 404)
        ctype = mimetypes.guess_type(safe)[0] or "application/octet-stream"
        try:
            with open(full, "rb") as fh:
                data = fh.read()
        except OSError:
            return self._json({"ok": False, "error": "файл не читается"}, 500)
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = self.path.split("?")[0]
        # новая точка входа; старый однофайловый адрес ведёт на неё
        if p == "/":
            return self._redirect("/index.html")
        if p == "/tsekh-concept.html":
            return self._redirect("/index.html")
        if p == "/api/health":
            return self._json({"ok": True, "mcpReady": CACHE["ready"],
                               "stateFile": os.path.exists(STATE_FILE), "model": RUN_MODEL,
                               "tickets": len(get_state().get("tickets") or [])})
        if p.startswith("/attachments/"):
            return self._serve_attachment(urllib.parse.unquote(p[len("/attachments/"):]))
        if p == "/api/state":
            return self._json({"state": get_state()})
        if p == "/api/overview":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            focus = (q.get("focus") or [None])[0]
            return self._json({"state": _light_state(get_state(), focus)})
        if p == "/api/events":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            try:
                n = max(1, min(2000, int((q.get("tail") or ["100"])[0])))
            except ValueError:
                n = 100
            return self._json({"events": logs.tail(n)})
        if p == "/api/runner":
            st = get_state()
            return self._json({"on": bool((st.get("settings") or {}).get("runner")), "model": RUN_MODEL})
        if p == "/api/model-defaults":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            wid = (q.get("worker") or [""])[0]
            st = get_state()
            w = next((x for x in st.get("workers", []) if x["id"] == wid), None)
            if not w:
                return self._json({"ok": False, "error": "воркер не найден"}, 404)
            return self._json(model_defaults(w))
        if p == "/api/models":
            q = urllib.parse.parse_qs(self.path.split("?", 1)[1]) if "?" in self.path else {}
            wid = (q.get("worker") or [""])[0]
            st = get_state()
            w = next((x for x in st.get("workers", []) if x["id"] == wid), None)
            if not w:
                return self._json({"ok": False, "error": "воркер не найден"}, 404)
            return self._json(list_models(w))
        if p == "/api/workers/health":
            st = get_state()
            with ThreadPoolExecutor(max_workers=4) as ex:
                res = list(ex.map(check_worker, st.get("workers", [])))
            return self._json({"checked": time.time(), "workers": res})
        if p == "/api/mcp":
            if "refresh=1" in self.path:
                READY.clear()
                threading.Thread(target=build, daemon=True).start()
            READY.wait(timeout=40)
            return self._json({"ready": CACHE["ready"], "ts": CACHE["ts"], "servers": CACHE["servers"]})
        return super().do_GET()

    def do_POST(self):
        p = self.path.split("?")[0]
        try:
            body = self._read_body()
        except Exception:
            return self._json({"ok": False, "error": "bad json"}, 400)
        try:
            logs.event("http", method="POST", path=p,
                       ticketId=(body or {}).get("ticketId") if isinstance(body, dict) else None,
                       hasState=isinstance(body, dict) and "tickets" in body)
        except Exception:
            pass
        if p == "/api/state":
            return self._json({"ok": set_state(body or {})})
        if p == "/api/runner":
            on = bool((body or {}).get("on"))
            st = get_state()
            st.setdefault("settings", {})["runner"] = on
            with LOCK:
                _write_state(st)
            logs.event("runner", on=on)
            return self._json({"ok": True, "on": on})
        if p == "/api/run":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(start_run(tid))
        if p == "/api/upload":
            b = body or {}
            att = save_attachment(b.get("name"), b.get("dataUrl") or b.get("data"), b.get("mime") or "")
            if not att:
                return self._json({"ok": False, "error": "файл не принят (пустой или больше 25 МБ)"}, 400)
            return self._json({"ok": True, "attachment": att})
        if p == "/api/models":
            b = body or {}
            st = get_state()
            w = next((x for x in st.get("workers", []) if x["id"] == b.get("workerId")), None)
            if not w:
                return self._json({"ok": False, "error": "воркер не найден"}, 404)
            # берём адрес/ключ из формы, если их ещё не сохранили
            probe = dict(w)
            if str(b.get("url") or "").strip():
                probe["url"] = str(b["url"]).strip()
            if b.get("key"):
                probe["key"] = b["key"]
            return self._json(list_models(probe))
        if p == "/api/ticket":
            return self._json(create_ticket(body or {}))
        if p == "/api/answer":
            return self._json(answer_question(body or {}))
        if p == "/api/ticket/decision":
            return self._json(ticket_decision(body or {}))
        if p == "/api/retry":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(retry_ticket(tid))
        if p == "/api/ticket/abort":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(abort_ticket(tid))
        if p == "/api/ticket/resume":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(resume_ticket(tid))
        if p == "/api/ticket/restart":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(restart_ticket(tid))
        if p == "/api/ticket/emergency":
            tid = (body or {}).get("ticketId")
            if tid is None:
                return self._json({"ok": False, "error": "ticketId required"}, 400)
            return self._json(emergency_close(tid, (body or {}).get("text") or ""))
        return self._json({"ok": False, "error": "not found"}, 404)

    def log_message(self, *a):
        pass


class Server(ThreadingHTTPServer):
    # На Windows allow_reuse_address разрешает второму процессу «привязаться» к
    # занятому порту: поднимаются два бэкенда и ловят соединения по очереди.
    # False — второй запуск падает с внятным сообщением.
    allow_reuse_address = False


def sweep_orphans():
    """После рестарта ни один прогон не жив: возвращаем «в работе» в очередь."""
    def fn(st):
        n = 0
        for t in st["tickets"]:
            if t.get("status") == "work":
                t["status"] = "queue"
                t["by"] = None
                t.setdefault("log", []).append(
                    {"t": now(), "who": "Система",
                     "text": "⟲ Прогон прервался вместе с процессом бэкенда. "
                             "Тикет возвращён в очередь; наберите «▶ Модель» снова."})
                n += 1
            if t.get("status") == "error":
                t["status"] = "review"
                t["errorText"] = t.get("errorText") or t.get("result") or "Прогон завершился ошибкой"
                if not any(str(q.get("ticket")) == str(t.get("id")) and not q.get("answer")
                           for q in st.get("questions") or []):
                    new_question(st, t, "approval",
                                 "Тикет #%s завершился с ошибкой и ждёт вашего решения: «%s»" % (t["id"], t.get("title") or ""),
                                 [{"id": "rework", "label": "↺ Вернуть в очередь"},
                                  {"id": "approve", "label": "Закрыть тикет"}],
                                 extra={"summary": t["errorText"], "modelStatus": "error", "errorText": t["errorText"]})
            tr = t.get("trace")
            if isinstance(tr, list):
                t["trace"] = [s for s in tr if isinstance(s, dict) and s.get("text")]
        return n
    return _mutate(fn)


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    try:
        srv = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        print(f"порт {PORT} занят: уже запущен другой mcp-bridge ({e}). "
              f"Остановите его или запустите этот на другом порту.")
        sys.exit(2)
    orphan = sweep_orphans()
    try:
        from .children import reconcile_waiting
        healed = _mutate(lambda st: {"ok": True, "n": reconcile_waiting(st)})["n"]
    except Exception as e:
        logs.error("startup.reconcile", e)
        healed = 0
    logs.event("startup", port=PORT, orphan=orphan, healed=healed)
    threading.Thread(target=build, daemon=True).start()
    threading.Thread(target=watch, daemon=True).start()
    threading.Thread(target=runner_loop, daemon=True).start()
    print(f"tsekh backend on http://127.0.0.1:{PORT}/  open http://127.0.0.1:{PORT}/index.html")
    if orphan:
        print(f"⟲ после рестарта в очередь возвращено тикетов: {orphan}")
    srv.serve_forever()
