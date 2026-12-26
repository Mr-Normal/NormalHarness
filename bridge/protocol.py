"""ЦЕХ — протокол ответа модели: JSON-статус, проверки, разбор ответа."""
import json
import re

PROTOCOL_PROMPT = (
    "\n\nФОРМАТ ОТВЕТА — строго один JSON-объект, без markdown и текста вокруг:\n"
    '{"status":"done|review|question|error","message":"...",'
    '"checks":[{"name":"...","ok":true,"details":"..."}],'
    '"question":{"text":"...","options":["..."],"multi":false,'
    '"items":[{"text":"...","options":["..."],"multi":true}]},'
    '"children":[{"role":"id или имя роли","title":"...","sub":"...","done":"..."}],'
    '"rework":[{"ticket":123,"reason":"..."}],'
    '"answers":[{"ticket":123,"text":"...","selected":["..."]}]}\n'
    "status:\n"
    " - done — задача выполнена и автоматические проверки пройдены; перечисли проверки в checks (name, ok, details).\n"
    " - review — задача выполнена, но автоматических проверок нет; постановщик проверит и утвердит сам.\n"
    " - question — нужен ответ постановщика, без него дальше нельзя; заполни question (text, options).\n"
    " - error — выполнить невозможно; в message конкретная причина (например, тулз сломан).\n"
    "message — короткий итог для постановщика по-русски: что сделано или что пошло не так.\n"
    "question — можно задать один вопрос (text + options) или сразу несколько подвопросов "
    "в items: [{\"text\":\"...\",\"options\":[\"...\"],\"multi\":false}, ...]. "
    "multi=false — выбрать можно только один вариант, multi=true — несколько. "
    "Каждый подвопрос может иметь свои options и своё multi. Без options — свободный текстовый ответ. "
    "Корневой тикет спрашивает человека, подзадача — своего родителя по цепочке.\n"
    "children — если задачу нужно разбить на подзадачи (себе или подчинённым ролям), "
    "перечисли их здесь и верни status \"done\" (или \"review\"): родительский тикет подождёт, "
    "получит результаты подзадач и вернётся в очередь. Поля: role (id/имя роли), title, sub, done.\n"
    "ВАЖНО: разбиение на подзадачи — это НЕ ошибка. Не ставь error, если создал children; "
    "error только когда выполнить задачу невозможно.\n"
    "rework — вернуть свои уже выполненные подзадачи на доработку (ticket — их id, reason).\n"
    "answers — ответы на вопросы твоих подзадач (они перечислены в контексте): "
    "ticket — id подзадачи, text — ответ (можно добавить selected — выбранные варианты). "
    "Если не знаешь ответа и нужно уточнение — верни status \"question\" с question.text: "
    "вопрос уйдёт твоему постановщику по цепочке (у корневого тикета — человеку).\n"
    "Не ставь done, если критерий готовности тикета не достигнут или проверки не прошли — "
    "используй error или review. Любой результат закрывает только постановщик."
)

STATUS_ALIASES = {
    "done": "done", "success": "done", "completed": "done", "ok": "done",
    "review": "review", "needs_review": "review", "approval": "review",
    "wait": "review", "waiting": "review", "pending": "review",
    "delegated": "review", "subtasks": "review", "in_progress": "review",
    "question": "question", "need_info": "question", "clarify": "question",
    "error": "error", "failed": "error", "failure": "error", "blocked": "error",
    "impossible": "error",
}


def extract_json(text):
    """Достаёт первый JSON-объект из ответа модели (в т.ч. из ```json блока)."""
    s = (text or "").strip()
    if not s:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", s, re.S)
    if m:
        try:
            obj = json.loads(m.group(1))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    dec = json.JSONDecoder()
    for i, ch in enumerate(s):
        if ch != "{":
            continue
        try:
            obj, _end = dec.raw_decode(s[i:])
        except Exception:
            continue
        if isinstance(obj, dict):
            return obj
    try:
        obj = json.loads(s)
        return obj if isinstance(obj, dict) else None
    except Exception:
        return None


def _as_checks(v):
    out = []
    if isinstance(v, list):
        for c in v:
            if isinstance(c, dict):
                out.append({"name": str(c.get("name") or "проверка")[:200],
                            "ok": bool(c.get("ok")), "details": str(c.get("details") or "")[:1500]})
            elif isinstance(c, str):
                out.append({"name": c[:200], "ok": True, "details": ""})
    return out[:30]


def q_items(q):
    """Нормализованные подвопросы вопроса: [{text, options:[{id,label}], multi}]."""
    raw = q.get("items")
    if isinstance(raw, list) and raw:
        out = []
        for it in raw:
            if not isinstance(it, dict):
                continue
            out.append({"text": str(it.get("text") or ""),
                        "options": _norm_opt_list(it.get("options") or []),
                        "multi": bool(it.get("multi") or it.get("multiple"))})
        if out:
            return out
    return [{"text": str(q.get("text") or ""), "options": _norm_opt_list(q.get("options") or []),
             "multi": bool(q.get("multi") or q.get("multiple"))}]


def q_opt_label(q, oid, idx=None):
    """Подпись варианта; idx — номер пункта (у разных пунктов свои id)."""
    items = q_items(q)
    if idx is not None and 0 <= idx < len(items):
        for o in items[idx].get("options") or []:
            if str(o.get("id")) == str(oid):
                return o.get("label") or oid
        return oid
    for it in items:
        for o in it.get("options") or []:
            if str(o.get("id")) == str(oid):
                return o.get("label") or oid
    return oid


def answer_summary(q):
    """Человекочитаемый ответ на вопрос (с учётом нескольких подвопросов и multi)."""
    ans = q.get("answer") or {}
    items = q_items(q)
    lines = []
    ans_items = ans.get("items")
    if isinstance(ans_items, list) and ans_items:
        for idx, it in enumerate(items):
            ai = ans_items[idx] if idx < len(ans_items) and isinstance(ans_items[idx], dict) else {}
            sel = ai.get("selected") or []
            if isinstance(sel, str):
                sel = [sel]
            lbls = [str(q_opt_label(q, s, idx)) for s in sel]
            txt = str(ai.get("text") or "").strip()
            if not (lbls or txt):
                continue
            head = it.get("text") or ("Вопрос" if len(items) == 1 else "Пункт %d" % (idx + 1))
            lines.append("Вопрос: " + head)
            if lbls:
                lines.append("Выбрано: " + ", ".join(lbls))
            if txt:
                lines.append("Ответ: " + txt)
    else:
        opt = ans.get("option")
        if opt:
            if opt == "approve":
                lbl = "Утвердить"
            elif opt == "rework":
                lbl = "На доработку"
            else:
                lbl = q_opt_label(q, opt)
            lines.append("Выбрано: " + str(lbl))
        if ans.get("selected"):
            lines.append("Выбрано: " + ", ".join(str(q_opt_label(q, s)) for s in ans["selected"]))
        if ans.get("text"):
            lines.append("Ответ: " + str(ans["text"]))
    return "\n".join(lines)


def _as_answer_items(v):
    """Нормализует items в ответе: [{selected:[...], text:"..."}]."""
    out = []
    if isinstance(v, list):
        for x in v:
            if not isinstance(x, dict):
                continue
            sel = x.get("selected") or x.get("options") or x.get("values") or []
            if isinstance(sel, str):
                sel = [sel]
            out.append({"selected": [str(s) for s in sel if str(s).strip()],
                        "text": str(x.get("text") or "").strip()})
    return out


def content_answers(parsed):
    """Ответы родителя на вопросы подзадач (поле answers) в едином виде."""
    out = []
    if not isinstance(parsed, dict):
        return out
    raw = parsed.get("answers")
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                tid = int(k)
            except (TypeError, ValueError):
                continue
            if isinstance(v, dict):
                text = str(v.get("text") or "").strip()
                selected = v.get("selected") or []
                items = _as_answer_items(v.get("items"))
            else:
                text = str(v or "").strip()
                selected, items = [], []
            if isinstance(selected, str):
                selected = [selected]
            if text or selected or items:
                out.append({"ticket": tid, "text": text, "selected": list(selected or []), "items": items})
    elif isinstance(raw, list):
        for a in raw:
            if not isinstance(a, dict):
                continue
            try:
                tid = int(a.get("ticket") or a.get("id"))
            except (TypeError, ValueError):
                continue
            text = str(a.get("text") or a.get("answer") or "").strip()
            selected = a.get("selected") or []
            if isinstance(selected, str):
                selected = [selected]
            items = _as_answer_items(a.get("items"))
            if text or selected or items:
                out.append({"ticket": tid, "text": text, "selected": list(selected or []), "items": items})
    return out


def _norm_opt_list(raw):
    opts = []
    for o in raw or []:
        if isinstance(o, dict):
            oid = str(o.get("id") or o.get("label") or "").strip()
            label = str(o.get("label") or o.get("id") or "").strip()
        else:
            oid = label = str(o).strip()
        if not label:
            continue
        opts.append({"id": oid or ("opt%d" % len(opts)), "label": label})
    return opts[:20]


def _norm_question_items(parsed_q):
    """Единый список подвопросов: [{text, options:[{id,label}], multi}]."""
    raw = []
    if isinstance(parsed_q, dict):
        raw = parsed_q.get("items") or parsed_q.get("questions") or []
    if not isinstance(raw, list) or not raw:
        raw = [parsed_q if isinstance(parsed_q, dict) else {}]
    items = []
    for it in raw[:12]:
        if not isinstance(it, dict):
            continue
        items.append({
            "text": str(it.get("text") or "").strip(),
            "options": _norm_opt_list(it.get("options")),
            "multi": bool(it.get("multi") or it.get("multiple")),
        })
    if not items:
        items = [{"text": "", "options": [], "multi": False}]
    return items


def parse_answer(content):
    """Возвращает (pstatus, pmsg, checks, pquestion, parsed) по ответу модели."""
    parsed = extract_json(content)
    if parsed is None:
        return ("error", "Модель вернула ответ не по протоколу (нет JSON-объекта).", [], None, None)
    raw = str(parsed.get("status") or "").strip().lower()
    pstatus = STATUS_ALIASES.get(raw, "error")
    pmsg = str(parsed.get("message") or "").strip()
    checks = _as_checks(parsed.get("checks"))
    pquestion = None
    q = parsed.get("question")
    if isinstance(q, dict):
        items = _norm_question_items(q)
        first = items[0]
        pquestion = {"text": str(q.get("text") or "").strip() or first.get("text") or "",
                     "options": [o["label"] for o in first.get("options") or []],
                     "multi": bool(first.get("multi")),
                     "items": items}
    if pstatus == "question" and not pquestion:
        pquestion = {"text": pmsg or "Нужно уточнение постановщика", "options": [],
                     "multi": False, "items": [{"text": "", "options": [], "multi": False}]}
    if pstatus == "question" and pquestion and not pquestion["text"]:
        pquestion["text"] = pmsg or "Нужно уточнение постановщика"
    if not pmsg:
        pmsg = {"done": "Задача выполнена, проверки пройдены.",
                "review": "Задача выполнена, автоматических проверок нет.",
                "question": "Нужно уточнение постановщика.",
                "error": "Модель сообщила об ошибке без пояснения."}.get(pstatus, "Нет сообщения.")
    return pstatus, pmsg, checks, pquestion, parsed
