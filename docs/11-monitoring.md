# 11 — Monitoring and observability

Free, self-hosted, no data leaves the machine (this rules out hosted error trackers). Nothing sensitive
is exposed: metrics are counts, states and timestamps; logs redact amounts, NIPs and tokens.

## What this repository owns

**Tier 1, always on (Phase 0):** structured JSON logs with a request ID, `/health` (liveness),
`/ready` (data directory and database), `/metrics` (Prometheus).

**Business metrics (Phase 7):** read from the database at **scrape time**
(`observability/domain_metrics.py`), so they stay correct across restarts and the services need no
instrumentation.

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

## Tier 2: the central monitoring hub

Prometheus, Grafana, Loki and Alloy no longer live here. They run once for all of the owner's apps in
the separate repository **`piotr6789/my-monitoring`** (local checkout `C:\projekty\my-monitoring`),
which holds the scrape target, the **MyInvoices dashboard**, the **alert rules** (app down, no
successful KSeF sync for more than 3 days, last sync failing, an invoice rejected by KSeF, 5xx rate,
slow requests, poor LCP) and a Command center for every app. Grafana: http://localhost:3000 (the
admin password is in the hub's production folder, not in this repository).

How this app plugs in (`deploy/docker-compose.yml`):

- the `app` container joins the shared Docker network **`monitoring`** under the alias
  `<compose project>-app` (`myinvoices-app` in production, `myinvoices-dev-app` for the dev project, so
  dev never shadows production), and the hub's Prometheus scrapes `/metrics` on port 8000;
- the labels `monitoring.logs=true` and `monitoring.app=<compose project>` make the hub's Alloy ship
  the container's logs to Loki.

The network is declared with a fixed name and not as `external`, so the app starts and deploys with or
without the hub installed.

### Keeping the two repositories in step

The dashboard and the rules query the metric families listed in
`backend/tests/integration/test_metrics_contract.py`; that test fails if one of them stops being
exposed. Renaming a metric therefore means changing this repository **and** the hub in the same time
frame; the hub's post-deploy check (`scripts/smoke_queries.py`) sends every dashboard and rule query
to the live Prometheus and reports one that stopped working. The "no successful KSeF sync for more
than 3 days" alert in the hub must match `STALE_AFTER_DAYS` (the warning chip on the Costs page).

## Performance budgets in CI

`lighthouserc.json` + `.github/workflows/lighthouse.yml` run Lighthouse CI against the app with demo
data on pull requests that touch the frontend. Budgets (performance 0.9, accessibility 0.95, LCP 2.5 s,
CLS 0.1, TBT 300 ms) **warn** for now and become errors once the baseline is stable.
