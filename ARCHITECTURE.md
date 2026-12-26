# ЦЕХ (PencilBox) — карта проекта для быстрой работы агента

## Где что лежит

| Файл / модуль | Ответственность |
|---|---|
| `mcp-bridge.py` | точка входа, запуск `bridge.server.main()` |
| `bridge/server.py` | HTTP API и статика; `GET /api/events?tail=N` — последние события журнала |
| `bridge/config.py` | пути (`HERE`, `STATE_FILE`, `RUNS_DIR`, `ATTACH_DIR`), константы, `LOCK` |
| `bridge/store.py` | чтение/запись `state.json`, `_mutate` (атомарно), `build_ticket`, вопросы, инварианты `invariant_problems`, бэкапы |
| `bridge/children.py` | эпики и подзадачи: `create_children`, `rework_children`, `settle_parent`, `open_children`, `requeue_ticket`, сторож `reconcile_waiting` |
| `bridge/tickets.py` | `mark_run` (атомарный захват), `answer_question`, `ticket_decision` |
| `bridge/control.py` | `abort_ticket`, `resume_ticket`, `restart_ticket`, `emergency_close` |
| `bridge/autopilot.py` | `runner_loop` (автопилот; параллельные прогоны по слотам воркеров), `retry_ticket` |
| `bridge/runner.py` | вызов LLM (SSE), MCP-тулзы, разбор ответа, `finish_state`, маршрутизация вопросов |
| `bridge/runs.py` | история прогонов (память + `runs_cache/run-<id>.json`) |
| `bridge/workers.py` | воркеры: выбор свободного воркера роли, занятость, модели, health |
| `bridge/protocol.py` | описание протокола ответа модели |
| `bridge/logs.py` | JSONL-журнал `logs/bridge.jsonl` (события API, мутации, ошибки) |
| `bridge/notify.py` | Windows-toast для вопросов человеку |
| `js/` | UI (ES-модули без сборки): `state.js`, `actions.js`, `api.js`, `ui/*` |
| `tools/inspect.py` | CLI-инспекция состояния и журнала |
| `docs/AGENT_GUIDELINES.md` | правила работы ИИ-агента с этим (и не только) проектом |

## Кто меняет состояние

- **Единственный писатель** `state.json` — `bridge.store._mutate` (под `LOCK`) и
  `_write_state` (также `set_state`, `retry_ticket` используют `_mutate`).
- `POST /api/state` из браузера принимает только `roles`/`workers`/`settings`;
  тикеты, вопросы и `nextTicketId` всегда остаются серверными (устаревшая вкладка
  не может удалить или откатить тикеты).
- Каждая мутация логируется событием `state` в `logs/bridge.jsonl`:
  `added`/`removed` id тикетов и `moved` (статус до → после).
- `_write_state` держит ротацию бэкапов `state.json.bak`, `.bak.2`, `.bak.3`
  (не чаще раза в 60 с).

## Инварианты (`bridge/store.py::invariant_problems`)

- `childIds`/`parentId` не ссылаются на несуществующие тикеты;
- `queue` ⇒ нет открытых подзадач **или** тикет проснулся отвечать на вопросы подзадач (`childQuestions`);
- `wait` + `waitReason=children` ⇒ есть хотя бы одна незавершённая существующая подзадача;
- `work` ⇒ заполнен `by`.

Нарушения пишутся событием `invariant` в журнал. Сторож автопилота
`children.reconcile_waiting` (и на старте бэкенда) приводит эпики в согласованный
статус: `wait/children` без живых подзадач → `queue`; `queue` с открытыми
подзадачами → `wait/children`. `requeue_ticket` используется при ответе на вопрос,
возврате на доработку и повторе.

## Жизненный цикл тикета (кратко)

`queue` → `mark_run` → `work` → `finish_state`:
`done` (подзадача) / `review` (человеку на утверждение) / `wait+question` /
`wait+children` (эпик, создал подзадачи) / `review` с ошибкой.
`settle_parent` будит родителя, когда все подзадачи `done`.

### Автопилот и параллельность

`runner_loop` не блокируется на прогоне: он вызывает `start_run()` (поток на
тикет) и заполняет **все свободные слоты** воркеров. `workers.runner_worker`
выбирает воркера роли, у которых `worker_busy < max`, а не первого по списку.
Поэтому AnyModel (`max=2`) ведёт два тикета одновременно, Strata (`max=1`) —
один; суммарно может идти столько прогонов, сколько свободных слотов.

### Вопросы: человеку или родителю

- Корневой тикет (`parentId is None`) задаёт вопрос **человеку** → `st["questions"]`,
  виден в «Потоке человека», Windows-toast.
- Подзадача задаёт вопрос **родителю**: `children.add_child_question` кладёт его в
  `parent["childQuestions"]`, ребёнок ждёт в `wait/parent_question`, родитель
  просыпается (`queue`, даже если у него открыты подзадачи).
- Родитель видит вопросы подзадач в промпте и отвечает JSON-полем
  `answers: [{"ticket": <id>, "text": "..."}]`; `children.answer_child_questions`
  доставляет ответ ребёнку (`parentAnswer`), ребёнок возвращается в очередь.
- Если родитель не может ответить (вернул `done/review` без `answers`), вопрос
  **эскалируется вверх** по цепочке: родитель спрашивает своего родителя, у корня —
  человека. Ответ спускается обратно: родитель получает `parentAnswer` и на
  следующем прогоне отвечает ребёнку. Так вопрос глубокого ребёнка доходит до
  создателя корневого тикета и возвращается с ответом.
- В «Потоке человека» вопросы подзадач не показываются (`flow.js` фильтрует по
  `parentId` тикета).

### Вопросы с несколькими пунктами и мультивыбором

Модель может вернуть `question.items` — список подвопросов, у каждого свои
`options` и флаг `multi`:
```json
{"status":"question","message":"...","question":{"items":[
  {"text":"Какой движок?","options":["Unity","Godot"],"multi":false},
  {"text":"Какие модули?","options":["ввод","рендер","UI"],"multi":true}
]}}
```
`multi=false` — один вариант, `multi=true` — несколько. Вопросы могут быть и
одиночные (старый формат `question.text` + `options` работает как один пункт).
Ответ хранится как `answer.items: [{selected:[id...], text:"..."}]`;
`protocol.q_items`/`answer_summary` нормализуют старый и новый формат, а
`flow.js` и `ticket-parts.js` рисуют отдельные блоки по каждому пункту и
сохраняют выбор/черновик при перерисовке. Родитель отвечает на вопрос
подзадачи в поле `answers` (можно `text` + `selected`).

## Диагностика

```powershell
# из папки html
C:\Users\norma\.dsh\dsh-runtimes\dsh-primary-runtime\dependencies\python\python.exe tools/inspect.py summary
... tools/inspect.py broken
... tools/inspect.py ticket 195
... tools/inspect.py events 200 --filter state,invariant,error,http
```

- Лог: `html/logs/bridge.jsonl` (ротация `.1`…`.4`, по 2 МБ).
- API: `GET http://127.0.0.1:8790/api/events?tail=200`.
- Бэкапы состояния: `html/state.json.bak*`.

## Запуск и проверка

```powershell
# бэкенд (Windows, скрыто)
Start-Process -FilePath $py -ArgumentList '-u','D:\Dev\projects\AIHarness\html\mcp-bridge.py','8790' `
  -WorkingDirectory 'D:\Dev\projects\AIHarness\html' -WindowStyle Hidden
# здоровье
Invoke-RestMethod http://127.0.0.1:8790/api/health
# синтаксис
& $py -m py_compile html\bridge\*.py
```

## Тяжёлые данные

`state.json` сейчас один файл (~несколько МБ): в тикетах лежат `thinking`,
`trace`, `log`, `draft`. Вынос их в отдельные файлы (`data/tickets/<id>/...`) —
следующий разумный шаг, если файл начнёт мешать (см. рекомендации в
`docs/AGENT_GUIDELINES.md`).
