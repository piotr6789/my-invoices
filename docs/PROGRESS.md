# PROGRESS — living status

> Update at the end of every work chunk, in the same PR as the code.

## Current state (2026-12-01)

- Repo scaffolding and documentation created: `CLAUDE.md`, `docs/` (vision, architecture proposal,
  KSeF notes, testing, git workflow, monitoring proposal, roadmap, open questions).
- **Phase 0 done (2026-12-01)**: backend skeleton, privacy guard, Docker, CI/security workflows and the auto-deploy pipeline (PRs #2, #3, #6). First live deploy verified: production container healthy at http://localhost:8000, old images removed, runner `invoices-pc` online.
- **Phase 1 done, gate passed (2026-12-01)**: pastel-blue design system and clickable prototype approved. Dark is the default theme (lightened twice on feedback), own invoice brand icon. See `docs/design/README.md`.
- **Phase 2 done (domain)**: pure, I/O-free `domain/` with `Period`, `InvoiceNumber`, `Nip`/`Contractor`, `Invoice` (per-rate VAT totals, issuing, template), `CostInvoice`, `amount_in_words`, `TaxEngine` + `LumpSumTaxEngine` (sample rules), immutable `BookingRevision` with idempotent booking and diff, `month_status`. Rules are tagged in `docs/03-calculations.md`; design in ADR-0005. 100% coverage on `domain/`, property tests for booking invariants. The prototype's editor now computes totals through the domain.
- **Next: Phase 3** (SQLite + Alembic persistence, contractors, real invoice editor and issuing, PDF).
- Owner decisions on the calculations (2026-12-01): no rounding to full złoty, all obligation amounts are exact to the grosz; weekend-only due-date shifting accepted; invoice VAT is the sum of line VATs exactly like inFakt (verified with the owner's test invoice: 2 x 10,10 net at 23% -> VAT 4,64); the per-rate method stays available as an option.
- Python base image moved to 3.15 (final 3.15.2 in Docker; local uv currently provides 3.15.0b4). Declared minimum stays `>=3.12`. Grafana bump deferred to Phase 7 (PR closed).
- Reference project: `piotr6789/my-portfolio` (same stack, CI/CD, docs layout, design system).

## Owner decisions so far

- Python web app, Docker locally, self-hosted runner auto-deploys on merge to `main`.
- Replaces the used subset of inFakt: invoicing + KSeF send, issued list, cost list from KSeF
  (fetch at start + button), month closing → booking → taxes (VAT-7, ZUS, lump-sum income tax),
  monthly/yearly summaries.
- Style like my-portfolio but light pastel blue; very smooth UI with loaders and transitions.
- Private GitHub repo for now, public after completion. Commits in English, descriptive, no
  Co-Authored-By, private email identity.
- No sensitive data in the repo.
- Sample tax rates for now; real rules supplied later.
- Replace inFakt completely; **no real sending to KSeF until the final stage** (fake client by default).
- Cleaner own PDF design; no login/PIN for now (localhost only), added later.
- CI/CD copies `my-offers-agent-ai`: dedicated Windows runner, PowerShell deploy workflow, separate
  production folder via repo variable.
- Accepted ideas: copy last month, re-booking diff, deadline strip with paid flags, unpaid-invoice
  tracker. Rejected: CSV hours import.

## Challenges log
- `make` is not installed on the Windows host: added `scripts/check.ps1` as the local equivalent.
- Writing regexes/paths through Python heredocs in bash mangled escapes (``, ``): edit files with the Edit tool instead.
- Windows `read_text()` defaults to cp1250: always pass `encoding="utf-8"`; the OS mime database lacks `woff2` (registered explicitly in `static_files.py`).
- Dev vs prod isolation: compose project `myinvoices-dev` on port 8001 vs production `myinvoices` on 8000 with `INVOICES_HOME`.

## Before making the repo public (checklist)
- Audit history and PR refs for sensitive data; prefer publishing a fresh repo with squashed history.
- Confirm LICENSE, add SECURITY.md, enable branch protection and "require approval for workflows".
- Screenshots only from DEMO data.
