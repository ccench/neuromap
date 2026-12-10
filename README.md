# Нейрокарта

Нейрокарта строит интерактивный граф ваших чатов с нейросетями (ChatGPT, Claude, DeepSeek)
в стиле OSINT-досок: нейросеть → темы → чаты → прикреплённые файлы. Можно кликать по
узлам, искать, фильтровать по датам и переключаться между режимами «Схема» и
«Хронология».

**Что делает:** разбирает официальную выгрузку чатов, сама группирует чаты по темам
(локально, без внешних API) и показывает даты, первые сообщения и файлы каждого чата —
отдельным цветом те, что создала нейросеть (артефакты Claude, Canvas и картинки ChatGPT);
текст артефактов можно открыть и скачать.
**Чего не делает:** не входит в аккаунт нейросети (провайдеры не дают такого доступа),
не хранит содержимое файлов и никуда не отправляет ваши данные.

## Как получить выгрузку
| Нейросеть | Где |
|---|---|
| ChatGPT | Settings → Data controls → Export data → архив .zip из письма |
| Claude | Settings → Privacy → Export data → архив .zip из письма |
| DeepSeek | встроенного экспорта нет: чат в .txt (реплики «User:» / «DeepSeek:») или JSON расширения |

Для пробы есть вымышленные выгрузки в `samples/` (`uv run python scripts/make_samples.py`).

## Запуск через Docker Compose
```bash
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(48))"   # → SECRET_KEY в .env
python3 -c "import secrets; print(secrets.token_urlsafe(24))"   # → POSTGRES_PASSWORD в .env
docker compose up -d --build
open http://127.0.0.1:8000        # регистрация → загрузка выгрузки → «Открыть граф»
```
Подробно (HTTPS, резервные копии, обновление): [docs/09-deployment.md](docs/09-deployment.md).

## Файлы из Claude через MCP
Нейрокарта умеет принимать файлы прямо из Claude Desktop. Откройте «Подключить Claude», создайте
токен и добавьте в Claude Desktop (Settings → Developer → Edit Config) сервер:
```json
{"mcpServers": {"neuromap": {
  "command": "/полный/путь/к/uv",
  "args": ["run", "--script", "/путь/к/neuromap/mcp_server/neuromap_mcp.py"],
  "env": {"NEUROMAP_URL": "http://127.0.0.1:8000", "NEUROMAP_TOKEN": "nm_…"}}}}
```
После перезапуска Claude Desktop, создав файл, спросит «Сохранить файл в Нейрокарту?» и после
согласия отправит его. Файл появится на графе Claude в чате с этим запросом.

## Разработка
```bash
uv sync
SECRET_KEY=dev uv run flask --app neuromap:create_app db upgrade   # SQLite по умолчанию
SECRET_KEY=dev uv run flask --app neuromap:create_app run
uv run ruff check . && uv run pytest            # тесты; на PostgreSQL — задать TEST_DATABASE_URL
uv run playwright install chromium && uv run pytest -m system   # браузерные тесты
```

## Структура
```
neuromap/importers   разбор выгрузок ChatGPT, Claude, DeepSeek
neuromap/topics.py   темы: TF-IDF + KMeans
neuromap/graph.py    узлы и рёбра для Cytoscape.js
neuromap/services.py импорт в БД и пересчёт тем
neuromap/auth, web   маршруты; templates, static — интерфейс
migrations/          Alembic
tests/               модульные, интеграционные, tests/system — браузерные
loadtests/           locust
docs/                анализ, требования, архитектура, план, тесты, развёртывание, поддержка
```
