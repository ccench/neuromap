"""Разбор DeepSeek (JSON расширений-экспортёров) и универсального формата.

Универсальный формат Нейрокарты:
[{"id": "...", "title": "...", "created_at": "...", "updated_at": "...",
  "messages": [{"role": "user", "content": "...", "created_at": "...",
                "files": [{"name": "a.pdf", "size": 123}]}]}]
Также понимается форма веб-API DeepSeek: {"chat_session": {...}, "chat_messages": [...]}.
"""

from __future__ import annotations

import hashlib
import json

from . import Attachment, Conversation, Message, finalize, parse_time

USER_ROLES = {"user", "human", "you"}


def _first(d: dict, *keys: str) -> object:
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return None


def _unwrap(doc: object) -> list[dict]:
    if isinstance(doc, dict):
        for path in (("data", "biz_data"), ("biz_data",)):
            cur: object = doc
            for k in path:
                cur = cur.get(k) if isinstance(cur, dict) else None
            if isinstance(cur, dict):
                doc = cur
                break
        for key in ("conversations", "chats", "sessions"):
            if isinstance(doc.get(key), list):
                return [x for x in doc[key] if isinstance(x, dict)]
        return [doc]
    if isinstance(doc, list):
        return [x for x in doc if isinstance(x, dict)]
    return []


def _content(m: dict) -> str:
    c = _first(m, "content", "text", "message")
    if isinstance(c, list):
        return "\n".join(
            str(x.get("text", "")) if isinstance(x, dict) else str(x) for x in c
        ).strip()
    if isinstance(c, dict):
        return str(c.get("text") or c.get("content") or "")
    return str(c or "")


def _files(m: dict) -> list[Attachment]:
    out = []
    for f in m.get("files") or m.get("attachments") or []:
        if isinstance(f, str):
            out.append(Attachment(f))
        elif isinstance(f, dict):
            name = _first(f, "file_name", "name", "filename")
            if name:
                size = _first(f, "file_size", "size") or 0
                mime = _first(f, "mime", "file_type", "type") or ""
                out.append(Attachment(str(name), str(mime), int(size)))
    return out


def parse_generic(doc: object) -> list[Conversation]:
    result = []
    for item in _unwrap(doc):
        session = item.get("chat_session") if isinstance(item.get("chat_session"), dict) else item
        raw_msgs = _first(item, "chat_messages", "messages", "history") or []
        if not isinstance(raw_msgs, list):
            continue
        messages = []
        for m in raw_msgs:
            if not isinstance(m, dict):
                continue
            role_raw = str(_first(m, "role", "sender", "author") or "").lower()
            role = "user" if role_raw in USER_ROLES else "assistant"
            text, files = _content(m), _files(m)
            if not text.strip() and not files:
                continue
            ts = parse_time(_first(m, "created_at", "inserted_at", "create_time", "timestamp"))
            messages.append(Message(role, text, ts, files))
        if not messages:
            continue
        ext = _first(session, "id", "uuid", "chat_id", "conversation_id")
        if ext is None:  # стабильный id по содержимому, чтобы повторная загрузка не дублировала
            basis = json.dumps([m.text[:200] for m in messages[:3]], ensure_ascii=False)
            ext = "h-" + hashlib.sha256(basis.encode()).hexdigest()[:16]
        result.append(
            finalize(
                Conversation(
                    external_id=str(ext),
                    title=str(_first(session, "title", "name") or ""),
                    created_at=parse_time(
                        _first(session, "created_at", "inserted_at", "create_time")
                    ),
                    updated_at=parse_time(_first(session, "updated_at", "update_time")),
                    messages=messages,
                )
            )
        )
    return result
