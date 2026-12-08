# 10 — Roadmap

Strategy: **foundation and delivery pipeline first, then design gate, then domain, then KSeF on the
TEST environment, then taxes, reports, monitoring, polish, and only last the production cutover.**
Each phase is a set of small PRs. Tick boxes in the PR that completes the item.
Items marked ❓ depend on an answer in [`OPEN-QUESTIONS.md`](OPEN-QUESTIONS.md).

Guiding principles: correctness of money first, smooth UI second, privacy always, every merge
deploys itself, every feature ships with tests and docs.

---

## Phase 0 — Engineering foundation
Goal: an empty-but-professional app that builds, is tested, deploys itself and is observable.

- [x] Private repo `piotr6789/my-invoices`, local git identity (private email), initial scaffolding,
      `CLAUDE.md`, docs skeleton, ADR-0001 tech stack
- [x] Layered backend structure `backend/src/myinvoices/{domain,services,integrations,db,api,web,observability}`
- [x] uv, ruff, mypy `--strict`, pytest (+cov gates), hypothesis, pre-commit, `Makefile`
- [x] `Money`/`Currency`/`VatRate` value types (Decimal, explicit rounding) with property tests
- [x] `/health`, `/ready`, structured JSON logs with request IDs, `/metrics`
- [x] Dockerfile (multi-stage, non-root) + `docker-compose.yml` (+ `monitoring` profile placeholder)
- [x] Privacy guard: `scripts/privacy_check.py` + local denylist, wired into pre-commit and CI
      (blocks NIPs, IBANs, tokens, PDFs/XMLs outside fixtures, `Co-Authored-By` trailers)
- [x] CI on GitHub-hosted runners: lint, types, tests+coverage, Docker build + smoke test,
      `pip-audit`, gitleaks; PR template, issue templates, CODEOWNERS, Dependabot
- [x] **Continuous deployment (ADR-0002)**, modelled on `my-offers-agent-ai` (Windows, PowerShell):
  - [x] Dedicated runner for this repo (`C:ctions-runner-invoices`, label `my-invoices`), started
        hidden at sign-in via a Startup-folder shortcut; connects out only, no open ports
  - [x] Separate production folder `C:\projekty\my-invoices-prod` (`.env`, `data/`) pointed to by the
        repo variable `INVOICES_HOME`; compose refuses to start without it, so a dev checkout can
        never replace the running app by accident
  - [x] `deploy.yml` on push to `main` (+ `workflow_dispatch`), never on PRs: load PATH from the
        registry, check prod folder, run tests, SHA-tagged build, `docker compose up -d`, wait for
        `/ready`, then prune old images; on failure keep/restore the previous container (rollback)
  - [x] Pre-deploy backup of the production `data/`
  - [x] Control-flow tests of the deploy logic

## Phase 1 — Design system and clickable prototype (owner gate)
Goal: agree on the look before building features. Light pastel blue, calm, airy, few icons.

- [x] Design tokens (light + dark, contrast-tested), self-hosted font, app shell, navigation
- [x] Component gallery `/design`: cards, pills (status), segmented control, tables, forms,
      skeletons, toasts, dialogs, stepper, empty states
- [x] Motion system: page transitions, skeleton → content crossfade, button progress states,
      optimistic UI where safe, `prefers-reduced-motion` respected
- [x] SVG charts (bars, area, donut) with animations
- [x] Prototype screens on synthetic data: Dashboard, Invoices, Costs, Month, Obligations, Reports
- [x] **Gate passed (2026-12-01):** owner approved the look (light good; dark is default and was lightened twice)

## Phase 2 — Domain model and calculation engine (pure, no I/O)
Goal: correct invoice and tax math, exhaustively tested, independent of framework and KSeF.

- [x] Entities: `Contractor`, `Invoice`, `InvoiceLine`, `InvoiceTemplate`, `Period` (month), `CostInvoice`
- [x] Invoice math: net/VAT/gross per line and per VAT rate, rounding rules, amount in words (PL)
- [x] Numbering: `n/MM/YYYY` sequence per month, gap/duplicate detection ❓ (confirm scheme)
- [x] Tax engine behind interfaces: VAT-7 (output − input VAT), lump-sum income tax (rate per
      activity), ZUS social, health contribution ❓ (rules supplied by owner, sample rates until then)
- [x] Obligation model: type, amount, due date, payee account, status (due/paid)
- [x] Booking model with **revisions** (a re-booking creates revision N+1 and a diff)
- [x] `docs/03-calculations.md` with every rule tagged `verified`/`unverified`
- [x] Hypothesis invariants (Σ lines = totals, VAT never negative on sales, re-booking idempotent
      with unchanged inputs, revision diff = difference of sums)

## Phase 3 — Persistence and invoicing (without KSeF)
Goal: the full monthly invoice flow works locally: draft → issued, PDF generated.

- [x] SQLAlchemy models + Alembic migrations (SQLite in `data/`), repository layer (ADR-0006)
- [x] Settings: seller profile (own data, local only), bank accounts, defaults (payment term, VAT)
- [x] Contractors CRUD (saved once, reused every month)
- [x] Invoice editor: pick contractor → prefilled lines from last month → change hours/rates/VAT →
      live totals (HTMX) → issue (locks the invoice)
- [x] Issued invoices list with filters (month, contractor, status), detail view
- [x] PDF rendering with the same information as inFakt's but a cleaner own design (ADR-0007); the QR is drawn once the KSeF phase supplies the verification payload
- [x] Demo seed (`MYINVOICES_DEMO_MODE=true`): synthetic data in a separate demo database, visible banner, ignored in production

## Phase 4 — KSeF integration (against a fake client; nothing is sent)
Goal: build the whole send/receive flow safely. **The owner does not want anything actually sent to
KSeF until the final stage (Phase 9).** Everything is built and tested against a `FakeKsefClient`
and recorded, anonymized responses. Live calls to the KSeF TEST environment happen only after the
owner's explicit go-ahead for that step. Details in `docs/04-ksef.md`.

- [x] ADR-0004: own thin `httpx` client behind an interface vs. community SDK; official docs, OpenAPI and FA(3) XSD analysed (`docs/04-ksef.md`)
- [x] `KsefClient` interface with `FakeKsefClient` as the default (validates like KSeF, rejects duplicates, issues checksummed numbers); config for FAKE / TEST / DEMO / PROD,
      real environments gated behind explicit opt-in + UI banner
- [x] HTTP client: KSeF token authentication (RSA-OAEP), refresh, read-only purchase-invoice download; verified live read-only on PROD (token ❓ certificate not needed), secure local secret storage, token refresh
- [x] FA(3) XML builder from the domain invoice + **XSD validation** before sending (XSD vendored, offline validator, KSeF technical rules, KSeF number check; builder matches the inFakt structure; exempt rate refused explicitly)
- [x] HTTP send path (AES session encryption): covered by mocks and **verified live on the TEST environment** (2026-12-01, synthetic invoice accepted); enabled only with `KSEF_ALLOW_SEND` on TEST, **disabled for PROD** until Phase 9: online session (encryption per KSeF 2.0 spec), status polling, UPO download,
      KSeF number stored on the invoice; retries and idempotency; clear error mapping to the UI
- [x] Invoice states: none → pending → accepted / rejected (with reason), resend after rejection (fake client)
- [x] Fetch cost invoices (fake client): incremental sync with high water mark, idempotent by KSeF number, namespace-aware parser;
      parse FA(3) into `CostInvoice`, deduplicate by KSeF number
      (parse namespace-aware; per-rate VAT, exempt amounts, gross-only lines, KSeF acceptance date; see
      the sample findings in `docs/04-ksef.md`)
- [x] **Sync on app start** (background task, non-blocking, status chip) + manual
      "Fetch from KSeF" button with loader and result toast ("3 new")
- [x] Rate-limit/outage handling, sync run log table, failures never lose data (HTTP backoff comes with the real client)
- [x] Contract tests against a spec-faithful mock server (httpx MockTransport); live checks via `scripts/ksef_probe.py` (read-only, anonymized output)
- [x] Costs list: all fetched invoices with "included in booking" marker

## Phase 5 — Month closing, booking and obligations
Goal: the core monthly ritual from the requirements.

- [x] Month states: open → complete (owner marks "all invoices issued") → booked (rev N)
- [x] "Complete month" unlocks "Book month"; booking computes taxes from issued + cost invoices
      of the right periods and marks used cost invoices as included (with the revision number)
- [x] Late invoice arrives after booking → month shows "needs re-booking" badge → re-book creates
      revision N+1 and shows what changed (diff of each obligation)
- [x] Obligations panel: ZUS, lump-sum tax, VAT-7 — amount, type, due date, payee account with
      copy buttons, optional "paid" flag; recalculated after every booking
- [x] Deadline strip on the dashboard ("VAT-7 due in 6 days")
- [x] Audit trail of bookings (who/when/inputs), immutable revisions

## Phase 6 — Reports
- [x] Monthly summary: revenue, costs, profit, taxes, contributions, net in hand
- [x] Yearly summary: same per month + totals, charts, comparison with previous year
- [x] Per-contractor breakdown, hours and effective hourly rate
- [ ] Lump-sum revenue threshold tracker for contribution brackets ❓ (moved to Phase 10: needs the owner's rules)
- [x] CSV export of the yearly summary (PDF export deferred to Phase 8 polish)

## Phase 7 — Monitoring
Free and self-hosted (`docs/11-monitoring.md`): Prometheus + Grafana + Loki/Alloy behind a
compose profile, mirroring my-portfolio.

- [x] Provisioned Grafana dashboards: API latency/errors, KSeF sync runs and failures, send
      success rate, booking runs, container resources, web vitals
- [x] Domain metrics (invoices sent, sync duration, last successful sync age) + alert rules
- [x] Browser Web Vitals beacon; Lighthouse CI with performance budgets in the pipeline
- [x] Uptime check + notification if KSeF sync has been failing for days

## Phase 8 — UX polish and hardening
- [x] Loader/transition pass on every screen (CLS measured per page in the browser tests)
- [x] Accessibility pass: axe (serious/critical) on every page in both themes, skip link, visible focus, reduced motion
- [x] End-to-end browser tests (Playwright) for the monthly ritual (visual snapshots replaced by axe + CLS checks: pixel baselines differ per OS and fonts)
- [x] Performance audit against budgets (Lighthouse CI from Phase 7 plus per-page CLS in the browser tests)
- [x] Backup & restore of the database (scheduled daily, verified, CLI restore tested)
- [x] Data export (CSV of invoices and costs) and PDF of the yearly report
- [x] Security headers and strict CSP
- [x] Security review (`docs/12-security.md`)

## Phase 9 — Cutover and publication
Owner decision (2026-12-01): **nothing is sent to KSeF until the tax calculations are calibrated**
(Phase 10). The owner must be certain the app computes ZUS, lump-sum tax and VAT-7 correctly first.
So Phase 9 is split: what can be prepared now, and what is gated on Phase 10.

Prepared now (no KSeF writes):
- [x] Parallel-run tooling: the month screen takes the amounts shown by inFakt and compares them
      with the computed obligations (agreement or difference), stored in `data/` only
- [x] History audit (`scripts/history_audit.py`): scans every commit, added line and message with
      the privacy rules; clean at the time of writing, reviewed false positives are listed
- [x] Public-readiness: README with status, features and demo screenshots (`scripts/screenshots.py`,
      synthetic data only), `docs/PUBLISHING.md` (fresh-history procedure), SECURITY.md
- [x] Layout shift on pages with Polish text fixed (latin-ext font preloaded)

Gated on Phase 10 (calibration) and the owner's explicit go-ahead:
- [x] Parallel run on real months: figures compared with inFakt, the owner reports they agree
      (2026-12-08; November 2026 is still booked by inFakt)
- [x] KSeF send verified on TEST, then production sending enabled with a confirmation per invoice
      (2026-12-07, ADR-0008)
- [x] Document archive per month with imports, and an automatic month-closing checklist
- [ ] Settle December 2026 entirely in the app (first own month)
- [ ] Retire inFakt (owner's goal: replace it completely)
- [x] Choose the license (MIT), make the repo public (existing history kept), enable branch
      protection and runner approval rules

## Phase 10 — Tax policy review and calibration (mostly done)
Postponed by the owner until the other phases were done. Use the inFakt comparison on the month
screen as the working tool. Still open: the rules tagged `unverified` in `docs/03-calculations.md`
and the engine gaps below that were not needed so far (VAT surplus carry-over, automation of the
annual health settlement).
- [ ] Revisit how ZUS, ryczałt and VAT-7 are calculated, together with the owner: rounding rules,
      per-cost-type VAT deduction percentages (the unexplained inFakt VAT-7 gap in OPEN-QUESTIONS),
      due dates and holidays, ZUS schedule, accounting-month rules at month boundaries
- [x] Compare several real months against inFakt (ryczałt: 30 of 30 months to the grosz; VAT-7: June 2026 to the grosz, other months differ only by explained items), then mark the rules `verified` in `docs/03-calculations.md`
- [x] Lump-sum revenue threshold tracker for contribution brackets (yearly report card, 2026 rules)
- [x] Add regression tests for every rule changed (income tax like inFakt, seller deduction rules, calibrated month)
- [ ] Engine gaps found while planning (2026-12-02): ryczałt base reductions (paid social contributions and
      part of the health contribution), health contribution by yearly-revenue bracket with the annual
      settlement, Labour Fund, ZUS variant changing within a year, VAT surplus carried to the next month,
      cost deduction percentages per category (50% mixed-use), correction invoices (korekty) in the month
      they belong to, revenue recognition date (issue, sale or payment), historical invoice import
- [x] Ground truth: a folder of the owner's past invoices, registers and filed declarations; the engine must
      reproduce every month to the grosz (golden tests on synthetic look-alikes, real data stays in `data/`)

## Phase 11 — Tax-change watcher (owner idea, after calibration)
An agent behind a button: reads current tax and social-security news, analyses the owner's documents
and tells whether the tax treatment changed (rates, thresholds, deadlines, ZUS rules). Needs: a source
list with citations, the owner's profile, no personal data sent anywhere except to the model provider the
owner approves, and every suggestion marked as advice to confirm, never applied automatically.
- [ ] Design (ADR): sources, what is sent where, how a rule change becomes a reviewed config change

---

## Cross-cutting (every phase)
- **Testing layers**: unit → property → integration → contract (recorded KSeF) → golden (invoice XML/PDF)
  → E2E browser → performance/visual → opt-in live KSeF test env. See `docs/08-testing-strategy.md`.
- **Docs**: ADR per decision, `PROGRESS.md` and this roadmap updated in each PR.
- **Git**: one branch/PR per topic, descriptive English commits, no attribution trailers.
