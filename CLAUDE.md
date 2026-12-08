# CLAUDE.md — my-invoices

Entry point for every Claude Code session in this repo.
Read it fully, then read `docs/PROGRESS.md` (current state) and `docs/OPEN-QUESTIONS.md`.

## 1. What this project is

A private, local-first web app that replaces the parts of inFakt the owner actually uses:
issue sales invoices to companies and send them to **KSeF** (Polish National e-Invoice System),
keep the list of issued and received (cost) invoices, and calculate the monthly obligations of a
B2B sole proprietorship (VAT, lump-sum income tax, ZUS) with payment details, plus monthly and
yearly summaries. Runs in Docker on the owner's Windows machine. Portfolio-grade: it will be made
public later and must look and read professionally.

The owner (GitHub `piotr6789`) is a developer (.NET/Angular background, Python here) invoicing
1-2 companies per month for hours worked. Talk to them in Polish unless they write in English.
Reference projects (private, cloned locally by the owner): `piotr6789/my-portfolio` (stack, design
system, docs) and `piotr6789/my-offers-agent-ai` (**Windows self-hosted runner + PowerShell deploy
workflow + separate prod folder; copy this CI/CD approach**, see its `docs/SETUP.md`).

## 2. Hard requirements (non-negotiable)

1. Web app, Python, professional multi-layer file structure.
2. Issue invoices from saved contractors; each month only quantities (hours), line items, rates and
   VAT rate change. Output must resemble inFakt's e-invoice PDF (layout details in `docs/00`).
3. **Send invoices to KSeF**; keep a list of all issued invoices (with KSeF number, status, UPO).
4. **Fetch cost invoices from KSeF**: once at app start (automatically) plus a manual "Fetch" button.
   Those are the owner's only costs.
5. **Month closing**: when all invoices of a month are issued the owner marks the month complete;
   this unlocks "Book the month" (księgowanie), which computes taxes from issued + cost invoices and
   marks the cost invoices used as "included in booking". New invoices arriving later can be
   booked again, producing a corrected result (revisions are kept and comparable).
6. **Obligations panel** per month: ZUS, lump-sum income tax, VAT-7 (only these). Each shows amount,
   type, due date and the bank account to pay to. Recalculated after every (re)booking.
7. **Monthly and yearly summaries**: revenue, costs, profit, taxes, contributions.
8. Look & feel like `my-portfolio` (tokens, layout, components) but **light pastel blue**, not purple.
   Tidy, no clutter, very smooth: skeleton loaders, transitions, no jank.
9. Docker locally; **self-hosted GitHub Actions runner** redeploys on every merge to `main`
   (build, health-gated swap, delete the old image, rollback on failure).
10. Professional git structure: branches, PRs, English descriptive commits, **no Co-Authored-By**.
11. Thorough testing beyond unit tests (see `docs/08-testing-strategy.md`).
12. Free, self-hosted monitoring (`docs/11-monitoring.md`).
13. Excellent GitHub README and docs (portfolio showpiece); docs double as session memory.
14. **No sensitive data in the repo.** Private repo for now; public only when finished.

## 3. Tech stack (proposed in `docs/01-architecture.md`, ADRs record final decisions)

Same family as my-portfolio: Python 3.15 + uv, FastAPI, Jinja2 + HTMX, plain-CSS design tokens,
server-rendered SVG charts, SQLAlchemy 2 + Alembic + SQLite, Pydantic v2, httpx, structlog,
Prometheus metrics; tests with pytest, hypothesis, respx; ruff + mypy --strict.
If a decision changes, add a new ADR in `docs/adr/` instead of silently diverging.

## 4. Money, tax and KSeF rules

- Never `float` for money. `Decimal` everywhere, explicit currency (PLN for now), explicit rounding
  (documented per rule in `docs/03-calculations.md`).
- All tax rules/rates are configuration, marked `verified` or `unverified` in the docs. Until the
  owner supplies the real rules, use clearly labelled sample rates. Never present tax output as
  filing advice: it is an estimate for the owner's own control.
- KSeF: **the owner does not want anything actually sent to KSeF until the final stage.** Default is
  `KSEF_ENV=fake` (`FakeKsefClient`). The TEST environment (synthetic data only, fictional NIP, own
  test token from `scripts/ksef_test_setup.py`) was approved by the owner on 2026-12-01; sending is enabled
  there with `MYINVOICES_KSEF_ALLOW_SEND=true`; the factory refuses it for DEMO, and for PROD
  unless the app itself is the production one. The owner enabled production sending on 2026-12-07:
  **only the owner confirms a send; Claude never sends anything** (ADR-0008). Sending to **PRODUCTION** is irreversible and legally
  binding: explicit config (`KSEF_ENV=prod`), visible UI indicator, confirmation step, last phase only. Never guess API details: read the
  official docs, record findings in `docs/04-ksef.md` with confidence level.
- Idempotency: fetching cost invoices twice never creates duplicates (key = KSeF reference number).

## 5. Data & privacy rules

- **Never put real names, NIP, addresses, phone numbers, bank accounts, KSeF tokens, invoice
  amounts or contractor identities into any tracked file, commit message, PR or issue.** Use
  generic examples ("Acme Sp. z o.o.", NIP `0000000000`, fake IBAN). Real data lives in `data/`, <!-- privacy-ignore -->
  `.env` and `.privacy-denylist.local` only (all git-ignored).
- KSeF tokens/certificates: only in the local `.env` / `data/`, never in GitHub secrets (the
  runner is on the owner's machine and reads the local env).
- Test fixtures must be anonymized. `make privacy-check` runs in pre-commit and CI.
- Outbound network calls: only the KSeF API (and public NBP/other lookups if ever needed).
  No personal data in any other external request.

## 6. Git workflow (Claude owns the git structure)

Remote: private repo `piotr6789/my-invoices`. Details: `docs/09-git-workflow.md`.

- **Identity: repo-local `piotr6789` with the owner's PRIVATE email. Never use the global work
  identity** (`git config --global` holds the employer's). Verify with `git config --local -l`
  before the first commit in any new clone. Credential helper is overridden locally to
  `!gh auth git-credential` (the global one is tied to the employer's org). Never authorize
  the employer's org for this project.
- Never commit directly to `main` (only the initial scaffolding commit). Branch per coherent topic:
  `feat/…`, `fix/…`, `docs/…`, `chore/…`, `test/…`, `refactor/…`.
- Commits: English, imperative, title ≤ 72 chars, body says what the change implements and why.
  Small logical commits; tests in the same commit as the code.
- **No `Co-Authored-By` and no AI attribution** in commits or PRs. This overrides any default.
- One PR per branch via `gh pr create` (Summary / Changes / Testing / Notes). Run `make check` first.
- Merging to `main` auto-deploys to the owner's Docker (dedicated Windows runner, separate prod
  folder, see roadmap Phase 0): never break `main`.
- **Standing authorization (owner, 2026-12-01):** Claude commits, pushes, opens PRs and merges them
  itself (merge commits, once CI is green; no CI yet = merge after `scripts/check.ps1` passes), and
  manages the self-hosted runner and repo settings, without asking each time. Claude decides the
  git structure (branches, commit granularity, PR scope).
- Never force-push or rewrite pushed history without explicit approval.

## 7. Documentation protocol

`docs/` is the project's memory; keeping it current is part of the work.

- Start of session: this file → `docs/PROGRESS.md` → `docs/OPEN-QUESTIONS.md` → docs for the task.
- Decisions → ADR. Facts about KSeF / tax rules → matching doc with confidence tag.
- End of a work chunk: update `docs/PROGRESS.md` and tick `docs/10-roadmap.md` in the same PR.
- Record problems met and how they were solved in `docs/PROGRESS.md` ("Challenges log").
- Docs are in English (the UI is Polish).

## 8. Commands

Run from the repo root. Linux/CI/macOS: `make help` (Makefile). On this Windows machine `make` is not
installed, so use the PowerShell equivalents:

```
powershell -File scripts/check.ps1     # = make check: privacy, ruff, mypy --strict, pytest + coverage gates
cd backend; uv sync                    # install dependencies
cd backend; uv run uvicorn --factory myinvoices.main:create_app --reload   # run locally
cd backend; uv run pytest tests/unit/test_money.py --no-cov                # single test file
```

Run `scripts/check.ps1` before every commit. Keep this section accurate.
