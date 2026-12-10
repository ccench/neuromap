"""Замер импорта N чатов (по умолчанию 1000) в БД из DATABASE_URL. Только для проверки НФТ."""

import json
import sys
import time

from neuromap import create_app
from neuromap.extensions import db
from neuromap.importers.archive import read_upload
from neuromap.models import User
from neuromap.services import get_or_create_source, import_conversations
from scripts.make_samples import _conversations, chatgpt_doc

n = int(sys.argv[1]) if len(sys.argv) > 1 else 1000
import random  # noqa: E402

rnd = random.Random(1)  # noqa: S311
convs = []
while len(convs) < n:
    convs += _conversations("chatgpt", rnd)
data = json.dumps(chatgpt_doc(convs[:n]), ensure_ascii=False).encode()
app = create_app()
with app.app_context():
    user = User(username=f"bench{int(time.time())}")
    user.set_password("password123")
    db.session.add(user)
    db.session.commit()
    t0 = time.perf_counter()
    _, items = read_upload("conversations.json", data)
    t1 = time.perf_counter()
    stats = import_conversations(get_or_create_source(user.id, "chatgpt"), items, "bench")
    t2 = time.perf_counter()
    print(f"чатов {len(items)}: разбор {t1 - t0:.2f} с, импорт {t2 - t1:.2f} с, тем {stats.topics}")
