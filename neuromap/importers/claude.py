"""Разбор conversations.json из выгрузки Claude."""

from __future__ import annotations

from pathlib import PurePosixPath

from . import Attachment, Conversation, Message, clean_text, finalize, parse_time

ARTIFACT_EXT = {
    "application/vnd.ant.code": "",
    "text/markdown": ".md",
    "text/html": ".html",
    "image/svg+xml": ".svg",
    "application/vnd.ant.react": ".jsx",
    "application/vnd.ant.mermaid": ".mmd",
}


def is_claude(item: dict) -> bool:
    return "chat_messages" in item and "uuid" in item


def _message_text(m: dict) -> str:
    text = m.get("text")
    if isinstance(text, str) and text.strip():
        return text
    parts = [
        c.get("text", "")
        for c in m.get("content") or []
        if isinstance(c, dict) and c.get("type") == "text"
    ]
    return "\n".join(p for p in parts if p)


def _artifacts(m: dict, known: dict[str, Attachment]) -> list[Attachment]:
    """Артефакты и файлы, созданные Claude в сообщении (блоки tool_use).

    artifacts: create/rewrite задают текст, update заменяет old_str на new_str в уже
    созданном — правится тот же объект, поэтому в чате остаётся итоговая версия.
    create_file: путь и текст файла.
    """
    new = []
    for block in m.get("content") or []:
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        inp = block.get("input") if isinstance(block.get("input"), dict) else {}
        if block.get("name") == "artifacts":
            art_id = str(inp.get("id") or inp.get("title") or "artifact")
            cmd = inp.get("command", "create")
            if cmd in ("create", "rewrite") or art_id not in known:
                mime = str(inp.get("type") or "")
                title = str(inp.get("title") or art_id)
                ext = ARTIFACT_EXT.get(mime, "")
                if mime == "application/vnd.ant.code" and inp.get("language"):
                    ext = "." + str(inp["language"]).lower()
                has_ext = (
                    bool(PurePosixPath(title).suffix) and " " not in PurePosixPath(title).suffix
                )
                name = title if has_ext or not ext else title + ext
                if art_id in known:
                    known[art_id].content = str(inp.get("content") or "")
                    known[art_id].size = 0
                else:
                    att = Attachment(name, mime, 0, "assistant", str(inp.get("content") or ""))
                    known[art_id] = att
                    new.append(att)
            elif cmd == "update":
                att = known[art_id]
                old, repl = str(inp.get("old_str") or ""), str(inp.get("new_str") or "")
                if old and att.content is not None:
                    att.content = att.content.replace(old, repl, 1)
                    att.size = 0
        elif block.get("name") in ("create_file", "Write") and (
            inp.get("path") or inp.get("file_path")
        ):
            path = str(inp.get("path") or inp.get("file_path"))
            text = str(inp.get("file_text") or inp.get("content") or "")
            if path in known:  # файл перезаписан — та же запись, новое содержимое
                known[path].content, known[path].size = text, 0
            else:
                att = Attachment(PurePosixPath(path).name, "", 0, "assistant", text)
                known[path] = att
                new.append(att)
        elif block.get("name") in ("Edit", "str_replace") and (
            inp.get("file_path") or inp.get("path")
        ):
            att = known.get(str(inp.get("file_path") or inp.get("path")))
            old = str(inp.get("old_string") or inp.get("old_str") or "")
            repl = str(inp.get("new_string") or inp.get("new_str") or "")
            if att is not None and old and att.content is not None:
                count = -1 if inp.get("replace_all") else 1
                att.content, att.size = att.content.replace(old, repl, count), 0
    return new


def parse_claude(doc: object) -> list[Conversation]:
    items = doc if isinstance(doc, list) else [doc]
    result = []
    for item in items:
        if not isinstance(item, dict) or not is_claude(item):
            continue
        messages = []
        known: dict[str, Attachment] = {}
        for m in item.get("chat_messages") or []:
            if not isinstance(m, dict):
                continue
            role = "user" if m.get("sender") == "human" else "assistant"
            files, names = [], set()
            for a in (m.get("attachments") or []) + (m.get("files") or []):
                if not isinstance(a, dict):
                    continue
                name = str(a.get("file_name") or a.get("name") or "").strip()
                if not name or name in names:
                    continue
                names.add(name)
                files.append(
                    Attachment(name, str(a.get("file_type") or ""), int(a.get("file_size") or 0))
                )
            if role == "assistant":
                files += _artifacts(m, known)
            text = clean_text(_message_text(m))
            if not text.strip() and not files:
                continue
            messages.append(Message(role, text, parse_time(m.get("created_at")), files))
        if not messages:  # пустой чат (в выгрузке бывают чаты без сообщений)
            continue
        result.append(
            finalize(
                Conversation(
                    external_id=str(item["uuid"]),
                    title=str(item.get("name") or ""),
                    created_at=parse_time(item.get("created_at")),
                    updated_at=parse_time(item.get("updated_at")),
                    messages=messages,
                )
            )
        )
    return result
