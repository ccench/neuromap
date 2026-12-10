"""Регистрация, вход, выход; блокировка после 5 неудачных попыток."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import select

from ..extensions import db, login_manager
from ..models import User

bp = Blueprint("auth", __name__)
MAX_FAILS, LOCK = 5, timedelta(minutes=5)
USERNAME = re.compile(r"^[A-Za-z0-9_.-]{3,64}$")


@login_manager.user_loader
def load_user(user_id: str) -> User | None:
    return db.session.get(User, int(user_id))


login_manager.login_view = "auth.login"
login_manager.login_message = "Войдите, чтобы продолжить."


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt and dt.tzinfo is None else dt


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("web.sources"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        error = None
        if not USERNAME.match(username):
            error = "Логин: 3–64 символа, латиница, цифры, точка, дефис, подчёркивание."
        elif len(password) < 8:
            error = "Пароль должен быть не короче 8 символов."
        elif password != request.form.get("password2", ""):
            error = "Пароли не совпадают."
        elif db.session.scalar(select(User).filter_by(username=username)):
            error = "Такой логин уже занят."
        if error:
            flash(error, "error")
            return render_template("auth/register.html", username=username), 400
        user = User(username=username)
        user.set_password(password)
        db.session.add(user)
        db.session.commit()
        login_user(user)
        return redirect(url_for("web.sources"))
    return render_template("auth/register.html")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("web.sources"))
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db.session.scalar(select(User).filter_by(username=username))
        now = datetime.now(UTC)
        if user and user.locked_until and _aware(user.locked_until) > now:
            flash(
                "Вход временно заблокирован после нескольких ошибок. Попробуйте через 5 минут.",
                "error",
            )
            return render_template("auth/login.html", username=username), 429
        if user and user.check_password(password):
            user.failed_logins = 0
            user.locked_until = None
            db.session.commit()
            login_user(user)
            nxt = request.args.get("next", "")
            return redirect(
                nxt if nxt.startswith("/") and not nxt.startswith("//") else url_for("web.sources")
            )
        if user:
            user.failed_logins += 1
            if user.failed_logins >= MAX_FAILS:
                user.failed_logins = 0
                user.locked_until = now + LOCK
            db.session.commit()
        flash("Неверный логин или пароль.", "error")
        return render_template("auth/login.html", username=username), 401
    return render_template("auth/login.html")


@bp.post("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))
