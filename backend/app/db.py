"""A single paper desk, serialized under a write lock to prevent duplicate fills."""

from contextlib import contextmanager
from threading import RLock

from sqlalchemy import (
    JSON,
    Float,
    ForeignKey,
    String,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column


class Base(DeclarativeBase):
    pass


class Desk(Base):
    __tablename__ = "desk"
    id: Mapped[int] = mapped_column(primary_key=True)
    revision: Mapped[int]
    body: Mapped[dict] = mapped_column(JSON)


class Login(Base):
    __tablename__ = "login_session"
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    expires: Mapped[float] = mapped_column(Float(53))
    identity: Mapped[str] = mapped_column(String(64))


class Instrument(Base):
    __tablename__ = "instrument"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    sector: Mapped[str] = mapped_column(String(100))
    actions: Mapped[dict] = mapped_column(JSON, default=dict)


class Candle(Base):
    __tablename__ = "candle"
    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    resolution: Mapped[str] = mapped_column(String(8), primary_key=True)
    stamp: Mapped[str] = mapped_column(String(24), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Store:
    def __init__(self, url: str):
        self.sqlite = url.startswith("sqlite")
        self.lock = RLock()
        options = (
            {"connect_args": {"check_same_thread": False, "timeout": 20}}
            if self.sqlite
            else {}
        )
        self.engine = create_engine(
            url, hide_parameters=True, pool_pre_ping=True, **options
        )
        if self.sqlite:

            @event.listens_for(self.engine, "connect")
            def set_wal(connection, _):
                connection.execute("PRAGMA journal_mode=WAL")

    @contextmanager
    def transaction(self):
        with self.lock, Session(self.engine, expire_on_commit=False) as db, db.begin():
            if self.sqlite:
                db.execute(text("BEGIN IMMEDIATE"))
            yield db

    def read(self) -> Desk:
        with Session(self.engine) as db:
            return db.get(Desk, 1)

    @contextmanager
    def edit(self):
        with self.transaction() as db:
            desk = db.get(Desk, 1, with_for_update=True)
            yield desk
            if db.is_modified(desk):
                desk.revision += 1


class Hub(Base):
    __tablename__ = "signal_hub"
    owner: Mapped[str] = mapped_column(String(64), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)


class Record(Base):
    __tablename__ = "signal_record"
    __table_args__ = (UniqueConstraint("owner", "key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("signal_hub.owner"), index=True)
    key: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[dict] = mapped_column(JSON)


class Experiment(Base):
    __tablename__ = "experiment"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner: Mapped[str] = mapped_column(ForeignKey("signal_hub.owner"), index=True)
    kind: Mapped[str] = mapped_column(String(24), index=True)
    stamp: Mapped[str] = mapped_column(String(40))
    body: Mapped[dict] = mapped_column(JSON)
