# 11 — Monitoring and observability (proposal)

Free, self-hosted, no data leaves the machine (rules out hosted error trackers).

**Tier 1, always on:** structured JSON logs (request ID, route, status, duration; amounts, NIPs and
tokens redacted), `/health` (liveness), `/ready` (DB + migrations), `/metrics` (Prometheus).

**Tier 2, `docker compose --profile monitoring`:** Prometheus (scrape), Grafana (provisioned dashboards
and alerts as code), Loki + Alloy (container logs).

Domain metrics: KSeF sync runs/duration/failures, age of last successful sync, invoices sent per
status, booking runs, HTTP latency/errors, browser web vitals. Alerts: sync failing for days, send
failures, container unhealthy. Optional lightweight uptime view: Uptime Kuma.

Details are finalized in Phase 7; health, logs and metrics start in Phase 0.
