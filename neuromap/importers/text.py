"""Разбор чата, выгруженного в .txt (например, экспорт DeepSeek).

Формат: реплики начинаются со строки «Говорящий: текст»; реплика продолжается до следующей
такой строки. Название чата — имя файла (подчёркивания → пробелы). Дат в .txt нет:
берётся дата файла в архиве, если она есть.
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import PurePosixPath

from . import Conversation, Message, finalize

USER = {"user", "you", "human", "me", "вы", "я", "пользователь"}
ASSISTANT = {
    "deepseek",
    "assistant",
    "ai",
    "chatgpt",
    "gpt",
    "claude",
    "bot",
    "ассистент",
    "модель",
}
SPEAKER = re.compile(
    r"^\s*(?P<who>"
    + "|".join(sorted(USER | ASSISTANT, key=len, reverse=True))
    + r")\s*:\s?(?P<rest>.*)$",
    re.IGNORECASE,
)


def decode(data: bytes) -> str:
    """UTF-8 (с BOM или без), иначе Windows-1251."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1251", errors="replace")


def title_from_filename(filename: str) -> str:
    stem = PurePosixPath(filename.replace("\\", "/")).stem
    stem = re.sub(r"^[0-9a-f]{8}-", "", stem)  # служебный префикс загрузки
    return re.sub(r"[_\s]+", " ", stem).strip()


def parse_text(filename: str, text: str, file_time: datetime | None = None) -> list[Conversation]:
    """Один .txt → один чат; без реплик с метками говорящего — пустой список."""
    messages: list[Message] = []
    role, lines = None, []

    def flush() -> None:
        body = "\n".join(lines).strip()
        if role and body:
            messages.append(Message(role, body, file_time))

    for line in text.splitlines():
        m = SPEAKER.match(line)
        if m:
            flush()
            role = "user" if m["who"].lower() in USER else "assistant"
            lines = [m["rest"]]
        elif role:
            lines.append(line)
    flush()
    if not messages:
        return []
    title = title_from_filename(filename)
    basis = title + "\n" + messages[0].text[:500]
    ext = "txt-" + hashlib.sha256(basis.encode()).hexdigest()[:16]
    return [finalize(Conversation(ext, title, file_time, file_time, messages))]
