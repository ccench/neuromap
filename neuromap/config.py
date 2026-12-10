"""Настройки приложения из переменных окружения."""

import os


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL", "sqlite:///neuromap.db")
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    MAX_CONTENT_LENGTH = 50 * 1024 * 1024  # 50 МБ на загрузку
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE
    WTF_CSRF_TIME_LIMIT = None
    FILES_DIR = os.environ.get("FILES_DIR", "")  # пусто — instance/files
    MCP_MAX_FILE = int(os.environ.get("MCP_MAX_FILE", str(10 * 1024 * 1024)))  # 10 МБ на файл
    MCP_QUOTA = int(os.environ.get("MCP_QUOTA", str(500 * 1024 * 1024)))  # 500 МБ на пользователя
