"""Нагрузка: вход, «Мои нейросети», граф и карточки чатов.

Перед запуском: в приложении есть пользователь load / password123 с загруженной выгрузкой
ChatGPT (см. docs/06-testing.md). Запуск:
uv run locust -f loadtests/locustfile.py --headless -u 20 -r 5 -t 1m --host http://127.0.0.1:8000
"""

import random
import re

from locust import HttpUser, between, task

CSRF = re.compile(r'name="csrf_token" value="([^"]+)"')


class Viewer(HttpUser):
    wait_time = between(0.5, 2)

    def on_start(self):
        page = self.client.get("/login").text
        token = CSRF.search(page).group(1)
        self.client.post(
            "/login", data={"username": "load", "password": "password123", "csrf_token": token}
        )
        graph = self.client.get("/api/graph/chatgpt").json()
        self.chats = [n["data"]["db_id"] for n in graph["nodes"] if n["data"]["kind"] == "chat"]

    @task(3)
    def graph(self):
        self.client.get("/api/graph/chatgpt")

    @task(1)
    def graph_by_month(self):
        self.client.get("/api/graph/chatgpt?group=month", name="/api/graph/chatgpt?group=month")

    @task(4)
    def chat_card(self):
        self.client.get(f"/api/chat/{random.choice(self.chats)}", name="/api/chat/[id]")  # noqa: S311

    @task(1)
    def sources(self):
        self.client.get("/sources")
