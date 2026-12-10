"""Разбор conversations.json из выгрузки ChatGPT.

Чат хранится деревом `mapping`; берётся основная ветка от `current_node` к корню.
"""

from __future__ import annotations

import json
import re

from . import Attachment, Conversation, ImportErrorRu, Message, finalize, parse_time

SANDBOX = re.compile(r"sandbox:/mnt/data/([^\s)\]\"'>]+)")


def is_chatgpt(item: dict) -> bool:
    return isinstance(item.get("mapping"), dict)


def _branch(mapping: dict, current: str | None) -> list[dict]:
    if not current or current not in mapping:
        leaves = [n for n in mapping.values() if isinstance(n, dict) and not n.get("children")]

        def _ts(node: dict) -> float:
            msg = node.get("message") or {}
            return float(msg.get("create_time") or 0)

        current = max(leaves, key=_ts)["id"] if leaves else None
    path, seen = [], set()
    while current and current in mapping and current not in seen:
        seen.add(current)
        node = mapping[current]
        path.append(node)
        current = node.get("parent")
    return list(reversed(path))


def _text(content: dict) -> tuple[str, list[Attachment]]:
    ctype = content.get("content_type")
    parts = content.get("parts") or []
    files: list[Attachment] = []
    texts: list[str] = []
    if ctype in ("text", "multimodal_text"):
        for p in parts:
            if isinstance(p, str):
                texts.append(p)
            elif isinstance(p, dict) and p.get("content_type") == "image_asset_pointer":
                pointer = str(p.get("asset_pointer", ""))
                files.append(
                    Attachment(
                        name="изображение " + pointer.rsplit("/", 1)[-1][-8:],
                        mime="image",
                        size=int(p.get("size_bytes") or 0),
                    )
                )
    elif ctype == "code":
        texts.append(str(content.get("text", "")))
    return "\n".join(t for t in texts if t), files


def _canvas(msg: dict, docs: list[Attachment]) -> list[Attachment]:
    """Документ Canvas: create_textdoc создаёт, update_textdoc правит последний документ."""
    recipient = str(msg.get("recipient") or "")
    raw = (msg.get("content") or {}).get("text") or "".join(
        p for p in (msg.get("content") or {}).get("parts") or [] if isinstance(p, str)
    )
    try:
        data = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return []
    if not isinstance(data, dict):
        return []
    if recipient.endswith("create_textdoc"):
        att = Attachment(
            str(data.get("name") or "документ Canvas"),
            str(data.get("type") or ""),
            0,
            "assistant",
            str(data.get("content") or ""),
        )
        docs.append(att)
        return [att]
    if recipient.endswith("update_textdoc") and docs:
        att = docs[-1]
        for upd in data.get("updates") or []:
            if not isinstance(upd, dict):
                continue
            replacement = str(upd.get("replacement", ""))
            try:
                att.content = re.sub(
                    str(upd.get("pattern", "")),
                    lambda _m, r=replacement: r,
                    att.content or "",
                    count=0 if upd.get("multiple") else 1,
                    flags=re.DOTALL,
                )
            except re.error:
                continue
            att.size = 0
    return []


def parse_chatgpt(doc: object) -> list[Conversation]:
    items = doc if isinstance(doc, list) else [doc]
    result = []
    for item in items:
        if not isinstance(item, dict) or not is_chatgpt(item):
            continue
        ext = str(item.get("conversation_id") or item.get("id") or "")
        if not ext:
            raise ImportErrorRu("В выгрузке ChatGPT есть чат без id.")
        messages: list[Message] = []
        pending: list[Attachment] = []  # картинки инструмента — к ближайшему ответу
        canvas_docs: list[Attachment] = []
        for node in _branch(item["mapping"], item.get("current_node")):
            msg = node.get("message")
            if not isinstance(msg, dict):
                continue
            role = (msg.get("author") or {}).get("role")
            meta = msg.get("metadata") or {}
            recipient = str(msg.get("recipient") or "all")
            if role == "tool":  # генерация картинок и т. п.: текст не нужен, файлы — да
                _, tool_files = _text(msg.get("content") or {})
                pending += tool_files
                continue
            if role == "assistant" and "canmore" in recipient:
                pending += _canvas(msg, canvas_docs)
                continue
            if role not in ("user", "assistant") or meta.get(
                "is_visually_hidden_from_conversation"
            ):
                continue
            if role == "assistant" and recipient != "all":  # вызов инструмента (код и т. п.)
                continue
            text, files = _text(msg.get("content") or {})
            for a in meta.get("attachments") or []:
                if isinstance(a, dict) and a.get("name"):
                    files.append(
                        Attachment(
                            name=str(a["name"]),
                            mime=str(a.get("mime_type") or a.get("mimeType") or ""),
                            size=int(a.get("size") or 0),
                        )
                    )
            if role == "assistant":
                seen = {f.name for f in files}
                for name in SANDBOX.findall(text):
                    if name not in seen:
                        seen.add(name)
                        files.append(Attachment(name, "", 0, "assistant"))
                files = pending + files
                pending = []
            if not text.strip() and not files:
                continue
            messages.append(Message(role, text, parse_time(msg.get("create_time")), files))
        if pending:  # инструмент отработал, а ответа после него нет
            last = next((m for m in reversed(messages) if m.role == "assistant"), None)
            if last:
                last.attachments += pending
            else:
                messages.append(Message("assistant", "", None, pending))
        if not messages:
            continue
        result.append(
            finalize(
                Conversation(
                    external_id=ext,
                    title=str(item.get("title") or ""),
                    created_at=parse_time(item.get("create_time")),
                    updated_at=parse_time(item.get("update_time")),
                    messages=messages,
                )
            )
        )
    return result
