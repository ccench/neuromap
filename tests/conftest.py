import pytest

from neuromap import create_app


@pytest.fixture()
def app():
    return create_app(
        {"TESTING": True, "SECRET_KEY": "test", "SQLALCHEMY_DATABASE_URI": "sqlite://"}
    )


@pytest.fixture()
def client(app):
    return app.test_client()
