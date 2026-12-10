"""Страница «Подключить Claude», API для MCP-сервера, скачивание и превью файлов."""

from __future__ import annotations

import io
import logging

from flask import (
    Blueprint,
    abort,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_file,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import select

from .. import files
from ..extensions import csrf, db
from ..models import ApiToken, Attachment, Conversation, Source

bp = Blueprint("files", __name__)
log = logging.getLogger("neuromap")


def _own_attachment(file_id: int) -> Attachment:
    att = db.session.get(Attachment, file_id)
    if att is None or att.conversation.source.user_id != current_user.id:
        abort(404)
    return att


# ---------- скачивание и превью ----------
@bp.get("/files/<int:file_id>/download")
@login_required
def download(file_id: int):
    att = _own_attachment(file_id)
    data = files.read_bytes(att)
    if data is None:
        abort(404)
    # всегда «вложение» и octet-stream: присланный HTML или SVG не выполнится на нашем сайте
    resp = send_file(
        io.BytesIO(data), mimetype="application/octet-stream", as_attachment=True,
        download_name=att.name, max_age=0,
    )  # fmt: skip
    resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.get("/files/<int:file_id>/preview")
@login_required
def preview(file_id: int):
    att = _own_attachment(file_id)
    if att.mime not in files.PREVIEW_MIME or not att.storage_path:
        abort(404)
    data = files.read_bytes(att)
    if data is None:
        abort(404)
    resp = send_file(io.BytesIO(data), mimetype=att.mime, max_age=0)
    resp.headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------- страница подключения ----------
@bp.get("/connect")
@login_required
def connect():
    tokens = db.session.scalars(
        select(ApiToken).filter_by(user_id=current_user.id).order_by(ApiToken.created_at.desc())
    ).all()
    return render_template(
        "connect.html",
        tokens=tokens,
        new_token=None,
        base_url=request.host_url.rstrip("/"),
        used=files.used_bytes(current_user.id),
    )


@bp.post("/connect/tokens")
@login_required
def create_token():
    token = files.create_token(current_user.id)
    tokens = db.session.scalars(
        select(ApiToken).filter_by(user_id=current_user.id).order_by(ApiToken.created_at.desc())
    ).all()
    # токен показывается только в этом ответе; страница не кешируется
    resp = render_template(
        "connect.html",
        tokens=tokens,
        new_token=token,
        base_url=request.host_url.rstrip("/"),
        used=files.used_bytes(current_user.id),
    )
    return resp, 200, {"Cache-Control": "no-store"}


@bp.post("/connect/tokens/<int:token_id>/delete")
@login_required
def delete_token(token_id: int):
    row = db.session.get(ApiToken, token_id)
    if row is None or row.user_id != current_user.id:
        abort(404)
    db.session.delete(row)
    db.session.commit()
    flash("Токен отозван: MCP-сервер с ним больше не подключится.", "success")
    return redirect(url_for("files.connect"))


# ---------- API для MCP-сервера (вход по токену, без cookie и CSRF) ----------
def _api_user():
    user = files.user_by_token(request.headers.get("Authorization"))
    if user is None:
        resp = jsonify(error="Неверный или отозванный токен.")
        resp.status_code = 401
        abort(resp)
    return user


@bp.get("/api/mcp/chats")
@csrf.exempt
def api_chats():
    user = _api_user()
    q = (request.args.get("q") or "").strip().casefold()
    rows = db.session.scalars(
        select(Conversation)
        .join(Source)
        .where(Source.user_id == user.id, Conversation.external_id.startswith(files.MCP_PREFIX))
        .order_by(Conversation.updated_at.desc())
        .limit(200)
    ).all()
    out = [
        {
            "title": c.title,
            "files": len(c.attachments),
            "updated_at": c.updated_at.isoformat() if c.updated_at else None,
        }
        for c in rows
        if q in c.title.casefold()
    ]
    return jsonify(chats=out[:50])


@bp.post("/api/mcp/files")
@csrf.exempt
def api_save_file():
    user = _api_user()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Ожидается JSON."), 400
    fields = (
        "filename", "content", "encoding", "chat_title", "user_request", "description", "mime",
    )  # fmt: skip
    args = {k: body.get(k) for k in fields if body.get(k) is not None}
    if not all(isinstance(v, str) for v in args.values()):
        return jsonify(error="Все поля должны быть строками."), 400
    if not args.get("filename") or "content" not in args:
        return jsonify(error="Нужны filename и content."), 400
    try:
        saved = files.save_file(user.id, **args)
    except files.FileError as exc:
        return jsonify(error=str(exc)), exc.status
    att, conv = saved.attachment, saved.conversation
    log.info("mcp_file", extra={"user_id": user.id, "provider": "claude", "added": 1})
    base = request.host_url.rstrip("/")
    return (
        jsonify(
            id=att.id,
            name=att.name,
            size=att.size,
            mime=att.mime,
            chat_title=conv.title,
            new_chat=saved.created_chat,
            download_url=base + url_for("files.download", file_id=att.id),
            graph_url=base + url_for("web.graph", provider="claude"),
        ),
        201,
    )
