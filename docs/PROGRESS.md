# PROGRESS — living status

> Update at the end of every work chunk, in the same PR as the code.

## Current state (2026-12-01)

- Repo scaffolding and documentation created: `CLAUDE.md`, `docs/` (vision, architecture proposal,
  KSeF notes, testing, git workflow, monitoring proposal, roadmap, open questions).
- **Phase 0 done (2026-12-01)**: backend skeleton, privacy guard, Docker, CI/security workflows and the auto-deploy pipeline (PRs #2, #3, #6). First live deploy verified: production container healthy at http://localhost:8000, old images removed, runner `invoices-pc` online.
- **Phase 1 built, awaiting the owner's gate**: pastel-blue design system (tokens, 9 icons, component gallery `/design`, SVG charts, motion) and a clickable prototype on synthetic data (Pulpit, Faktury + editor with live totals, Koszty with KSeF-fetch demo, Miesiąc with open/complete/booked/needs-re-booking states and obligations, Raporty, Ustawienia). The owner reviews the look; adjustments follow before Phase 2. See `docs/design/README.md`.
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
