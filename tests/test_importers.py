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
    with pytest.raises(ImportErrorRu, match=r"\.zip, \.json и \.txt"):
        read_upload("a.pdf", b"x")
    with pytest.raises(ImportErrorRu, match="повреждён"):
        read_upload("a.zip", b"not a zip")
    with pytest.raises(ImportErrorRu, match="корректным JSON"):
        read_upload("a.json", b"{oops")
    with pytest.raises(ImportErrorRu, match="нет conversations.json"):
        read_upload("a.zip", _zip({"readme.md": b"hi"}))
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


TXT = (
    "User: Составь маршрут по Казани\n\n1. Кремль\n2. Баумана\n\n"
    "DeepSeek: **Маршрут**\n\nДень 1: Кремль.\nUser - это не метка\n\n"
    "User: а на второй день?\nDeepSeek: Свияжск."
)


def test_txt_speakers_and_multiline():
    from neuromap.importers.text import parse_text

    [c] = parse_text("Kazan_Trip_Plan.txt", TXT)
    assert c.title == "Kazan Trip Plan"
    assert [m.role for m in c.messages] == ["user", "assistant", "user", "assistant"]
    assert c.messages[0].text.endswith("2. Баумана")  # многострочная реплика
    assert "User - это не метка" in c.messages[1].text
    assert c.created_at is None and c.external_id.startswith("txt-")
    assert parse_text("a.txt", TXT)[0].external_id == parse_text("a.txt", TXT)[0].external_id


def test_txt_without_speakers_and_cp1251():
    with pytest.raises(ImportErrorRu, match="не найдены реплики"):
        read_upload("note.txt", "просто заметка".encode())
    fmt, [c] = read_upload("чат.txt", "User: привет\nDeepSeek: здравствуйте".encode("cp1251"))
    assert fmt == "text" and c.messages[1].text == "здравствуйте"


def test_txt_files_in_zip_get_file_dates():
    data = _zip(
        {
            "Chat_one.txt": TXT.encode(),
            "Chat_two.txt": b"User: q\nDeepSeek: a",
            "__MACOSX/._x.txt": b"\0",
        }
    )
    fmt, convs = read_upload("deepseek.zip", data)
    assert fmt == "text"
    assert sorted(c.title for c in convs) == ["Chat one", "Chat two"]
    assert all(c.created_at is not None for c in convs)


def test_sample_txt():
    fmt, [c] = read_upload(
        "Маршрут_по_Казани_на_выходные.txt",
        (SAMPLES / "Маршрут_по_Казани_на_выходные.txt").read_bytes(),
    )
    assert fmt == "text" and len(c.messages) == 4


def test_claude_artifacts_create_update_and_create_file():
    def tool(name, **inp):
        return {"type": "tool_use", "name": name, "input": inp}

    doc = [
        {
            "uuid": "a1",
            "name": "Скрипт",
            "chat_messages": [
                {"sender": "human", "text": "напиши compose"},
                {
                    "sender": "assistant",
                    "text": "Готово",
                    "content": [
                        {"type": "text", "text": "Готово"},
                        tool(
                            "artifacts",
                            id="c",
                            command="create",
                            title="compose",
                            type="application/vnd.ant.code",
                            language="YAML",
                            content="image: old",
                        ),
                    ],
                },
                {"sender": "human", "text": "поменяй образ"},
                {
                    "sender": "assistant",
                    "text": "Поменял",
                    "content": [
                        tool("artifacts", id="c", command="update", old_str="old", new_str="new"),
                        tool(
                            "create_file",
                            path="/mnt/user-data/outputs/report.md",
                            file_text="# Отчёт",
                        ),
                    ],
                },
            ],
        }
    ]
    [c] = parse_claude(doc)
    gen = {a.name: a for a in c.attachments if a.origin == "assistant"}
    assert set(gen) == {"compose.yaml", "report.md"}
    assert gen["compose.yaml"].content == "image: new"  # итоговая версия после update
    assert gen["compose.yaml"].size == len("image: new")


def test_chatgpt_generated_files():
    def node(nid, parent, msg):
        return {"id": nid, "parent": parent, "children": [], "message": msg}

    canvas = json.dumps({"name": "Эссе", "type": "document", "content": "Черновик эссе"})
    update = json.dumps({"updates": [{"pattern": "Черновик", "replacement": "Чистовик $1 \\\\1"}]})
    msgs = [
        (
            "u",
            {
                "author": {"role": "user"},
                "content": {"content_type": "text", "parts": ["нарисуй и напиши"]},
            },
        ),
        (
            "t",
            {
                "author": {"role": "tool", "name": "dalle.text2im"},
                "content": {
                    "content_type": "multimodal_text",
                    "parts": [
                        {
                            "content_type": "image_asset_pointer",
                            "asset_pointer": "file-service://file-ABCDEFGH",
                            "size_bytes": 5,
                        }
                    ],
                },
            },
        ),
        (
            "c",
            {
                "author": {"role": "assistant"},
                "recipient": "canmore.create_textdoc",
                "content": {"content_type": "code", "text": canvas},
            },
        ),
        (
            "p",
            {
                "author": {"role": "assistant"},
                "recipient": "python",
                "content": {"content_type": "code", "text": "df.to_excel('a.xlsx')"},
            },
        ),
        (
            "up",
            {
                "author": {"role": "assistant"},
                "recipient": "canmore.update_textdoc",
                "content": {"content_type": "code", "text": update},
            },
        ),
        (
            "a",
            {
                "author": {"role": "assistant"},
                "content": {
                    "content_type": "text",
                    "parts": ["Вот [файл](sandbox:/mnt/data/a.xlsx)"],
                },
            },
        ),
    ]
    mapping, parent = {"r": {"id": "r", "message": None, "parent": None, "children": []}}, "r"
    for nid, msg in msgs:
        mapping[nid] = node(nid, parent, msg)
        mapping[parent]["children"].append(nid)
        parent = nid
    [c] = parse_chatgpt([{"id": "g", "title": "T", "mapping": mapping, "current_node": parent}])
    assert [m.role for m in c.messages] == ["user", "assistant"]  # вызовы инструментов не сообщения
    assert "df.to_excel" not in c.messages[1].text
    gen = {a.name: a for a in c.attachments}
    assert all(a.origin == "assistant" for a in gen.values())
    content = gen["Эссе"].content
    assert content.startswith("Чистовик $1 ") and content.endswith(" эссе")  # без подстановок
    assert "a.xlsx" in gen and any(n.startswith("изображение") for n in gen)


def test_chatgpt_tool_image_without_following_answer():
    mapping = {
        "r": {"id": "r", "message": None, "parent": None, "children": ["u"]},
        "u": {
            "id": "u",
            "parent": "r",
            "children": ["t"],
            "message": {
                "author": {"role": "user"},
                "content": {"content_type": "text", "parts": ["кот"]},
            },
        },
        "t": {
            "id": "t",
            "parent": "u",
            "children": [],
            "message": {
                "author": {"role": "tool"},
                "content": {
                    "content_type": "multimodal_text",
                    "parts": [{"content_type": "image_asset_pointer", "asset_pointer": "x"}],
                },
            },
        },
    }
    [c] = parse_chatgpt([{"id": "i", "mapping": mapping, "current_node": "t"}])
    assert (
        c.messages[-1].role == "assistant" and c.messages[-1].attachments[0].origin == "assistant"
    )


def test_claude_empty_chats_skipped_and_placeholders_removed():
    stub = "\n```\nThis block is not supported on your current device yet.\n```\n"
    doc = [
        {"uuid": "e1", "name": "", "chat_messages": []},
        {
            "uuid": "e2",
            "name": "",
            "chat_messages": [
                {"sender": "assistant", "text": stub},
                {"sender": "human", "text": "Вопрос про CMake"},
                {"sender": "assistant", "text": stub + "Ответ"},
            ],
        },
    ]
    [c] = parse_claude(doc)
    assert [m.role for m in c.messages] == ["user", "assistant"]
    assert c.messages[1].text == "Ответ" and c.title == "Вопрос про CMake"


def test_generic_names():
    from neuromap.importers import is_generic_name

    assert is_generic_name("image-0-0.jpg") and is_generic_name("image.png")
    assert is_generic_name("изображение ABCD1234") and is_generic_name("Pasted image 2.png")
    assert not is_generic_name("compose.yaml") and not is_generic_name("images_report.pdf")


def test_claude_write_edit_tools_and_textless_chat_title():
    def tool(name, **inp):
        return {"type": "tool_use", "name": name, "input": inp}

    doc = [
        {
            "uuid": "w1",
            "name": "",
            "created_at": "2026-12-01T10:00:00Z",
            "chat_messages": [
                {
                    "sender": "human",
                    "text": "",
                    "files": [{"file_uuid": "f", "file_name": "photo.jpeg"}],
                },
                {
                    "sender": "assistant",
                    "text": "",
                    "content": [
                        tool("Write", file_path="/home/x/app.py", content="print('a')\nprint('a')"),
                        tool(
                            "Edit", file_path="/home/x/app.py", old_string="'a'", new_string="'b'"
                        ),
                        tool("Edit", file_path="/home/x/other.py", old_string="x", new_string="y"),
                    ],
                },
                {"sender": "human", "text": "", "files": [{"file_uuid": "g", "file_name": None}]},
            ],
        },
        {"uuid": "w2", "name": "", "chat_messages": [{"sender": "human", "text": ""}]},
    ]
    [c] = parse_claude(doc)  # второй чат без текста и файлов пропущен
    assert c.title == "Чат от 01.12.2026"
    files = {a.name: a for a in c.attachments}
    assert files["photo.jpeg"].origin == "user"
    assert files["app.py"].origin == "assistant"
    assert files["app.py"].content == "print('b')\nprint('a')"  # Edit заменяет первое вхождение
    assert "other.py" not in files
