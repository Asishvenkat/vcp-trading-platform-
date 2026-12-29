import time

import pytest
from alembic import command
from alembic.config import Config
from pydantic import ValidationError
from sqlalchemy import inspect

from app.config import Settings
from app.db import Desk, Store
from app.auth import digest, identity, Login, signed_in, hasher
from types import SimpleNamespace


def test_migrate_and_rollback(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "test.db")
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    command.check(cfg)
    store = Store(url)
    with store.transaction() as s:
        s.add(Desk(id=1, revision=0, body={}))
    with pytest.raises(RuntimeError):
        with store.edit() as row:
            row.body = {"wrong": 1}
            raise RuntimeError
    assert store.read().body == {}
    with store.edit() as row:
        row.body = {"cursor": 2}
    assert store.read().revision == 1
    store.engine.dispose()
    command.downgrade(cfg, "base")
    assert "desk" not in inspect(store.engine).get_table_names()
    command.upgrade(cfg, "head")


def test_session_bound_to_credentials(tmp_path, monkeypatch):
    url = "sqlite:///" + str(tmp_path / "access.sqlite")
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    state = SimpleNamespace(store=Store(url), settings=Settings(_env_file=None))
    with state.store.transaction() as s:
        for token, delta in [("good", 60), ("bad", -60)]:
            s.add(
                Login(
                    digest=digest(token),
                    expires=time.time() + delta,
                    identity=identity(state.settings),
                )
            )
    assert signed_in(state, "good")
    assert not signed_in(state, "bad")
    state.settings = Settings(_env_file=None, password_hash=hasher.hash("fixture"))
    assert not signed_in(state, "good")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, password_hash=None, fyers_secret="test")
