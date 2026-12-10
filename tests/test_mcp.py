"""Файлы из Claude через MCP: токены, API, хранение, скачивание, изоляция, сам MCP-сервер."""

import asyncio
import base64
import importlib.util
import re
from pathlib import Path

import pytest

from neuromap.extensions import db
from neuromap.models import ApiToken, Attachment, Conversation
from tests.conftest import register, text, upload

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def new_token(client) -> str:
    resp = client.post("/connect/tokens")
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
    return re.search(r"nm_[A-Za-z0-9_-]{20,}", resp.get_data(as_text=True)).group(0)


def save(client, token, **body):
    body.setdefault("chat_title", "Отчёт по продажам")
    return client.post("/api/mcp/files", json=body, headers={"Authorization": f"Bearer {token}"})


def test_token_shown_once_and_stored_as_hash(logged):
    token = new_token(logged)
    assert token not in text(logged.get("/connect"))
    assert token[:10] in text(logged.get("/connect"))
    row = db.session.query(ApiToken).one()
    assert row.token_hash != token and len(row.token_hash) == 64
    assert "claude_desktop_config.json" in text(logged.get("/connect"))


def test_api_requires_valid_token(logged):
    assert logged.post("/api/mcp/files", json={}).status_code == 401
    assert save(logged, "nm_wrong", filename="a.txt", content="x").status_code == 401
    token = new_token(logged)
    row = db.session.query(ApiToken).one()
    logged.post(f"/connect/tokens/{row.id}/delete")
    assert save(logged, token, filename="a.txt", content="x").status_code == 401


def test_save_text_file_creates_chat_and_graph(logged):
    token = new_token(logged)
    resp = save(
        logged, token, filename="report.md", content="# Продажи\nрост 12%",
        user_request="Сделай отчёт по продажам", description="Отчёт в Markdown",
    )  # fmt: skip
    assert resp.status_code == 201, resp.get_json()
    data = resp.get_json()
    assert data["new_chat"] and data["download_url"].endswith(f"/files/{data['id']}/download")
    again = save(logged, token, filename="data.csv", content="month,sum\n1,10\n")
    assert again.get_json()["new_chat"] is False
    conv = db.session.query(Conversation).one()
    assert conv.external_id.startswith("mcp:") and conv.message_count == 4
    tree = logged.get("/api/tree/claude").get_json()
    chats = [c for t in tree["topics"] for s in t["subtopics"] for c in s["chats"]] + [
        c for t in tree["topics"] for c in t.get("chats", [])
    ]
    chat = next(c for c in chats if c["id"] == conv.id)
    assert chat["prompts"] == 2 and chat["files"] == 2
    card = logged.get(f"/api/chat/{conv.id}").get_json()
    assert card["messages"][0]["text"] == "Сделай отчёт по продажам"
    f = card["messages"][1]["files"][0]
    assert f["origin"] == "assistant" and f["has_content"] and f["has_blob"]
    assert logged.get(f"/api/file/{f['id']}").get_json()["content"].startswith("# Продажи")
    assert "Подключить Claude" in text(logged.get("/sources"))


def test_download_is_safe_attachment(logged):
    token = new_token(logged)
    fid = save(logged, token, filename="page.html", content="<script>alert(1)</script>").get_json()[
        "id"
    ]
    resp = logged.get(f"/files/{fid}/download")
    assert resp.status_code == 200
    assert resp.data == b"<script>alert(1)</script>"
    assert resp.mimetype == "application/octet-stream"
    assert resp.headers["Content-Disposition"].startswith("attachment")
    assert "page.html" in resp.headers["Content-Disposition"]
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert "sandbox" in resp.headers["Content-Security-Policy"]
    assert logged.get(f"/files/{fid}/preview").status_code == 404  # HTML не показываем


def test_binary_files_preview_and_limits(app, logged):
    token = new_token(logged)
    png = save(
        logged, token, filename="chart.png", content=base64.b64encode(PNG).decode(),
        encoding="base64",
    ).get_json()  # fmt: skip
    att = db.session.get(Attachment, png["id"])
    assert att.content is None and att.size == len(PNG) and att.mime == "image/png"
    prev = logged.get(f"/files/{png['id']}/preview")
    assert prev.status_code == 200 and prev.mimetype == "image/png" and prev.data == PNG
    xlsx = save(
        logged, token, filename="t.xlsx", content=base64.b64encode(b"PK\x03\x04\xff\xfe").decode(),
        encoding="base64",
    ).get_json()  # fmt: skip
    assert db.session.get(Attachment, xlsx["id"]).content is None
    assert logged.get(f"/files/{xlsx['id']}/download").data == b"PK\x03\x04\xff\xfe"
    bad = save(logged, token, filename="x.bin", content="не base64!", encoding="base64")
    assert bad.status_code == 400 and "base64" in bad.get_json()["error"]
    assert save(logged, token, filename="x.txt", content="").status_code == 400
    app.config["MCP_MAX_FILE"] = 10
    assert save(logged, token, filename="big.txt", content="x" * 11).status_code == 413
    app.config["MCP_MAX_FILE"] = 1000
    app.config["MCP_QUOTA"] = len(PNG) + 6 + 5
    assert save(logged, token, filename="q.txt", content="x" * 6).status_code == 413


def test_filename_cannot_escape_storage(app, logged):
    token = new_token(logged)
    fid = save(logged, token, filename="../../etc/passwd", content="x").get_json()["id"]
    att = db.session.get(Attachment, fid)
    assert att.name == "passwd"
    assert re.fullmatch(r"\d+/[0-9a-f]{32}", att.storage_path)
    assert (Path(app.config["FILES_DIR"]) / att.storage_path).is_file()


def test_foreign_files_are_404(client):
    register(client, "alice")
    fid = save(client, new_token(client), filename="secret.txt", content="s").get_json()["id"]
    alice_token = db.session.query(ApiToken).one()
    client.post("/logout")
    register(client, "bob")
    for url in (f"/files/{fid}/download", f"/files/{fid}/preview", f"/api/file/{fid}"):
        assert client.get(url).status_code == 404
    assert client.post(f"/connect/tokens/{alice_token.id}/delete").status_code == 404
    bob = new_token(client)
    save(client, bob, filename="bob.txt", content="b", chat_title="Отчёт по продажам")
    assert db.session.query(Conversation).count() == 2  # одинаковые названия — разные чаты
    titles = client.get("/api/mcp/chats", headers={"Authorization": f"Bearer {bob}"}).get_json()
    assert [c["files"] for c in titles["chats"]] == [1]


def test_reimport_keeps_mcp_files_and_delete_removes_them(app, logged):
    token = new_token(logged)
    fid = save(logged, token, filename="plan.md", content="план").get_json()["id"]
    path = Path(app.config["FILES_DIR"]) / db.session.get(Attachment, fid).storage_path
    upload(logged, "claude", "claude_export.zip")
    upload(logged, "claude", "claude_export.zip")
    assert db.session.get(Attachment, fid) is not None and path.is_file()
    assert db.session.query(Conversation).count() == 31
    logged.post("/sources/claude/delete")
    assert db.session.get(Attachment, fid) is None and not path.exists()


# ---------- сам MCP-сервер ----------
@pytest.fixture()
def server(monkeypatch, logged):
    spec = importlib.util.spec_from_file_location(
        "neuromap_mcp", Path(__file__).resolve().parent.parent / "mcp_server/neuromap_mcp.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    token = new_token(logged)
    monkeypatch.setenv("NEUROMAP_TOKEN", token)

    def fake_request(method, path, body=None):  # вместо HTTP — тестовый клиент Flask
        headers = {"Authorization": f"Bearer {token}"}
        resp = logged.open(path, method=method, json=body, headers=headers)
        if resp.status_code >= 400:
            raise RuntimeError(f"Нейрокарта ответила {resp.status_code}")
        return resp.get_json()

    monkeypatch.setattr(mod, "_request", fake_request)
    return mod


def test_mcp_server_tools_and_consent_instructions(server):
    tools = {t.name: t for t in asyncio.run(server.mcp.list_tools())}
    assert set(tools) == {"save_file", "list_chats"}
    assert "согласи" in tools["save_file"].description
    assert tools["save_file"].annotations.readOnlyHint is False
    assert tools["list_chats"].annotations.readOnlyHint is True
    assert "согласия" in server.INSTRUCTIONS


def test_mcp_server_saves_text_and_local_file(server, tmp_path, monkeypatch):
    out = server.save_file(filename="notes.md", chat_title="Курсовая", content="# Итоги")
    assert "Сохранено в Нейрокарту: notes.md" in out and "новый чат" in out
    allowed = tmp_path / "Downloads"
    allowed.mkdir()
    (allowed / "chart.png").write_bytes(PNG)
    monkeypatch.setenv("NEUROMAP_ALLOWED_DIRS", str(allowed))
    out = server.save_file(
        filename="", chat_title="Курсовая", local_path=str(allowed / "chart.png")
    )
    assert "chart.png" in out and "новый" not in out
    att = db.session.query(Attachment).filter_by(name="chart.png").one()
    assert att.mime == "image/png" and att.size == len(PNG)
    secret = tmp_path / "secret.txt"
    secret.write_text("x")
    with pytest.raises(RuntimeError, match="вне разрешённых"):
        server.save_file(filename="s.txt", chat_title="Курсовая", local_path=str(secret))
    assert "Курсовая — файлов: 2" in server.list_chats("курс")


def test_mcp_server_needs_token(server, monkeypatch):
    monkeypatch.delenv("NEUROMAP_TOKEN")
    with pytest.raises(RuntimeError, match="NEUROMAP_TOKEN"):
        server._config()
