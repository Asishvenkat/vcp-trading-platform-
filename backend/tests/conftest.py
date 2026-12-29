import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


@pytest.fixture()
def settings(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "case.sqlite")
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    return Settings(
        _env_file=None,
        database_url=url,
        enable_scheduler=False,
        redis_url="",
        password_hash=None,
        fyers_access_token=None,
        fyers_secret=None,
        telegram_token=None,
    )


@pytest.fixture()
def client(settings):
    with TestClient(create_app(settings)) as test:
        test.headers.update({"X-Pivot": "app"})
        assert test.post("/api/auth/login", json={"demo": True}).status_code == 200
        yield test
