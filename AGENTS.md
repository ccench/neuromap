# AGENTS.md — Нейрокарта

Граф чатов пользователя с нейросетями (ChatGPT, Claude, DeepSeek) по их выгрузкам.

## Где что
- `SPEC.md` — что делаем; `docs/02-requirements.md` — F1–F15; `docs/03-architecture.md` — схема.
- `neuromap/importers` — разбор выгрузок (только stdlib, без Flask).
- `neuromap/topics.py` — темы (TF-IDF + KMeans), без Flask.
- `neuromap/graph.py` — элементы графа для Cytoscape.
- `neuromap/services.py` — импорт в БД и пересчёт тем.
- `neuromap/files.py`, `neuromap/web/files_web.py` — файлы из Claude (MCP): токены, хранение, API.
- `mcp_server/neuromap_mcp.py` — MCP-сервер для Claude Desktop (отдельный скрипт, `uv run --script`).
- `neuromap/auth`, `neuromap/web` — маршруты; `templates`, `static` — интерфейс.
- `samples/` — вымышленные выгрузки для демо и тестов.

## Команды
- `uv sync` — зависимости; `uv run flask --app neuromap:create_app run` — запуск.
- `uv run ruff check . && uv run ruff format --check .` — стиль.
- `uv run pytest` — тесты; `uv run pytest -m system` — браузерные.

## Правила
- Не открывать и не менять `.env`.
- Тексты чатов не писать в логи; чужие данные → 404.
- Пользовательский текст в JS — только через textContent.
- Файлы пользователя отдавать только «вложением» (octet-stream, CSP sandbox); на странице — только
  картинки png/jpg/gif/webp. Имя файла от пользователя в путь на диске не попадает.
- MCP-сервер сохраняет файл только после согласия пользователя; токены хранятся хешем.
