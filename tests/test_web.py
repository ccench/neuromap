from io import BytesIO

from neuromap import create_app
from neuromap.extensions import db
from neuromap.models import Attachment, Conversation, Message, Topic, User
from tests.conftest import register, text, upload


def test_health_and_metrics(client):
    assert client.get("/health").get_json() == {"status": "ok"}
    m = client.get("/metrics").get_data(as_text=True)
    assert "neuromap_conversations_total 0" in m


def test_app_requires_secret_key():
    import pytest

    with pytest.raises(RuntimeError):
        create_app({"SECRET_KEY": ""})


def test_security_headers(client):
    r = client.get("/login")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]


def test_pages_require_login(client):
    assert client.get("/sources").status_code == 302
    assert client.get("/api/graph/chatgpt").status_code == 302


def test_register_validation(client):
    assert register(client, "a", "password123").status_code == 400
    assert register(client, "alice", "short").status_code == 400
    r = client.post(
        "/register", data={"username": "alice", "password": "password123", "password2": "x"}
    )
    assert "не совпадают" in text(r)
    assert register(client).status_code == 302
    client.post("/logout")
    assert register(client).status_code == 400  # логин занят


def test_password_hashed_and_lockout(client, app):
    register(client)
    client.post("/logout")
    user = db.session.scalar(db.select(User))
    assert user.password_hash != "password123" and user.password_hash.startswith("scrypt")
    for _ in range(5):
        r = client.post("/login", data={"username": "alice", "password": "wrong"})
        assert r.status_code == 401 and "Неверный логин или пароль" in text(r)
    r = client.post("/login", data={"username": "alice", "password": "password123"})
    assert r.status_code == 429  # заблокирован даже с верным паролем


def test_login_ok_and_safe_next(client):
    register(client)
    client.post("/logout")
    r = client.post("/login?next=//evil.com", data={"username": "alice", "password": "password123"})
    assert r.status_code == 302 and r.headers["Location"] == "/sources"


def test_upload_sources_and_reupload_without_duplicates(logged):
    r = upload(logged, "chatgpt", "chatgpt_export.zip")
    assert "добавлено 39" in text(r)
    assert "39 чатов" in text(logged.get("/sources"))
    r = upload(logged, "chatgpt", "chatgpt_export.zip")
    assert "добавлено 0, обновлено 0, без изменений 39" in text(r)
    assert db.session.scalar(db.select(db.func.count(Conversation.id))) == 39
    assert db.session.scalar(db.select(db.func.count(Topic.id))) >= 2


def test_upload_wrong_provider_and_bad_file(logged):
    r = upload(logged, "claude", "chatgpt_export.zip")
    assert "Похоже, это выгрузка ChatGPT" in text(r)
    r = logged.post(
        "/sources/claude/upload",
        data={"file": (BytesIO(b"hello"), "x.pdf")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "только файлы .zip, .json и .txt" in text(r)
    assert logged.post("/sources/unknown/upload").status_code == 404


def test_upload_too_large(app, logged):
    app.config["MAX_CONTENT_LENGTH"] = 100
    r = logged.post(
        "/sources/claude/upload",
        data={"file": (BytesIO(b"x" * 1000), "a.json")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "больше 50 МБ" in text(r)


def test_deepseek_txt_import_and_reupload(logged):
    assert "добавлено 1" in text(upload(logged, "deepseek", "Маршрут_по_Казани_на_выходные.txt"))
    assert "без изменений 1" in text(
        upload(logged, "deepseek", "Маршрут_по_Казани_на_выходные.txt")
    )
    g = logged.get("/api/graph/deepseek").get_json()
    [chat] = [n for n in g["nodes"] if n["data"]["kind"] == "chat"]
    assert chat["data"]["label"] == "Маршрут по Казани на выходные"


def test_deepseek_and_claude_import(logged):
    assert "добавлено 20" in text(upload(logged, "deepseek", "deepseek_export.json"))
    assert "добавлено 30" in text(upload(logged, "claude", "claude_export.zip"))


def test_graph_api_and_chat_card(logged):
    upload(logged, "claude", "claude_export.zip")
    assert logged.get("/graph/claude").status_code == 200
    g = logged.get("/api/graph/claude").get_json()
    kinds = {n["data"]["kind"] for n in g["nodes"]}
    assert {"provider", "topic", "chat", "file"} <= kinds
    g = logged.get("/api/graph/claude?group=month&from=2026-09&to=2026-10").get_json()
    assert all(n["data"]["kind"] != "topic" for n in g["nodes"])
    assert logged.get("/api/graph/claude?from=bad").status_code == 400
    chat = next(n for n in g["nodes"] if n["data"]["kind"] == "chat")
    card = logged.get(f"/api/chat/{chat['data']['db_id']}").get_json()
    assert card["messages"] and card["provider"] == "Claude"
    assert logged.get("/api/chat/999999").status_code == 404


def test_graph_without_data_redirects(logged):
    r = logged.get("/graph/chatgpt", follow_redirects=True)
    assert "Сначала загрузите выгрузку ChatGPT" in text(r)
    assert logged.get("/api/graph/chatgpt").status_code == 404


def test_foreign_chat_is_404(client):
    register(client, "alice")
    upload(client, "claude", "claude_export.zip")
    chat_id = db.session.scalar(db.select(Conversation.id))
    client.post("/logout")
    register(client, "bob")
    assert client.get(f"/api/chat/{chat_id}").status_code == 404
    assert client.get("/api/graph/claude").status_code == 404


def test_delete_cascades(logged):
    upload(logged, "claude", "claude_export.zip")
    r = logged.post("/sources/claude/delete", follow_redirects=True)
    assert "удалены" in text(r)
    for model in (Conversation, Message, Attachment, Topic):
        assert db.session.scalar(db.select(db.func.count(model.id))) == 0


def test_csrf_enforced():
    app = create_app({"TESTING": True, "SECRET_KEY": "t", "SQLALCHEMY_DATABASE_URI": "sqlite://"})
    with app.app_context():
        db.create_all()
        c = app.test_client()
        r = c.post(
            "/register",
            data={"username": "zed", "password": "password123", "password2": "password123"},
        )
        assert r.status_code == 400
        db.drop_all()


def test_generated_file_content_api(client):
    register(client, "alice")
    upload(client, "claude", "claude_export.zip")
    g = client.get("/api/graph/claude").get_json()
    gen = [
        n["data"]
        for n in g["nodes"]
        if n["data"]["kind"] == "file" and n["data"]["origin"] == "assistant"
    ]
    assert gen and all(d["content_ids"] for d in gen)
    fid = gen[0]["content_ids"][0]
    f = client.get(f"/api/file/{fid}").get_json()
    assert f["origin"] == "assistant" and f["content"] and f["chat_title"]
    card = client.get(f"/api/chat/{f['chat_id']}").get_json()
    assert any(x["origin"] == "assistant" and x["has_content"] for x in card["files"])
    user_file = db.session.scalar(db.select(Attachment.id).where(Attachment.origin == "user"))
    assert client.get(f"/api/file/{user_file}").status_code == 404  # содержимого нет
    client.post("/logout")
    register(client, "bob")
    assert client.get(f"/api/file/{fid}").status_code == 404  # чужой файл


def test_reupload_detects_new_files(logged):
    import json
    from io import BytesIO

    conv = {
        "title": "T",
        "id": "x1",
        "updated_at": "2026-12-01T10:00:00Z",
        "messages": [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}],
    }

    def send(doc):
        payload = BytesIO(json.dumps([doc]).encode())
        return logged.post(
            "/sources/deepseek/upload",
            data={"file": (payload, "d.json")},
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    send(conv)
    conv["messages"][1]["files"] = [{"name": "result.csv"}]
    assert "обновлено 1" in text(send(conv))


def test_reupload_removes_empty_chats(logged, app):
    from neuromap.services import get_or_create_source

    src = get_or_create_source(db.session.scalar(db.select(User.id)), "claude")
    db.session.add(Conversation(source=src, external_id="empty", title="Без названия"))
    db.session.commit()
    upload(logged, "claude", "claude_export.zip")
    titles = db.session.scalars(db.select(Conversation.title)).all()
    assert "Без названия" not in titles and len(titles) == 30


def test_tree_api_subtopics_and_counts(logged):
    upload(logged, "chatgpt", "chatgpt_export.zip")
    t = logged.get("/api/tree/chatgpt").get_json()
    assert t["provider"]["count"] == 39
    assert sum(x["count"] for x in t["topics"]) == 39
    with_subs = [x for x in t["topics"] if x["subtopics"]]
    assert with_subs  # крупные темы делятся на подтемы
    for x in with_subs:
        assert sum(s["count"] for s in x["subtopics"]) == x["count"]
        parent_words = set(x["label"].split(" · "))
        for s in x["subtopics"]:
            assert not parent_words & set(s["label"].split(" · "))  # без слов родительской темы
            assert all({"prompts", "files", "title"} <= set(c) for c in s["chats"])
    assert db.session.scalar(
        db.select(db.func.count(Topic.id)).where(Topic.parent_id.is_(None))
    ) == len(t["topics"])
    assert logged.get("/api/tree/chatgpt?from=bad").status_code == 400
    assert logged.get("/api/tree/claude").status_code == 404
