"""Разбор conversations.json из выгрузки Claude."""

from __future__ import annotations

from . import Attachment, Conversation, Message, finalize, parse_time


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


def parse_claude(doc: object) -> list[Conversation]:
    items = doc if isinstance(doc, list) else [doc]
    result = []
    for item in items:
        if not isinstance(item, dict) or not is_claude(item):
            continue
        messages = []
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
            text = _message_text(m)
            if not text.strip() and not files:
                continue
            messages.append(Message(role, text, parse_time(m.get("created_at")), files))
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
