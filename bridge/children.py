"""ЦЕХ — подзадачи: эпик, дочерние тикеты, возврат на доработку родителю."""
from .config import now
from .store import _find, _has_open_children, _ticket_log, build_ticket

MAX_CHILDREN_PER_RUN = 12


def role_of(st, rid):
    return next((r for r in st.get("roles") or [] if r["id"] == rid), None)


def child_roles(st, parent):
    """Роли, которым тикет вправе давать подзадачи: своя и подчинённые."""
    prole = role_of(st, parent.get("role"))
    return [prole] + [role_of(st, x) for x in (prole or {}).get("childRoleIds") or [] if role_of(st, x)]


def resolve_role(st, value):
    """Принимает id или имя роли (модель может прислать и то, и другое)."""
    v = str(value or "").strip().lower()
    for r in st.get("roles") or []:
        if v in (r["id"].lower(), (r.get("name") or "").lower()):
            return r
    return None


def children_of(st, parent):
    return [c for c in (_find(st, cid) for cid in parent.get("childIds") or []) if c]


def open_children(st, parent):
    return [c for c in children_of(st, parent) if c.get("status") != "done"]


def children_prompt(st, parent):
    """Что модель-родитель должна знать про свои подзадачи при следующем прогоне."""
    kids = children_of(st, parent)
    if not kids:
        return ""
    lines = ["\n\nПодзадачи этого тикета (результат приходит сюда):"]
    for c in kids:
        mark = "✓" if c.get("status") == "done" else "…"
        lines.append("%s #%s [%s] «%s» — %s" % (
            mark, c["id"], c.get("status"), c.get("title") or "",
            (c.get("result") or "ещё не завершена").strip()[:800]))
    roles = child_roles(st, parent)
    if roles:
        lines.append("Можно создавать новые подзадачи для ролей: " +
                     ", ".join("%s (%s)" % (r["name"], r["id"]) for r in roles if r))
    return "\n".join(lines)


def create_children(st, parent, specs, by="Модель", actor_role=None, actor_worker=None):
    """Создаёт подзадачи из JSON модели. Возвращает список созданных тикетов."""
    if not isinstance(specs, list):
        return []
    created = []
    for spec in specs[:MAX_CHILDREN_PER_RUN]:
        if not isinstance(spec, dict):
            continue
        title = str(spec.get("title") or "").strip()
        if not title:
            continue
        role = resolve_role(st, spec.get("role"))
        if not role:
            _ticket_log(parent, by, "⚠ Подзадача «%s» не создана: роль «%s» не найдена" % (title[:80], spec.get("role")))
            continue
        res = build_ticket(st, {
            "title": title, "role": role["id"], "p": spec.get("p") or parent.get("p") or "P1",
            "sub": spec.get("sub") or "", "why": spec.get("why") or "",
            "done": spec.get("done") or "", "parentId": parent["id"],
            "fromRole": actor_role, "fromWorker": actor_worker,
        }, who=by)
        if not res.get("ok"):
            _ticket_log(parent, by, "⚠ Подзадача «%s» не создана: %s" % (title[:80], res.get("error")))
            continue
        created.append(res["ticket"])
        _ticket_log(parent, by, "➕ Подзадача #%s для роли %s: «%s»" % (res["ticket"]["id"], role["name"], title))
    if created:
        parent["status"] = "wait"
        parent["waitReason"] = "children"
        parent["epic"] = True
    return created


def rework_children(st, parent, reqs, by="Модель"):
    """Родитель возвращает свои подзадачи на доработку: [{ticket: id, reason: "..."}]."""
    if not isinstance(reqs, list):
        return []
    done = []
    for req in reqs[:MAX_CHILDREN_PER_RUN]:
        if isinstance(req, dict):
            cid, reason = req.get("ticket") or req.get("id"), str(req.get("reason") or "").strip()
        else:
            cid, reason = req, ""
        try:
            cid = int(cid)
        except (TypeError, ValueError):
            continue
        if cid not in (parent.get("childIds") or []):
            continue
        child = _find(st, cid)
        if not child:
            continue
        child["status"] = "queue"
        child["by"] = None
        child["startedAt"] = None
        child["errorText"] = None
        child["waitReason"] = None
        _ticket_log(child, "Родитель #" + str(parent["id"]),
                    "↺ Возврат на доработку." + ((" Причина: " + reason[:1000]) if reason else ""))
        _ticket_log(parent, by, "↺ Подзадача #%s возвращена на доработку" % cid +
                    ((": " + reason[:500]) if reason else ""))
        done.append(child)
    if done:
        parent["status"] = "wait"
        parent["waitReason"] = "children"
    return done


def settle_parent(st, child):
    """Вызывается после завершения тикета: отмечает результат в родителе и будит его."""
    pid = child.get("parentId")
    if pid is None:
        return
    parent = _find(st, pid)
    if not parent:
        return
    action = "✓" if child.get("status") == "done" else "•"
    _ticket_log(parent, "Подзадача #" + str(child["id"]),
                action + " «%s» — %s" % (child.get("title") or "",
                                         (child.get("result") or child.get("status") or "")[:800]))
    if not _has_open_children(st, parent) and parent.get("status") not in ("done",):
        parent["status"] = "queue"
        parent["by"] = None
        parent["startedAt"] = None
        parent["waitReason"] = None
        parent["errorText"] = None      # прежняя ошибка/разбиение больше не актуальны
        parent.setdefault("log", []).append(
            {"t": now(), "who": "Система",
             "text": "✅ Все подзадачи готовы — эпик вернулся в очередь, можно подводить итог."})


def requeue_ticket(st, t):
    """Вернуть тикет в работу: если есть открытые подзадачи — в wait/children."""
    t["by"] = None
    t["startedAt"] = None
    if open_children(st, t):
        t["status"] = "wait"
        t["waitReason"] = "children"
    else:
        t["status"] = "queue"
        t["waitReason"] = None
    return t


def reconcile_waiting(st):
    """Сторож эпиков: приводит статус в соответствие с подзадачами.
    - wait/children без незавершённых существующих подзадач → очередь;
    - queue с открытыми подзадачами → wait/children.
    """
    n = 0
    for t in st.get("tickets") or []:
        if t.get("status") == "wait" and t.get("waitReason") == "children":
            live = [c for c in (_find(st, cid) for cid in t.get("childIds") or [])
                    if c and c.get("status") != "done"]
            if live:
                continue
            t["status"] = "queue"
            t["by"] = None
            t["startedAt"] = None
            t["waitReason"] = None
            t["errorText"] = None
            _ticket_log(t, "Система",
                        "✅ Незавершённых подзадач не осталось — эпик вернулся в очередь.")
            n += 1
        elif t.get("status") == "queue" and open_children(st, t):
            t["status"] = "wait"
            t["waitReason"] = "children"
            t["by"] = None
            t["startedAt"] = None
            n += 1
    return n
