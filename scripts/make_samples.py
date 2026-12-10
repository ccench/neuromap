"""Генерирует вымышленные выгрузки ChatGPT, Claude и DeepSeek в samples/.

Запуск: uv run python scripts/make_samples.py
Все тексты придуманы; совпадения случайны.
"""

from __future__ import annotations

import io
import json
import random
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "samples"

TOPICS = {
    "dev": {
        "titles": [
            "Docker compose для Flask",
            "Ошибка CSRF во Flask",
            "Миграции Alembic",
            "Настройка GitHub Actions",
            "Pytest фикстуры для БД",
            "Gunicorn и потоки",
            "SQLAlchemy связи моделей",
            "Dockerfile multi-stage",
            "Ruff вместо flake8",
        ],
        "q": [
            "Как настроить docker compose, чтобы flask приложение ждало postgres?",
            "Почему flask возвращает ошибку CSRF token missing при отправке формы?",
            "Как написать миграцию alembic для новой таблицы в postgres?",
            "Помоги настроить github actions: ruff, pytest и сборка docker образа.",
        ],
        "a": [
            "Добавьте healthcheck для postgres и depends_on с condition service_healthy в compose.",
            "В шаблон формы нужно добавить csrf_token, а в приложении включить CSRFProtect.",
            "Сгенерируйте миграцию командой flask db migrate и проверьте upgrade на postgres.",
        ],
        "files": ["compose.yaml", "Dockerfile", "app.py", "ci.yml", "models.py", "traceback.txt"],
    },
    "fin": {
        "titles": [
            "DCF модель для сделки",
            "Синергии при слиянии",
            "WACC и бета компании",
            "LBO: структура долга",
            "Мультипликаторы EV/EBITDA",
            "Реструктуризация долга",
            "Due diligence чек-лист",
            "Оценка премии за контроль",
        ],
        "q": [
            "Как посчитать DCF и терминальную стоимость для сделки слияния?",
            "Как оценить синергии и премию за контроль при поглощении компании?",
            "Объясни расчёт WACC: бета, стоимость долга, налоговый щит.",
            "Как устроена структура долга в LBO и как считать IRR фонда?",
        ],
        "a": [
            "Свободный денежный поток дисконтируется по WACC, терминальная стоимость по Гордону.",
            "Синергии делят на операционные и финансовые; премия не должна превышать их стоимость.",
            "Мультипликатор EV/EBITDA сравнивают с аналогами по отрасли и размеру сделки.",
        ],
        "files": ["deal_model.xlsx", "dcf.xlsx", "term_sheet.pdf", "comps.csv", "lbo.xlsx"],
    },
    "eng": {
        "titles": [
            "Слайды From small talk to deal",
            "Vocabulary Unit 8",
            "Speaking: rapport phrases",
            "Cover letter на английском",
            "Презентация на английском: структура",
            "Phrasal verbs для переговоров",
            "Эссе IELTS writing task 2",
        ],
        "q": [
            "Help me with english vocabulary for small talk and building rapport in negotiations.",
            "Сделай структуру презентации на английском: slides, speakers, timing.",
            "Check my english cover letter for grammar and tone please.",
        ],
        "a": [
            "Useful phrases for rapport: 'How was your trip?', 'I really appreciate your time'.",
            "Slide plan: intro, small talk, rapport, negotiation, closing the deal, Q&A.",
            "Your cover letter is clear; consider stronger verbs and a shorter opening paragraph.",
        ],
        "files": ["slides.pptx", "script.docx", "vocabulary.pdf", "cover_letter.docx"],
    },
    "trip": {
        "titles": [
            "Маршрут по Казани на выходные",
            "Что посмотреть в Санкт-Петербурге",
            "Поезд или самолёт до Сочи",
            "Бюджет поездки в Калининград",
            "Отели в Нижнем Новгороде",
        ],
        "q": [
            "Составь маршрут поездки в Казань на два дня: что посмотреть, где поесть, отель.",
            "Сколько стоит поездка в Калининград на поезде и отель на три ночи?",
        ],
        "a": [
            "День первый: Кремль, улица Баумана, вечером набережная; день второй: Свияжск.",
            "Билеты на поезд и отель в центре — бюджет поездки примерно на троих дней.",
        ],
        "files": ["маршрут.pdf", "билеты.pdf", "карта.png"],
    },
    "ml": {
        "titles": [
            "Промпт-инжиниринг: роли и формат",
            "Few-shot примеры в промпте",
            "Кластеризация текстов TF-IDF",
            "Оценка модели: точность и полнота",
            "Цепочка рассуждений в промптах",
            "Методичка: практика 2",
        ],
        "q": [
            "Как написать хороший промпт: роль, контекст, формат ответа, примеры few-shot?",
            "Объясни кластеризацию текстов через TF-IDF и KMeans, как выбрать число кластеров?",
            "Как посчитать точность и полноту модели классификации?",
        ],
        "a": [
            "Хороший промпт задаёт роль, контекст и формат; few-shot примеры помогают.",
            "TF-IDF превращает тексты в векторы; число кластеров KMeans выбирают по силуэту.",
            "Точность — доля верных среди найденных, полнота — доля найденных среди всех.",
        ],
        "files": ["методичка.pdf", "dataset.csv", "prompt.md", "results.json"],
    },
    "food": {
        "titles": [
            "Рецепт борща",
            "Меню на неделю",
            "Паста карбонара без сливок",
            "Как испечь хлеб",
        ],
        "q": [
            "Дай рецепт борща на кастрюлю: ингредиенты, время варки, советы.",
            "Составь меню на неделю: завтрак, обед, ужин и список покупок.",
        ],
        "a": [
            "Свёклу тушите отдельно с уксусом, чтобы борщ был ярким; варить около двух часов.",
            "Список покупок сгруппирован по отделам магазина; ужины можно готовить заранее.",
        ],
        "files": ["список_покупок.txt", "фото_блюда.jpg"],
    },
}

# файлы, которые «создаёт нейросеть» в ответе: (вид, имя, тип, содержимое)
GEN = {
    "dev": [
        (
            "code",
            "docker-compose.yml",
            "yaml",
            "services:\n  db:\n    image: postgres:17-alpine\n    healthcheck:\n"
            '      test: ["CMD-SHELL", "pg_isready"]\n  app:\n    build: .\n'
            "    depends_on:\n      db:\n        condition: service_healthy\n",
        ),
        (
            "code",
            "ci.yml",
            "yaml",
            "name: CI\non: [push]\njobs:\n  test:\n    runs-on: ubuntu-latest\n"
            "    steps:\n      - uses: actions/checkout@v7\n      - run: uv run pytest\n",
        ),
    ],
    "fin": [("file", "dcf_result.xlsx", "", None), ("file", "sensitivity.png", "", None)],
    "eng": [
        (
            "doc",
            "Presentation script",
            "document",
            "# From small talk to deal\n\n**Speaker 1:** Good morning! Let's start with a story...\n"
            "\n**Speaker 2:** Thank you! Now let's talk about rapport.\n",
        ),
    ],
    "trip": [("image", "", "", None)],
    "ml": [
        (
            "doc",
            "Шаблон промпта",
            "document",
            "# Шаблон промпта\n\n1. Роль: ты — ...\n2. Контекст: ...\n3. Формат ответа: таблица\n"
            "4. Пример (few-shot): ...\n",
        ),
    ],
    "food": [("image", "", "", None)],
}

PLAN = {
    "chatgpt": ["dev", "fin", "eng", "trip", "ml", "food"],
    "claude": ["dev", "ml", "fin", "eng"],
    "deepseek": ["dev", "ml", "trip"],
}


def _conversations(provider: str, rnd: random.Random) -> list[dict]:
    start = datetime(2026, 6, 1, tzinfo=UTC)
    convs = []
    for topic in PLAN[provider]:
        t = TOPICS[topic]
        for title in t["titles"]:
            created = start + timedelta(days=rnd.randint(0, 190), minutes=rnd.randint(0, 1400))
            n = rnd.randint(1, 3)
            msgs = []
            for i in range(n):
                q = rnd.choice(t["q"])
                a = rnd.choice(t["a"])
                files = [rnd.choice(t["files"])] if rnd.random() < 0.35 else []
                ts = created + timedelta(minutes=7 * i)
                msgs.append({"role": "user", "text": f"{title}. {q}", "ts": ts, "files": files})
                msgs.append({"role": "assistant", "text": a, "ts": ts + timedelta(seconds=40)})
            if topic in GEN and rnd.random() < 0.5:
                msgs[-1]["gen"] = rnd.choice(GEN[topic])
            convs.append(
                {"id": str(uuid.UUID(int=rnd.getrandbits(128))), "title": title, "msgs": msgs}
            )
    return convs


def chatgpt_doc(convs: list[dict]) -> list[dict]:
    out = []
    for c in convs:
        mapping = {"root": {"id": "root", "message": None, "parent": None, "children": []}}
        parent = "root"

        def add(node_id, message, mapping=mapping):
            nonlocal parent
            mapping[node_id] = {"id": node_id, "parent": parent, "children": [], "message": message}
            mapping[parent]["children"].append(node_id)
            parent = node_id

        for i, m in enumerate(c["msgs"]):
            nid = f"{c['id']}-{i}"
            gen = m.get("gen")
            text = m["text"]
            if gen and gen[0] in ("code", "doc"):
                body = {"name": gen[1], "type": "code/" + gen[2] if gen[0] == "code" else "document",
                        "content": gen[3]}  # fmt: skip
                add(nid + "-canvas", {
                    "author": {"role": "assistant"}, "recipient": "canmore.create_textdoc",
                    "create_time": m["ts"].timestamp() - 5,
                    "content": {"content_type": "code", "text": json.dumps(body, ensure_ascii=False)},
                })  # fmt: skip
            elif gen and gen[0] == "image":
                add(nid + "-img", {
                    "author": {"role": "tool", "name": "dalle.text2im"},
                    "create_time": m["ts"].timestamp() - 5,
                    "content": {"content_type": "multimodal_text", "parts": [{
                        "content_type": "image_asset_pointer",
                        "asset_pointer": f"file-service://file-{c['id'][:8].upper()}",
                        "size_bytes": 284000}]},
                })  # fmt: skip
            elif gen and gen[0] == "file":
                text += f"\n\n[Скачать {gen[1]}](sandbox:/mnt/data/{gen[1]})"
            meta = {}
            if m.get("files"):
                meta["attachments"] = [
                    {"id": f"file-{i}", "name": f, "size": 1000 + 37 * i, "mime_type": ""}
                    for f in m["files"]
                ]
            mapping[nid] = {
                "id": nid,
                "parent": parent,
                "children": [],
                "message": {
                    "id": nid,
                    "author": {"role": m["role"]},
                    "create_time": m["ts"].timestamp(),
                    "content": {"content_type": "text", "parts": [text]},
                    "metadata": meta,
                },
            }
            mapping[parent]["children"].append(nid)
            parent = nid
        out.append(
            {
                "id": c["id"],
                "conversation_id": c["id"],
                "title": c["title"],
                "create_time": c["msgs"][0]["ts"].timestamp(),
                "update_time": c["msgs"][-1]["ts"].timestamp(),
                "mapping": mapping,
                "current_node": parent,
            }
        )
    return out


def _claude_tool(gen) -> list[dict]:
    if not gen or gen[0] not in ("code", "doc"):
        return []
    inp = {
        "id": gen[1].lower().replace(" ", "-"),
        "command": "create",
        "title": gen[1],
        "content": gen[3],
    }
    if gen[0] == "code":
        inp.update(type="application/vnd.ant.code", language=gen[2])
    else:
        inp["type"] = "text/markdown"
    return [{"type": "tool_use", "name": "artifacts", "input": inp}]


def claude_doc(convs: list[dict]) -> list[dict]:
    return [
        {
            "uuid": c["id"],
            "name": c["title"],
            "created_at": c["msgs"][0]["ts"].isoformat(),
            "updated_at": c["msgs"][-1]["ts"].isoformat(),
            "chat_messages": [
                {
                    "uuid": f"{c['id']}-{i}",
                    "sender": "human" if m["role"] == "user" else "assistant",
                    "text": m["text"],
                    "content": [{"type": "text", "text": m["text"]}] + _claude_tool(m.get("gen")),
                    "created_at": m["ts"].isoformat(),
                    "attachments": [
                        {
                            "file_name": f,
                            "file_size": 2048,
                            "file_type": "",
                            "extracted_content": "",
                        }
                        for f in m.get("files", [])
                    ],
                    "files": [],
                }
                for i, m in enumerate(c["msgs"])
            ],
        }
        for c in convs
    ]


def deepseek_doc(convs: list[dict]) -> list[dict]:
    return [
        {
            "chat_session": {
                "id": c["id"],
                "title": c["title"],
                "inserted_at": c["msgs"][0]["ts"].timestamp(),
                "updated_at": c["msgs"][-1]["ts"].timestamp(),
            },
            "chat_messages": [
                {
                    "role": "USER" if m["role"] == "user" else "ASSISTANT",
                    "content": m["text"],
                    "inserted_at": m["ts"].timestamp(),
                    "files": [{"file_name": f, "file_size": 512} for f in m.get("files", [])],
                }
                for m in c["msgs"]
            ],
        }
        for c in convs
    ]


def main() -> None:
    OUT.mkdir(exist_ok=True)
    rnd = random.Random(42)  # noqa: S311 — демоданные, не криптография
    for provider, build, zipped in (
        ("chatgpt", chatgpt_doc, True),
        ("claude", claude_doc, True),
        ("deepseek", deepseek_doc, False),
    ):
        doc = build(_conversations(provider, rnd))
        payload = json.dumps(doc, ensure_ascii=False, indent=1).encode()
        if zipped:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("conversations.json", payload)
                zf.writestr("user.json", b'{"id": "demo"}')
            (OUT / f"{provider}_export.zip").write_bytes(buf.getvalue())
        else:
            (OUT / f"{provider}_export.json").write_bytes(payload)
        print(provider, len(doc), "чатов")


if __name__ == "__main__":
    main()
