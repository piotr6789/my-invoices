# PROGRESS — living status

> Update at the end of every work chunk, in the same PR as the code.

## Current state (2026-12-01)

- Repo scaffolding and documentation created: `CLAUDE.md`, `docs/` (vision, architecture proposal,
  KSeF notes, testing, git workflow, monitoring proposal, roadmap, open questions).
- **No application code yet.** Owner answered the open questions (see decisions). Next: Phase 0.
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
_(empty — record problems met and how they were solved)_

## Before making the repo public (checklist)
- Audit history and PR refs for sensitive data; prefer publishing a fresh repo with squashed history.
- Confirm LICENSE, add SECURITY.md, enable branch protection and "require approval for workflows".
- Screenshots only from DEMO data.
