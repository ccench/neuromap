import io
import json
import zipfile
from pathlib import Path

import pytest

from neuromap.importers import ImportErrorRu, parse_time
from neuromap.importers.archive import read_upload
from neuromap.importers.chatgpt import parse_chatgpt
from neuromap.importers.claude import parse_claude
from neuromap.importers.generic import parse_generic

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _gpt_conv(branching: bool = False) -> dict:
    mapping = {
        "r": {"id": "r", "message": None, "parent": None, "children": ["s"]},
        "s": {
            "id": "s",
            "parent": "r",
            "children": ["u"],
            "message": {
                "author": {"role": "system"},
                "content": {"content_type": "text", "parts": ["sys"]},
            },
        },
        "u": {
            "id": "u",
            "parent": "s",
            "children": ["a1", "a2"] if branching else ["a2"],
            "message": {
                "author": {"role": "user"},
                "create_time": 1765000000,
                "content": {"content_type": "text", "parts": ["Привет, вопрос про Docker"]},
                "metadata": {"attachments": [{"name": "compose.yaml", "size": 120}]},
            },
        },
        "a2": {
            "id": "a2",
            "parent": "u",
            "children": [],
            "message": {
                "author": {"role": "assistant"},
                "create_time": 1765000100,
                "content": {"content_type": "text", "parts": ["Основной ответ"]},
            },
        },
    }
    if branching:
        mapping["a1"] = {
            "id": "a1",
            "parent": "u",
            "children": [],
            "message": {
                "author": {"role": "assistant"},
                "create_time": 1765000050,
                "content": {"content_type": "text", "parts": ["Старая ветка"]},
            },
        }
    return {
        "id": "c1",
        "title": "Docker",
        "create_time": 1765000000.5,
        "update_time": 1765000100,
        "mapping": mapping,
        "current_node": "a2",
    }


def test_parse_time_variants():
    assert parse_time(1765000000).year == 2025
    assert parse_time(1765000000000) == parse_time(1765000000)
    assert parse_time("2026-12-01T10:00:00Z").tzinfo is not None
    assert parse_time("2026-12-01T10:00:00").tzinfo is not None
    assert parse_time("мусор") is None
    assert parse_time(None) is None
    assert parse_time(True) is None


def test_chatgpt_main_branch_and_attachments():
    [c] = parse_chatgpt([_gpt_conv(branching=True)])
    assert c.external_id == "c1"
    assert [m.role for m in c.messages] == ["user", "assistant"]  # system пропущен
    assert c.messages[1].text == "Основной ответ"  # не старая ветка
    assert [a.name for a in c.attachments] == ["compose.yaml"]
    assert c.created_at < c.updated_at


def test_chatgpt_without_current_node_takes_latest_leaf():
    conv = _gpt_conv(branching=True)
    conv["current_node"] = None
    [c] = parse_chatgpt([conv])
    assert c.messages[-1].text == "Основной ответ"


def test_chatgpt_image_part_is_attachment():
    conv = _gpt_conv()
    conv["mapping"]["u"]["message"]["content"] = {
        "content_type": "multimodal_text",
        "parts": [
            {
                "content_type": "image_asset_pointer",
                "asset_pointer": "file-service://file-ABCDEFGH12",
                "size_bytes": 99,
            },
            "что на фото?",
        ],
    }
    [c] = parse_chatgpt([conv])
    names = [a.name for a in c.attachments]
    assert any(n.startswith("изображение") for n in names)
    assert c.messages[0].text == "что на фото?"


def test_claude_messages_and_files_dedup():
    doc = [
        {
            "uuid": "x1",
            "name": "",
            "created_at": "2026-11-01T10:00:00Z",
            "updated_at": "2026-11-01T11:00:00Z",
            "chat_messages": [
                {
                    "sender": "human",
                    "text": "",
                    "content": [{"type": "text", "text": "Как посчитать WACC?"}],
                    "created_at": "2026-11-01T10:00:00Z",
                    "attachments": [{"file_name": "dcf.xlsx", "file_size": 10}],
                    "files": [{"file_name": "dcf.xlsx"}],
                },
                {"sender": "assistant", "text": "Так-то", "created_at": "2026-11-01T10:01:00Z"},
            ],
        }
    ]
    [c] = parse_claude(doc)
    assert c.title == "Как посчитать WACC?"  # пустое имя → первая реплика
    assert [a.name for a in c.attachments] == ["dcf.xlsx"]
    assert c.messages[0].role == "user"


def test_generic_deepseek_api_shape_and_hash_id():
    doc = {
        "data": {
            "biz_data": {
                "chat_session": {"id": "d1", "title": "T", "inserted_at": 1765000000},
                "chat_messages": [
                    {"role": "USER", "content": "q", "inserted_at": 1765000000},
                    {"role": "ASSISTANT", "content": "a"},
                ],
            }
        }
    }
    [c] = parse_generic(doc)
    assert c.external_id == "d1" and c.messages[0].role == "user"
    no_id = [{"title": "X", "messages": [{"role": "user", "content": "один"}]}]
    first = parse_generic(no_id)[0].external_id
    assert first.startswith("h-") and first == parse_generic(no_id)[0].external_id


def test_generic_skips_empty_chats():
    assert parse_generic([{"title": "пусто", "messages": []}]) == []


def test_read_upload_rejects_bad_inputs():
    with pytest.raises(ImportErrorRu, match="zip и .json"):
        read_upload("a.txt", b"x")
    with pytest.raises(ImportErrorRu, match="повреждён"):
        read_upload("a.zip", b"not a zip")
    with pytest.raises(ImportErrorRu, match="корректным JSON"):
        read_upload("a.json", b"{oops")
    with pytest.raises(ImportErrorRu, match="нет conversations.json"):
        read_upload("a.zip", _zip({"readme.txt": b"hi"}))
    with pytest.raises(ImportErrorRu, match="ни одного чата"):
        read_upload("a.json", b"[]")


def test_zip_bomb_rejected(monkeypatch):
    from neuromap.importers import archive

    monkeypatch.setattr(archive, "MAX_UNPACKED", 1000)
    data = _zip({"conversations.json": b" " * 5000 + b"[]"})
    with pytest.raises(ImportErrorRu, match="300 МБ"):
        read_upload("a.zip", data)


def test_read_upload_zip_prefers_conversations_and_merges_parts():
    part = json.dumps([_gpt_conv()]).encode()
    other = _gpt_conv()
    other["id"] = "c2"
    data = _zip(
        {
            "conversations-000.json": part,
            "conversations-001.json": json.dumps([other]).encode(),
            "user.json": b"{}",
        }
    )
    fmt, convs = read_upload("export.zip", data)
    assert fmt == "chatgpt" and {c.external_id for c in convs} == {"c1", "c2"}


@pytest.mark.parametrize(
    ("name", "fmt", "count"),
    [
        ("chatgpt_export.zip", "chatgpt", 39),
        ("claude_export.zip", "claude", 30),
        ("deepseek_export.json", "generic", 20),
    ],
)
def test_samples(name, fmt, count):
    got_fmt, convs = read_upload(name, (SAMPLES / name).read_bytes())
    assert got_fmt == fmt
    assert len(convs) == count
    assert all(c.created_at and c.messages for c in convs)
