"""ЦЕХ — автообнаружение MCP-серверов, tools/list и вызов тулзов (stdio).

Список серверов не зашит: рецепт запуска восстанавливается из командных строк
живых процессов (npx / uvx / node / python / *.exe) и из конфигов MCP-клиентов
(LM Studio, Claude, Cursor, Windsurf, Codex). Появился новый сервер — он сам
попадёт в список при следующем обновлении.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from queue import Queue, Empty

from .config import MCP_MANIFEST, MCP_OUT_KEEP, MCP_PROBE_TIMEOUT, MCP_SEEN

NODE = shutil.which("node") or "node"
NPX = shutil.which("npx.cmd") or shutil.which("npx") or "npx"
UVX = shutil.which("uvx") or os.path.join(os.path.expanduser("~"), ".local", "bin", "uvx.exe")
PY = sys.executable
HOME = os.path.expanduser("~")

# Каталог названий и тулзов на случай, если сервер не ответил на tools/list.
FALLBACK = {
    "playwright": [("browser_navigate", "Открыть URL"), ("browser_snapshot", "Снимок доступности"),
                   ("browser_click", "Клик"), ("browser_type", "Ввод текста"),
                   ("browser_take_screenshot", "Скриншот"), ("browser_evaluate", "JS в странице")],
    "windows-mcp": [("Screenshot", "Снимок экрана"), ("Click", "Клик мышью"), ("Type", "Ввод"),
                    ("Scroll", "Прокрутка"), ("Snapshot", "UI-дерево"), ("Wait", "Пауза"),
                    ("Shortcut", "Клавиши")],
    "strata-visual": [("browser_open", "Открыть"), ("browser_snapshot", "Снимок"), ("browser_click", "Клик"),
                      ("browser_type", "Ввод"), ("browser_scroll", "Прокрутка"),
                      ("browser_inspect_design", "Инспекция вёрстки")],
    "strata-memory": [("memory_remember", "Запомнить"), ("memory_recall", "Вспомнить"),
                      ("memory_list", "Список"), ("memory_forget", "Забыть"),
                      ("workspace_search", "Поиск по workspace")],
    "strata-admin": [("run_as_administrator", "PowerShell с правами администратора (UAC)")],
    "blender": [("execute_blender_code", "Python в Blender"), ("get_scene_info", "Сцена"),
                ("look", "Просмотр"), ("generate_3d", "Генерация модели")],
    "semgrep": [("semgrep_scan", "Скан файлов/папки"), ("semgrep_scan_with_custom_rule", "Скан своим правилом"),
                ("get_supported_languages", "Поддерживаемые языки"), ("get_abstract_syntax_tree", "AST кода"),
                ("semgrep_rule_schema", "Схема правил")],
    "desktop-commander": [("read_file", "Читать файл"), ("write_file", "Писать файл"),
                          ("edit_block", "Правка блока"), ("list_directory", "Список папки"),
                          ("start_process", "Запустить процесс"), ("read_process_output", "Вывод процесса"),
                          ("start_search", "Поиск по файлам")],
    "unity": [("manage_scene", "Сцена"), ("manage_gameobject", "GameObject"), ("manage_script", "Скрипты"),
              ("manage_asset", "Ассеты"), ("execute_menu_item", "Меню Unity"),
              ("read_console", "Консоль Unity"), ("run_tests", "Тесты")],
}
NAMES = {"playwright": "Playwright MCP (браузер / computer-use)",
         "windows-mcp": "Windows MCP (desktop computer-use)",
         "strata-visual": "Strata visual-browser (computer-use)",
         "strata-memory": "Strata memory",
         "strata-admin": "Strata admin (elevated shell)",
         "blender": "MCP for Blender",
         "semgrep": "Semgrep MCP (статический анализ)",
         "desktop-commander": "Desktop Commander (файлы / терминал)",
         "unity": "Unity MCP (редактор Unity)",
         "strata": "Strata control (инструменты управления)"}

# Известные серверы по подстрокам в командной строке. Порядок важен:
# «mcpforunity» раньше общего «unity», «windows-mcp» — отдельно от остальных.
ALIASES = (
    ("mcpforunity", "unity"), ("mcp-for-unity", "unity"),
    ("blender", "blender"),
    ("semgrep", "semgrep"),
    ("desktop-commander", "desktop-commander"), ("desktop_commander", "desktop-commander"),
    ("playwright", "playwright"),
    ("visual-browser", "strata-visual"),
    ("strata-memory", "strata-memory"),
    ("admin-tool", "strata-admin"),
    ("windows-mcp", "windows-mcp"), ("windows_mcp", "windows-mcp"),
)

# Чем «обёрнутее» рецепт, тем он воспроизводимее: npx/uvx лучше, чем путь к exe.
SRC_PRIORITY = {"npx": 3, "uvx": 3, "node": 2, "python": 2, "exe": 1}

CONFIG_FILES = (
    (os.path.join(HOME, ".lmstudio", "mcp.json"), "lmstudio"),
    (os.path.join(HOME, ".cursor", "mcp.json"), "cursor"),
    (os.path.join(HOME, ".codeium", "windsurf", "mcp_config.json"), "windsurf"),
    (os.path.join(os.environ.get("APPDATA", ""), "Claude", "claude_desktop_config.json"), "claude-desktop"),
    (os.path.join(HOME, ".claude.json"), "claude"),
)

_SKIP = re.compile(r"(?i)mcp-bridge\.py")


def process_cmdlines():
    try:
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new(); "
             "Get-CimInstance Win32_Process | Select-Object -ExpandProperty CommandLine"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20).stdout
        return [l for l in out.splitlines() if l.strip()]
    except Exception:
        return []


def _tokens(cl):
    return [t.strip('"') for t in re.findall(r'"[^"]+"|\S+', cl) if t.strip('"')]


def _recipe(cl):
    """Командная строка процесса -> (вид, команда запуска) или None.

    Возвращается «рецепт» — команда, которой такой же сервер можно поднять
    заново для tools/list и вызовов тулзов.
    """
    toks = _tokens(cl)
    best = None
    for i, t in enumerate(toks):
        base = os.path.basename(t).lower()
        if base in ("npx", "npx.cmd"):
            rest = toks[i + 1:]
            if rest:
                return "npx", [NPX, *rest]
        if base in ("uvx", "uvx.exe"):
            rest = toks[i + 1:]
            if rest:
                return "uvx", [UVX, *rest]
        if base in ("node", "node.exe"):
            rest = toks[i + 1:]
            j = next((k for k, x in enumerate(rest) if x.lower().endswith((".js", ".mjs", ".cjs"))), None)
            if j is not None and (best is None or SRC_PRIORITY["node"] > SRC_PRIORITY[best[0]]):
                best = ("node", [t, *rest[j:]])
        if base in ("python", "python.exe", "pythonw.exe", "py", "py.exe"):
            rest = toks[i + 1:]
            j = next((k for k, x in enumerate(rest) if x.lower().endswith(".py")), None)
            if j is not None and (best is None or SRC_PRIORITY["python"] > SRC_PRIORITY[best[0]]):
                best = ("python", [t, *rest[j:]])
        if base.endswith(".exe") and re.search(r"(?i)mcp|semgrep", base):
            if best is None:
                best = ("exe", [t, *toks[i + 1:]])
    return best


def _slug(src, cmd):
    rest = cmd[1:]
    if src in ("npx", "uvx"):
        pkg = None
        for i, t in enumerate(rest):
            if t == "--from" and i + 1 < len(rest):
                pkg = rest[i + 1]
        pkg = next((t for t in rest if not t.startswith("-")), rest[0] if rest else "mcp")
        # @scope/name@version -> name ; name@version -> name
        parts = pkg.split("/")
        name = parts[1] if pkg.startswith("@") and len(parts) > 1 else pkg
        name = name.split("@")[0]
    else:
        name = os.path.basename(cmd[1] if len(cmd) > 1 else cmd[0])
        name = re.sub(r"(?i)\.(mjs|js|cjs|py|exe|cmd)$", "", name)
    name = re.sub(r"(?i)^(mcp[-_]?)+", "", name)
    name = re.sub(r"(?i)([-_]?mcp)+$", "", name)
    name = re.sub(r"[^A-Za-z0-9]+", "-", name).strip("-").lower()
    return name or "mcp"


def _source_id(text, src, cmd):
    low = text.lower()
    for word, sid in ALIASES:
        if word in low:
            return sid
    return _slug(src, cmd)


def _pretty(src, cmd):
    head = {"npx": "npx", "uvx": "uvx", "node": "node", "python": "python",
            "exe": os.path.basename(cmd[0])}.get(src, src)
    return " ".join([head, *cmd[1:]])


def _resolve(cmd):
    base = os.path.basename(cmd).lower()
    if base in ("npx", "npx.cmd"):
        return NPX
    if base in ("uvx", "uvx.exe"):
        return UVX
    if base == "node":
        return NODE
    return shutil.which(cmd) or cmd


def _configured():
    """Серверы из конфигов MCP-клиентов: [(id-кандидат, [command, *args])]."""
    out = []
    for path, source in CONFIG_FILES:
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
        except Exception:
            continue
        blocks = [data.get("mcpServers")]
        if source == "claude":
            blocks += [p.get("mcpServers") for p in (data.get("projects") or {}).values()]
        for block in blocks:
            for name, cfg in (block or {}).items():
                if isinstance(cfg, dict) and cfg.get("command"):
                    cmd = [_resolve(cfg["command"]), *(cfg.get("args") or [])]
                    out.append((str(name), cmd))
    codex = os.path.join(HOME, ".codex", "config.toml")
    if os.path.isfile(codex):
        try:
            txt = open(codex, encoding="utf-8", errors="replace").read()
            for m in re.finditer(
                    r"\[mcp_servers\.([^\]]+)\]\s*\nargs\s*=\s*\[([^\]]*)\]\s*\ncommand\s*=\s*'([^']+)'", txt):
                args = [a.strip().strip("'\"") for a in m.group(2).split(",") if a.strip()]
                out.append(("codex-" + m.group(1), [_resolve(m.group(3)), *args]))
        except Exception:
            pass
    return out


def _load_seen():
    try:
        with open(MCP_SEEN, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_seen(specs):
    """Запоминает рецепты запуска живых серверов.

    Сервер обычно поднимает чужой клиент (DSH, Strata, Codex). Когда он закрыт,
    процесс исчезает — но рецепт остаётся, и ЦЕХ по-прежнему умеет поднять
    сервер сам, чтобы показать тулзы и вызвать их.
    """
    seen = _load_seen()
    changed = False
    for sid, sp in specs.items():
        cmd = sp.get("query")
        if sp.get("running") and cmd and seen.get(sid) != cmd:
            seen[sid] = cmd
            changed = True
    if changed:
        try:
            with open(MCP_SEEN, "w", encoding="utf-8") as fh:
                json.dump(seen, fh, ensure_ascii=False, indent=1)
        except Exception:
            pass


def _installed():
    """MCP, установленные и управляемые самим ЦЕХом: html/mcp/servers.json."""
    try:
        with open(MCP_MANIFEST, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return {}
    out = {}
    for sid, cfg in (data.get("servers") or {}).items():
        cmd = cfg.get("command")
        if not cmd:
            continue
        out[sid] = {
            "id": sid, "name": cfg.get("name") or NAMES.get(sid, sid), "transport": "stdio",
            "running": False, "configured": True, "installed": True, "source": "local",
            "_score": 99, "query": [_resolve(cmd), *(cfg.get("args") or [])],
            "endpoint": " ".join([os.path.basename(cmd), *(cfg.get("args") or [])]),
        }
    return out


def discover():
    specs = _installed()
    for cl in process_cmdlines():
        if _SKIP.search(cl):
            continue
        rec = _recipe(cl)
        if not rec:
            continue
        src, cmd = rec
        # «mcp» должно быть в самом имени запускаемого (скрипт/exe/пакет),
        # а не в пути node.exe или в аргументе соседнего процесса — иначе шум
        # вроде node_repl.exe из Codex попадает в список.
        joined = " ".join(cmd)
        target = os.path.basename(cmd[1] if len(cmd) > 1 else cmd[0]) + " " + " ".join(cmd[1:])
        if not re.search(r"(?i)mcp|semgrep|playwright|desktop-commander|blender", target):
            continue
        sid = _source_id(joined, src, cmd)
        if sid in specs:          # уже установлен и ведётся ЦЕХом — его рецепт главнее
            continue
        prev = specs.get(sid)
        score = SRC_PRIORITY[src]
        if prev is None or score > prev.get("_score", 0):
            specs[sid] = {
                "id": sid, "name": NAMES.get(sid, sid), "transport": "stdio",
                "running": True, "configured": True, "source": "external",
                "_score": score,
                "query": cmd, "endpoint": _pretty(src, cmd),
            }
    for name, cmd in _configured():
        text = " ".join(cmd)
        sid = _source_id(text, _src_of(cmd), cmd)
        if sid in specs:
            continue
        specs[sid] = {
            "id": sid, "name": NAMES.get(sid, name), "transport": "stdio",
            "running": False, "configured": True, "source": "external", "_score": 0,
            "query": cmd, "endpoint": _pretty(_src_of(cmd), cmd),
        }
    # Рецепты, выученные в прошлые запуски: сервер не живёт без своего клиента,
    # но ЦЕХ всё равно знает, как его поднять (DSH/Strata бывают закрыты).
    for sid, cmd in _load_seen().items():
        if sid in specs or not isinstance(cmd, list) or not cmd:
            continue
        specs[sid] = {
            "id": sid, "name": NAMES.get(sid, sid), "transport": "stdio",
            "running": False, "configured": True, "source": "external", "_score": 0,
            "query": cmd, "endpoint": _pretty(_src_of(cmd), cmd),
        }
    _save_seen(specs)
    return specs


def _src_of(cmd):
    base = os.path.basename(cmd[0]).lower()
    if base in ("npx", "npx.cmd"):
        return "npx"
    if base in ("uvx", "uvx.exe"):
        return "uvx"
    if base in ("node", "node.exe"):
        return "node"
    if base in ("python", "python.exe", "py", "py.exe"):
        return "python"
    return "exe"


def query_tools(cmd):
    if not cmd:
        return None
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
    except Exception:
        return None
    try:
        def send(obj):
            p.stdin.write(json.dumps(obj) + "\n")
            p.stdin.flush()
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                         "clientInfo": {"name": "tsekh-bridge", "version": "3"}}})
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        deadline = time.time() + MCP_PROBE_TIMEOUT
        while time.time() < deadline:
            line = p.stdout.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                msg = json.loads(line)
            except json.JSONDecodeError:
                continue
            # сервер может сам задать вопрос (roots/list, ping) — отвечаем,
            # иначе часть серверов (semgrep) вешает tools/call до таймаута
            if "method" in msg and "id" in msg:
                if msg["method"] == "roots/list":
                    send({"jsonrpc": "2.0", "id": msg["id"], "result": {"roots": []}})
                elif msg["method"] == "ping":
                    send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                continue
            if msg.get("id") == 2 and "result" in msg:
                return [{"id": t.get("name", ""), "desc": t.get("description", ""),
                         "schema": t.get("inputSchema") or {"type": "object", "properties": {}}}
                        for t in msg["result"].get("tools", [])]
        return None
    except Exception:
        return None
    finally:
        try:
            p.kill()
        except Exception:
            pass


def mcp_call(cmd, tool_name, arguments, timeout=60.0):
    """Вызов tools/call у MCP-сервера. Возвращает текст результата.

    Сервер держится живым между вызовами (сессия на команду запуска): состояние
    браузера/сцены сохраняется, следующий вызов не платит за старт процесса.
    Прогон держит ссылку на сессию; когда её отпускают — процесс закрывается.
    """
    if not cmd:
        return {"ok": False, "error": "у сервера нет команды запуска"}
    key = tuple(cmd)
    with _sessions_lock:
        sess = _sessions.get(key)
        if sess is None:
            sess = _Session(key)
            _sessions[key] = sess
        sess.refs += 1
    try:
        return sess.call(tool_name, arguments, timeout)
    except Exception as e:
        _drop_session(key)
        return {"ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}
    finally:
        with _sessions_lock:
            sess.refs = max(0, sess.refs - 1)


def gc_sessions():
    """Закрывает сессии MCP без активных прогонов."""
    with _sessions_lock:
        idle = [k for k, s in _sessions.items() if s.refs <= 0]
    for k in idle:
        _drop_session(k)


class _Session:
    """Один запущенный MCP-сервер (stdio, newline-delimited JSON-RPC)."""

    def __init__(self, cmd):
        self.cmd = list(cmd)
        self.lock = threading.Lock()
        self.wlock = threading.Lock()
        self.p = None
        self.q = Queue()
        self.next_id = 3          # 1 initialize, 2 первый tools/call в разовом режиме
        self.dead = False
        self.refs = 0

    def _reader(self):
        try:
            for raw in self.p.stdout:
                line = (raw if isinstance(raw, str) else raw.decode("utf-8", "replace")).strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # запрос от сервера (roots/list, ping) — отвечаем, иначе
                # tools/call может зависнуть в ожидании ответа
                if "method" in msg and "id" in msg:
                    if msg["method"] == "roots/list":
                        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": {"roots": []}})
                    elif msg["method"] == "ping":
                        self._send({"jsonrpc": "2.0", "id": msg["id"], "result": {}})
                    continue
                self.q.put(msg)
        except Exception:
            pass
        finally:
            self.dead = True
            self.q.put({"__eof__": True})

    def _start(self):
        self.p = subprocess.Popen(self.cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True,
                                  encoding="utf-8", errors="replace", bufsize=1)
        threading.Thread(target=self._reader, daemon=True).start()
        self._send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                               "clientInfo": {"name": "tsekh-bridge", "version": "5"}}})
        self._await(1, MCP_PROBE_TIMEOUT)
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def _send(self, obj):
        with self.wlock:
            self.p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
            self.p.stdin.flush()

    def _await(self, mid, timeout):
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError("таймаут ответа сервера " + " ".join(self.cmd)[:80])
            try:
                msg = self.q.get(timeout=min(left, 1.0))
            except Empty:
                continue
            if msg.get("__eof__"):
                raise ConnectionError("сервер закрылся")
            if msg.get("id") == mid:
                return msg

    def call(self, tool_name, arguments, timeout):
        with self.lock:
            if self.p is None or self.p.poll() is not None:
                self._start()
            mid = self.next_id
            self.next_id += 1
            self._send({"jsonrpc": "2.0", "id": mid, "method": "tools/call",
                        "params": {"name": tool_name, "arguments": arguments or {}}})
            msg = self._await(mid, timeout)
            if "error" in msg:
                return {"ok": False, "error": str(msg["error"])[:300]}
            res = msg.get("result") or {}
            parts = []
            for item in res.get("content") or []:
                if item.get("type") == "text":
                    parts.append(item.get("text", ""))
                else:
                    parts.append("[" + str(item.get("type", "?")) + "]")
            text = "\n".join(parts).strip() or "(пустой ответ тулза)"
            raw_len = len(text)
            return {"ok": not res.get("isError"), "text": text[:MCP_OUT_KEEP],
                    "fullLen": raw_len, "truncated": raw_len > MCP_OUT_KEEP}


_sessions = {}
_sessions_lock = threading.Lock()


def _drop_session(key):
    with _sessions_lock:
        sess = _sessions.pop(tuple(key), None)
    if sess and sess.p:
        try:
            sess.p.kill()
        except Exception:
            pass


def role_tools(role):
    """Открытые тулзы роли в формате OpenAI tools + карта имени на (сервер, тулз)."""
    allowed = (role or {}).get("tools") or {}
    defs, names = [], {}
    for srv in CACHE.get("servers", []):
        ids = allowed.get(srv["id"]) or []
        if not ids:
            continue
        for tl in srv.get("tools") or []:
            tid = tl.get("id")
            if tid in ids:
                nm = srv["id"] + "__" + tid
                defs.append({"type": "function", "function": {
                    "name": nm,
                    "description": (tl.get("desc") or "")[:600],
                    "parameters": tl.get("schema") or {"type": "object", "properties": {}}}})
                names[nm] = (srv["id"], tid)
    # Стабильный порядок обязателен для prompt-кэша провайдера: кэш работает по
    # точному префиксу токенов, и перестановка тулз в tools ломает попадание.
    defs.sort(key=lambda d: d["function"]["name"])
    return defs, names


CACHE = {"ready": False, "servers": [], "ts": 0}
SPECS = {}
READY = threading.Event()
_BUILD_LOCK = threading.Lock()
_QUERIED = {}          # sid -> (команда, [тулзы]) — чтобы не дёргать серверы повторно


def build():
    with _BUILD_LOCK:
        _build()
    READY.set()


def _build():
    specs = discover()
    old = set(SPECS)
    SPECS.update(specs)
    for k in old - set(specs):
        SPECS.pop(k, None)

    def one(item):
        sid, sp = item
        cmd = sp.get("query")
        key = tuple(cmd) if cmd else None
        prev = _QUERIED.get(sid)
        if prev and prev[0] == key:
            live = prev[1]
        else:
            live = query_tools(cmd)
            if live is not None and key:
                _QUERIED[sid] = (key, live)
        tools = live if live is not None else [{"id": i, "desc": d} for i, d in FALLBACK.get(sid, [])]
        installed = bool(sp.get("installed"))
        connected = installed or bool(sp.get("running")) or bool(sp.get("configured")) or live is not None
        return {"id": sid, "name": sp["name"], "transport": sp["transport"],
                "endpoint": sp.get("endpoint", ""), "connected": connected,
                "installed": installed, "source": sp.get("source", "external"),
                "running": bool(sp.get("running")), "toolsSource": "live" if live is not None else "catalog",
                "tools": tools}
    with ThreadPoolExecutor(max_workers=8) as ex:
        servers = list(ex.map(one, specs.items()))
    order = ["playwright", "windows-mcp", "semgrep", "desktop-commander", "unity",
             "strata-visual", "strata-memory", "strata-admin", "blender"]
    # свои — первыми
    servers.sort(key=lambda s: (0 if s["installed"] else 1,
                                order.index(s["id"]) if s["id"] in order else 99, s["name"]))
    CACHE.update(ready=True, servers=servers, ts=time.time())


def watch(interval=45.0):
    """Фон: перестраивает список, чтобы новые MCP подхватывались без кнопки."""
    while True:
        time.sleep(interval)
        try:
            build()
        except Exception:
            pass
