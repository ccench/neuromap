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
        data={"file": (BytesIO(b"hello"), "x.txt")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert "только файлы .zip и .json" in text(r)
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
