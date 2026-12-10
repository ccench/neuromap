# 3. Архитектура

## Почему модульный монолит
Один разработчик, срок два дня, небольшая нагрузка (один пользователь — десятки–тысячи чатов).
Монолит = один контейнер приложения + PostgreSQL: проще развернуть и отлаживать.
Чистые модули `importers`, `topics`, `graph` не зависят от Flask и БД — их можно вынести в
отдельный воркер, если импорт больших архивов начнёт блокировать веб-запросы.
Теряем: независимое масштабирование импорта. Делить стоит при архивах > 200 МБ или
многопользовательской облачной версии.

## Компоненты
```mermaid
flowchart LR
  B[Браузер: страницы + Cytoscape.js] -->|HTML, формы, CSRF| W[web: Flask-маршруты]
  B -->|GET /api/graph, /api/chat| W
  W --> A[auth: вход, регистрация, блокировка]
  W --> S[services: импорт и пересчёт тем]
  S --> I[importers: archive, chatgpt, claude, deepseek]
  S --> T[topics: TF-IDF + KMeans]
  W --> G[graph: сборка узлов и рёбер]
  S --> DB[(PostgreSQL)]
  G --> DB
  A --> DB
  C[Claude Desktop] -->|stdio| M[mcp_server: save_file, list_chats]
  M -->|HTTP + токен: /api/mcp/files| F[files_web: токены, API, скачивание]
  F --> FS[(том files: байты файлов)]
  F --> DB
```

## Последовательность «загрузить выгрузку → увидеть граф»
```mermaid
sequenceDiagram
  participant U as Пользователь
  participant W as web
  participant I as importers
  participant S as services
  participant T as topics
  participant D as БД
  U->>W: POST /sources/chatgpt/upload (zip)
  W->>I: read_upload(filename, bytes)
  I-->>W: список Conversation (нормализованный)
  W->>S: import_conversations(source, items)
  S->>D: upsert чатов по external_id, сообщения, файлы
  S->>T: cluster(тексты чатов)
  T-->>S: метки тем и ключевые слова
  S->>D: темы, conversation.topic_id
  W-->>U: «Добавлено N, обновлено M»
  U->>W: GET /graph/chatgpt → страница
  U->>W: GET /api/graph/chatgpt
  W->>D: темы, чаты, файлы
  W-->>U: элементы графа (JSON для Cytoscape)
```

## База данных
```mermaid
erDiagram
  users ||--o{ sources : has
  users ||--o{ api_tokens : has
  sources ||--o{ topics : has
  sources ||--o{ conversations : has
  sources ||--o{ imports : log
  topics |o--o{ conversations : groups
  conversations ||--o{ messages : has
  conversations ||--o{ attachments : has
  users { int id PK
    string username UK
    string password_hash
    int failed_logins
    datetime locked_until
    datetime created_at }
  sources { int id PK
    int user_id FK
    string provider "chatgpt|claude|deepseek"
    datetime last_import_at }
  topics { int id PK
    int source_id FK
    string label
    string keywords }
  conversations { int id PK
    int source_id FK
    string external_id
    string title
    datetime created_at
    datetime updated_at
    int message_count
    int topic_id FK }
  messages { int id PK
    int conversation_id FK
    int position
    string role
    datetime created_at
    text text }
  attachments { int id PK
    int conversation_id FK
    string name
    string mime
    int size
    string origin
    text content
    string storage_path
    string sha256 }
  api_tokens { int id PK
    int user_id FK
    string token_hash UK
    string prefix
    datetime last_used_at }
  imports { int id PK
    int source_id FK
    datetime created_at
    string filename
    int added
    int updated }
```
Индексы: `users.username` (уникальный), `sources(user_id, provider)` (уникальный),
`conversations(source_id, external_id)` (уникальный), `conversations(source_id, updated_at)`,
`messages(conversation_id, position)`. Удаление источника каскадно удаляет темы, чаты,
сообщения, файлы и историю импорта; удаление темы обнуляет `topic_id`.

## Структура пакетов
| Модуль | Что внутри | Может импортировать |
|---|---|---|
| `neuromap.importers` | нормализованные dataclass, безопасное чтение zip, разбор форматов | только stdlib |
| `neuromap.topics` | токенизация, стоп-слова, TF-IDF + KMeans, подписи тем | scikit-learn |
| `neuromap.graph` | сборка элементов графа из моделей | models |
| `neuromap.services` | импорт в БД, пересчёт тем | importers, topics, models |
| `neuromap.auth`, `neuromap.web` | маршруты и шаблоны | всё выше |

## Безопасность
- Пароли — `werkzeug` (scrypt), блокировка после 5 неудач на 5 минут.
- CSRF во всех формах (Flask-WTF), cookie HttpOnly + SameSite=Lax, Secure по переменной.
- Каждый запрос к данным фильтруется по `user_id`; чужой объект → 404.
- Загрузка: ≤ 50 МБ, в zip читается только `conversations.json`/`*.json`,
  распакованный размер ≤ 300 МБ (защита от zip-бомб).
- Тексты чатов не пишутся в журналы.
- Файлы из Claude (MCP) лежат на диске под именем `<user_id>/<uuid>`, имя от пользователя в путь
  не попадает; скачивание — всегда «вложением» с `application/octet-stream`, `nosniff` и
  `CSP: sandbox`; превью только для png/jpg/gif/webp. API MCP — по токену `Bearer` (в БД SHA-256),
  без cookie, поэтому CSRF к нему не применяется. Лимиты: 10 МБ на файл, 500 МБ на пользователя.
- Текст в интерфейс выводится через `textContent`, без `innerHTML`.

## Решения (ADR)
1. **Загрузка выгрузки вместо OAuth.** Причина: провайдеры не дают доступа к истории.
   Последствие: данные обновляются вручную повторной загрузкой.
2. **Темы локально (TF-IDF + KMeans).** Причина: приватность и отсутствие платных API.
   Последствие: подписи тем — ключевые слова, а не «человеческие» названия.
3. **Cytoscape.js, без сборщика и CDN.** Причина: готовые раскладки (cose, breadthfirst
   circle, preset) и работа офлайн. Последствие: файл библиотеки хранится в репозитории.
4. **Хранится только основная ветка диалога ChatGPT** (от `current_node` к корню).
   Причина: граф строится по чатам, а не по веткам. Последствие: альтернативные ответы не видны.
5. **Файлы из Claude — через локальный MCP-сервер Claude Desktop.** Причина: в выгрузке Claude нет
   файлов, созданных кодом, а удалённому коннектору claude.ai нужен публичный HTTPS-адрес.
   Последствие: двоичные файлы Claude передаёт в base64 (удобно до сотен КБ) или путём к файлу.
