"""Нейрокарта: фабрика приложения."""

from flask import Flask

from .config import Config
from .extensions import csrf, db, login_manager, migrate


def create_app(overrides: dict | None = None) -> Flask:
    """Создаёт приложение; без SECRET_KEY не запускается."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    if not app.config.get("SECRET_KEY"):
        raise RuntimeError("Не задан SECRET_KEY")

    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    login_manager.init_app(app)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app
