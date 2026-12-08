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
- **Phase 4 read-only KSeF verified live (2026-12-01)**: the HTTP client authenticates with the owner's token and downloads purchase invoices; the send path stays disabled.
- **Phase 5 in progress**: domain, persistence (migration 0003), `MonthService`, the real month screen (complete, book, re-book with diff, deduction % per cost invoice, obligations with parts, payee-account copy buttons, paid markers, booking history), the dashboard "to pay" strip and the tax settings page (rate, ZUS schedule, accounts, per-seller deduction rules) are done. Merged (PR #31).
- **Phase 6 done (reports)**: yearly and monthly summaries on real data (KPIs, revenue chart, split of client payments, month table with estimate labels, previous-year comparison, per-contractor hours and effective rate) and CSV export. Threshold tracker moved to Phase 10, PDF export to Phase 8.
- **Phase 7 done (monitoring)**: business metrics read at scrape time, Web Vitals beacon, provisioned Grafana dashboard, Prometheus alert rules, Loki + Alloy logs, a warning chip when KSeF has not synced for 3 days, Lighthouse CI budgets (warn-only until the baseline is stable). No notification channel yet (owner's choice).
- **Phase 8 done (UX polish and hardening)**: security headers with a strict CSP, verified daily backups with a restore CLI, a security review (`docs/12-security.md`), Playwright browser tests (monthly ritual, axe accessibility on every page in both themes, keyboard and focus, reduced motion, layout-shift per page; CI job `e2e`, local `make e2e`), report PDF and CSV exports of invoices and costs. The browser tests found and fixed a real accessibility bug (an empty label overrode a button's name). Monitoring stack was started locally and verified.
- **Phase 9 prepared (owner decision 2026-12-01: no KSeF sending until the tax calculations are calibrated)**: inFakt comparison on the month screen (enter inFakt's amounts, see agreement or difference; stored locally), full-history privacy audit (`scripts/history_audit.py`, clean; only the owner's personal e-mail in commit metadata, fixed by a fresh-history publish), README refresh with demo screenshots, `docs/PUBLISHING.md`. The KSeF send, `KSEF_ENV=prod`, retiring inFakt and going public wait for Phase 10 and the owner's go-ahead. A real layout shift on pages with Polish text (late latin-ext font) was found by the browser tests and fixed.
- **KSeF TEST send verified (owner go-ahead 2026-12-01, TEST only)**: `scripts/ksef_test_setup.py` makes a self-signed certificate for a fictional NIP, logs in with XAdES and creates a token (stored under the git-ignored `data/ksef-test/`); the app then issued and sent a synthetic invoice to the TEST environment and got it accepted with a KSeF number. Sending is configurable (`MYINVOICES_KSEF_ALLOW_SEND`) and the factory refuses it for DEMO and PROD. PROD sending stays disabled until the tax calibration is done and the owner says so.
- **Phase 10 added (owner request)**: the calculation policy for ZUS, VAT-7 and the lump-sum tax is revisited with the owner after all other phases.
- Owner decisions on the calculations (2026-12-01): first no rounding to full złoty, later superseded: the advance and VAT-7 are rounded to full złoty like inFakt, ZUS keeps its grosze (see `docs/03-calculations.md`); weekend-only due-date shifting accepted; invoice VAT is the sum of line VATs exactly like inFakt (verified with the owner's test invoice: 2 x 10,10 net at 23% -> VAT 4,64); the per-rate method stays available as an option.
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

## Challenges log (Phase 5)

- inFakt shows the lump-sum advance and VAT-7 in whole złoty, contradicting the earlier "no rounding" decision: the engine now rounds those two (configurable flags) and keeps ZUS to the grosz.
- The inFakt VAT-7 of the sample month cannot be reproduced from the cost invoices with simple 50/100% rules: the deduction percentage is therefore configurable per invoice and per seller, and the question stays open (OPEN-QUESTIONS, Phase 10).
- A deduction change after booking must trigger re-booking: the percentage is part of the booking fingerprint.
- Decimal `normalize()` renders 50 as `5E+1`: form values use `format(x, "f")`.
- inFakt's lump-sum statement rounds the taxable base of each rate to whole złoty before multiplying, and the rate is set per invoice line; the engine now does the same (3 pages of statement per month were compared offline, no differences).
- Phase 10 progress: per-line ryczałt rate (migration 0005) and actually paid ZUS payments (migration 0006, Settings -> Taxes) drive the income tax deduction; a month with entered payments uses them, other months fall back to the schedule. Changing payments does not flag a booked month for re-booking yet (same as the other settings).
- KSeF cost archive (Phase 10): invoices issued before 2026 arrive as FA(2) (namespace `2023/06/29/12648`); the parser rejected them, now both FA(2) and FA(3) are read (49 of 49 real documents parse). Compared with the inFakt purchase register, matched by document number: leasing and fuel invoices are booked at 50% of net and VAT, the internet provider and telephone at 100%. One telephone invoice differs by a rounded amount in the register (inFakt booked a lower net), and a few register rows have no KSeF invoice (paper or other source). Monthly purchase VAT agrees exactly only for months with no unmatched rows, so the VAT-7 gaps come from rows booked outside KSeF.
- Cost list (Phase 10): each invoice has a "Settle" switch (off = 0% VAT deduction on the invoice) and a "Do not settle from this seller" button (0% seller rule, editable in Settings -> Taxes). Invoices KSeF delivered but the parser could not read are named in a warning card and a toast ("Nie udało się sparsować faktur"); they are retried on the next sync.
- UI forms (Phase 10): native select popups and `type=date` fields replaced by a styled drop-down and calendar (`widgets.js`, `widgets.css`); axe flagged the first version (visible text missing from the button's accessible name), fixed by naming the button from label plus value. Tax settings spacing reworked (`card--form`).
- VAT-7 calibration against the real KSeF archive (Phase 10, 86 purchase invoices Jan 2025 - Nov 2026): deduction by seller is leasing 50%, fuel 50%, a vehicle-related supplier 50%, internet and telephone 100%, a sports-card benefit 0%, everything else 100% (stored as seller rules in the local database, never in the repo). With these rules June 2026 equals the inFakt purchase register to the grosz, and the other checked months differ only by explained items: purchase rows that exist in the register but not in KSeF (paper receipts), the telephone invoice dated on the 21st that inFakt books in the following month, and one telephone invoice booked by inFakt at a lower net (1.15 zl). Open: confirm the month attribution of the telephone invoice with the accountant.
- Phase 10 status: ryczałt reproduces 30 of 30 inFakt months; VAT-7 deduction rules are fixed to what inFakt did (internet and telephone 100%, leasing, fuel and a vehicle supplier 50%, a sports-card benefit 0%), with a regression test on a synthetic month. Still open: contribution bracket/threshold tracker, ZUS variant and annual health settlement automation, VAT surplus carry-over, korekty, and the owner's confirmation of the telephone month attribution.
- Threshold tracker (Phase 10): the yearly report shows the year's revenue against the health contribution brackets with remaining amount, progress, the extra monthly contribution after crossing and the projected crossing month. It needs the sales invoices in the app, so on a database without the historical invoices it starts from zero.
- Decisions of the owner (2026-12-02): costs are deducted like inFakt did; a telephone invoice booked by receipt date (inFakt does the same since the KSeF integration); May 2026 is not chased, one reference value is accepted; VAT surplus carry-over and annual health settlement automation are not implemented yet (never needed in 30 months, settlement comes from eZUS).
- VAT surplus (owner decision 2026-12-02): when input VAT exceeds output VAT the month screen shows a warning (no carry-over, 0 to pay); the owner decides with the accountant when it ever happens.
- Historical invoices: KSeF state `imported` marks invoices brought in from the previous system. They count in months and reports but cannot be sent to KSeF (guard in `KsefSendService`, no send button).
- Invoice lines may have a negative unit price (discounts, as on the historical invoices); the live totals preview now includes them.
- Dashboard (owner 2026-12-02): now reads the real database through `DashboardService` (the prototype data module is gone); the default period is "Rok" (current calendar year), 3M and 6M are the last months. Found after the historical import because the dashboard still showed the Phase 1 sample data.
- Due dates now skip Polish public holidays, and VAT-7 rounds output and input VAT to whole złoty separately, as the filed JPK_V7M files do (found by comparing October and November 2026).
- KSeF certificate login (XAdES) added and verified read-only on PROD; production now fetches cost invoices with it. Sending to PROD remains refused by the client factory (owner, 2026-12-07: never send test invoices, they reach real companies).
- Seller deduction rules can leave named invoice lines out (migration 0007), matching how inFakt books the telephone bill.
- Annual settlement page (PIT-28 figures, health contribution settlement, revenue ledger CSV; migration 0008). JPK_EWP export still to do. ZUS DRA stays a monthly duty (biznes.gov.pl).
- Correcting invoices (`n/KOR/MM/YYYY`, migration 0009): button on the invoice, difference-only accounting, FA(3) `KOR` XML valid against the schema, PDF. Sending stays blocked on PROD.
- Challenge: migration 0009 passed on empty test databases but failed on real data (SQLite rebuilds a table by dropping it, which trips foreign keys). Migrations now run with foreign keys off and check references before committing; a test upgrades a database with rows.
- Production sending enabled with a per-invoice confirmation step and double-send guards; UPO download and JPK exports still to do.
- JPK exports (V7M, EWP, FA) with a page for the owner's data; migration 0010. Filing stays manual by the owner. Next: instant navigation with skeletons.
- Instant navigation (`js/nav.js`): a skeleton at once, only the page area replaced; links still work without JS.
- Challenge: reports, dashboard and annual settlement took 1.5-2 s because every month reloaded all invoices, one query per invoice for its lines. A per-month query with bulk loading made them about five times faster.
- Challenge: after saving, fields looked empty until a reload. The request's transaction committed after the response was sent, so the redirect could read old data. The session dependency now has function scope; a test checks the database at the moment the response starts.
- Every action reports its outcome in a green, yellow or red snackbar; refused forms keep what was typed.
- UPO download (migration 0011) and cancelling an invoice by a correction to zero (also the way out of a wrong buyer: cancel, then issue anew).
- Month-closing instructions in the app (`/settings/guide`).
- An invoice rejected by KSeF can be reopened, fixed and issued again, keeping its number or taking the next one.
- An issued invoice that has not been sent can be taken back to a draft (owner request); anything KSeF may have stays immutable.
- Challenge: the app showed times one hour behind, because the container runs in UTC and "system local time" meant UTC. The app now works in `Europe/Warsaw` (`localtime.py`); the database stays in UTC.
- The month-closing instructions open on the current month (the owner takes over from inFakt with December 2026) and explain in plain words why a payer insuring only themselves files DRA alone.
- Document archive (owner request): `data/archive/<year>/<month>/` is filled by the app (accepted sales invoices with XML and UPO, cost XML, the downloaded JPK_V7M, a database copy; refreshed hourly and when the page is opened) and takes imports (JPK receipt, ZUS DRA confirmation, bank confirmations) on the archive page and inside the month guide.
- ZUS DRA is filled in and sent in eZUS (owner decision 2026-12-08: no DRA generator in the app). A KEDU export would be possible, but the schema names fields only by position, so it would need a filed sample to be built without guessing.
- The month screen shows the sum of all transfers above the three obligation cards, with what is still unpaid (owner request).
- Month-closing checklist (owner request): the month screen and the guide show whether a month settled here is really closed (KSeF numbers and UPO, costs fetched after the month and booked, JPK receipt newer than the last booking, DRA confirmation, payments marked, documents archived). Months before `MYINVOICES_FIRST_MONTH` (default 2026-12) are not judged.
- README, roadmap and `.env.example` brought up to date (production sending on, archive, closing checklist, December 2026 as the first own month).
- The archive page shows the same closing checklist, so a completed month is marked there too.
- Fix: notices were flex containers, so bold words and links fell into separate columns; the KSeF note in the settings also still claimed nothing is ever sent.
- Calibration: a sales invoice counts in the month of its sale date, not of its issue date (no past invoice moves).
- Calibration: a VAT surplus is carried to the next month (engine, re-booking flag, JPK `P_39`), replacing the earlier decision to leave it out.
- Calibration: cost invoices of cash-method sellers are flagged (a good share of the real ones carry the mark); amounts are computed as before.
- Phase 10 closed: calibration results and accepted limits recorded in the roadmap and `docs/03-calculations.md`; README updated.
- Fix: counting by sale date alone could move a backdated invoice to the next month when the sale date was left at today; the earlier of the two dates now decides.
- Dashboard: months not invoiced yet no longer lower the 3M/6M figures or the percentage; the card says which months are compared.
