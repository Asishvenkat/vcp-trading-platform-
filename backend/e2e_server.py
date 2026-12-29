"""Temporary end-to-end backend. Never reuse an operator database or settings."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from alembic import command
from alembic.config import Config

from app.config import Settings

if __name__ == "__main__":
    if not Path("../frontend/dist/index.html").exists():
        raise RuntimeError("Build the frontend before running browser tests")
    with TemporaryDirectory(dir=".") as root:
        os.environ["DATABASE_URL"] = "sqlite:///" + root + "/test.sqlite"
        for setting in Settings.model_fields:
            if setting != "database_url":
                os.environ.pop(setting.upper(), None)
        settings = Settings(_env_file=None, enable_scheduler=False)
        from app.main import create_app

        command.upgrade(Config("alembic.ini"), "head")
        uvicorn.run(create_app(settings), port=3184, access_log=False)
