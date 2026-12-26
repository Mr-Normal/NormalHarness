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
    cq = parent.get("childQuestions") or []
    if not kids and not cq:
        return ""
    lines = []
    if kids:
        lines.append("\n\nПодзадачи этого тикета (результат приходит сюда):")
        for c in kids:
            mark = "✓" if c.get("status") == "done" else "…"
            lines.append("%s #%s [%s] «%s» — %s" % (
                mark, c["id"], c.get("status"), c.get("title") or "",
                (c.get("result") or "ещё не завершена").strip()[:800]))
        roles = child_roles(st, parent)
        if roles:
            lines.append("Можно создавать новые подзадачи для ролей: " +
                         ", ".join("%s (%s)" % (r["name"], r["id"]) for r in roles if r))
    if cq:
        lines.append("\n\nВОПРОСЫ ПОДЗАДАЧ К ТЕБЕ (ответь в JSON-поле answers: "
                     '[{"ticket": <id подзадачи>, "text": "ответ", "selected": ["..."]}]):')
        for ent in cq:
            lines.append("• #%s «%s»:" % (ent.get("ticket"), ent.get("title") or ""))
            ents = ent.get("items") or [{"text": ent.get("text") or "",
                                        "options": ent.get("options") or [],
                                        "multi": ent.get("multi") or False}]
            for idx, it in enumerate(ents):
                opts = []
                for o in it.get("options") or []:
                    lbl = (o.get("label") or o.get("id")) if isinstance(o, dict) else str(o)
                    if lbl and lbl not in opts:
                        opts.append(lbl)
                if len(ents) > 1:
                    lines.append("  %d) %s" % (idx + 1, it.get("text") or "пункт"))
                elif it.get("text"):
                    lines.append("  " + it["text"])
                if opts:
                    lines.append("     Варианты (%s): %s" % (
                        "можно несколько" if it.get("multi") else "один", "; ".join(opts)))
        lines.append("Если ответа не знаешь и нужно уточнение — верни status \"question\" "
                     "с question.text: вопрос уйдёт твоему постановщику по цепочке "
                     "(у корневого тикета — человеку), а ответ вернётся тебе.")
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
    """Вернуть тикет в работу: если есть открытые подзадачи — в wait/children,
    кроме случая, когда он должен ответить на вопросы подзадач."""
    t["by"] = None
    t["startedAt"] = None
    if open_children(st, t) and not (t.get("childQuestions") or []):
        t["status"] = "wait"
        t["waitReason"] = "children"
    else:
        t["status"] = "queue"
        t["waitReason"] = None
    return t


def wake_for_child_questions(st, parent):
    """У родителя появились вопросы подзадач — он должен проснуться и ответить."""
    if not parent or parent.get("status") == "done":
        return False
    if parent.get("status") == "work":
        return False            # уже работает, увидит вопросы в следующем прогоне
    if parent.get("status") == "queue":
        return True
    # ждёт подзадачи — будим; если сам ждёт ответа на свой вопрос, не трогаем:
    # после ответа requeue_ticket всё равно поставит его в очередь из-за childQuestions
    if parent.get("status") == "wait" and parent.get("waitReason") == "children":
        parent["status"] = "queue"
        parent["waitReason"] = None
        parent["by"] = None
        parent["startedAt"] = None
        _ticket_log(parent, "Система", "▶ Проснулся: есть вопросы подзадач — нужно ответить.")
        return True
    return False


def add_child_question(st, child, text, options=None, items=None):
    """Ребёнок задал вопрос: не человеку, а родителю (вверх по цепочке).

    Вопрос кладётся в `childQuestions` родителя, ребёнок ждёт в
    wait/parent_question. Возвращает родителя или None.
    """
    pid = child.get("parentId")
    if pid is None:
        return None
    parent = _find(st, pid)
    if not parent:
        return None
    if not items:
        items = [{"text": text or "", "options": list(options or []), "multi": False}]
    entry = {"ticket": child["id"], "title": child.get("title") or "",
             "text": text or "", "options": list(options or []),
             "items": items, "at": now()}
    lst = parent.setdefault("childQuestions", [])
    # не дублируем один и тот же вопрос
    lst[:] = [x for x in lst if str(x.get("ticket")) != str(child["id"])]
    lst.append(entry)
    child["status"] = "wait"
    child["waitReason"] = "parent_question"
    child["parentQuestion"] = {"text": entry["text"], "options": entry["options"],
                               "items": items, "at": entry["at"], "parentId": pid}
    first = (items[0].get("text") if items else "") or entry["text"]
    _ticket_log(child, "Система", "❓ Вопрос родителю #%s (человек не нужен): %s" % (pid, first[:500]))
    _ticket_log(parent, "Подзадача #" + str(child["id"]),
                "❓ Вопрос к родителю (ответь в поле answers): " + first[:500])
    wake_for_child_questions(st, parent)
    return parent


def answer_child_questions(st, parent, answers):
    """Родитель ответил на вопросы подзадач (поле answers в ответе модели).
    Возвращает список id подзадач, которым ответ доставлен."""
    delivered = []
    pend = parent.get("childQuestions") or []
    by_tid = {}

    def _put(cid, text, selected, items=None):
        text = str(text or "").strip()
        if isinstance(selected, str):
            selected = [selected]
        selected = [str(x) for x in (selected or []) if str(x).strip()]
        items = items if isinstance(items, list) else []
        if text or selected or items:
            by_tid[cid] = {"text": text, "selected": selected, "items": items}

    if isinstance(answers, dict):
        for k, v in answers.items():
            try:
                cid = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, dict):
                _put(cid, v.get("text") or v.get("answer"), v.get("selected"), v.get("items"))
            else:
                _put(cid, v, [])
    elif isinstance(answers, list):
        for a in answers:
            if not isinstance(a, dict):
                continue
            try:
                cid = int(a.get("ticket") or a.get("id"))
            except (TypeError, ValueError):
                continue
            _put(cid, a.get("text") or a.get("answer"), a.get("selected"), a.get("items"))
    remaining = []
    for entry in pend:
        cid = entry.get("ticket")
        got = by_tid.get(cid)
        child = _find(st, cid)
        if not child:
            continue
        if not got:
            remaining.append(entry)
            continue
        # выбранные id превращаем в подписи, чтобы ребёнок понял ответ
        labels = []
        items = entry.get("items") or []
        for sel in got["selected"]:
            lab = None
            for it in items:
                for o in it.get("options") or []:
                    if isinstance(o, dict) and str(o.get("id")) == sel:
                        lab = o.get("label") or sel
                        break
                if lab:
                    break
            labels.append(lab or sel)
        text = got["text"] or ", ".join(labels)
        if labels and got["text"]:
            text = ", ".join(labels) + " — " + got["text"]
        ans_items = got.get("items") or []
        if ans_items:
            lines = []
            for idx, ai in enumerate(ans_items):
                src = items[idx] if idx < len(items) else {}
                sel = ai.get("selected") or []
                lab = []
                for sid in sel:
                    for o in src.get("options") or []:
                        if isinstance(o, dict) and str(o.get("id")) == str(sid):
                            lab.append(o.get("label") or str(sid))
                            break
                    else:
                        lab.append(str(sid))
                t = (ai.get("text") or "").strip()
                if lab or t:
                    head = src.get("text") or ("Пункт %d" % (idx + 1))
                    lines.append(head + (": " + ", ".join(lab) if lab else "") + ((" — " + t) if t else ""))
            if lines:
                text = "; ".join(lines)
        child["parentAnswer"] = {"text": text, "from": parent["id"], "at": now(),
                                 "question": entry.get("text") or "",
                                 "selected": got["selected"], "items": ans_items}
        child.pop("parentQuestion", None)
        child["waitReason"] = None
        child["errorText"] = None
        requeue_ticket(st, child)
        _ticket_log(child, "Родитель #" + str(parent["id"]),
                    "✅ Ответ на вопрос: " + text[:500])
        delivered.append(cid)
    parent["childQuestions"] = remaining
    return delivered


def reconcile_waiting(st):
    """Сторож эпиков: приводит статус в соответствие с подзадачами.
    - wait/children без незавершённых существующих подзадач → очередь;
    - queue с открытыми подзадачами → wait/children (кроме тех, кто отвечает на вопросы подзадач).
    """
    n = 0
    for t in st.get("tickets") or []:
        if t.get("status") == "wait" and t.get("waitReason") == "children":
            live = [c for c in (_find(st, cid) for cid in t.get("childIds") or [])
                    if c and c.get("status") != "done"]
            if live:
                if t.get("childQuestions"):
                    wake_for_child_questions(st, t)
                    n += 1
                continue
            t["status"] = "queue"
            t["by"] = None
            t["startedAt"] = None
            t["waitReason"] = None
            t["errorText"] = None
            _ticket_log(t, "Система",
                        "✅ Незавершённых подзадач не осталось — эпик вернулся в очередь.")
            n += 1
        elif t.get("status") == "queue" and open_children(st, t) and not (t.get("childQuestions") or []):
            t["status"] = "wait"
            t["waitReason"] = "children"
            t["by"] = None
            t["startedAt"] = None
            n += 1
    return n
