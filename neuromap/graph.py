"""Сборка элементов графа (формат Cytoscape.js) из простых словарей.

Не зависит от Flask и БД: вход — списки dict, выход — {"nodes": [...], "edges": [...]}.
"""

from __future__ import annotations

from datetime import datetime

from .importers import is_generic_name

MONTHS = [
    "январь", "февраль", "март", "апрель", "май", "июнь",
    "июль", "август", "сентябрь", "октябрь", "ноябрь", "декабрь",
]  # fmt: skip


def month_key(dt: datetime | None) -> str:
    return dt.strftime("%Y-%m") if dt else "без даты"


def month_label(key: str) -> str:
    if key == "без даты":
        return key
    year, month = key.split("-")
    return f"{MONTHS[int(month) - 1]} {year}"


def build_graph(
    provider: str,
    provider_label: str,
    topics: list[dict],
    chats: list[dict],
    files: list[dict],
    group: str = "topic",
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    """Строит граф.

    topics: {id, label, keywords}; chats: {id, title, created_at, updated_at, message_count,
    topic_id}; files: {id, conversation_id, name, size}. group: "topic" или "month".
    date_from/date_to — "ГГГГ-ММ" включительно по дате создания чата.
    Одинаковые по имени файлы одного происхождения (от человека или от нейросети)
    объединяются в один узел и связывают свои чаты.
    """

    def in_range(c: dict) -> bool:
        key = month_key(c.get("created_at"))
        if key == "без даты":
            return not (date_from or date_to)
        return (not date_from or key >= date_from) and (not date_to or key <= date_to)

    chats = [c for c in chats if in_range(c)]
    root = f"p:{provider}"
    nodes = [
        {"data": {"id": root, "label": provider_label, "kind": "provider", "count": len(chats)}}
    ]
    edges = []
    topic_by_id = {t["id"]: t for t in topics}

    if group == "month":
        months: dict[str, int] = {}
        for c in chats:
            k = month_key(c.get("created_at"))
            months[k] = months.get(k, 0) + 1
        for k in sorted(months):
            nid = f"m:{k}"
            nodes.append(
                {
                    "data": {
                        "id": nid,
                        "label": month_label(k),
                        "kind": "month",
                        "key": k,
                        "count": months[k],
                    }
                }
            )
            edges.append({"data": {"id": f"e:{root}:{nid}", "source": root, "target": nid}})
        parent_of = {c["id"]: f"m:{month_key(c.get('created_at'))}" for c in chats}
    else:
        sizes: dict[int | None, int] = {}
        for c in chats:
            sizes[c.get("topic_id")] = sizes.get(c.get("topic_id"), 0) + 1
        for tid, size in sizes.items():
            t = topic_by_id.get(tid)
            nid = f"t:{tid}" if t else "t:none"
            label = t["label"] if t else "без темы"
            nodes.append(
                {
                    "data": {
                        "id": nid,
                        "label": label,
                        "kind": "topic",
                        "count": size,
                        "topic_id": tid,
                    }
                }
            )
            edges.append({"data": {"id": f"e:{root}:{nid}", "source": root, "target": nid}})
        parent_of = {
            c["id"]: (f"t:{c['topic_id']}" if c.get("topic_id") in topic_by_id else "t:none")
            for c in chats
        }

    for c in chats:
        nid = f"c:{c['id']}"
        t = topic_by_id.get(c.get("topic_id"))
        nodes.append(
            {
                "data": {
                    "id": nid,
                    "label": c["title"],
                    "kind": "chat",
                    "db_id": c["id"],
                    "count": c.get("message_count", 0),
                    "created": c["created_at"].isoformat() if c.get("created_at") else None,
                    "topic": t["label"] if t else None,
                }
            }
        )
        edges.append(
            {
                "data": {
                    "id": f"e:{parent_of[c['id']]}:{nid}",
                    "source": parent_of[c["id"]],
                    "target": nid,
                }
            }
        )

    visible = {c["id"] for c in chats}
    file_nodes: dict[tuple[str, str], str] = {}
    file_data: dict[str, dict] = {}
    for f in files:
        if f["conversation_id"] not in visible:
            continue
        origin = f.get("origin") or "user"
        key = (origin, f["name"].strip().lower())
        if is_generic_name(f["name"]):  # image-0-0.jpg из разных чатов — разные файлы
            key = (origin, f"{key[1]}#{f['conversation_id']}")
        if key not in file_nodes:
            nid = f"f:{len(file_nodes)}"
            file_nodes[key] = nid
            data = {"id": nid, "label": f["name"], "kind": "file", "name": f["name"], "count": 0,
                    "origin": origin, "content_ids": []}  # fmt: skip
            file_data[nid] = data
            nodes.append({"data": data})
        if f.get("has_content"):
            file_data[file_nodes[key]]["content_ids"].append(f["id"])
        nid = file_nodes[key]
        eid = f"e:c:{f['conversation_id']}:{nid}"
        edges.append({"data": {"id": eid, "source": f"c:{f['conversation_id']}", "target": nid}})
    # убрать дубли рёбер (один файл дважды в одном чате)
    seen: set[str] = set()
    edges = [e for e in edges if not (e["data"]["id"] in seen or seen.add(e["data"]["id"]))]
    # счётчик чатов у файла
    counts: dict[str, int] = {}
    for e in edges:
        if e["data"]["target"].startswith("f:"):
            counts[e["data"]["target"]] = counts.get(e["data"]["target"], 0) + 1
    for n in nodes:
        if n["data"]["kind"] == "file":
            n["data"]["count"] = counts.get(n["data"]["id"], 0)
    return {"nodes": nodes, "edges": edges}
