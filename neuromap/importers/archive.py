"""Безопасное чтение загруженного .zip или .json и выбор разборщика."""

from __future__ import annotations

import io
import json
import zipfile
from datetime import UTC, datetime
from pathlib import PurePosixPath

from . import Conversation, ImportErrorRu
from .chatgpt import is_chatgpt, parse_chatgpt
from .claude import is_claude, parse_claude
from .generic import parse_generic
from .text import decode, parse_text

MAX_UNPACKED = 300 * 1024 * 1024
MAX_ENTRIES = 20000


def _load_json(raw: bytes, name: str) -> object:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportErrorRu(f"Файл {name} не является корректным JSON.") from exc


def _read_zip(data: bytes) -> list[tuple[str, bytes, datetime | None]]:
    """Возвращает (имя, байты, дата файла) нужных файлов архива с проверкой размеров."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportErrorRu("Архив повреждён или это не zip.") from exc
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_ENTRIES:
        raise ImportErrorRu("В архиве слишком много файлов.")
    names = {i: PurePosixPath(i.filename).name.lower() for i in infos}
    infos = [i for i in infos if not names[i].startswith(("._", "."))]  # служебные файлы macOS
    jsons = [i for i in infos if names[i].endswith(".json")]
    preferred = [i for i in jsons if names[i].startswith("conversations")]
    chosen = preferred or [
        i for i in jsons if names[i] not in {"user.json", "users.json", "projects.json"}
    ]
    if not chosen:
        chosen = [i for i in infos if names[i].endswith(".txt")]
    if not chosen:
        raise ImportErrorRu("В архиве нет conversations.json, других JSON или .txt с чатами.")
    total = 0
    files = []
    for info in chosen:
        total += info.file_size
        if total > MAX_UNPACKED:
            raise ImportErrorRu("Распакованный архив больше 300 МБ — загрузка отклонена.")
        with zf.open(info) as fh:
            raw = fh.read(MAX_UNPACKED + 1)
        if len(raw) > info.file_size or len(raw) > MAX_UNPACKED:
            raise ImportErrorRu("Размер файла в архиве не совпадает с заявленным.")
        try:
            when = datetime(*info.date_time, tzinfo=UTC)
        except ValueError:
            when = None
        files.append((info.filename, raw, when))
    return files


def detect_format(doc: object) -> str:
    """Возвращает 'chatgpt', 'claude' или 'generic' по первому чату документа."""
    items = doc if isinstance(doc, list) else [doc]
    first = next((x for x in items if isinstance(x, dict)), None)
    if first is None:
        return "generic"
    if is_chatgpt(first):
        return "chatgpt"
    if is_claude(first):
        return "claude"
    return "generic"


def read_upload(filename: str, data: bytes) -> tuple[str, list[Conversation]]:
    """Разбирает загрузку; возвращает (формат, чаты). Ошибки — ImportErrorRu.

    Форматы: 'chatgpt', 'claude', 'generic' (JSON DeepSeek и универсальный), 'text' (.txt).
    """
    name = (filename or "").lower()
    if name.endswith(".zip"):
        files = _read_zip(data)
    elif name.endswith((".json", ".txt")):
        files = [(filename, data, None)]
    else:
        raise ImportErrorRu("Поддерживаются только файлы .zip, .json и .txt.")

    fmt = None
    result: list[Conversation] = []
    for fname, raw, when in files:
        if fname.lower().endswith(".txt"):
            kind = "text"
            result += parse_text(fname, decode(raw), when)
        else:
            doc = _load_json(raw, fname)
            kind = detect_format(doc)
            if kind == "chatgpt":
                result += parse_chatgpt(doc)
            elif kind == "claude":
                result += parse_claude(doc)
            else:
                result += parse_generic(doc)
        fmt = fmt or kind
    if not result:
        if fmt == "text":
            raise ImportErrorRu(
                "В .txt не найдены реплики. Каждая реплика должна начинаться со строки "
                "«User:» или «DeepSeek:»."
            )
        raise ImportErrorRu("В файле не найдено ни одного чата.")
    return fmt or "generic", result
