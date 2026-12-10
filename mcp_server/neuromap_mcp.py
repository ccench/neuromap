# /// script
# requires-python = ">=3.11"
# dependencies = ["mcp>=1.20,<2"]
# ///
"""MCP-сервер Нейрокарты для Claude Desktop.

Даёт Claude два инструмента: save_file — сохранить созданный файл в Нейрокарту (только после
согласия пользователя) и list_chats — посмотреть, в какие чаты Нейрокарты уже сохранялись файлы.

Запуск (его выполняет Claude Desktop): uv run --script mcp_server/neuromap_mcp.py
Переменные окружения: NEUROMAP_URL (по умолчанию http://localhost:8000), NEUROMAP_TOKEN —
токен со страницы «Подключить Claude», NEUROMAP_ALLOWED_DIRS — папки, из которых можно
отправлять файлы по пути (через «:», по умолчанию ~/Downloads, ~/Desktop, ~/Documents).
"""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

INSTRUCTIONS = """Нейрокарта — сервис пользователя, где хранятся его чаты с нейросетями
и файлы, которые создал Claude. Каждый раз, когда ты создал для пользователя файл
(код, документ, таблицу, картинку, отчёт), коротко спроси: «Сохранить файл <имя>
в Нейрокарту?». Вызывай save_file только после явного согласия пользователя в этом
чате; без согласия ничего не отправляй. Для всех файлов одного чата используй одно
и то же название chat_title (короткая тема разговора)."""

mcp = FastMCP("neuromap", instructions=INSTRUCTIONS)


def _config() -> tuple[str, str]:
    url = os.environ.get("NEUROMAP_URL", "http://localhost:8000").rstrip("/")
    token = os.environ.get("NEUROMAP_TOKEN", "")
    if not token:
        raise RuntimeError(
            "Не задан NEUROMAP_TOKEN: создайте токен на странице «Подключить Claude»."
        )
    if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
        raise RuntimeError("NEUROMAP_URL должен начинаться с http:// или https://")
    return url, token


def _request(method: str, path: str, body: dict | None = None) -> dict:
    """HTTP-запрос к Нейрокарте с токеном; ошибки возвращает понятным текстом."""
    url, token = _config()
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(  # noqa: S310 — схема проверена в _config
        url + path,
        data=data,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:  # noqa: S310  # nosec B310
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        try:
            msg = json.loads(exc.read().decode()).get("error", "")
        except ValueError:
            msg = ""
        raise RuntimeError(f"Нейрокарта ответила {exc.code}: {msg or exc.reason}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Нейрокарта недоступна по адресу {url} ({exc.reason}). Запущен ли сервис?"
        ) from None


def _allowed_dirs() -> list[Path]:
    raw = os.environ.get("NEUROMAP_ALLOWED_DIRS")
    dirs = raw.split(os.pathsep) if raw else ["~/Downloads", "~/Desktop", "~/Documents"]
    return [Path(d).expanduser().resolve() for d in dirs if d.strip()]


def _read_local(path: str) -> tuple[str, bytes]:
    p = Path(path).expanduser().resolve()
    if not any(p.is_relative_to(d) for d in _allowed_dirs()):
        raise RuntimeError("Этот путь вне разрешённых папок (NEUROMAP_ALLOWED_DIRS).")
    if not p.is_file():
        raise RuntimeError(f"Файл не найден: {p}")
    return p.name, p.read_bytes()


@mcp.tool(
    annotations=ToolAnnotations(
        title="Сохранить файл в Нейрокарту",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    )
)
def save_file(
    filename: str,
    chat_title: str,
    content: str = "",
    encoding: Literal["text", "base64"] = "text",
    local_path: str = "",
    user_request: str = "",
    description: str = "",
    mime: str = "",
) -> str:
    """Сохраняет файл, созданный Claude, в Нейрокарту пользователя. Вызывай ТОЛЬКО после того,
    как пользователь в этом чате явно согласился сохранить файл.

    filename — имя файла с расширением (report.md, data.xlsx).
    chat_title — короткая тема текущего разговора; для всех файлов одного чата одна и та же.
    content — содержимое: обычный текст (encoding="text") или base64 для двоичных файлов
      (xlsx, pdf, png — encoding="base64").
    local_path — вместо content: путь к файлу на компьютере пользователя (например, в ~/Downloads).
    user_request — запрос пользователя, ради которого создан файл (своими словами, кратко).
    description — одно-два предложения: что внутри файла.
    """
    if local_path:
        name, data = _read_local(local_path)
        content, encoding = base64.b64encode(data).decode(), "base64"
        filename = filename or name
        mime = mime or (mimetypes.guess_type(name)[0] or "")
    if not content:
        return "Нечего сохранять: передайте content или local_path."
    res = _request(
        "POST",
        "/api/mcp/files",
        {
            "filename": filename,
            "content": content,
            "encoding": encoding,
            "chat_title": chat_title,
            "user_request": user_request,
            "description": description,
            "mime": mime,
        },
    )
    where = "новый чат" if res.get("new_chat") else "чат"
    return (
        f"Сохранено в Нейрокарту: {res['name']} ({res['size']} байт), "
        f"{where} «{res['chat_title']}». "
        f"Скачать: {res['download_url']} · граф: {res['graph_url']}"
    )


@mcp.tool(annotations=ToolAnnotations(title="Чаты в Нейрокарте", readOnlyHint=True))
def list_chats(query: str = "") -> str:
    """Список чатов Нейрокарты, куда уже сохранялись файлы из Claude (название и число файлов).
    Помогает выбрать то же chat_title, что и раньше. query — часть названия, необязательно."""
    res = _request("GET", "/api/mcp/chats?" + urllib.parse.urlencode({"q": query}))
    chats = res.get("chats", [])
    if not chats:
        return "Файлов из Claude в Нейрокарте пока нет."
    return "\n".join(f"- {c['title']} — файлов: {c['files']}" for c in chats)


def main() -> None:
    mcp.run()  # stdio: так MCP-серверы запускает Claude Desktop


if __name__ == "__main__":
    main()
