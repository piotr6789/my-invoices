# Local setup and operations

## Development
```
cd backend; uv sync
uv run uvicorn --factory myinvoices.main:create_app --reload     # http://localhost:8000
powershell -File scripts/check.ps1                               # all quality gates
```
Dev container: `make docker-up` (project `myinvoices-dev`, http://localhost:8001, data in `./data`).

## Production (the owner's PC)
- App: http://localhost:8000, container from compose project `myinvoices`, data in
  `C:\projekty\my-invoices-prod\data` (git-ignored, outside the repo), config in
  `C:\projekty\my-invoices-prod\.env`, backups in `...\backups` (newest 5 kept).
- Deploys: every merge to `main` runs `.github/workflows/deploy.yml` on the self-hosted runner
  (`C:\actions-runner-invoices`, name `invoices-pc`, label `my-invoices`, console log
  `runner-console.log`, started at sign-in by the Startup shortcut "GitHub Actions runner (my-invoices)").
  Manual redeploy: Actions → Deploy → Run workflow.
- Manual deploy from a checkout: `$env:INVOICES_HOME="C:/projekty/my-invoices-prod"; py -3 scripts/deploy.py`.
- Re-register the runner: `config.cmd --url https://github.com/piotr6789/my-invoices --token <token> --labels my-invoices --unattended --replace`
  with a token from `gh api -X POST repos/piotr6789/my-invoices/actions/runners/registration-token`.
- Docker Desktop must be running; after an unattended reboot nothing runs until sign-in.
