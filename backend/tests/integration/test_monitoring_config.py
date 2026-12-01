"""The monitoring stack as code must only reference metrics the app really exposes."""

import json
import re
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

MONITORING = Path(__file__).resolve().parents[3] / "deploy" / "monitoring"
METRIC = re.compile(r"\b((?:myinvoices|http|web_vitals|process)_[a-z0-9_]+|up)\b")
SUFFIXES = ("_bucket", "_count", "_sum", "_total", "_created")


def referenced(expression: str) -> set[str]:
    return set(METRIC.findall(re.sub(r'"[^"]*"', "", expression)))


def exposed(client: TestClient) -> set[str]:
    # Make every conditional family appear: a sync state, run and a vital sample.
    client.post("/vitals", content='{"name":"lcp","value":1,"path":"/"}')
    client.post("/vitals", content='{"name":"cls","value":0.1,"path":"/"}')
    client.post("/vitals", content='{"name":"inp","value":0.1,"path":"/"}')
    client.post("/vitals", content='{"name":"fcp","value":0.1,"path":"/"}')
    client.post("/vitals", content='{"name":"ttfb","value":0.1,"path":"/"}')
    names: set[str] = set()
    for line in client.get("/metrics").text.splitlines():
        match = re.match(r"^(?:# (?:HELP|TYPE) )?([a-zA-Z_:][a-zA-Z0-9_:]*)", line)
        if match:
            names.add(match.group(1))
    return names


def known(name: str, available: set[str]) -> bool:
    if name == "up" or name in available:
        return True
    return any(name.endswith(s) and name[: -len(s)] in available for s in SUFFIXES)


def dashboard_expressions() -> list[str]:
    data = json.loads((MONITORING / "grafana/dashboards/myinvoices.json").read_text("utf-8"))
    return [t["expr"] for p in data["panels"] for t in p.get("targets", [])]


def rule_expressions() -> list[str]:
    data = yaml.safe_load((MONITORING / "rules/myinvoices.yml").read_text("utf-8"))
    return [r["expr"] for g in data["groups"] for r in g["rules"]]


def test_dashboard_and_alerts_only_use_exposed_metrics(client: TestClient) -> None:
    available = exposed(client)
    # Business metrics that only appear once there is data are checked by name from the source.
    available |= {
        "myinvoices_ksef_last_success_timestamp_seconds",
        "myinvoices_ksef_last_sync_duration_seconds",
        "myinvoices_ksef_last_sync_failed",
        "myinvoices_invoices",
        "myinvoices_invoices_by_ksef_state",
        # The process collector reads /proc: present in the Linux container, absent on Windows.
        "process_cpu_seconds_total",
        "process_resident_memory_bytes",
        "process_open_fds",
    }
    missing = {
        name
        for expression in [*dashboard_expressions(), *rule_expressions()]
        for name in referenced(expression)
        if not known(name, available)
    }
    assert missing == set()


def test_dashboard_is_valid_and_has_unique_panel_ids() -> None:
    data = json.loads((MONITORING / "grafana/dashboards/myinvoices.json").read_text("utf-8"))
    ids = [p["id"] for p in data["panels"]]
    assert len(ids) == len(set(ids))
    assert data["uid"] == "myinvoices-overview"
    assert all(p["datasource"]["uid"] == "prometheus" for p in data["panels"] if "targets" in p)


def test_every_alert_has_severity_summary_and_a_duration() -> None:
    data = yaml.safe_load((MONITORING / "rules/myinvoices.yml").read_text("utf-8"))
    rules = [r for g in data["groups"] for r in g["rules"]]
    names = [r["alert"] for r in rules]
    assert len(names) == len(set(names))
    assert {"AppDown", "KsefSyncStale", "KsefInvoiceRejected"} <= set(names)
    for rule in rules:
        assert rule["labels"]["severity"] in {"critical", "warning", "info"}
        assert rule["annotations"]["summary"]
        assert rule["for"]


@pytest.mark.parametrize(
    "path", ["prometheus.yml", "loki.yml", "grafana/provisioning/dashboards/dashboards.yml"]
)
def test_monitoring_yaml_files_parse(path: str) -> None:
    assert yaml.safe_load((MONITORING / path).read_text("utf-8"))


def test_prometheus_loads_the_rules_and_scrapes_the_app() -> None:
    config = yaml.safe_load((MONITORING / "prometheus.yml").read_text("utf-8"))
    assert config["rule_files"] == ["/etc/prometheus/rules/*.yml"]
    assert config["scrape_configs"][0]["static_configs"][0]["targets"] == ["app:8000"]


def test_the_stale_sync_threshold_matches_the_in_app_warning() -> None:
    from myinvoices.web.routes_costs import STALE_AFTER_DAYS

    rules = yaml.safe_load((MONITORING / "rules/myinvoices.yml").read_text("utf-8"))
    stale = next(r for g in rules["groups"] for r in g["rules"] if r["alert"] == "KsefSyncStale")
    assert f"> {STALE_AFTER_DAYS} * 86400" in stale["expr"]
