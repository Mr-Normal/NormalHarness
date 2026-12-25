#!/usr/bin/env python3
"""
ЦЕХ — точка входа локального бэкенда.

Запуск:  python mcp-bridge.py [порт, по умолчанию 8790]
Страница: http://127.0.0.1:8790/index.html

Код разбит по модулям в пакете bridge/:
  config.py    — константы и пути
  store.py     — state.json, вложения, тикеты, вопросы
  workers.py   — проверка воркеров
  protocol.py  — JSON-протокол ответа модели и его разбор
  mcp.py       — автообнаружение MCP-серверов и вызов тулзов
  tickets.py   — захват тикета в работу, ответы и решения постановщика
  runner.py    — потоковый прогон модели: размышления, тулзы, статус
  autopilot.py — автопилот и повтор прогона
  server.py    — HTTP API и раздача статики
"""
from bridge.server import main

if __name__ == "__main__":
    main()
