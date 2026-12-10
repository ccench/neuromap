"""Таблицы БД по ER-диаграмме docs/03-architecture.md."""

from __future__ import annotations

from datetime import UTC, datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow() -> datetime:
    return datetime.now(UTC)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    failed_logins = db.Column(db.Integer, nullable=False, default=0)
    locked_until = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    sources = db.relationship(
        "Source", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )
    tokens = db.relationship(
        "ApiToken", backref="user", cascade="all, delete-orphan", passive_deletes=True
    )

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Source(db.Model):
    __tablename__ = "sources"
    __table_args__ = (db.UniqueConstraint("user_id", "provider", name="uq_source_user_provider"),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    provider = db.Column(db.String(16), nullable=False)
    last_import_at = db.Column(db.DateTime(timezone=True))
    conversations = db.relationship(
        "Conversation", backref="source", cascade="all, delete-orphan", passive_deletes=True
    )
    topics = db.relationship(
        "Topic", backref="source", cascade="all, delete-orphan", passive_deletes=True
    )
    imports = db.relationship(
        "ImportLog", backref="source", cascade="all, delete-orphan", passive_deletes=True,
        order_by="ImportLog.created_at.desc()",
    )  # fmt: skip


class Topic(db.Model):
    __tablename__ = "topics"
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(
        db.Integer, db.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label = db.Column(db.String(200), nullable=False)
    keywords = db.Column(db.String(500), nullable=False, default="")
    parent_id = db.Column(db.Integer, db.ForeignKey("topics.id", ondelete="CASCADE"), index=True)


class Conversation(db.Model):
    __tablename__ = "conversations"
    __table_args__ = (
        db.UniqueConstraint("source_id", "external_id", name="uq_conv_source_external"),
        db.Index("ix_conv_source_updated", "source_id", "updated_at"),
    )
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(
        db.Integer, db.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False
    )
    external_id = db.Column(db.String(128), nullable=False)
    title = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True))
    updated_at = db.Column(db.DateTime(timezone=True))
    message_count = db.Column(db.Integer, nullable=False, default=0)
    topic_id = db.Column(db.Integer, db.ForeignKey("topics.id", ondelete="SET NULL"))
    subtopic_id = db.Column(db.Integer, db.ForeignKey("topics.id", ondelete="SET NULL"))
    topic = db.relationship("Topic", foreign_keys=[topic_id])
    subtopic = db.relationship("Topic", foreign_keys=[subtopic_id])
    messages = db.relationship(
        "Message", backref="conversation", cascade="all, delete-orphan", passive_deletes=True,
        order_by="Message.position",
    )  # fmt: skip
    attachments = db.relationship(
        "Attachment", backref="conversation", cascade="all, delete-orphan", passive_deletes=True
    )


class Message(db.Model):
    __tablename__ = "messages"
    __table_args__ = (db.Index("ix_msg_conv_pos", "conversation_id", "position"),)
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    position = db.Column(db.Integer, nullable=False)
    role = db.Column(db.String(16), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True))
    text = db.Column(db.Text, nullable=False, default="")


class Attachment(db.Model):
    __tablename__ = "attachments"
    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(
        db.Integer,
        db.ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(300), nullable=False)
    mime = db.Column(db.String(120), nullable=False, default="")
    size = db.Column(db.BigInteger, nullable=False, default=0)
    origin = db.Column(db.String(16), nullable=False, default="user", server_default="user")
    message_position = db.Column(db.Integer)  # к какому сообщению чата относится файл
    content = db.Column(db.Text)
    # файл, присланный из Claude через MCP: байты лежат на диске (FILES_DIR), в БД — путь
    storage_path = db.Column(db.String(255))
    sha256 = db.Column(db.String(64))
    created_at = db.Column(db.DateTime(timezone=True))


class ApiToken(db.Model):
    """Личный токен для MCP-сервера; в БД хранится только SHA-256 токена."""

    __tablename__ = "api_tokens"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    prefix = db.Column(db.String(12), nullable=False)  # начало токена — для списка
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    last_used_at = db.Column(db.DateTime(timezone=True))


class ImportLog(db.Model):
    __tablename__ = "imports"
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(
        db.Integer, db.ForeignKey("sources.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    filename = db.Column(db.String(255), nullable=False)
    added = db.Column(db.Integer, nullable=False, default=0)
    updated = db.Column(db.Integer, nullable=False, default=0)
