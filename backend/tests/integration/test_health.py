from pathlib import Path

from fastapi.testclient import TestClient

from myinvoices.config import Settings
from myinvoices.main import create_app


def test_health_reports_ok_and_version(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "test"}


def test_ready_when_data_dir_is_writable(client: TestClient) -> None:
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"data_dir": True, "database": True}}


def test_not_ready_when_data_dir_is_unusable(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    settings = Settings(data_dir=blocker / "data", version="test")
    with TestClient(create_app(settings)) as client:
        response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {
        "status": "not_ready",
        "checks": {"data_dir": False, "database": False},
    }


def test_health_endpoints_are_hidden_from_openapi_metrics(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert "/metrics" not in paths
    assert "/health" in paths


def test_startup_creates_and_migrates_the_database(client: TestClient, settings: Settings) -> None:
    assert settings.db_path.is_file()
    assert client.app.state.session_factory is not None  # type: ignore[attr-defined]


def test_readiness_fails_when_the_database_stops_answering(client: TestClient) -> None:
    client.app.state.engine.dispose()  # type: ignore[attr-defined]
    client.app.state.engine = None  # type: ignore[attr-defined]
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json()["checks"]["database"] is False
