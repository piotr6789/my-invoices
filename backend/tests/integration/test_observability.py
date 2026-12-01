import json

import pytest
from fastapi.testclient import TestClient

from myinvoices.config import Settings
from myinvoices.main import create_app


def test_request_id_is_generated_and_returned(client: TestClient) -> None:
    response = client.get("/health")
    assert len(response.headers["x-request-id"]) >= 16


def test_valid_incoming_request_id_is_kept(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "abc-123"})
    assert response.headers["x-request-id"] == "abc-123"


def test_unsafe_incoming_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "bad id\twith spaces" * 10})
    assert response.headers["x-request-id"] != "bad id\twith spaces" * 10
    assert " " not in response.headers["x-request-id"]


def test_metrics_expose_http_counters_with_route_templates(client: TestClient) -> None:
    client.get("/health")
    client.get("/does-not-exist")
    body = client.get("/metrics").text
    assert 'http_requests_total{method="GET",route="/health",status="200"} 1.0' in body
    assert 'route="unmatched",status="404"' in body
    assert "http_request_duration_seconds_bucket" in body
    assert 'myinvoices_build_info{version="test"} 1.0' in body


def test_metrics_do_not_leak_raw_paths(client: TestClient) -> None:
    client.get("/secret/account/123456")  # privacy-ignore: fake id
    assert "123456" not in client.get("/metrics").text


def test_access_log_is_structured_json_with_request_id(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    # The access line is written after the response is sent, so read output after shutdown.
    with TestClient(create_app(settings)) as client:
        client.get("/nope", headers={"X-Request-ID": "trace-1"})
    lines = [line for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    entries = [json.loads(line) for line in lines]
    access = [e for e in entries if e.get("event") == "http_request" and e["path"] == "/nope"]
    assert access, entries
    entry = access[-1]
    assert entry["request_id"] == "trace-1"
    assert entry["status"] == 404
    assert entry["method"] == "GET"
    assert entry["duration_ms"] >= 0
    assert entry["level"] == "info"
    assert "timestamp" in entry


def test_healthy_probes_are_logged_at_debug_only(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    with TestClient(create_app(settings)) as client:
        client.get("/health")
    assert '"path": "/health"' not in capsys.readouterr().out


def test_unhandled_exception_is_logged_counted_and_returns_500(
    settings: Settings, capsys: pytest.CaptureFixture[str]
) -> None:
    app = create_app(settings)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("kaboom")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500
        body = client.get("/metrics").text
    assert 'route="/boom",status="500"' in body
    assert "unhandled_exception" in capsys.readouterr().out
