"""ЦЕХ — реестр активных прогонов для прерывания человеком."""
import json
import os
import threading

from .config import RUNS_DIR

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
        if role == "system":      # системный промпт каждый прогон собирается заново
            continue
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
    out = out[cut:]
    # После обрезки хвост может начинаться с tool-сообщений без парного
    # assistant/tool_calls — строгие API отвечают 400 «tool message has no name
    # and no matching tool_call_id». Дополняем имя тулза по tool_calls из
    # исходного диалога, а осиротевшие tool-сообщения без пары выбрасываем.
    names = {}
    for m in messages:
        if m.get("role") == "assistant":
            for tc in m.get("tool_calls") or []:
                names[tc.get("id")] = (tc.get("function") or {}).get("name") or ""
    for m in out:
        if m.get("role") == "tool" and not m.get("name"):
            nm = names.get(m.get("tool_call_id"))
            if nm:
                m["name"] = nm
    fixed = []
    pending = set()     # id вызовов из последнего assistant с tool_calls
    for m in out:
        role = m.get("role")
        if role == "assistant":
            pending = {tc.get("id") for tc in (m.get("tool_calls") or []) if tc.get("id")}
            fixed.append(m)
        elif role == "tool":
            tid = m.get("tool_call_id")
            if tid and tid in pending:
                fixed.append(m)
                pending.discard(tid)
            # иначе — tool без парного вызова: выбрасываем
        else:
            pending = set()
            fixed.append(m)
    return fixed


def _path(tid):
    return os.path.join(RUNS_DIR, "run-%s.json" % int(tid))


def keep(tid, messages):
    """Запоминает диалог завершившегося прогона тикета (память + диск)."""
    try:
        data = _compact(messages)
    except Exception:
        return
    with _lock:
        _hist[int(tid)] = data
    # на диск — чтобы продолжение работало и после перезапуска бэкенда
    try:
        os.makedirs(RUNS_DIR, exist_ok=True)
        tmp = _path(tid) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, _path(tid))
    except Exception:
        pass


def history(tid):
    """Диалог прошлого прогона: из памяти, иначе с диска."""
    tid = int(tid)
    with _lock:
        if tid in _hist:
            return list(_hist[tid])
    try:
        with open(_path(tid), encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, list) and data:
            data = _compact(data)
            with _lock:
                _hist[tid] = data
            return list(data)
    except Exception:
        pass
    return []


def drop(tid):
    """Тикет утверждён/закрыт/перезапущен — контекст больше не нужен."""
    tid = int(tid)
    with _lock:
        _hist.pop(tid, None)
    try:
        os.remove(_path(tid))
    except Exception:
        pass
