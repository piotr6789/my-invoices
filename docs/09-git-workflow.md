# 09 — Git workflow

Remote: **private** repo `piotr6789/my-invoices`. Repo-local identity: user `piotr6789` with the
owner's private email (never the employer identity; global git config is the employer's).
Local credential helper is `!gh auth git-credential`.

## Branching
`main` is always green and deployable; changes only via PR. Branch per coherent topic:
`feat/`, `fix/`, `docs/`, `chore/`, `test/`, `refactor/` + lowercase-hyphenated topic. Small
follow-ups stay on the branch. Exception: the initial scaffolding commit went straight to `main`.

## Commits
English, imperative ("Add FA(3) invoice XML builder"), title ≤ 72 chars, body explains what the
change implements and why. One logical change per commit, tests with the code. **No `Co-Authored-By`
or AI attribution.** CI rejects such trailers.

## Pull requests
`gh pr create`, English: Summary / Changes / Testing / Notes. `make check` first; update
`docs/PROGRESS.md` and roadmap ticks. Merge with merge commits after green CI (granular history).
Branch protection is unavailable on private free repos, so discipline + CI replace it; enable once public.

## Never commit
`data/`, `.env`, tokens, certificates, real invoices (PDF/XML), real NIPs/IBANs/names, databases.
`make privacy-check` (pre-commit + CI) enforces this.
