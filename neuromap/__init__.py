"""Нейрокарта: фабрика приложения."""

from __future__ import annotations

import json
import logging
import sys
import time

from flask import Flask, flash, g, redirect, request, url_for
from flask_login import current_user
from sqlalchemy import event, func, select
from sqlalchemy.engine import Engine
from werkzeug.exceptions import RequestEntityTooLarge

from .config import Config
from .extensions import csrf, db, login_manager, migrate


@event.listens_for(Engine, "connect")
def _sqlite_fk(dbapi_conn, _record):  # каскадное удаление в SQLite
    if type(dbapi_conn).__module__.startswith("sqlite3"):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()


class JsonFormatter(logging.Formatter):
    """Журнал в JSON: только служебные поля, без текстов чатов."""

    FIELDS = ("method", "path", "status", "duration_ms", "user_id", "provider", "added", "updated")

    def format(self, record: logging.LogRecord) -> str:
        data = {"level": record.levelname, "event": record.getMessage()}
        data.update({k: getattr(record, k) for k in self.FIELDS if hasattr(record, k)})
        return json.dumps(data, ensure_ascii=False)


def _setup_logging() -> None:
    log = logging.getLogger("neuromap")
    if not log.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        log.propagate = False


def create_app(overrides: dict | None = None) -> Flask:
    """Создаёт приложение; без SECRET_KEY не запускается."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("Не задан SECRET_KEY")

    db.init_app(app)
    migrate.init_app(app, db, directory="migrations")
    csrf.init_app(app)
    login_manager.init_app(app)
    _setup_logging()
    log = logging.getLogger("neuromap")

    from . import models  # noqa: F401 — регистрация таблиц
    from .auth import bp as auth_bp
    from .web import bp as web_bp
    from .web.files_web import bp as files_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(web_bp)
    app.register_blueprint(files_bp)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics():
        from .models import Attachment, Conversation, Source, User

        lines = []
        for name, model in (
            ("users", User),
            ("sources", Source),
            ("conversations", Conversation),
            ("attachments", Attachment),
        ):
            value = db.session.scalar(select(func.count(model.id)))
            lines += [f"# TYPE neuromap_{name}_total gauge", f"neuromap_{name}_total {value}"]
        return "\n".join(lines) + "\n", 200, {"Content-Type": "text/plain; version=0.0.4"}

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_exc):
        if request.path.startswith("/api/"):
            return {"error": "Запрос больше 50 МБ."}, 413
        flash("Файл больше 50 МБ. Загрузите выгрузку меньшего размера.", "error")
        return redirect(url_for("web.sources"))

    @app.before_request
    def _start_timer():
        g.t0 = time.perf_counter()

    @app.after_request
    def _headers_and_log(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
        )
        if request.path != "/health":
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": resp.status_code,
                    "duration_ms": round(
                        (time.perf_counter() - g.get("t0", time.perf_counter())) * 1000, 1
                    ),
                    "user_id": current_user.get_id() if current_user else None,
                },
            )
        return resp

    return app
