import os
import re
from pathlib import Path

import pytest

from neuromap import create_app
from neuromap.extensions import db

SAMPLES = Path(__file__).resolve().parent.parent / "samples"


@pytest.fixture()
def app(tmp_path):
    url = os.environ.get("TEST_DATABASE_URL", "sqlite://")
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test",
            "SQLALCHEMY_DATABASE_URI": url,
            "WTF_CSRF_ENABLED": False,
            "FILES_DIR": str(tmp_path / "files"),
        }
    )
    with app.app_context():
        db.drop_all()
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def register(client, username="alice", password="password123"):
    return client.post(
        "/register", data={"username": username, "password": password, "password2": password}
    )


def upload(client, provider, name):
    data = (SAMPLES / name).read_bytes()
    from io import BytesIO

    return client.post(
        f"/sources/{provider}/upload",
        data={"file": (BytesIO(data), name)},
        content_type="multipart/form-data",
        follow_redirects=True,
    )


@pytest.fixture()
def logged(client):
    register(client)
    return client


def text(resp) -> str:
    return re.sub(r"\s+", " ", resp.get_data(as_text=True))
