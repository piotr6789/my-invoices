# PROGRESS — living status

> Update at the end of every work chunk, in the same PR as the code.

## Current state (2026-12-01)

- Repo scaffolding and documentation created: `CLAUDE.md`, `docs/` (vision, architecture proposal,
  KSeF notes, testing, git workflow, monitoring proposal, roadmap, open questions).
- **Phase 0 done (2026-12-01)**: backend skeleton, privacy guard, Docker, CI/security workflows and the auto-deploy pipeline (PRs #2, #3, #6). First live deploy verified: production container healthy at http://localhost:8000, old images removed, runner `invoices-pc` online.
- **Phase 1 done, gate passed (2026-12-01)**: pastel-blue design system and clickable prototype approved. Dark is the default theme (lightened twice on feedback), own invoice brand icon. See `docs/design/README.md`.
- **Phase 2 done (domain)**: pure, I/O-free `domain/` with `Period`, `InvoiceNumber`, `Nip`/`Contractor`, `Invoice` (per-rate VAT totals, issuing, template), `CostInvoice`, `amount_in_words`, `TaxEngine` + `LumpSumTaxEngine` (sample rules), immutable `BookingRevision` with idempotent booking and diff, `month_status`. Rules are tagged in `docs/03-calculations.md`; design in ADR-0005. 100% coverage on `domain/`, property tests for booking invariants. The prototype's editor now computes totals through the domain.
- **Phase 3 done (persistence and invoicing)**: SQLite + Alembic (ADR-0006), contractors, seller settings, the real invoice editor (copy last month, live totals through the domain, issuing with numbering and snapshots), filterable list, detail page, PDF (ADR-0007) and a demo mode with its own database. In production the DB lives in `C:\projekty\my-invoices-prod\data`.
- **Phase 4 mostly done (fake KSeF)**: official docs analysed, XSD vendored, FA(3) builder and parser, fake client, cost sync (start + button), send flow with status in the UI. Left, all needing the owner's go-ahead because they target real KSeF: the HTTP client (token auth, RSA/AES crypto), contract tests on recorded responses and opt-in live TEST tests.
- **Next: finish Phase 4, then Phase 5** (KSeF against a fake client: FA(3) XML + XSD, send, fetch cost invoices at start and on demand).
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
- Compose mounted the whole production folder as `/app/data`, so the first database landed next to `.env` instead of in `data/` (outside the deploy backup); fixed in PR #20 and pinned by a test.
- SQLite returns naive datetimes: a fresh read of `issued_at` did not equal the aware value written (CI caught it, the session identity map hid it locally); fixed with a `UtcDateTime` column type and a regression test that forces a real read.
- GitHub's API occasionally fails transiently on `gh pr create/merge`: always verify the PR state before pulling `main`.
- `make` is not installed on the Windows host: added `scripts/check.ps1` as the local equivalent.
- Writing regexes/paths through Python heredocs in bash mangled escapes (``, ``): edit files with the Edit tool instead.
- Windows `read_text()` defaults to cp1250: always pass `encoding="utf-8"`; the OS mime database lacks `woff2` (registered explicitly in `static_files.py`).
- Dev vs prod isolation: compose project `myinvoices-dev` on port 8001 vs production `myinvoices` on 8000 with `INVOICES_HOME`.

## Before making the repo public (checklist)
- Audit history and PR refs for sensitive data; prefer publishing a fresh repo with squashed history.
- Confirm LICENSE, add SECURITY.md, enable branch protection and "require approval for workflows".
- Screenshots only from DEMO data.
