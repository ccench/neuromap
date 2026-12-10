"""Экраны «Мои нейросети», граф и JSON для графа."""

from __future__ import annotations

import logging
import re

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func, select

from .. import services
from ..extensions import db
from ..graph import build_graph
from ..importers import PROVIDERS, ImportErrorRu
from ..importers.archive import read_upload
from ..models import Attachment, Conversation, Source, Topic

bp = Blueprint("web", __name__)
log = logging.getLogger("neuromap")
MONTH = re.compile(r"^\d{4}-\d{2}$")
HELP = {
    "chatgpt": "ChatGPT → Settings → Data controls → Export data. Придёт письмо со ссылкой на "
    "архив .zip — загрузите его целиком.",
    "claude": "Claude → Settings → Privacy → Export data. Придёт письмо со ссылкой на архив .zip "
    "— загрузите его целиком.",
    "deepseek": "Встроенного массового экспорта у DeepSeek нет. Экспортируйте чаты в JSON "
    "расширением-экспортёром (например, DeepSeek Exporter) и загрузите .json или .zip.",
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
                select(func.count(Topic.id)).filter_by(source_id=src.id)
            )
        rows.append({"key": key, "name": name, "src": src, "stats": stats, "help": HELP[key]})
    return render_template("sources.html", rows=rows)


@bp.post("/sources/<provider>/upload")
@login_required
def upload(provider: str):
    _provider_or_404(provider)
    file = request.files.get("file")
    if not file or not file.filename:
        flash("Выберите файл выгрузки (.zip или .json).", "error")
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
    topics = [{"id": t.id, "label": t.label, "keywords": t.keywords} for t in src.topics]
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
    files = [
        {"id": a.id, "conversation_id": a.conversation_id, "name": a.name, "size": a.size}
        for a in db.session.scalars(
            select(Attachment).join(Conversation).filter(Conversation.source_id == src.id)
        )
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

    resp = jsonify(
        {
            "id": conv.id,
            "title": conv.title,
            "provider": PROVIDERS[conv.source.provider],
            "created_at": iso(conv.created_at),
            "updated_at": iso(conv.updated_at),
            "message_count": conv.message_count,
            "topic": conv.topic.label if conv.topic else None,
            "files": [{"name": a.name, "size": a.size, "mime": a.mime} for a in conv.attachments],
            "messages": [
                {"role": m.role, "text": m.text[:1500], "created_at": iso(m.created_at)}
                for m in conv.messages[:8]
            ],
        }
    )
    resp.headers["Cache-Control"] = "no-store"
    return resp
