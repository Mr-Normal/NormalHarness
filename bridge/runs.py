"""ЦЕХ — реестр активных прогонов для прерывания человеком."""
import threading

_active = {}
_lock = threading.Lock()


def begin(tid):
    """Регистрирует прогон; возвращает токен события отмены."""
    ev = threading.Event()
    with _lock:
        _active[int(tid)] = ev
    return ev


def cancel(tid):
    """Просит активный прогон тикета остановиться. True — прогон был активен."""
    with _lock:
        ev = _active.get(int(tid))
    if ev is None:
        return False
    ev.set()
    return True


def cancelled(tid):
    with _lock:
        ev = _active.get(int(tid))
    return bool(ev and ev.is_set())


def active(tid):
    with _lock:
        return int(tid) in _active


def end(tid, ev=None):
    """Снимает регистрацию, только если это всё ещё наш прогон."""
    with _lock:
        cur = _active.get(int(tid))
        if ev is None or cur is ev:
            _active.pop(int(tid), None)


# --- история диалога прогона -------------------------------------------------
# Доработка и «Продолжить» раньше начинались с чистого листа: модель теряла всё,
# что уже сделала (вызовы тулзов, созданные файлы) и шла по кругу. Держим
# сообщения последнего прогона, чтобы продолжить с того же места.
_hist = {}
HIST_MAX_CHARS = 120_000     # сколько символов диалога переносим в следующий прогон
TOOL_KEEP = 2_000            # длинные ответы тулзов переносим обрезанными


def _compact(messages):
    """Готовит сообщения к переносу: обрезает ответы тулзов и старый хвост."""
    out = []
    for m in messages:
        role = m.get("role")
        content = m.get("content")
        if role == "tool" and isinstance(content, str) and len(content) > TOOL_KEEP:
            content = content[:TOOL_KEEP] + "\n…(ответ тулза обрезан)"
        item = {"role": role, "content": content}
        if m.get("tool_calls"):
            item["tool_calls"] = m["tool_calls"]
        if m.get("tool_call_id"):
            item["tool_call_id"] = m["tool_call_id"]
        out.append(item)
    # висячий assistant с tool_calls без ответов ломает последовательность
    while out and out[-1].get("tool_calls"):
        out.pop()
    total = sum(len(str(x.get("content") or "")) for x in out)
    cut = 0
    while total > HIST_MAX_CHARS and cut < len(out) - 2:
        j = cut
        while j < len(out) and out[j].get("role") == "tool":
            total -= len(str(out[j].get("content") or ""))
            j += 1
        if j < len(out):
            total -= len(str(out[j].get("content") or ""))
            j += 1
        cut = j
    return out[cut:]


def keep(tid, messages):
    """Запоминает диалог завершившегося прогона тикета."""
    try:
        with _lock:
            _hist[int(tid)] = _compact(messages)
    except Exception:
        pass


def history(tid):
    with _lock:
        return list(_hist.get(int(tid)) or [])


def drop(tid):
    """Тикет утверждён/закрыт — контекст больше не нужен."""
    with _lock:
        _hist.pop(int(tid), None)
