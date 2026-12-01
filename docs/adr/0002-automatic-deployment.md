# ADR-0002: Automatic deployment on merge to main

- Status: accepted (2026-12-01)

## Context
The app runs in Docker on the owner's Windows PC. A merged PR must update the running app by itself,
and the superseded image must disappear once the new one is healthy. The owner already runs this
pattern for another project (`my-offers-agent-ai`).

## Decision
- A **dedicated self-hosted GitHub Actions runner** on the owner's PC (`C:\actions-runner-invoices`,
  name `invoices-pc`, label `my-invoices`), started hidden at sign-in by a Startup-folder shortcut.
  It only connects out to GitHub; no inbound ports.
- `deploy.yml` triggers on `push` to `main` and `workflow_dispatch`, never on pull requests, and is
  guarded by `github.repository == 'piotr6789/my-invoices'`.
- Production lives in a **separate folder** (`C:\projekty\my-invoices-prod`: `.env`, `data/`,
  `backups/`) referenced by the repository variable `INVOICES_HOME`. Compose project `myinvoices`
  (port 8000) is production; a dev checkout uses `myinvoices-dev` (port 8001) and `./data`, so it can
  never replace the running app.
- The logic lives in `scripts/deploy.py` (stdlib Python, unit-tested with a fake Docker): back up
  `data/`, build the SHA-tagged image, `docker compose up -d --wait` (healthcheck = `/ready`), then
  delete older images of this app; on failure roll back to the previous image (or stop if none),
  delete the failed image and fail the workflow.
- CI (lint, types, tests, Docker smoke test) runs on GitHub-hosted runners and gates merges.

## Alternatives considered
- Bash/PowerShell deploy script: harder to test portably than Python.
- Registry + Watchtower: no health-gated rollback.
- Windows service for the runner: Docker Desktop only runs after sign-in, so a sign-in autostart
  is equivalent and simpler (same as the offers project).

## Consequences
Deploys happen only while the PC is on and signed in; if not, the job waits for the runner. Never
make the repository public without requiring approval for workflow runs from outside collaborators.
