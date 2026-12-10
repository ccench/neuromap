"""Безопасное чтение загруженного .zip или .json и выбор разборщика."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import PurePosixPath

from . import Conversation, ImportErrorRu
from .chatgpt import is_chatgpt, parse_chatgpt
from .claude import is_claude, parse_claude
from .generic import parse_generic

MAX_UNPACKED = 300 * 1024 * 1024
MAX_ENTRIES = 20000


def _load_json(raw: bytes, name: str) -> object:
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ImportErrorRu(f"Файл {name} не является корректным JSON.") from exc


def _read_zip(data: bytes) -> list[object]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as exc:
        raise ImportErrorRu("Архив повреждён или это не zip.") from exc
    infos = [i for i in zf.infolist() if not i.is_dir()]
    if len(infos) > MAX_ENTRIES:
        raise ImportErrorRu("В архиве слишком много файлов.")
    jsons = [i for i in infos if i.filename.lower().endswith(".json")]
    names = {i: PurePosixPath(i.filename).name.lower() for i in jsons}
    preferred = [i for i in jsons if names[i].startswith("conversations")]
    chosen = preferred or [
        i for i in jsons if names[i] not in {"user.json", "users.json", "projects.json"}
    ]
    if not chosen:
        raise ImportErrorRu("В архиве нет conversations.json или других JSON с чатами.")
    total = 0
    docs = []
    for info in chosen:
        total += info.file_size
        if total > MAX_UNPACKED:
            raise ImportErrorRu("Распакованный архив больше 300 МБ — загрузка отклонена.")
        with zf.open(info) as fh:
            raw = fh.read(MAX_UNPACKED + 1)
        if len(raw) > info.file_size or len(raw) > MAX_UNPACKED:
            raise ImportErrorRu("Размер файла в архиве не совпадает с заявленным.")
        docs.append(_load_json(raw, info.filename))
    return docs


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
    """Разбирает загрузку; возвращает (формат, чаты). Ошибки — ImportErrorRu."""
    name = (filename or "").lower()
    if name.endswith(".zip"):
        docs = _read_zip(data)
    elif name.endswith(".json"):
        docs = [_load_json(data, filename)]
    else:
        raise ImportErrorRu("Поддерживаются только файлы .zip и .json.")

    fmt = None
    result: list[Conversation] = []
    for doc in docs:
        kind = detect_format(doc)
        fmt = fmt or kind
        if kind == "chatgpt":
            result += parse_chatgpt(doc)
        elif kind == "claude":
            result += parse_claude(doc)
        else:
            result += parse_generic(doc)
    if not result:
        raise ImportErrorRu("В файле не найдено ни одного чата.")
    return fmt or "generic", result
