"""Shared Pytest fixtures for QueueMind data layer tests."""

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from queuemind.db.session import create_db_engine, create_session_factory, init_db


@pytest.fixture()
def db_url(tmp_path: Path) -> str:
    """Return a temporary file-backed SQLite database URL."""
    db_file = tmp_path / "test_queuemind.db"
    return f"sqlite:///{db_file}"


@pytest.fixture()
def db_engine(db_url: str) -> Generator[Engine, None, None]:
    """Create and initialize a temporary SQLite database engine."""
    engine = create_db_engine(database_url=db_url)
    init_db(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def db_session_factory(db_engine: Engine) -> sessionmaker[Session]:
    """Return a sessionmaker bound to the test engine."""
    return create_session_factory(db_engine)


@pytest.fixture()
def db_session(db_session_factory: sessionmaker[Session]) -> Generator[Session, None, None]:
    """Yield a clean SQLAlchemy session for each test."""
    session = db_session_factory()
    try:
        yield session
    finally:
        session.close()
