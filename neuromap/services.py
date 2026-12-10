"""Импорт разобранных чатов в БД и пересчёт тем."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC

from sqlalchemy import delete, select

from . import importers
from .extensions import db
from .models import Attachment, Conversation, ImportLog, Message, Source, Topic, utcnow
from .topics import cluster, conversation_text


def _same_time(a, b) -> bool:
    """Сравнение дат без учёта того, сохранила ли БД часовой пояс (SQLite не хранит)."""
    if a is None or b is None:
        return a is b

    def norm(d):
        return d.astimezone(UTC).replace(tzinfo=None) if d.tzinfo else d

    return norm(a) == norm(b)


@dataclass
class ImportStats:
    added: int
    updated: int
    unchanged: int
    topics: int


def get_or_create_source(user_id: int, provider: str) -> Source:
    src = db.session.scalar(select(Source).filter_by(user_id=user_id, provider=provider))
    if src is None:
        src = Source(user_id=user_id, provider=provider)
        db.session.add(src)
        db.session.flush()
    return src


def _fill(conv: Conversation, item: importers.Conversation) -> None:
    conv.title = item.title
    conv.created_at = item.created_at
    conv.updated_at = item.updated_at
    conv.message_count = len(item.messages)
    conv.messages = [
        Message(position=i, role=m.role, created_at=m.created_at, text=m.text)
        for i, m in enumerate(item.messages)
    ]
    conv.attachments = [
        Attachment(
            name=a.name[:300],
            mime=a.mime[:120],
            size=a.size,
            origin=a.origin,
            content=a.content,
            message_position=i,
        )
        for i, m in enumerate(item.messages)
        for a in m.attachments
    ]


def import_conversations(
    source: Source, items: list[importers.Conversation], filename: str
) -> ImportStats:
    """Добавляет новые чаты, обновляет изменённые (по external_id), пересчитывает темы."""
    for empty in [c for c in source.conversations if c.message_count == 0]:
        source.conversations.remove(empty)  # пустые чаты прежних версий импорта
    existing = {c.external_id: c for c in source.conversations}
    added = updated = unchanged = 0
    seen: set[str] = set()
    for item in items:
        if item.external_id in seen:
            continue
        seen.add(item.external_id)
        conv = existing.get(item.external_id)
        if conv is None:
            conv = Conversation(source=source, external_id=item.external_id)
            _fill(conv, item)
            db.session.add(conv)
            added += 1
        elif (
            not _same_time(conv.updated_at, item.updated_at)
            or conv.message_count != len(item.messages)
            or len(conv.attachments) != len(item.attachments)
            or any(a.message_position is None for a in conv.attachments)  # импорт старой версии
        ):
            _fill(conv, item)
            updated += 1
        else:
            unchanged += 1
    db.session.flush()
    topics = recluster(source)
    source.last_import_at = utcnow()
    db.session.add(ImportLog(source=source, filename=filename[:255], added=added, updated=updated))
    db.session.commit()
    return ImportStats(added, updated, unchanged, topics)


def recluster(source: Source) -> int:
    """Пересчитывает темы источника; возвращает число тем."""
    convs = sorted(source.conversations, key=lambda c: c.id)
    for c in convs:
        c.topic_id = None
        c.subtopic_id = None
    db.session.flush()
    db.session.execute(delete(Topic).where(Topic.source_id == source.id))
    if not convs:
        return 0
    texts = [
        conversation_text(c.title, [m.text for m in c.messages if m.role == "user"]) for c in convs
    ]
    result = cluster(texts)
    topics = [
        Topic(source_id=source.id, label=" · ".join(kw), keywords=",".join(kw))
        for kw in result.keywords
    ]
    db.session.add_all(topics)
    db.session.flush()
    for conv, label in zip(convs, result.labels, strict=True):
        conv.topic_id = topics[label].id
    # второй уровень: подтемы внутри каждой темы (если тема делится хотя бы на две части)
    for i, topic in enumerate(topics):
        members = [
            (c, t) for c, t, lab in zip(convs, texts, result.labels, strict=True) if lab == i
        ]
        if len(members) < 4:
            continue
        sub = cluster(
            [t for _, t in members],
            max_topics=min(5, len(members) // 2),
            exclude=set(result.keywords[i]),
        )
        if len(sub.keywords) < 2:
            continue
        subtopics = [
            Topic(
                source_id=source.id, parent_id=topic.id, label=" · ".join(kw), keywords=",".join(kw)
            )
            for kw in sub.keywords
        ]
        db.session.add_all(subtopics)
        db.session.flush()
        for (conv, _), label in zip(members, sub.labels, strict=True):
            conv.subtopic_id = subtopics[label].id
    return len(topics)


def delete_source(source: Source) -> None:
    from .files import remove_stored, stored_paths

    paths = stored_paths(source)  # файлы из Claude (MCP) лежат на диске — удаляем и их
    db.session.delete(source)
    db.session.commit()
    remove_stored(paths)
