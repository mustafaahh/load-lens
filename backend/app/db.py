from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Base declarative class for all SQLAlchemy ORM models."""


def build_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured for SQLite concurrency and foreign keys."""
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    sa_engine = create_engine(database_url, connect_args=connect_args)
    if is_sqlite:
        @event.listens_for(sa_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: Any, _record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return sa_engine


settings = get_settings()
engine = build_engine(settings.database_url)
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


def create_tables(target_engine: Engine | None = None) -> None:
    """Create all ORM database tables on the target engine."""
    import app.models  # noqa: F401 - ensures models register on Base.metadata

    Base.metadata.create_all(bind=target_engine or engine)


def get_db() -> Iterator[Session]:
    """Yield a database session per request and close it cleanly afterward."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
