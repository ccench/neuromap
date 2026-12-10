"""Разбор выгрузок чатов нейросетей в единый формат.

Только стандартная библиотека: модуль не зависит от Flask и БД.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime

PROVIDERS = {"chatgpt": "ChatGPT", "claude": "Claude", "deepseek": "DeepSeek"}


class ImportErrorRu(Exception):
    """Ошибка разбора с сообщением для пользователя на русском."""


@dataclass
class Attachment:
    name: str
    mime: str = ""
    size: int = 0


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


def finalize(conv: Conversation) -> Conversation:
    """Заполняет пустые даты и название по сообщениям."""
    times = [m.created_at for m in conv.messages if m.created_at]
    if conv.created_at is None and times:
        conv.created_at = min(times)
    if conv.updated_at is None:
        conv.updated_at = max(times) if times else conv.created_at
    if not conv.title.strip():
        first = next((m.text for m in conv.messages if m.role == "user" and m.text.strip()), "")
        conv.title = (first.strip().splitlines() or ["Без названия"])[0][:80] or "Без названия"
    conv.title = conv.title.strip()[:300]
    return conv
