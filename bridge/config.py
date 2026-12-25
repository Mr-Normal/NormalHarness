"""ЦЕХ — конфигурация и общие константы бэкенда."""
import os
import re
import sys
import threading
import time

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
QUERY_TIMEOUT = 8.0
MCP_PROBE_TIMEOUT = 20.0    # сколько ждать initialize/tools/list у MCP-сервера (uvx/npx стартуют не мгновенно)
STATE_FILE = os.path.join(HERE, "state.json")
MCP_SEEN = os.path.join(HERE, "mcp_seen.json")   # выученные рецепты запуска MCP
RUNS_DIR = os.path.join(HERE, "runs_cache")      # история прогонов (переживает рестарт)
MCP_HOME = os.path.join(HERE, "mcp")             # локальные экземпляры MCP, управляет ЦЕХ
MCP_MANIFEST = os.path.join(MCP_HOME, "servers.json")
ATTACH_DIR = os.path.join(HERE, "attachments")
LOCK = threading.RLock()

MAX_TOOL_STEPS = 50         # лимит вызовов тулзов за прогон по умолчанию (роль может переопределить)
THINK_KEEP = 20000          # сколько символов размышлений хранить в state.json
TRACE_KEEP = 200            # сколько шагов трассы хранить в state.json
FLUSH_EVERY = 0.8           # как часто сохранять поток в state.json, сек
TOOL_OUT_KEEP = 6000        # сколько символов результата тулза отдавать модели
MCP_OUT_KEEP = 20000        # сколько символов ответа тулза хранить для проверки в трассе
TRACE_OUT_KEEP = 20000      # сколько символов аргументов/ответа/мыслей писать в трассу
ATTACH_KEEP = 4096          # сколько символов текстового вложения отдавать модели
MAX_ATTACH_BYTES = 25 * 1024 * 1024
TEXT_MIME = re.compile(r"^text/|json|xml|javascript|markdown|csv|yaml", re.I)
TEXT_EXT = re.compile(
    r"\.(txt|md|json|xml|csv|yaml|yml|py|js|ts|tsx|jsx|html?|css|log|ini|cfg|toml|sh|ps1|"
    r"java|c|cpp|h|cs|go|rs|sql)$", re.I)

# Единственная разрешённая модель (просил пользователь).
# Ключ в репозиторий не попадает: задайте переменную окружения TSEKH_API_KEY
# или впишите его в поле ключа воркера на экране «Воркеры» (хранится в state.json).
RUN_BASE = "https://anymodel.org/v1"
RUN_KEY = os.environ.get("TSEKH_API_KEY", "")
RUN_MODEL = "am/nemotron-3.5-lightning-30b-a3b"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def now():
    return time.strftime("%H:%M")
