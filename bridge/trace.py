"""ЦЕХ — живое сохранение размышлений и шагов прогона в state.json."""
from .config import TRACE_KEEP, now
from .store import _find, _mutate


def flush_live(tid, thinking, draft, used=None):
    """Потоково сохраняет живое размышление/черновик ответа в state.json.

    used — prompt_tokens последнего ответа сервера: по нему страница рисует
    заполнение контекстного окна ещё во время прогона.
    """
    def fn(st):
        t = _find(st, tid)
        if not t or t["status"] != "work":
            return
        t["thinking"] = (thinking or "")[-20000:]
        t["draft"] = (draft or "")[-8000:]
        if used:
            ctx = t.get("ctx") or {}
            ctx["used"] = int(used)
            t["ctx"] = ctx
    try:
        _mutate(fn)
    except (OSError, ValueError):
        pass


def trace_step(tid, kind, text, extra=None):
    """Добавляет шаг в трассу тикета.

    extra хранит полные мысли/аргументы/ответ тулза, чтобы их можно было
    проверить в чате независимо от модели.
    """
    def fn(st):
        t = _find(st, tid)
        if not t:
            return
        tr = t.setdefault("trace", [])
        step = {"t": now(), "kind": kind, "text": text}
        if extra:
            step.update(extra)
        tr.append(step)
        if len(tr) > TRACE_KEEP:
            del tr[:len(tr) - TRACE_KEEP]
    try:
        _mutate(fn)
    except (OSError, ValueError):
        pass
