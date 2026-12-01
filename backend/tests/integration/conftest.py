from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from myinvoices.config import Settings
from myinvoices.main import create_app


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    return Settings(
        data_dir=tmp_path / "data",
        log_json=True,
        log_level="INFO",
        version="test",
        demo_latency_ms=0,
        ksef_sync_on_start=False,
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def db_session(tmp_path: Path) -> Iterator[Session]:
    from myinvoices.db.session import make_engine, make_session_factory, run_migrations

    engine = make_engine(tmp_path / "test.sqlite3")
    run_migrations(engine)
    session = make_session_factory(engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()
