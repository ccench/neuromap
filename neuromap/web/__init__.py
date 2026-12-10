"""Экраны «Мои нейросети», граф и JSON для графа."""

from __future__ import annotations

import logging
import re

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, select

from .. import services
from ..extensions import db
from ..files import PREVIEW_MIME
from ..graph import build_graph
from ..importers import PROVIDERS, ImportErrorRu
from ..importers.archive import read_upload
from ..models import Attachment, Conversation, Message, Source, Topic

bp = Blueprint("web", __name__)
log = logging.getLogger("neuromap")
MONTH = re.compile(r"^\d{4}-\d{2}$")
MAX_MESSAGE_CHARS = 60_000
HELP = {
    "chatgpt": "ChatGPT → Settings → Data controls → Export data. Придёт письмо со ссылкой на "
    "архив .zip — загрузите его целиком.",
    "claude": "Claude → Settings → Privacy → Export data. Придёт письмо со ссылкой на архив .zip "
    "— загрузите его целиком.",
    "deepseek": "Встроенного массового экспорта у DeepSeek нет. Загрузите чат, сохранённый в .txt "
    "(реплики начинаются с «User:» и «DeepSeek:»), JSON из расширения-экспортёра или .zip "
    "с несколькими такими файлами.",
}


def _provider_or_404(provider: str) -> str:
    if provider not in PROVIDERS:
        abort(404)
    return provider


def _own_source(provider: str) -> Source | None:
    return db.session.scalar(select(Source).filter_by(user_id=current_user.id, provider=provider))


@bp.get("/")
def index():
    return redirect(
        url_for("web.sources") if current_user.is_authenticated else url_for("auth.login")
    )


@bp.get("/sources")
@login_required
def sources():
    rows = []
    for key, name in PROVIDERS.items():
        src = _own_source(key)
        stats = {"chats": 0, "files": 0, "topics": 0}
        if src:
            stats["chats"] = db.session.scalar(
                select(func.count(Conversation.id)).filter_by(source_id=src.id)
            )
            stats["files"] = db.session.scalar(
                select(func.count(Attachment.id))
                .join(Conversation)
                .filter(Conversation.source_id == src.id)
            )
            stats["topics"] = db.session.scalar(
                select(func.count(Topic.id)).filter_by(source_id=src.id, parent_id=None)
            )
        rows.append({"key": key, "name": name, "src": src, "stats": stats, "help": HELP[key]})
    return render_template("sources.html", rows=rows)


@bp.post("/sources/<provider>/upload")
@login_required
def upload(provider: str):
    _provider_or_404(provider)
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Выберите файл выгрузки (.zip, .json или .txt).", "error")
        return redirect(url_for("web.sources"))
    try:
        fmt, items = read_upload(file.filename, file.read())
    except ImportErrorRu as exc:
        flash(str(exc), "error")
        return redirect(url_for("web.sources"))
    if fmt in ("chatgpt", "claude") and fmt != provider:
        flash(
            f"Похоже, это выгрузка {PROVIDERS[fmt]}, а загружается в {PROVIDERS[provider]}. "
            "Выберите нужную строку.",
            "error",
        )
        return redirect(url_for("web.sources"))
    source = services.get_or_create_source(current_user.id, provider)
    stats = services.import_conversations(source, items, file.filename)
    log.info(
        "import done", extra={"provider": provider, "added": stats.added, "updated": stats.updated}
    )
    flash(
        f"{PROVIDERS[provider]}: добавлено {stats.added}, обновлено {stats.updated}, "
        f"без изменений {stats.unchanged}; тем — {stats.topics}.",
        "success",
    )
    return redirect(url_for("web.sources"))


@bp.post("/sources/<provider>/delete")
@login_required
def delete(provider: str):
    _provider_or_404(provider)
    src = _own_source(provider)
    if src:
        services.delete_source(src)
        flash(f"Данные {PROVIDERS[provider]} удалены.", "success")
    return redirect(url_for("web.sources"))


@bp.get("/graph/<provider>")
@login_required
def graph(provider: str):
    _provider_or_404(provider)
    src = _own_source(provider)
    if not src or not src.conversations:
        flash(f"Сначала загрузите выгрузку {PROVIDERS[provider]}.", "error")
        return redirect(url_for("web.sources"))
    return render_template("graph.html", provider=provider, provider_name=PROVIDERS[provider])


@bp.get("/api/graph/<provider>")
@login_required
def api_graph(provider: str):
    _provider_or_404(provider)
    src = _own_source(provider)
    if not src:
        abort(404)
    group = request.args.get("group", "topic")
    date_from = request.args.get("from") or None
    date_to = request.args.get("to") or None
    if group not in ("topic", "month") or any(
        d and not MONTH.match(d) for d in (date_from, date_to)
    ):
        abort(400)
    topics = [
        {"id": t.id, "label": t.label, "keywords": t.keywords}
        for t in src.topics
        if t.parent_id is None
    ]
    chats = [
        {
            "id": c.id,
            "title": c.title,
            "created_at": c.created_at,
            "updated_at": c.updated_at,
            "message_count": c.message_count,
            "topic_id": c.topic_id,
        }
        for c in src.conversations
    ]
    rows = db.session.execute(
        select(
            Attachment.id,
            Attachment.conversation_id,
            Attachment.name,
            Attachment.size,
            Attachment.origin,
            Attachment.content.is_not(None),
        )
        .join(Conversation)
        .filter(Conversation.source_id == src.id)
    )
    files = [
        {"id": i, "conversation_id": c, "name": n, "size": sz, "origin": o, "has_content": h}
        for i, c, n, sz, o, h in rows
    ]
    data = build_graph(
        provider, PROVIDERS[provider], topics, chats, files, group, date_from, date_to
    )
    resp = jsonify(data)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/chat/<int:chat_id>")
@login_required
def api_chat(chat_id: int):
    conv = db.session.get(Conversation, chat_id)
    if conv is None or conv.source.user_id != current_user.id:
        abort(404)

    def iso(d):
        return d.isoformat() if d else None

    def file_json(a):
        return {
            "id": a.id,
            "name": a.name,
            "size": a.size,
            "mime": a.mime,
            "origin": a.origin,
            "has_content": a.content is not None,
            "has_blob": a.storage_path is not None or a.content is not None,
            "preview": a.storage_path is not None and a.mime in PREVIEW_MIME,
            "message": a.message_position,
        }

    by_message: dict[int | None, list] = {}
    for a in conv.attachments:
        by_message.setdefault(a.message_position, []).append(file_json(a))
    resp = jsonify(
        {
            "id": conv.id,
            "title": conv.title,
            "provider": PROVIDERS[conv.source.provider],
            "created_at": iso(conv.created_at),
            "updated_at": iso(conv.updated_at),
            "message_count": conv.message_count,
            "topic": conv.topic.label if conv.topic else None,
            "files": [file_json(a) for a in conv.attachments],
            "messages": [
                {
                    "position": m.position,
                    "role": m.role,
                    "text": m.text[:MAX_MESSAGE_CHARS],
                    "truncated": len(m.text) > MAX_MESSAGE_CHARS,
                    "created_at": iso(m.created_at),
                    "files": by_message.get(m.position, []),
                }
                for m in conv.messages
            ],
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/file/<int:file_id>")
@login_required
def api_file(file_id: int):
    """Содержимое файла, созданного нейросетью (если оно было в выгрузке). Только JSON-текст."""
    att = db.session.get(Attachment, file_id)
    if att is None or att.conversation.source.user_id != current_user.id or att.content is None:
        abort(404)
    resp = jsonify(
        {
            "id": att.id,
            "name": att.name,
            "mime": att.mime,
            "origin": att.origin,
            "chat_id": att.conversation_id,
            "chat_title": att.conversation.title,
            "content": att.content,
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/api/tree/<provider>")
@login_required
def api_tree(provider: str):
    """Иерархия для пошаговой схемы: нейросеть → темы → подтемы → чаты (со счётчиками)."""
    _provider_or_404(provider)
    src = _own_source(provider)
    if not src:
        abort(404)
    date_from = request.args.get("from") or None
    date_to = request.args.get("to") or None
    if any(d and not MONTH.match(d) for d in (date_from, date_to)):
        abort(400)
    prompts = dict(
        db.session.execute(
            select(Message.conversation_id, func.count(Message.id))
            .join(Conversation)
            .filter(Conversation.source_id == src.id, Message.role == "user")
            .group_by(Message.conversation_id)
        ).all()
    )
    files = {}
    names: dict[int, list[str]] = {}
    for conv_id, name in db.session.execute(
        select(Attachment.conversation_id, Attachment.name)
        .join(Conversation)
        .filter(Conversation.source_id == src.id)
    ):
        files[conv_id] = files.get(conv_id, 0) + 1
        names.setdefault(conv_id, []).append(name)

    def visible(c: Conversation) -> bool:
        key = c.created_at.strftime("%Y-%m") if c.created_at else None
        if key is None:
            return not (date_from or date_to)
        return (not date_from or key >= date_from) and (not date_to or key <= date_to)

    def chat_json(c: Conversation) -> dict:
        return {
            "id": c.id,
            "title": c.title,
            "created_at": c.created_at.isoformat() if c.created_at else None,
            "messages": c.message_count,
            "prompts": prompts.get(c.id, 0),
            "files": files.get(c.id, 0),
            "file_names": names.get(c.id, []),
        }

    chats = sorted(
        (c for c in src.conversations if visible(c)),
        key=lambda c: (c.created_at is None, c.created_at or 0),
    )
    by_topic: dict[int | None, list[Conversation]] = {}
    for c in chats:
        by_topic.setdefault(c.topic_id, []).append(c)
    subs: dict[int, list[Topic]] = {}
    for t in src.topics:
        if t.parent_id is not None:
            subs.setdefault(t.parent_id, []).append(t)
    out = []
    for t in src.topics:
        if t.parent_id is not None or t.id not in by_topic:
            continue
        members = by_topic[t.id]
        groups = []
        for st in subs.get(t.id, []):
            sc = [chat_json(c) for c in members if c.subtopic_id == st.id]
            if sc:
                groups.append({"id": st.id, "label": st.label, "count": len(sc), "chats": sc})
        rest = [chat_json(c) for c in members if c.subtopic_id is None]
        if rest and groups:
            groups.append({"id": -t.id, "label": "прочее", "count": len(rest), "chats": rest})
        out.append(
            {
                "id": t.id,
                "label": t.label,
                "count": len(members),
                "subtopics": groups,
                "chats": rest if not groups else [],
            }
        )
    out.sort(key=lambda t: -t["count"])
    resp = jsonify(
        {
            "provider": {"key": provider, "label": PROVIDERS[provider], "count": len(chats)},
            "topics": out,
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp
