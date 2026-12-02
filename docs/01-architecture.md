# 01 — Architecture (proposal, to be fixed by ADR-0001)

```mermaid
flowchart LR
    K[KSeF API<br/>TEST / DEMO / PROD] <--> I[integrations/ksef<br/>client, FA(3) builder, parser]
    I <--> S[services<br/>invoicing, sync, booking]
    S --> D[domain<br/>pure money + tax logic]
    S <--> DB[(SQLite<br/>data/)]
    S --> A[FastAPI<br/>HTML + JSON]
    A --> UI[Web UI<br/>Jinja2 + HTMX]
    A -. /metrics .-> M[Prometheus / Grafana / Loki]
```

## Layers and dependency rule
`domain` imports nothing from other layers (no I/O, no framework). `services` orchestrate domain,
`db` and `integrations`. `api` (JSON) and `web` (HTML pages/partials) call only `services`.
`integrations/ksef` is an adapter behind an interface so tests and DEMO mode use a fake.

```
backend/src/myinvoices/
  domain/          money, vat, invoice, contractor, period, tax engine, booking revisions
  services/        issue invoice, KSeF send/sync, close month, book month, reports
  integrations/ksef/  auth, session crypto, client, fa3 builder (+XSD), fa3 parser, fake
  db/              models, repositories, alembic migrations
  api/             health, JSON endpoints
  web/             routes, templates (pages/partials/components), static helpers, charts
  pdf/             invoice PDF rendering
  observability/   logging, metrics, middleware
  config.py  main.py
backend/tests/     unit/ integration/ contract/ golden/ e2e/ perf/ fixtures/(anonymized)
frontend/static/   css tokens + components, small JS, vendored htmx, fonts
deploy/            Dockerfile, compose (joins the shared `monitoring` network)
scripts/           deploy.sh/.ps1, privacy_check.py, seed_demo.py
docs/              knowledge base + adr/
data/              (git-ignored) database, tokens, real exports, backups
```

## Key design choices (candidates for ADRs)
- **Server-rendered HTMX** instead of an SPA: fewer moving parts, fast first paint, smooth partial
  updates; same as my-portfolio.
- **SQLite** in a mounted volume: single user, trivially backed up.
- **Immutable issued invoices and booking revisions**: corrections create new records.
- **Background sync** as an in-process async task with a persisted sync log (no Celery).
- **PDF**: WeasyPrint (HTML/CSS → PDF; needs system libs in the image) vs. ReportLab (pure Python,
  more code). Decision in Phase 3 (ADR).
- **KSeF client**: own thin `httpx` client over the official spec vs. SDK (ADR-0004, Phase 4).
- **Windows host**: the deploy logic is a stdlib Python script (`scripts/deploy.py`) run by the
  Windows runner and tested for control flow with a fake Docker (ADR-0002).
