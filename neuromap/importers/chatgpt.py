"""Разбор conversations.json из выгрузки ChatGPT.

Чат хранится деревом `mapping`; берётся основная ветка от `current_node` к корню.
"""

from __future__ import annotations

from . import Attachment, Conversation, ImportErrorRu, Message, finalize, parse_time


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


def parse_chatgpt(doc: object) -> list[Conversation]:
    items = doc if isinstance(doc, list) else [doc]
    result = []
    for item in items:
        if not isinstance(item, dict) or not is_chatgpt(item):
            continue
        ext = str(item.get("conversation_id") or item.get("id") or "")
        if not ext:
            raise ImportErrorRu("В выгрузке ChatGPT есть чат без id.")
        messages = []
        for node in _branch(item["mapping"], item.get("current_node")):
            msg = node.get("message")
            if not isinstance(msg, dict):
                continue
            role = (msg.get("author") or {}).get("role")
            meta = msg.get("metadata") or {}
            if role not in ("user", "assistant") or meta.get(
                "is_visually_hidden_from_conversation"
            ):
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
            if not text.strip() and not files:
                continue
            messages.append(Message(role, text, parse_time(msg.get("create_time")), files))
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
