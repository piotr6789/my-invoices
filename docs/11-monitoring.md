# 11 — Monitoring and observability

Free, self-hosted, no data leaves the machine (this rules out hosted error trackers). Nothing sensitive
is exposed: metrics are counts, states and timestamps; logs redact amounts, NIPs and tokens.

## Tier 1, always on (Phase 0)
Structured JSON logs with a request ID, `/health` (liveness), `/ready` (data directory and database),
`/metrics` (Prometheus).

## Business metrics (Phase 7)
Read from the database at **scrape time** (`observability/domain_metrics.py`), so they stay correct
across restarts and the services need no instrumentation.

| Metric | Meaning |
|---|---|
| `myinvoices_ksef_last_success_timestamp_seconds` | last successful KSeF fetch (absent until one succeeded) |
| `myinvoices_ksef_sync_runs_total{status}` | synchronization runs by outcome |
| `myinvoices_ksef_last_sync_duration_seconds`, `..._last_sync_failed` | the latest run |
| `myinvoices_invoices{status}`, `myinvoices_invoices_by_ksef_state{state}` | sales invoices by status and KSeF state |
| `myinvoices_cost_invoices{booked}` | cost invoices in or outside a booking |
| `myinvoices_booking_revisions_total` | booking revisions created |
| `myinvoices_domain_metrics_up` | 0 when the database cannot be read |

Browser Web Vitals: `static/js/vitals.js` measures LCP, FCP, CLS, INP and TTFB with the browser's own
observers and sends one tiny sample per metric to `POST /vitals` when the page is hidden. The server
keeps only histograms labelled by a fixed set of page names (record ids never become labels).

## Tier 2: `docker compose --profile monitoring up -d`
Run from `deploy/`. Prometheus (scrape and alert rules), Grafana (provisioned dashboard and
datasources), Loki + Alloy (the app's container logs). Ports are bound to `127.0.0.1`:
Grafana http://localhost:3000 (admin password from `GRAFANA_ADMIN_PASSWORD`), Prometheus :9090.

* Dashboard "MyInvoices overview": uptime, last successful sync age, HTTP rate/latency/status,
  sync runs, invoices by KSeF state, process CPU/memory, Web Vitals p75 per page, firing alerts.
* Alert rules in `deploy/monitoring/rules/myinvoices.yml`: app down, no successful KSeF sync for
  more than 3 days (the same limit as the warning chip on the Costs page), last sync failing,
  an invoice rejected by KSeF, 5xx rate, slow requests, poor LCP.
* No notification channel is configured on purpose (local-first). Alerts are visible in Prometheus
  and on the dashboard; wiring e-mail or a phone push needs an SMTP account or a push service and is
  left to the owner (see OPEN-QUESTIONS).
* "Container resources" are the app process's own CPU and memory (`process_*`). Per-container cAdvisor
  metrics were left out to avoid a privileged container.
* The dashboard and the rules are checked by tests: every metric they reference must be exposed.

Not exercised in CI: the compose stack itself (images are not started there). The config is validated
with `docker compose --profile monitoring config` and by the tests above.

## Performance budgets in CI
`lighthouserc.json` + `.github/workflows/lighthouse.yml` run Lighthouse CI against the app with demo
data on pull requests that touch the frontend. Budgets (performance 0.9, accessibility 0.95, LCP 2.5 s,
CLS 0.1, TBT 300 ms) **warn** for now and become errors once the baseline is stable.
