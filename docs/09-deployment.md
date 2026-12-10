# 9. Развёртывание

## Что нужно на сервере
Linux с Docker Engine 24+ и плагином Docker Compose, 1 vCPU, 1 ГБ ОЗУ, 5 ГБ диска,
доменное имя и обратный прокси с TLS (nginx или Caddy).

## Установка
```bash
git clone https://github.com/<владелец>/neuromap.git && cd neuromap
cp .env.example .env
python3 -c "import secrets; print('SECRET_KEY=' + secrets.token_urlsafe(48))" >> .env
python3 -c "import secrets; print('POSTGRES_PASSWORD=' + secrets.token_urlsafe(24))" >> .env
# готовый образ вместо локальной сборки:
echo "NEUROMAP_IMAGE=ghcr.io/<владелец>/neuromap:latest" >> .env
docker compose up -d          # db → migrate (миграции) → app
docker compose ps             # app и db — healthy, migrate — Exited (0)
curl http://127.0.0.1:8000/health   # {"status":"ok"}
```
В `.env` остаются пустые строки-шаблоны из `.env.example` — удалите дубли переменных.
Приложение слушает только `127.0.0.1:8000`; наружу его публикует обратный прокси.

## HTTPS (пример Caddy)
```
neuromap.example.ru {
    reverse_proxy 127.0.0.1:8000
}
```
После включения HTTPS задайте `COOKIE_SECURE=1` в `.env` и выполните `docker compose up -d`.
Ограничьте размер запроса на прокси не меньше 50 МБ (размер выгрузки).

## Резервное копирование и восстановление
```bash
docker compose exec -T db pg_dump -U neuromap neuromap | gzip > backup-$(date +%F).sql.gz
gunzip -c backup-2026-12-11.sql.gz | docker compose exec -T db psql -U neuromap neuromap
```
Файлы из Claude (MCP) лежат в томе `files`, их копируют отдельно:
```bash
docker run --rm -v neuromap_files:/data -v "$PWD":/backup alpine tar czf /backup/files-$(date +%F).tgz -C /data .
```
`.env` (SECRET_KEY и пароль БД) храните отдельно от дампа.

## Подключение Claude Desktop (MCP)
На компьютере с Claude Desktop нужен `uv`. На странице «Подключить Claude» создайте токен и
скопируйте конфигурацию в Claude Desktop → Settings → Developer → Edit Config, указав полный путь к
`uv` (`which uv`) и к `mcp_server/neuromap_mcp.py`. После перезапуска Claude Desktop в списке
инструментов появится `neuromap` (save_file, list_chats). Если Нейрокарта на сервере, в
`NEUROMAP_URL` укажите её HTTPS-адрес. Отзыв токена на той же странице сразу отключает сервер.

## Обновление и откат
```bash
# в .env: NEUROMAP_IMAGE=ghcr.io/<владелец>/neuromap:1.0.1
docker compose pull && docker compose up -d   # migrate применит новые миграции
# откат: вернуть прежний тег и восстановить дамп, если миграция меняла схему
```

## Наблюдение
- `GET /health` — проверка состояния (её же использует healthcheck контейнера).
- `GET /metrics` — счётчики в формате Prometheus (пользователи, источники, чаты, файлы).
- `docker compose logs app` — журнал запросов в JSON: метод, путь, код, время, user_id;
  тексты чатов в журнал не попадают.
