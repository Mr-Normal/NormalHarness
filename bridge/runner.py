"""ЦЕХ — прогон тикета моделью: поток, тулзы, протокол ответа."""
import json
import re
import threading
import time
import urllib.error
import urllib.request

from .config import (
    FLUSH_EVERY, MAX_TOOL_STEPS, RUN_MODEL, RUN_BASE, THINK_KEEP, TOOL_OUT_KEEP,
    TRACE_KEEP, TRACE_OUT_KEEP, UA, now,
)
from .children import (
    add_child_question, answer_child_questions, child_roles, children_of, children_prompt,
    create_children, open_children as _open_kids, requeue_ticket, rework_children, settle_parent,
)
from .mcp import CACHE, READY, SPECS, gc_sessions, mcp_call, role_tools
from .protocol import (
    PROTOCOL_PROMPT, STATUS_ALIASES, _as_checks, answer_summary, content_answers,
    extract_json, parse_answer, q_items,
)
from .store import (
    _find, _mutate, attachment_prompt, close_pending_questions, get_state, new_question,
)
from .tickets import mark_run
from .trace import flush_live as _flush, trace_step as _trace
from .workers import request_params as _params, runner_worker
from . import runs


def _rework_comment(st, tid):
    """Последний комментарий постановщика при возврате тикета на доработку."""
    best = ""
    for q in st.get("questions") or []:
        if str(q.get("ticket")) != str(tid) or q.get("kind") != "approval":
            continue
        ans = q.get("answer") or {}
        if ans.get("option") == "rework":
            best = (ans.get("text") or "").strip()
    return best


def _digest(t, pmsg):
    """Короткая выжимка прогона: итог, вызовы тулзов, созданные файлы."""
    calls, files = [], []
    for s in t.get("trace") or []:
        if s.get("kind") == "call":
            calls.append(s.get("tool") or "")
        elif s.get("kind") == "result":
            txt = (s.get("output") or "") + " " + (s.get("text") or "")
            for m in re.finditer(r'[A-Za-z]:[\\/][^\s"\'<>|]+\.(?:html?|md|txt|json|csv|png|js|py)', txt):
                if m.group(0) not in files:
                    files.append(m.group(0))
    return {"answer": (pmsg or "")[:4000], "files": files[:20],
            "calls": [c for c in calls if c][-30:]}


def _last_answer(st, tid):
    """Последний ответ постановщика на вопрос модели по тикету: (вопрос, ответ)."""
    for q in reversed(st.get("questions") or []):
        if str(q.get("ticket")) != str(tid) or q.get("kind") != "question":
            continue
        ans = q.get("answer")
        if not ans:
            continue
        qtext = "\n".join(it.get("text") or "" for it in q_items(q)
                          if it.get("text") and len(q_items(q)) > 1) or (q.get("text") or "")
        return (qtext, answer_summary(q))
    return ("", "")


def _continue_prompt(t, fb, digest, qa=None):
    """Текст продолжения: правка постановщика или ответ на вопрос + что сделано."""
    if fb:
        head = ["Постановщик вернул тикет #%s на доработку." % t.get("id"),
                "Комментарий постановщика: " + fb]
    else:
        head = ["Продолжение работы по тикету #%s: постановщик ответил на вопрос модели." % t.get("id")]
        if qa and (qa[0] or qa[1]):
            head.append("Вопрос: " + qa[0][:600])
            head.append("Ответ человека: " + qa[1][:600])
    parts = head + [
        "Продолжай с того места, где остановился: НЕ начинай задачу заново, не повторяй уже "
        "сделанные вызовы тулзов. Учти ответ/правку выше, доделай остаток и верни обычный JSON-ответ.",
    ]
    d = digest or {}
    if d.get("answer"):
        parts.append("Итог предыдущего прогона: " + str(d["answer"])[:1500])
    if d.get("files"):
        parts.append("Файлы, созданные или изменённые ранее (абсолютные пути):\n"
                     + "\n".join(d["files"][:20]))
    if d.get("calls"):
        parts.append("Тулзы, вызванные ранее: " + ", ".join(d["calls"][:30]))
    return "\n".join(parts)


def execute_run(tid, ev=None):
    """Обёртка треда прогона: любая непойманная ошибка возвращает тикет в очередь."""
    own = ev is None
    if own:
        ev = runs.begin(tid)
    try:
        return _execute_run(tid, ev)
    except Exception as e:
        err = "Прогон упал: " + type(e).__name__ + ": " + str(e)[:200]

        def fn(st):
            t = _find(st, tid)
            if not t or t["status"] != "work":
                return
            t["status"] = "review"
            t["by"] = None
            t["startedAt"] = None
            t["draft"] = ""
            t["errorText"] = err
            t.setdefault("log", []).append({"t": now(), "who": "Система", "text": "✗ " + err})
            t.setdefault("trace", []).append({"t": now(), "kind": "limit", "text": err})
            new_question(st, t, "approval",
                          "Тикет #%s упал и ждёт вашего решения: «%s»" % (t["id"], t.get("title") or ""),
                          [{"id": "rework", "label": "↺ Вернуть в очередь"},
                           {"id": "approve", "label": "Закрыть тикет"}],
                          by=t.get("by"), extra={"summary": err, "modelStatus": "error", "errorText": err})
        try:
            _mutate(fn)
        except Exception:
            pass
        return {"ok": False, "error": err}
    finally:
        if own:
            runs.end(tid, ev)


def _execute_run(tid, ev):
    """Поточно звонит модели: размышления и шаги тулзов пишутся в state.json по мере появления."""
    st = get_state()
    t = _find(st, tid)
    if not t:
        return {"ok": False, "error": "Тикет исчез"}
    if ev.is_set():
        return {"ok": False, "error": "прервано человеком"}
    if t.get("status") != "work":
        return {"ok": False, "error": "тикет уже не в работе"}
    w = runner_worker(st, t)
    if not w:
        return {"ok": False, "error": "Нет доступного воркера: все остановлены или без ключа/url"}
    model = (w or {}).get("model") or RUN_MODEL
    role = next((r for r in st["roles"] if r["id"] == t["role"]), None)
    P = _params(w)
    # после старта бэкенда список MCP-тулзов собирается в фоне: без него
    # прогон уйдёт без инструментов и модель не сможет ничего проверить
    if not CACHE.get("ready"):
        READY.wait(timeout=60)
    tools_def, name2srv = role_tools(role)
    tool_limit = MAX_TOOL_STEPS
    raw_limit = (role or {}).get("maxTools")
    if raw_limit is not None and raw_limit != "":
        try:
            tool_limit = max(0, min(999, int(raw_limit)))
        except (TypeError, ValueError):
            tool_limit = MAX_TOOL_STEPS
    system = (
        "Роль: " + (role["name"] if role else t["role"]) + ". "
        + (role["instr"] if role else "") + PROTOCOL_PROMPT
    )
    if tools_def:
        system += ("\nДоступные тулзы MCP указаны в tools. Вызывай их, когда нужно что-то "
                   "проверить или сделать, и опирайся на их результат в итоговом ответе. "
                   "Лимит вызовов тулзов за этот прогон: " + str(tool_limit) + ".")
    user = (
        f"Тикет #{t['id']} «{t['title']}»\n"
        f"Приоритет: {t['p']}  Доска: {role['name'] if role else '?'}\n"
        f"Контекст: {t.get('sub') or 'нет'}\nЗачем: {t.get('why') or 'нет'}\n"
        f"Критерий готовности: {t.get('done') or 'нет'}\nТекущий статус: {t['status']}"
        + attachment_prompt(t)
        + children_prompt(st, t)
    )
    kids_roles = child_roles(st, t)
    sub_roles = [x for x in kids_roles if x and x["id"] != t.get("role")]
    if sub_roles:
        user += ("\n\nТы можешь разбить работу на подзадачи и отдать их этим ролям: "
                 + ", ".join("%s (id: %s)" % (r["name"], r["id"]) for r in sub_roles)
                 + " (или оставить себе). Созданные подзадачи вернутся сюда результатом; эпик нельзя закрыть, "
                   "пока они не готовы. Верни их в JSON-поле children, а неудачные — в rework.")
    elif _open_kids(st, t):
        user += "\n\nУ этого эпика есть незавершённые подзадачи — дождись их результата."
    # ответы человека из «Потока» по этому тикету — тоже контекст
    qs = [q for q in (st.get("questions") or []) if str(q.get("ticket")) == str(tid) and q.get("answer")]
    if qs:
        user += "\n\nОтветы человека по этому тикету:"
        for q in qs:
            user += "\n- " + answer_summary(q)[:1500].replace("\n", "\n  ")
            ans = q.get("answer") or {}
            for a in ans.get("attachments") or []:
                user += "\n  Файл: " + str(a.get("name") or "")
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    # доработка / «Продолжить»: поднимаем прошлый диалог прогона и добавляем
    # правку постановщика, чтобы модель не начинала задачу заново
    feedback = _rework_comment(st, tid)
    qa = _last_answer(st, tid)
    digest = t.get("runDigest") or (_digest(t, t.get("result") or "") if (feedback or qa[1]) else None)
    hist = [m for m in runs.history(tid) if m.get("role") != "system"]
    if hist:
        messages = [{"role": "system", "content": system}] + hist
        cont = _continue_prompt(t, feedback, digest, qa)
        cp = children_prompt(st, t)
        if cp:
            cont += cp
        messages.append({"role": "user", "content": cont})
    elif digest:
        # истории нет (например, перезапуск бэкенда), но выжимка осталась —
        # подмешиваем её, чтобы модель не начинала заново
        messages[1]["content"] = user + "\n\n" + _continue_prompt(t, feedback, digest, qa)
    # ответ родителя на вопрос модели — тоже контекст продолжения
    pa = t.get("parentAnswer") or {}
    if pa.get("text"):
        tail = ("\n\nОтвет постановщика (родитель #%s) на твой вопрос:\nВопрос: %s\nОтвет: %s"
                % (pa.get("from"), str(pa.get("question") or "")[:600], str(pa.get("text") or "")[:1200]))
        if len(messages) > 1:
            messages[-1]["content"] = (messages[-1].get("content") or "") + tail
        else:
            messages[1]["content"] = user + tail
    body_last = {}

    def stream_once(max_tokens_override=None, think_prefix="", use_tools=True, extra=None):
        """Один потоковый круг. Возвращает (finish, usage, content, thinking, tool_calls)."""
        body = {"model": model,
                "messages": messages + (extra or []),
                "stream": True}
        if tools_def and use_tools:
            body["tools"] = tools_def
            body["tool_choice"] = "auto"
        if P["mode"] != "api":
            pairs = [
                ("temperature", P["temperature"]),
                ("top_p", P["topP"]),
                ("presence_penalty", P["presencePenalty"]),
                ("frequency_penalty", P["frequencyPenalty"]),
                ("max_tokens", max_tokens_override if max_tokens_override is not None else P["maxTokens"]),
                ("context_length", P["contextLength"]),
                ("reasoning_effort", P["reasoningEffort"]),
            ]
            for k, v in pairs:
                if v is not None:
                    body[k] = v
        elif max_tokens_override is not None:
            body["max_tokens"] = max_tokens_override
        body_last.clear()
        body_last.update(body)
        rq = urllib.request.Request(w["url"].rstrip("/") + "/chat/completions",
                                    data=json.dumps(body).encode("utf-8"),
                                    headers={"Content-Type": "application/json",
                                             "Accept": "text/event-stream",
                                             "Authorization": "Bearer " + w["key"], "User-Agent": UA})
        think, text, usage, finish = [], [], {}, None
        tc = {}                      # индекс -> {id, name, arguments}
        last_flush = [0.0]
        req_t0 = time.time()
        first_tok = [None]

        def flush(force=False):
            if time.time() - last_flush[0] < (0 if force else FLUSH_EVERY):
                return
            last_flush[0] = time.time()
            _flush(tid, think_prefix + "".join(think), "".join(text),
                   (body_last.get("usage") or {}).get("prompt_tokens"))

        with urllib.request.urlopen(rq, timeout=P["timeoutSec"]) as r:
            for raw in r:
                if ev.is_set():
                    aborted[0] = True
                    break
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    d = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                if d.get("usage"):
                    usage = d["usage"]
                    body_last["usage"] = usage
                for ch in d.get("choices") or []:
                    if ch.get("finish_reason"):
                        finish = ch["finish_reason"]
                    dl = ch.get("delta") or {}
                    if first_tok[0] is None and (dl.get("content") or dl.get("reasoning_content")
                                                 or dl.get("reasoning") or dl.get("tool_calls")):
                        first_tok[0] = time.time()
                    if dl.get("content"):
                        text.append(dl["content"])
                    for rk in ("reasoning_content", "reasoning"):
                        if dl.get(rk):
                            think.append(dl[rk])
                    for c in dl.get("tool_calls") or []:
                        slot = tc.setdefault(c.get("index", 0), {"id": "", "name": "", "arguments": ""})
                        if c.get("id"):
                            slot["id"] = c["id"]
                        fn = c.get("function") or {}
                        if fn.get("name"):
                            slot["name"] += fn["name"]
                        if fn.get("arguments"):
                            slot["arguments"] += fn["arguments"]
                flush()
        flush(True)
        req_end = time.time()
        meta = {"genSec": max(0.0, req_end - (first_tok[0] or req_t0)),
                "reqSec": req_end - req_t0,
                "firstSec": (first_tok[0] - req_t0) if first_tok[0] else None}
        calls = [tc[k] for k in sorted(tc)]
        return finish, usage, "".join(text).strip(), "".join(think), calls, meta

    content, err, usage = None, None, {}
    calls_total = 0
    think_prev = []              # размышления завершённых кругов (до вызова тулзов)
    limit_hit = False            # упёрлись в лимит тулзов: просим итог по собранному
    aborted = [False]            # человек нажал «Прервать»
    t0 = time.time()
    # статистика скорости генерации: сумма выходных токенов и времени собственно
    # генерации (от первого дельта-чанка до конца ответа, без префилла/TTFT)
    gen_out, gen_sec, gen_calls = 0, 0.0, 0

    def account_gen(u, meta):
        nonlocal gen_out, gen_sec, gen_calls
        try:
            ct = int((u or {}).get("completion_tokens") or 0)
        except (TypeError, ValueError):
            ct = 0
        try:
            secs = float((meta or {}).get("genSec") or 0.0)
        except (TypeError, ValueError):
            secs = 0.0
        if ct > 0 and secs > 0:
            gen_out += ct
            gen_sec += secs
            gen_calls += 1
    if tools_def:
        _trace(tid, "tools", f"Роль разрешает {len(tools_def)} тулз(ов): " +
               ", ".join(sorted(name2srv))[:300])
    else:
        _trace(tid, "tools", "Роль не разрешает ни одного тулза — модель отвечает без вызовов")
    attempt = 0
    while attempt < 2:
        try:
            if ev.is_set():
                aborted[0] = True
                break
            prefix = "".join(think_prev)
            if attempt == 0:
                finish, usage_r, ctext, think, calls, meta = stream_once(None, prefix)
            else:
                # повтор после пустого/обрезанного ответа: в режиме «api» параметры
                # не передаём (API сам применит свой лимит), в custom — поднимаем
                # лимит до 8000, только если текущий меньше
                bump = None
                if P["mode"] != "api":
                    cur = P["maxTokens"]
                    bump = 8000 if (cur is None or cur < 8000) else None
                finish, usage_r, ctext, think, calls, meta = stream_once(bump, prefix)
            if aborted[0]:
                break
            usage = usage_r or usage
            account_gen(usage_r, meta)
            if think:
                th = "".join(think)
                rt = (usage.get("completion_tokens_details") or {}).get("reasoning_tokens")
                tok = rt if rt is not None else usage.get("completion_tokens")
                label = f"{len(th)} симв." + (f" · {tok} ток." if tok is not None else "")
                _trace(tid, "think",
                       f"Размышление: {label}" + (" (обрезано на лимите)" if finish == "length" else ""),
                       {"chars": len(th), "tokens": tok,
                        "truncated": len(th) > TRACE_OUT_KEEP,
                        "output": th[:TRACE_OUT_KEEP]})
            if calls:
                if calls_total + len(calls) > tool_limit:
                    limit_hit = True
                    _trace(tid, "limit", f"достигнут лимит {tool_limit} вызовов тулзов за прогон")
                    content = ctext or None
                    break
                messages.append({"role": "assistant",
                                 "content": ctext or None,
                                 "tool_calls": [{"id": c["id"], "type": "function",
                                                 "function": {"name": c["name"], "arguments": c["arguments"]}}
                                                for c in calls]})
                think_prev.append(think)
                for c in calls:
                    if ev.is_set():
                        aborted[0] = True
                        break
                    calls_total += 1
                    _trace(tid, "call", f"▶ {c['name']} · {(c['arguments'] or '')[:180]}",
                           {"tool": c["name"], "args": (c["arguments"] or "")[:TRACE_OUT_KEEP],
                            "argsLen": len(c["arguments"] or ""),
                            "argsTruncated": len(c["arguments"] or "") > TRACE_OUT_KEEP})
                    pair = name2srv.get(c["name"])
                    if not pair:
                        out = {"ok": False, "error": "тулз не из разрешённых ролью"}
                        sec_t = 0.0
                    else:
                        sid, tn = pair
                        cmd = (SPECS.get(sid) or {}).get("query")
                        try:
                            args = json.loads(c["arguments"] or "{}")
                        except json.JSONDecodeError:
                            args = {}
                        t1 = time.time()
                        out = mcp_call(cmd, tn, args, timeout=min(120.0, float(P["timeoutSec"])))
                        sec_t = round(time.time() - t1, 1)
                    snippet = (out.get("text") or out.get("error") or "")[:220]
                    out_text = out.get("text") or ("ОШИБКА: " + (out.get("error") or "нет ответа"))
                    _trace(tid, "result", f"{'✓' if out.get('ok') else '✗'} {c['name']} за {sec_t}s: {snippet}",
                           {"tool": c["name"], "ok": bool(out.get("ok")), "sec": sec_t,
                            "output": out_text[:TRACE_OUT_KEEP],
                            "fullLen": out.get("fullLen", len(out_text)),
                            "truncated": bool(out.get("truncated")),
                            "error": out.get("error")})
                    messages.append({"role": "tool", "tool_call_id": c["id"],
                                     "content": (out.get("text") or "ОШИБКА: " + (out.get("error") or ""))[:TOOL_OUT_KEEP]})
                continue
            content = ctext
            if aborted[0]:
                break
            if not content:
                err = "Модель вернула пустой ответ" if attempt else err
                if attempt == 0:
                    attempt += 1      # всё ушло в размышления — один повтор с лимитом
                    continue
            elif finish == "length" and attempt == 0:
                attempt += 1          # ответ обрезан — один повтор с большим лимитом
                continue
            else:
                err = None if content else "Модель вернула пустой ответ"
            break
        except urllib.error.HTTPError as e:
            err = f"HTTP {e.code}: " + e.read().decode("utf-8", "replace")[:160]
            break
        except Exception as e:
            err = type(e).__name__ + ": " + str(e)[:160]
            break
    # лимит тулзов: не обрываем прогон ошибкой, а просим итог по уже собранному
    if limit_hit and err is None and not aborted[0]:
        _trace(tid, "limit", "Прошу модель подвести итог по собранному, без новых вызовов")
        try:
            _fin, usage_r, ctext, _think, _calls, _meta = stream_once(
                3000, "".join(think_prev), use_tools=False,
                extra=[{"role": "user", "content":
                        f"Лимит вызовов тулзов ({tool_limit}) исчерпан, новые вызовы невозможны. "
                        "Верни итоговый JSON по тому, что уже удалось выяснить. Если данных не хватает — "
                        "status \"review\" и честно перечисли в checks, что осталось непроверенным."}])
            usage = usage_r or usage
            account_gen(usage_r, _meta)
            if ctext:
                content = ctext
        except Exception as e:
            _trace(tid, "limit", "Не удалось получить итог: " + type(e).__name__)
        if not content:
            err = f"Стоп: лимит {tool_limit} вызовов тулзов за прогон"
    # если модель ответила не по протоколу — один раз просим только JSON
    if err is None and content and not aborted[0] and extract_json(content) is None:
        _trace(tid, "limit", "Ответ не по протоколу — прошу модель вернуть JSON")
        try:
            rem = ("Твой ответ не является JSON-объектом требуемого формата. "
                   "Верни ТОЛЬКО JSON без markdown и без текста вокруг: "
                   '{"status":"done|review|question|error","message":"...",'
                   '"checks":[{"name":"...","ok":true,"details":"..."}],'
                   '"question":{"text":"...","options":["..."]},'
                   '"children":[{"role":"id роли","title":"...","sub":"...","done":"..."}],'
                   '"rework":[{"ticket":123,"reason":"..."}]}')
            _fin, usage_r, ctext, _think, _calls, _meta = stream_once(
                2000, "".join(think_prev), use_tools=False,
                extra=[{"role": "assistant", "content": content},
                       {"role": "user", "content": rem}])
            usage = usage_r or usage
            account_gen(usage_r, _meta)
            if ctext:
                content = ctext
        except Exception as e:
            _trace(tid, "limit", "Не удалось получить JSON: " + type(e).__name__)
    sec = round(time.time() - t0, 1)
    # сохраняем диалог прогона (в т.ч. при прерывании) для доработки/продолжения
    runs.keep(tid, messages)

    parsed = extract_json(content) if (err is None and content) else None
    pstatus, pmsg, checks, pquestion = None, "", [], None
    if err is None and content:
        pstatus, pmsg, checks, pquestion, parsed = parse_answer(content)
    _trace(tid, "protocol", "Статус модели: %s — %s" % (pstatus or "error", (pmsg or err or "")[:240]))

    role_name = (role or {}).get("name") or str(t.get("role") or "Модель")
    worker_name = (w or {}).get("name") or model
    by_label = role_name + " · " + worker_name

    def _log_run(t, step):
        t.setdefault("log", []).append({"t": now(), "who": by_label, "text": step})

    def _apply_gen_totals(t):
        """Добавляет к статистике тикета выходные токены/секунды этого прогона."""
        if gen_calls <= 0:
            return
        try:
            prev_out = int(t.get("genTokens") or 0)
        except (TypeError, ValueError):
            prev_out = 0
        try:
            prev_sec = float(t.get("genSec") or 0.0)
        except (TypeError, ValueError):
            prev_sec = 0.0
        tot_out = prev_out + gen_out
        tot_sec = prev_sec + gen_sec
        t["genTokens"] = tot_out
        t["genSec"] = round(tot_sec, 3)
        t["genCalls"] = int(t.get("genCalls") or 0) + gen_calls
        t["genSpeed"] = round(tot_out / tot_sec, 2) if tot_sec > 0.01 else t.get("genSpeed")

    def finish_state(st):
        nonlocal pstatus
        t = _find(st, tid)
        if not t:
            return None
        # человека прервали прогон: тикет ждёт, его можно продолжить или закрыть
        if aborted[0] or ev.is_set():
            if t.get("status") == "work":
                t["status"] = "wait"
                t["waitReason"] = "paused"
                t["by"] = None
                t["startedAt"] = None
                t["draft"] = ""
                t["runDigest"] = _digest(t, (t.get("result") or ""))
                t["result"] = (t.get("result") or "") + (
                    "\n\n⏸ Прогон прерван человеком." if t.get("result") else "⏸ Прогон прерван человеком.")
                t.setdefault("log", []).append(
                    {"t": now(), "who": "Человек", "text": "⏸ Прервал прогон. Тикет ждёт: «Продолжить» или аварийное закрытие."})
                t.setdefault("trace", []).append({"t": now(), "kind": "limit", "text": "⏸ Прогон прерван человеком"})
                _apply_gen_totals(t)
            return t
        if t.get("status") != "work":
            # пока прогон шёл, тикет закрыли или вернули в очередь — не перетираем решение
            return t
        # подзадачи и возвраты на доработку, запрошенные моделью в этом ответе
        created = create_children(st, t, (parsed or {}).get("children") or [], by=by_label,
                                  actor_role=role_name, actor_worker=worker_name)
        reworked = rework_children(st, t, (parsed or {}).get("rework") or [], by=by_label)
        # ответы родителя на вопросы подзадач (поле answers)
        answered = answer_child_questions(st, t, content_answers(parsed))
        if answered:
            for cid in answered:
                _log_run(t, "✅ Ответил подзадаче #%s (поле answers)" % cid)
        # если остались вопросы подзадач без ответа — проснёмся ещё раз после ответа
        if pstatus == "error" and t.get("childQuestions") and err is None:
            pass
        # разбиение на подзадачи — не ошибка, даже если модель поставила status "error"
        if created and pstatus == "error" and err is None:
            pstatus = "done"
            t.setdefault("trace", []).append(
                {"t": now(), "kind": "limit",
                 "text": "Подзадачи созданы — статус модели «error» считаю разбиением задачи, а не сбоем"})
        t["startedAt"] = None
        t["draft"] = ""
        t["finishedAt"] = now()
        t["sec"] = sec
        t["thinking"] = (t.get("thinking") or "")[-THINK_KEEP:]
        t["checks"] = checks
        t["runDigest"] = _digest(t, pmsg)
        t.pop("parentAnswer", None)     # ответ родителя уже учтён в этом прогоне
        # занятость контекстного окна по последнему ответу сервера
        t["ctx"] = {"used": int(usage.get("prompt_tokens") or 0),
                    "completion": int(usage.get("completion_tokens") or 0),
                    "cached": int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0),
                    "worker": (w or {}).get("id"), "model": model, "at": now()}
        _apply_gen_totals(t)
        sent = [k for k in ("context_length", "max_tokens", "temperature", "top_p",
                            "presence_penalty", "frequency_penalty", "reasoning_effort")
                if k in body_last]
        used = ("умолчания API" if not sent else "передано: " + ", ".join(sent))
        if usage:
            used += (f" · prompt={usage.get('prompt_tokens', '?')}"
                     f" completion={usage.get('completion_tokens', '?')}"
                     f" cached={(usage.get('prompt_tokens_details') or {}).get('cached_tokens', 0)}"
                     f" reasoning={(usage.get('completion_tokens_details') or {}).get('reasoning_tokens', 0)}")
        step = f"⏱ {sec}s ({used})"
        if calls_total:
            step += f" · вызвано тулзов: {calls_total}"
        if t.get("genSpeed") is not None:
            step += f" · скорость={t['genSpeed']} ток/с"
        is_child = t.get("parentId") is not None
        waiting_kids = bool(created or reworked) or bool(_open_kids(st, t))
        # остались вопросы подзадач без ответа — тикет должен проснуться снова
        pending_cq = bool(t.get("childQuestions"))
        if pstatus in ("done", "review") and pending_cq:
            if answered:
                # что-то ответил, но не всё — остаёмся в очереди
                t["status"] = "queue"
                t["waitReason"] = None
                t["by"] = None
                t["startedAt"] = None
                t["result"] = pmsg
                t["errorText"] = None
                _log_run(t, "⏳ Остались вопросы подзадач (%s) — вернусь в очередь" % (
                    ", ".join("#%s" % x.get("ticket") for x in t.get("childQuestions") or [])))
            else:
                # сам ответить не смог — эскалируем вопрос вверх по цепочке:
                # родителю (он спросит своего), а у корня — человеку
                qtext = "Вопросы моих подзадач, на которые я не могу ответить: " + "; ".join(
                    "#%s: %s" % (x.get("ticket"), (x.get("text") or "")[:300])
                    for x in (t.get("childQuestions") or []))
                if is_child:
                    gp = add_child_question(st, t, qtext, [])
                    if gp:
                        _log_run(t, "❓ Не могу ответить подзадачам — спросил родителя #%s" % gp["id"])
                    else:
                        new_question(st, t, "question", qtext, [], by=t.get("by"),
                                      extra={"ticketTitle": t.get("title"), "summary": pmsg})
                        t["status"] = "wait"
                        t["waitReason"] = "question"
                else:
                    new_question(st, t, "question", qtext, [], by=t.get("by"),
                                  extra={"ticketTitle": t.get("title"), "summary": pmsg})
                    t["status"] = "wait"
                    t["waitReason"] = "question"
                    _log_run(t, "❓ Вопрос постановщику (%s)\n%s" % (step, qtext[:500]))
        elif pstatus in ("done", "review") and waiting_kids:
            # эпик: пока подзадачи не готовы, он «В ожидании», а не на утверждении
            t["status"] = "wait"
            t["waitReason"] = "children"
            t["result"] = pmsg
            t["errorText"] = None
            close_pending_questions(st, tid)
            _log_run(t, "⏳ Ответ (%s): %s\nЖдёт подзадачи (готово %s из %s)" % (
                pstatus, step, len(children_of(st, t)) - len(_open_kids(st, t)), len(t.get("childIds") or [])))
        elif pstatus in ("done", "review") and is_child:
            # подзадача закрывается сама: её заказчик — родительский тикет, а не человек
            t["status"] = "done"
            t["result"] = pmsg
            t["errorText"] = None
            close_pending_questions(st, tid)
            _log_run(t, "✓ Подзадача выполнена (%s): %s\n%s" % (pstatus, step, pmsg[:500]))
            settle_parent(st, t)
        elif pstatus in ("done", "review"):
            t["status"] = "review"
            t["result"] = pmsg
            close_pending_questions(st, tid)
            summary = pmsg
            if checks:
                summary += "\n\nПроверки:\n" + "\n".join(
                    ("✓ " if c["ok"] else "✗ ") + c["name"] + ((" — " + c["details"]) if c["details"] else "")
                    for c in checks)
            elif pstatus == "review":
                summary += "\n\nАвтоматических проверок нет — проверьте результат вручную."
            new_question(st, t, "approval",
                          "Тикет #%s готов к утверждению: «%s»" % (t["id"], t.get("title") or ""),
                          [{"id": "approve", "label": "Утвердить"},
                           {"id": "rework", "label": "На доработку"}],
                          by=t.get("by"),
                          extra={"summary": summary, "ticketTitle": t.get("title"),
                                 "modelStatus": pstatus, "checks": checks})
            _log_run(t, "⏳ Ответ (%s): %s\n%s" % (pstatus, step, pmsg[:500]))
        elif pstatus == "question":
            t["status"] = "wait"
            t["waitReason"] = "question"
            t["result"] = pmsg
            close_pending_questions(st, tid)
            items = (pquestion or {}).get("items") or [{"text": (pquestion or {}).get("text") or pmsg,
                                                        "options": [], "multi": False}]
            qt = (pquestion or {}).get("text") or pmsg
            if len(items) > 1 and not qt.strip():
                qt = items[0].get("text") or pmsg
            first_opts = items[0].get("options") or []
            if is_child:
                # вопрос подзадачи уходит родителю (по цепочке до корня и человека)
                parent = add_child_question(st, t, qt, first_opts, items=items)
                if parent:
                    _log_run(t, "❓ Вопрос родителю #%s (%s)\n%s" % (parent["id"], step, qt[:500]))
                else:
                    # родителя нет — как раньше, к человеку
                    new_question(st, t, "question", qt, first_opts, by=t.get("by"),
                                  extra={"ticketTitle": t.get("title"), "summary": pmsg, "items": items})
                    _log_run(t, "❓ Вопрос постановщику (%s)\n%s" % (step, qt[:500]))
            else:
                new_question(st, t, "question", qt, first_opts, by=t.get("by"),
                              extra={"ticketTitle": t.get("title"), "summary": pmsg, "items": items})
                _log_run(t, "❓ Вопрос постановщику (%s)\n%s" % (step, qt[:500]))
        else:
            # ошибки не отдельная колонка: всё идёт в «В ожидании» к постановщику
            t["status"] = "wait" if waiting_kids else "review"
            t["waitReason"] = "children" if waiting_kids else None
            msg = pmsg or err or "Не удалось выполнить"
            if parsed is None and content and err is None:
                msg += "\n\nСырой ответ модели:\n" + content[:2000]
            if err and pmsg and err not in pmsg:
                msg = pmsg + "\n\n" + err
            t["result"] = msg
            t["errorText"] = msg
            close_pending_questions(st, tid)
            if is_child:
                _log_run(t, "✗ Подзадача завершилась ошибкой (%s): %s\n%s" % (pstatus or "сбой", step, msg[:500]))
                new_question(st, t, "approval",
                              "Подзадача #%s завершилась с ошибкой и ждёт вашего решения: «%s»" % (t["id"], t.get("title") or ""),
                              [{"id": "rework", "label": "↺ Вернуть в очередь"},
                               {"id": "approve", "label": "Закрыть подзадачу"}],
                              by=t.get("by"),
                              extra={"summary": "ОШИБКА ПРОГОНА\n" + msg,
                                     "ticketTitle": t.get("title"), "modelStatus": "error",
                                     "errorText": msg, "checks": checks})
                settle_parent(st, t)
            else:
                new_question(st, t, "approval",
                              "Тикет #%s завершился с ошибкой и ждёт вашего решения: «%s»" % (t["id"], t.get("title") or ""),
                              [{"id": "rework", "label": "↺ Вернуть в очередь"},
                               {"id": "approve", "label": "Закрыть тикет"}],
                              by=t.get("by"),
                              extra={"summary": "ОШИБКА ПРОГОНА\n" + msg,
                                     "ticketTitle": t.get("title"), "modelStatus": "error",
                                     "errorText": msg, "checks": checks})
                _log_run(t, "✗ Ошибка (%s): %s\n%s" % (pstatus or "сбой", step, msg[:500]))
        return t
    finish_state_ = _mutate(finish_state)
    gc_sessions()
    if not finish_state_:
        return {"ok": False, "error": "Тикет исчез"}
    return {"ok": err is None and bool(content), "content": content, "sec": sec,
            "error": err, "toolCalls": calls_total, "status": pstatus}


def start_run(tid, cont=False):
    m = mark_run(tid, cont=cont)
    if not m.get("ok"):
        return m
    threading.Thread(target=execute_run, args=(int(tid),), daemon=True).start()
    return {"ok": True, "started": True, "ticketId": m["ticketId"],
            "model": (m.get("worker") or {}).get("model") or RUN_MODEL}

