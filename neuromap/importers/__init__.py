"""Разбор выгрузок чатов нейросетей в единый формат.

Только стандартная библиотека: модуль не зависит от Flask и БД.
"""

from __future__ import annotations

import re as _re
from dataclasses import dataclass, field
from datetime import UTC, datetime

PROVIDERS = {"chatgpt": "ChatGPT", "claude": "Claude", "deepseek": "DeepSeek"}


class ImportErrorRu(Exception):
    """Ошибка разбора с сообщением для пользователя на русском."""


MAX_CONTENT = 200_000  # символов содержимого артефакта


@dataclass
class Attachment:
    name: str
    mime: str = ""
    size: int = 0
    origin: str = "user"  # "user" — прикрепил человек, "assistant" — создала нейросеть
    content: str | None = None  # текст артефакта, если он есть в выгрузке


@dataclass
class Message:
    role: str  # "user" | "assistant"
    text: str
    created_at: datetime | None = None
    attachments: list[Attachment] = field(default_factory=list)


@dataclass
class Conversation:
    external_id: str
    title: str
    created_at: datetime | None
    updated_at: datetime | None
    messages: list[Message] = field(default_factory=list)

    @property
    def attachments(self) -> list[Attachment]:
        return [a for m in self.messages for a in m.attachments]


def parse_time(value: object) -> datetime | None:
    """Число (сек или мс с эпохи) или ISO-строка → datetime в UTC; иначе None."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        ts = float(value)
        if ts > 1e12:  # миллисекунды
            ts /= 1000
        try:
            return datetime.fromtimestamp(ts, tz=UTC)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(value, str):
        s = value.strip()
        try:
            return parse_time(float(s))
        except ValueError:
            pass
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return None


PLACEHOLDER = _re.compile(
    r"\n?```\s*\n?This block is not supported on your current device yet\.\s*\n?```\n?", _re.I
)
GENERIC_FILE = _re.compile(
    r"^(image-\d+(-\d+)*|image|pasted[ _-]?image.*|screenshot|изображение\b.*|file)(\.\w{2,5})?$",
    _re.I,
)


def is_generic_name(name: str) -> bool:
    """Безликие имена (image-0-0.jpg и т. п.) нельзя склеивать между разными чатами."""
    return bool(GENERIC_FILE.match(name.strip()))


def clean_text(text: str) -> str:
    """Убирает заглушки «This block is not supported…» вместо служебных блоков."""
    return PLACEHOLDER.sub("\n", text).strip("\n")


def finalize(conv: Conversation) -> Conversation:
    """Заполняет пустые даты и название; файлы в ответах помечает как созданные нейросетью."""
    for m in conv.messages:
        for a in m.attachments:
            if m.role == "assistant":
                a.origin = "assistant"
            if a.content is not None:
                a.content = a.content[:MAX_CONTENT]
                a.size = a.size or len(a.content.encode())
    times = [m.created_at for m in conv.messages if m.created_at]
    if conv.created_at is None and times:
        conv.created_at = min(times)
    if conv.updated_at is None:
        conv.updated_at = max(times) if times else conv.created_at
    if not conv.title.strip():
        first = next((m.text for m in conv.messages if m.role == "user" and m.text.strip()), "")
        line = (first.strip().splitlines() or [""])[0][:80].strip()
        if not line and conv.created_at:  # в выгрузке нет текста — назвать по дате
            line = "Чат от " + conv.created_at.strftime("%d.%m.%Y")
        conv.title = line or "Без названия"
    conv.title = conv.title.strip()[:300]
    return conv
