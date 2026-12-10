"""Файлы, присланные из Claude через MCP: токены, хранение на диске, сохранение в чат."""

from __future__ import annotations

import base64
import binascii
import hashlib
import mimetypes
import re
import secrets
import uuid
from dataclasses import dataclass
from pathlib import Path

from flask import current_app
from sqlalchemy import func, select

from . import services
from .extensions import db
from .importers import MAX_CONTENT
from .models import ApiToken, Attachment, Conversation, Message, Source, utcnow

TOKEN_PREFIX = "nm_"  # noqa: S105  # nosec B105 — префикс, а не пароль
MCP_PREFIX = "mcp:"  # external_id чатов, созданных через MCP: импорт выгрузки их не трогает
# картинки, которые безопасно показывать прямо на странице (SVG сюда не входит — в нём бывает JS)
PREVIEW_MIME = {"image/png", "image/jpeg", "image/gif", "image/webp"}


class FileError(Exception):
    """Ошибка с понятным пользователю текстом; status — HTTP-код ответа."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---------- токены ----------
def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_token(user_id: int) -> str:
    """Создаёт токен и возвращает его один раз; в БД остаётся только хеш."""
    token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    db.session.add(ApiToken(user_id=user_id, token_hash=_hash(token), prefix=token[:10]))
    db.session.commit()
    return token


def user_by_token(header: str | None):
    if not header or not header.startswith("Bearer "):
        return None
    token = header[len("Bearer ") :].strip()
    if not token.startswith(TOKEN_PREFIX):
        return None
    row = db.session.scalar(select(ApiToken).filter_by(token_hash=_hash(token)))
    if row is None:
        return None
    row.last_used_at = utcnow()
    db.session.commit()
    return row.user


# ---------- хранение ----------
def files_dir() -> Path:
    d = current_app.config.get("FILES_DIR") or str(Path(current_app.instance_path) / "files")
    return Path(d)


def file_path(att: Attachment) -> Path:
    # в storage_path только «<user_id>/<uuid>» — имя файла от пользователя в путь не попадает
    return files_dir() / att.storage_path


def read_bytes(att: Attachment) -> bytes | None:
    if att.storage_path:
        p = file_path(att)
        return p.read_bytes() if p.is_file() else None
    if att.content is not None:
        return att.content.encode()
    return None


def remove_stored(paths: list[str]) -> None:
    base = files_dir()
    for rel in paths:
        (base / rel).unlink(missing_ok=True)


def stored_paths(source: Source) -> list[str]:
    return list(
        db.session.scalars(
            select(Attachment.storage_path)
            .join(Conversation)
            .where(Conversation.source_id == source.id, Attachment.storage_path.is_not(None))
        )
    )


def used_bytes(user_id: int) -> int:
    return db.session.scalar(
        select(func.coalesce(func.sum(Attachment.size), 0))
        .join(Conversation)
        .join(Source)
        .where(Source.user_id == user_id, Attachment.storage_path.is_not(None))
    )


def clean_name(name: str) -> str:
    """Только имя файла: без папок, управляющих символов и с ограничением длины."""
    name = re.split(r"[\\/]", name or "")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return name[:200] or "file"


def guess_mime(name: str, given: str = "") -> str:
    given = (given or "").strip().lower()
    if re.fullmatch(r"[a-z0-9.+-]+/[a-z0-9.+-]+", given):
        return given
    return mimetypes.guess_type(name)[0] or "application/octet-stream"


# ---------- сохранение файла в чат ----------
@dataclass
class Saved:
    attachment: Attachment
    conversation: Conversation
    created_chat: bool


def _mcp_chat(source: Source, title: str) -> tuple[Conversation, bool]:
    digest = hashlib.sha1(title.casefold().encode(), usedforsecurity=False).hexdigest()
    key = MCP_PREFIX + digest[:20]
    conv = db.session.scalar(select(Conversation).filter_by(source_id=source.id, external_id=key))
    if conv is not None:
        return conv, False
    now = utcnow()
    conv = Conversation(
        source=source, external_id=key, title=title, created_at=now, updated_at=now,
        message_count=0,
    )  # fmt: skip
    db.session.add(conv)
    return conv, True


def save_file(
    user_id: int,
    *,
    filename: str,
    content: str,
    encoding: str = "text",
    chat_title: str = "",
    user_request: str = "",
    description: str = "",
    mime: str = "",
) -> Saved:
    """Сохраняет файл от Claude: в чат «chat_title» добавляются запрос и ответ с файлом."""
    if encoding == "base64":
        try:
            data = base64.b64decode(content, validate=True)
        except (binascii.Error, ValueError):
            raise FileError("Содержимое не похоже на base64.") from None
    elif encoding == "text":
        data = content.encode()
    else:
        raise FileError("encoding должен быть text или base64.")
    if not data:
        raise FileError("Файл пустой.")
    limit = current_app.config["MCP_MAX_FILE"]
    if len(data) > limit:
        raise FileError(f"Файл больше {limit // (1024 * 1024)} МБ.", 413)
    if used_bytes(user_id) + len(data) > current_app.config["MCP_QUOTA"]:
        raise FileError("Закончилось место для файлов. Удалите ненужные данные.", 413)

    name = clean_name(filename)
    title = (chat_title or "").strip()[:300] or "Файлы из Claude"
    source = services.get_or_create_source(user_id, "claude")
    conv, created = _mcp_chat(source, title)

    rel = f"{user_id}/{uuid.uuid4().hex}"
    path = files_dir() / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)

    kind = guess_mime(name, mime)
    text = None
    if not kind.startswith(("image/", "audio/", "video/")):
        try:  # текст храним и в БД — его можно читать прямо в панели графа
            text = data.decode()[:MAX_CONTENT]
        except UnicodeDecodeError:
            text = None

    now = utcnow()
    pos = len(conv.messages)
    req = (user_request or "").strip() or f"Сохранить файл {name}"
    conv.messages.append(Message(position=pos, role="user", created_at=now, text=req[:20000]))
    note = (description or "").strip() or f"Файл {name}"
    conv.messages.append(
        Message(position=pos + 1, role="assistant", created_at=now, text=note[:20000])
    )
    att = Attachment(
        name=name, mime=kind[:120], size=len(data), origin="assistant",
        content=text, message_position=pos + 1, storage_path=rel,
        sha256=hashlib.sha256(data).hexdigest(), created_at=now,
    )  # fmt: skip
    conv.attachments.append(att)
    conv.message_count = pos + 2
    conv.updated_at = now
    source.last_import_at = now
    try:
        db.session.flush()
        services.recluster(source)
        db.session.commit()
    except Exception:
        db.session.rollback()
        path.unlink(missing_ok=True)
        raise
    return Saved(att, conv, created)
