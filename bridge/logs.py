"""ЦЕХ — структурированный журнал событий (logs/bridge.jsonl) с ротацией.

Пишем только факты: изменения состояния (кто/что/какие id), HTTP-мутации,
ошибки фоновых потоков. Никаких секретов (ключи не логируем).
"""
import json
import os
import threading
import time

from .config import HERE

LOG_DIR = os.path.join(HERE, "logs")
LOG_FILE = os.path.join(LOG_DIR, "bridge.jsonl")
MAX_BYTES = 2 * 1024 * 1024
_lock = threading.Lock()


def _rotate():
    try:
        if os.path.getsize(LOG_FILE) < MAX_BYTES:
            return
        for i in (4, 3, 2, 1):
            src = LOG_FILE + ((".%d" % (i - 1)) if i > 1 else "")
            dst = LOG_FILE + (".%d" % i)
            if os.path.exists(src):
                if os.path.exists(dst):
                    os.remove(dst)
                os.replace(src, dst)
    except OSError:
        pass


def event(kind, **fields):
    """Одна JSON-строка в logs/bridge.jsonl. Никогда не роняет вызывающий код."""
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": round(time.time(), 3), "kind": kind}
    rec.update(fields)
    try:
        line = json.dumps(rec, ensure_ascii=False, default=str)
        with _lock:
            os.makedirs(LOG_DIR, exist_ok=True)
            with open(LOG_FILE, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
            _rotate()
    except Exception:
        pass


def error(where, exc, **fields):
    event("error", where=where,
          error=(type(exc).__name__ + ": " + str(exc))[:600], **fields)


def tail(n=100):
    """Последние n записей журнала (для /api/events и tools/inspect.py)."""
    try:
        with open(LOG_FILE, encoding="utf-8") as fh:
            lines = fh.readlines()[-int(n):]
        out = []
        for line in lines:
            try:
                out.append(json.loads(line))
            except Exception:
                pass
        return out
    except OSError:
        return []
