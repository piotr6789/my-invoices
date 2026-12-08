# Publishing checklist (repository is private until the owner decides)

Not to be run before Phase 10 and the owner's go-ahead. Nothing here changes the private repo.

1. **Audit** the full history: `python scripts/history_audit.py` (add `--strict` to also fail on
   real e-mail addresses in commit metadata). Reviewed false positives live in
   `scripts/history_audit.allow`.
2. **Fresh history.** The private history carries the owner's personal e-mail in author fields, so
   publish a squashed copy with the GitHub noreply identity instead of flipping visibility:
   ```
   git clone --no-local . ../my-invoices-public && cd ../my-invoices-public
   git checkout --orphan public && git add -A
   git -c user.name=piotr6789 -c user.email=<id>+piotr6789@users.noreply.github.com \
       commit -m "Initial public release"
   ```
   Create the public repo, push `public` as `main`, then run the audit with `--strict` there.
3. **License.** `LICENSE` currently says "all rights reserved". Choose one (for example MIT) and
   replace the file and the README license section.
4. **Repo settings.** Right after the visibility flip run `python scripts/harden_repo.py`: approval
   for every outside contributor's workflow, read-only default token, secret scanning with push
   protection, Dependabot alerts and a `protect-main` ruleset (PR required, no force-push). GitHub
   refuses most of these while the repo is private on a free plan, hence "right after". The
   self-hosted runner must never run pull request code: `test_workflow_safety.py` fails the build
   if a workflow using it gets a `pull_request`-like trigger, and `deploy.yml` is limited to `main`.
   Keep the runner under a normal (non-admin) Windows account.
5. **Content.** Screenshots come from `scripts/screenshots.py` (demo data only). Re-run
   `scripts/privacy_check.py` and read the README once as a stranger would.
6. **Local-only files** (`.env`, `data/`, `.privacy-denylist.local`) stay out: they are git-ignored
   and the privacy guard blocks them.
