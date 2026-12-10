from datetime import UTC, datetime

from neuromap.graph import build_graph, month_label
from neuromap.topics import cluster, conversation_text, tokenize


def test_tokenize_drops_stopwords_and_stems():
    toks = tokenize("Как настроить Docker compose для миграции и миграцию")
    assert "как" not in toks and "для" not in toks
    assert toks.count("миграц") == 2  # две формы → одна основа


def test_cluster_edge_cases():
    assert cluster([]).labels == []
    r = cluster(["один текст про docker"])
    assert r.labels == [0] and r.keywords[0]
    r = cluster(["и в на", "и в на", "и", "на"])  # пустой словарь
    assert r.labels == [0, 0, 0, 0]


def test_cluster_separates_obvious_topics():
    docker = [f"docker compose контейнер образ postgres сборка {i}" for i in range(6)]
    money = [f"dcf wacc оценка сделки синергии компания {i}" for i in range(6)]
    r = cluster(docker + money)
    assert len(set(r.labels[:6])) == 1 and len(set(r.labels[6:])) == 1
    assert r.labels[0] != r.labels[6]
    assert 2 <= len(r.keywords) <= 12


def test_cluster_is_deterministic():
    texts = [
        f"тема {w} пример текста {i}" for w in ("python", "финансы", "поездка") for i in range(5)
    ]
    assert cluster(texts).labels == cluster(texts).labels


def test_conversation_text_limits_body():
    assert len(conversation_text("T", ["x" * 10000], limit=100)) < 120


def _data():
    d1 = datetime(2026, 10, 5, tzinfo=UTC)
    d2 = datetime(2026, 11, 7, tzinfo=UTC)
    topics = [{"id": 1, "label": "docker · compose", "keywords": "docker"}]
    chats = [
        {
            "id": 10,
            "title": "A",
            "created_at": d1,
            "updated_at": d1,
            "message_count": 2,
            "topic_id": 1,
        },
        {
            "id": 11,
            "title": "B",
            "created_at": d2,
            "updated_at": d2,
            "message_count": 4,
            "topic_id": 1,
        },
        {
            "id": 12,
            "title": "C",
            "created_at": None,
            "updated_at": None,
            "message_count": 1,
            "topic_id": None,
        },
    ]
    files = [
        {"id": 1, "conversation_id": 10, "name": "compose.yaml", "size": 1},
        {"id": 2, "conversation_id": 11, "name": "Compose.yaml", "size": 1},
        {"id": 3, "conversation_id": 11, "name": "compose.yaml", "size": 1},
    ]
    return topics, chats, files


def test_graph_by_topic_shared_file_links_chats():
    g = build_graph("chatgpt", "ChatGPT", *_data())
    kinds = [n["data"]["kind"] for n in g["nodes"]]
    assert kinds.count("provider") == 1 and kinds.count("chat") == 3 and kinds.count("file") == 1
    assert "t:none" in {n["data"]["id"] for n in g["nodes"]}
    [f] = [n for n in g["nodes"] if n["data"]["kind"] == "file"]
    assert f["data"]["count"] == 2  # один файл связывает два чата
    ids = [e["data"]["id"] for e in g["edges"]]
    assert len(ids) == len(set(ids))
    node_ids = {n["data"]["id"] for n in g["nodes"]}
    assert all(
        e["data"]["source"] in node_ids and e["data"]["target"] in node_ids for e in g["edges"]
    )


def test_graph_by_month_and_date_filter():
    g = build_graph("claude", "Claude", *_data(), group="month")
    months = [n["data"]["label"] for n in g["nodes"] if n["data"]["kind"] == "month"]
    assert months == ["октябрь 2026", "ноябрь 2026", "без даты"]
    g = build_graph("claude", "Claude", *_data(), date_from="2026-11", date_to="2026-11")
    chats = [n["data"]["label"] for n in g["nodes"] if n["data"]["kind"] == "chat"]
    assert chats == ["B"]


def test_month_label():
    assert month_label("2026-01") == "январь 2026"


def test_graph_separates_user_and_generated_files():
    topics, chats, _ = _data()
    files = [
        {"id": 1, "conversation_id": 10, "name": "plan.md", "size": 1, "origin": "user"},
        {
            "id": 2,
            "conversation_id": 11,
            "name": "plan.md",
            "size": 1,
            "origin": "assistant",
            "has_content": True,
        },
        {
            "id": 3,
            "conversation_id": 10,
            "name": "plan.md",
            "size": 1,
            "origin": "assistant",
            "has_content": True,
        },
    ]
    g = build_graph("claude", "Claude", topics, chats, files)
    fnodes = {n["data"]["origin"]: n["data"] for n in g["nodes"] if n["data"]["kind"] == "file"}
    assert set(fnodes) == {"user", "assistant"}
    assert fnodes["assistant"]["content_ids"] == [2, 3] and fnodes["assistant"]["count"] == 2
    assert fnodes["user"]["content_ids"] == []


def test_graph_does_not_merge_generic_image_names():
    topics, chats, _ = _data()
    files = [
        {"id": 1, "conversation_id": 10, "name": "image-0-0.jpg", "size": 1, "origin": "user"},
        {"id": 2, "conversation_id": 11, "name": "image-0-0.jpg", "size": 1, "origin": "user"},
    ]
    g = build_graph("claude", "Claude", topics, chats, files)
    assert len([n for n in g["nodes"] if n["data"]["kind"] == "file"]) == 2
