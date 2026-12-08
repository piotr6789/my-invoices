# MyInvoices

**A private, local-first invoicing and tax-overview app for a Polish B2B contractor, built around KSeF, the National e-Invoice System, with production-grade engineering practices.**

Issue invoices to saved contractors, send them to KSeF, pull cost invoices back, close the month and
see exactly what to pay (VAT-7, ZUS, lump-sum income tax) with monthly and yearly summaries.
Think of a self-hosted, single-purpose alternative to the parts of inFakt a freelancer actually uses:
your financial data never leaves your machine.

[![CI](https://github.com/piotr6789/my-invoices/actions/workflows/ci.yml/badge.svg)](https://github.com/piotr6789/my-invoices/actions/workflows/ci.yml)
[![Security](https://github.com/piotr6789/my-invoices/actions/workflows/security.yml/badge.svg)](https://github.com/piotr6789/my-invoices/actions/workflows/security.yml)
![Python](https://img.shields.io/badge/python-3.15-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-009688)
![Docker](https://img.shields.io/badge/docker-ready-2496ED)
![Types](https://img.shields.io/badge/mypy-strict-success)
![Status](https://img.shields.io/badge/status-in%20daily%20use%20from%2012%2F2026-success)

---

## Why this project exists

A freelancer billing companies for hours worked repeats the same monthly ritual: same contractors, only
hours and rates change, invoices go to KSeF, cost invoices come back from KSeF, and VAT, income tax
and ZUS must be known and paid on time. Hosted accounting tools do far more than that, send your data
to a third party and are not pleasant to use. This project is built around three ideas:

1. **Correct money math.** Exact `Decimal` arithmetic, an explicit currency on every amount,
   explicit rounding rules, and tax logic that is pure, property-tested and versioned through
   booking revisions, so a late invoice corrects the result instead of silently changing history.
2. **Private and safe by design.** Runs in Docker on your own computer. Secrets and real invoices
   live outside the repository, a privacy guard blocks NIPs, bank accounts and tokens from ever being
   committed, and **nothing is sent to KSeF unless explicitly enabled** (a fake client is the default).
3. **Smooth and beautiful.** A calm light and dark interface with skeleton loaders, transitions and
   performance budgets, so "feels fast" is measured rather than hoped for.

## What it does

- **Invoicing**: saved contractors, "copy last month", PDF, correcting invoices, cancelling by a
  correction to zero.
- **KSeF**: sending with an explicit confirmation per invoice, status and UPO, fetching cost invoices
  on start and on demand, certificate or token login.
- **Month closing**: booking with immutable revisions and a diff, VAT deduction per seller or
  invoice, ZUS, lump-sum tax and VAT-7 (surplus carried forward) with due dates, accounts and **the
  total to transfer**; cost invoices of cash-method sellers are flagged.
- **Filing helpers**: JPK_V7M, JPK_EWP and JPK_FA files, annual settlement figures, and a step-by-step
  guide for the current month. Filing itself (tax office, ZUS) stays manual.
- **Document archive**: `data/archive/<year>/<month>/` is filled automatically (invoices, XML, UPO,
  costs, JPK, database copy) and takes imports such as the JPK receipt and ZUS confirmation.
- **"Is the month closed?"**: a checklist computed from the data and the archive, so a missing
  receipt or an unpaid obligation is visible rather than remembered.
- **Reports**: monthly and yearly summaries, charts, CSV and PDF export, health-contribution
  threshold tracker.

## Screenshots

Synthetic demo data (`MYINVOICES_DEMO_MODE=true`), dark and light themes.

| | |
|---|---|
| ![Dashboard, dark](docs/images/dashboard-dark.png) | ![Dashboard, light](docs/images/dashboard-light.png) |
| ![Month closing and booking](docs/images/month.png) | ![Yearly report](docs/images/reports.png) |

## Status

Developed UI-first on synthetic data, then the real domain, persistence and KSeF integration replaced
the prototype step by step. **December 2026 is the first month settled in the app** instead of the
previous accounting service; production sending to KSeF is enabled, one confirmed invoice at a time
([ADR-0008](docs/adr/0008-production-sending-with-confirmation.md)).

| Phase | Scope | State |
|---|---|---|
| 0. Engineering foundation | Structure, tooling, Docker, CI/CD with auto-deploy, health, logs, metrics, `Money` | Done |
| 1. Design system and prototype | Pastel-blue tokens, component gallery, charts, clickable screens | Done |
| 2. Domain and calculation engine | Invoices, VAT, numbering, tax engine, booking revisions | Done |
| 3. Persistence and invoicing | SQLite, contractors, invoice editor, PDF, demo mode | Done |
| 4. KSeF integration | FA(3) XML, fake and HTTP clients, sending with confirmation, UPO, cost invoices | Done |
| 5. Month closing and booking | Close, book, re-book with diff, obligations with due dates and accounts | Done |
| 6. Reports | Monthly and yearly summaries, CSV | Done |
| 7. Monitoring | Metrics, Web Vitals and logs, monitored by the central hub [`my-monitoring`](https://github.com/piotr6789/my-monitoring) (Prometheus, Grafana, Loki, alert rules) | Done |
| 8. Polish and hardening | CSP, backups, Playwright + axe tests, PDF and CSV exports | Done |
| 9. Cutover and publication | Public repository, history audit, comparison with the previous system, archive and closing checklist | In progress: first own month |
| 10. Tax policy calibration | Rounding, deductions, month rules and lump-sum tax matched against past months; VAT carry-over | Done |

Full roadmap with checkboxes: [`docs/10-roadmap.md`](docs/10-roadmap.md). Tax figures are estimates
while rules in [`docs/03-calculations.md`](docs/03-calculations.md) are tagged `unverified`.

## The monthly ritual

```mermaid
flowchart LR
    A[Issue invoices<br/>from saved contractors] --> B[Send to KSeF]
    K[(KSeF)] --> C[Fetch cost invoices<br/>on start + on demand]
    B --> D[Mark month complete]
    C --> D
    D --> E[Book month]
    E --> F[ZUS - income tax - VAT-7<br/>amount, due date, account]
    C -. late invoice .-> G[Re-book: revision N+1<br/>with a diff]
    G --> F
    F --> H[File JPK and DRA,<br/>pay, import receipts]
    H --> I[Checklist:<br/>month closed]
```

## Architecture

```mermaid
flowchart LR
    K[KSeF API<br/>fake / test / prod] <--> I[integrations/ksef<br/>client, FA3 builder, parser]
    I <--> S[services<br/>invoicing, sync, booking]
    S --> D[domain<br/>pure money + tax logic]
    S <--> DB[(SQLite)]
    S --> A[FastAPI<br/>HTML + JSON]
    A --> UI[Web UI<br/>Jinja2 + HTMX]
    A -. /metrics .-> M[Prometheus / Grafana / Loki]
```

- **Pure domain layer**: all money and tax logic lives in `domain/`, free of I/O and frameworks,
  which makes it exhaustively testable.
- **Immutable history**: issued invoices and booking revisions are never edited; corrections create
  new records.
- **Swappable KSeF adapter**: the integration sits behind an interface; development and tests run
  against a fake, real environments are an explicit opt-in.
- **Server-rendered UI**: Jinja2 + HTMX with a plain-CSS design system, so pages paint instantly and
  update smoothly without a JavaScript build chain.

More detail: [`docs/01-architecture.md`](docs/01-architecture.md), [`docs/00-vision-and-requirements.md`](docs/00-vision-and-requirements.md).

## Tech stack

| Area | Choice |
|---|---|
| Language / runtime | Python 3.15, managed with [uv](https://docs.astral.sh/uv/) |
| Web | FastAPI, Jinja2 + HTMX, plain-CSS design tokens (light and dark), server-rendered SVG charts |
| Data | SQLAlchemy 2, Alembic, SQLite with daily verified backups |
| Quality | pytest, Hypothesis (property tests), Playwright + axe browser tests, ruff, mypy `--strict`, pre-commit |
| Observability | structlog (JSON logs), Prometheus metrics, scraped by the shared monitoring hub (Grafana + Loki) |
| Delivery | Docker (multi-stage, non-root), GitHub Actions CI, health-gated auto-deploy |

Decisions and their trade-offs are recorded as ADRs in [`docs/adr/`](docs/adr/).

## Engineering practices

- **Test-first money math.** Example-based tests with hand-computed values plus Hypothesis property
  tests for invariants. Coverage gates: 85% overall, 95% for `domain/` and the KSeF adapter. The
  planned pyramid goes beyond unit tests: contract tests on recorded KSeF responses, golden XML/PDF
  tests, browser end-to-end tests with axe accessibility checks and performance budgets
  ([`docs/08-testing-strategy.md`](docs/08-testing-strategy.md)).
- **Strict static analysis.** `ruff` with a broad rule set and `mypy --strict` on all source.
- **CI on every pull request.** Lint, types, tests with coverage, Docker build with a smoke test,
  dependency audit (`pip-audit`), secret scan (gitleaks) and a commit-hygiene check.
- **Continuous deployment to a local machine.** Merging to `main` triggers a self-hosted runner that
  runs the tests, builds a SHA-tagged image, backs up the data, replaces the container, waits for its
  healthcheck and then deletes the old image. An unhealthy release **rolls back automatically**; the
  control flow is covered by tests ([ADR-0002](docs/adr/0002-automatic-deployment.md)).
- **Privacy by construction.** A guard in pre-commit and CI blocks Polish tax IDs, bank accounts, KSeF
  tokens and numbers, e-mail addresses and real invoice files; secrets and data stay in a separate
  production folder outside the repository.
- **Observability from day one.** Structured JSON logs with request IDs, Prometheus metrics labelled
  by route template (low cardinality), `/health` and `/ready` probes.
- **Disciplined git history.** Short-lived topic branches, small logically separate commits with
  descriptive English messages, pull requests with a template, Dependabot for dependencies.
- **Documentation as a first-class deliverable.** A knowledge base in [`docs/`](docs/README.md)
  (requirements, architecture, KSeF notes, testing strategy, setup, ADRs, progress log) kept in sync
  with the code.

## Getting started

Prerequisites: Docker, and [uv](https://docs.astral.sh/uv/) for development (browser tests also need `uv run playwright install chromium`).

```bash
# Development
cd backend
uv sync
uv run uvicorn --factory myinvoices.main:create_app --reload   # http://localhost:8000

# Quality gates (what CI runs): privacy check, ruff, mypy strict, tests + coverage
powershell -File scripts/check.ps1        # Windows
make check                                # Linux / macOS

# Run in Docker (dev project, http://localhost:8001)
make docker-up

# Try it with a synthetic year of invoices (separate demo database, never touches real data)
MYINVOICES_DEMO_MODE=true uv run uvicorn --factory myinvoices.main:create_app
```

Production runs from a separate folder (`.env`, `data/`, `backups/`) selected by `INVOICES_HOME`,
deployed by the self-hosted runner on every merge to `main`; see [`docs/SETUP.md`](docs/SETUP.md).

Operational endpoints: `GET /health` (liveness), `GET /ready` (readiness), `GET /metrics` (Prometheus).
Configuration is via environment variables (see [`.env.example`](.env.example)). Real data, tokens and
backups live outside git and are ignored.

## Safety notes

- Tax figures are **estimates for your own control**, not tax advice. All rules and rates are
  configuration tagged `verified` or `unverified` in `docs/03-calculations.md`.
- Sending to the production KSeF is legally binding and irreversible: it needs explicit
  configuration, is shown in a banner and every invoice is confirmed on its own screen. The default
  for development is a fake client that sends nothing.
- Security posture: [`docs/12-security.md`](docs/12-security.md). Publishing checklist:
  [`docs/PUBLISHING.md`](docs/PUBLISHING.md).

## License

Released under the [MIT License](LICENSE).

