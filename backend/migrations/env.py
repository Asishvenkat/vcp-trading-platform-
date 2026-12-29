from alembic import context
from sqlalchemy import create_engine

from app.config import Settings
from app.db import Base

with create_engine(Settings().database_url).connect() as connection:
    context.configure(
        connection=connection, target_metadata=Base.metadata, render_as_batch=True
    )
    with context.begin_transaction():
        context.run_migrations()
