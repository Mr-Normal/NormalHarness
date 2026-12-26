"""ЦЕХ — проверка воркеров и служебные выборки из состояния."""
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

from .config import RUN_BASE, UA


def _http(url, headers=None, timeout=6):
    req = urllib.request.Request(url, headers=headers or {})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status, r.read(), round(time.time() - t0, 2)


def _tcp(host, port, timeout=1.5):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def model_defaults(w):
    """Реальные лимиты модели из GET /models/{id} (контекст, макс. выход, reasoning)."""
    url = (w.get("url") or "").rstrip("/")
    model = (w.get("model") or "").strip()
    key = (w.get("key") or "").strip()
    if not url or not model:
        return {"ok": False, "error": "не заданы url/модель"}
    try:
        hdr = {"User-Agent": UA}
        if key:
            hdr["Authorization"] = "Bearer " + key
        rq = urllib.request.Request(url + "/models/" + urllib.parse.quote(model, safe=""), headers=hdr)
        with urllib.request.urlopen(rq, timeout=15) as r:
            d = json.loads(r.read().decode("utf-8"))
    except Exception:
        try:
            hdr = {"User-Agent": UA}
            if key:
                hdr["Authorization"] = "Bearer " + key
            rq = urllib.request.Request(url + "/models", headers=hdr)
            with urllib.request.urlopen(rq, timeout=15) as r:
                data = json.loads(r.read().decode("utf-8"))
            d = next((m for m in data.get("data", []) if m.get("id") == model), None) or {}
        except Exception as e:
            return {"ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}
    caps = d.get("capabilities") or {}
    return {"ok": True,
            "contextLength": d.get("context_length") or caps.get("contextWindow"),
            "maxTokens": d.get("max_completion_tokens") or caps.get("maxOutput"),
            "reasoning": bool(caps.get("reasoning", False)),
            "name": d.get("name") or model}


def list_models(w):
    """GET {url}/models: доступные модели воркера (id + название)."""
    url = (w.get("url") or "").rstrip("/")
    key = (w.get("key") or "").strip()
    if not url:
        return {"ok": False, "error": "не задан url"}
    hdr = {"User-Agent": UA}
    if key:
        hdr["Authorization"] = "Bearer " + key
    try:
        rq = urllib.request.Request(url + "/models", headers=hdr)
        with urllib.request.urlopen(rq, timeout=20) as r:
            data = json.loads(r.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": "HTTP %s" % e.code}
    except Exception as e:
        return {"ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        items = []
    out = []
    for m in items:
        if isinstance(m, str):
            out.append({"id": m, "name": m, "context": None})
            continue
        if not isinstance(m, dict):
            continue
        mid = m.get("id") or m.get("name") or m.get("model") or ""
        if not mid:
            continue
        caps = m.get("capabilities") or {}
        out.append({"id": str(mid), "name": str(m.get("name") or mid),
                    "context": m.get("context_length") or caps.get("contextWindow")})
    out.sort(key=lambda x: x["id"].lower())
    return {"ok": True, "models": out, "count": len(out)}


def check_worker(w):
    url = (w.get("url") or "").strip()
    key = (w.get("key") or "").strip()
    model = (w.get("model") or "").strip()
    if url.startswith("https://") and key:
        try:
            status, body, sec = _http(url.rstrip("/") + "/models",
                                      {"Authorization": "Bearer " + key, "User-Agent": UA})
            data = json.loads(body.decode("utf-8", "replace"))
            ids = [m.get("id", "") for m in data.get("data", [])]
            known = (model in ids) or any(model in i for i in ids) or not ids
            return {"id": w["id"], "status": "online" if status == 200 else "offline",
                    "latency": sec, "models": len(ids), "modelKnown": bool(known),
                    "note": "" if known else f"модель {model} не найдена в /models"}
        except urllib.error.HTTPError as e:
            return {"id": w["id"], "status": "offline", "latency": None,
                    "models": 0, "note": f"HTTP {e.code}"}
        except Exception as e:
            return {"id": w["id"], "status": "offline", "latency": None,
                    "models": 0, "note": type(e).__name__}
    if url.startswith("http://127.0.0.1") or url.startswith("http://localhost"):
        host = "127.0.0.1"
        port = int(re.search(r":(\d+)", url).group(1)) if re.search(r":(\d+)", url) else 8080
        up = _tcp(host, port)
        return {"id": w["id"], "status": "online" if up else "offline", "latency": None,
                "models": None, "note": f"TCP {host}:{port} {'открыт' if up else 'закрыт'} (инференс не проверялся)"}
    return {"id": w["id"], "status": "unknown", "latency": None, "models": None,
            "note": "нет ключа/адреса для проверки"}


def runner_worker(st, ticket=None):
    """Воркер, который может взять тикет: не на паузе, с url и ключом.

    Если передан тикет — сначала берём воркеров, назначенных его роли,
    причём в первую очередь тех, у кого есть свободный слот (worker_busy < max).
    """
    workers = [x for x in st.get("workers", [])
               if x.get("url") and x.get("key") and not x.get("paused")]
    if ticket is not None:
        r = next((x for x in st.get("roles", []) if x["id"] == ticket.get("role")), None)
        ids = set((r or {}).get("workerIds") or [])
        mine = [x for x in workers if x["id"] in ids]
        if mine:
            def free(x):
                try:
                    return worker_busy(st, x["id"]) < int(x.get("max", 1))
                except (TypeError, ValueError):
                    return worker_busy(st, x["id"]) < 1
            free_mine = [x for x in mine if free(x)]
            if free_mine:
                # самый свободный (меньше всего занятых слотов), при равенстве — первый в списке роли
                free_mine.sort(key=lambda x: worker_busy(st, x["id"]))
                return free_mine[0]
            return mine[0]
    return workers[0] if workers else None


def available_worker(st, ticket=None):
    """Свободный слот есть? (без запуска)."""
    if ticket is not None:
        w = runner_worker(st, ticket)
        if not w:
            return None
        try:
            busy = worker_busy(st, w["id"])
            return w if busy < int(w.get("max", 1)) else None
        except (TypeError, ValueError):
            return w if worker_busy(st, w["id"]) < 1 else None
    w = runner_worker(st)
    if not w:
        return None
    try:
        return w if worker_busy(st, w["id"]) < int(w.get("max", 1)) else None
    except (TypeError, ValueError):
        return w if worker_busy(st, w["id"]) < 1 else None


def worker_busy(st, wid):
    return sum(1 for t in st["tickets"] if t.get("by") == wid and t["status"] == "work")


def role_allows(st, ticket, wid):
    r = next((x for x in st["roles"] if x["id"] == ticket["role"]), None)
    return bool(r and wid in r.get("workerIds", []))


def request_params(w):
    """Параметры запроса воркера. Пустое поле = не передавать, API подставит своё.
    mode="api" — не передавать ни один параметр (только model и messages)."""
    p = w.get("params") or {}
    mode = "api" if p.get("mode") == "api" else "custom"

    def num(key, cast=int, lo=None, hi=None):
        v = p.get(key)
        if v is None or v == "":
            return None
        try:
            v = cast(v)
        except (TypeError, ValueError):
            return None
        if lo is not None and v < lo:
            v = lo
        if hi is not None and v > hi:
            v = hi
        return v

    effort = str(p.get("reasoningEffort") or "").lower()
    if effort in ("", "auto"):
        effort = None
    elif effort not in ("none", "low", "medium", "high"):
        effort = None
    return {
        "mode": mode,
        "contextLength": num("contextLength", int, 0, 4000000),
        "maxTokens": num("maxTokens", int, 0, 400000),
        "temperature": num("temperature", float, 0.0, 2.0),
        "topP": num("topP", float, 0.0, 1.0),
        "presencePenalty": num("presencePenalty", float, -2.0, 2.0),
        "frequencyPenalty": num("frequencyPenalty", float, -2.0, 2.0),
        "reasoningEffort": effort,
        "timeoutSec": num("timeoutSec", int, 10, 900) or 180,
    }
