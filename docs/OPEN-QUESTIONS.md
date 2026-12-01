# Open questions and ideas for the owner

Answer inline (or in chat); Claude moves resolved items to `PROGRESS.md` / ADRs.

## Blocking for early phases

1. **Replace inFakt or run next to it?** If this app issues the invoices, inFakt will also see them in
   KSeF. Is inFakt's bookkeeping still the official one (accountant/filing), with this app as a
   personal control panel? This decides how strict the tax output must be ("estimate" vs. "source of truth").
2. **KSeF authentication**: do you already have a KSeF token or certificate generated in the KSeF
   taxpayer application, or only inFakt's connection? Token is simpler; certificate is more robust.
   Neither is needed until Phase 4, and development uses the TEST environment.
3. **Runner**: Windows 11 + Docker Desktop. The runner works best as an interactive-session service
   (auto-start at login) because Docker Desktop must be running. OK with that? Is the PC on most days?
4. **Tax form names**: you wrote "vat-7, zus, ppe". Is "ppe" the lump-sum income tax advance (ryczałt)?
   Which lump-sum rate(s) apply to your activity, and which ZUS/health contribution variant?
   (Can wait until Phase 2; sample rates used until then.)
5. **Invoice numbering**: `1/10/2026` = nth invoice of the month / month / year. Does it restart every
   month, and is the order per month fixed that way for all contractors?

## Design decisions I need

6. **PDF**: visually mimic the inFakt e-invoice (frames, QR code, "e-Faktura", signature boxes) or a cleaner
   own design? Default: same information/structure, own cleaner style.
7. **Auth**: bind to `127.0.0.1` with no login (simplest, same as my-portfolio) or add a PIN/password
   because invoices are sensitive? Default: localhost only, no login.
8. **Currencies**: PLN only, or also foreign invoices (EUR with NBP rate)? Default: PLN only.
9. **Costs and ryczałt**: under lump-sum income tax, costs do not reduce income tax (they matter for
   VAT input and for your own profit view). Confirm you want costs in summaries as information plus
   VAT deduction only.
10. **Pay-to accounts**: tax payments go to per-taxpayer individual accounts (US) and ZUS accounts. Will
    you enter them once in Settings (stored locally only)?
11. **UI language**: Polish only (default) or switchable?

## Ideas (tell me which to include)

- **Copy last month**: one-click new invoice from last month's, cursor starts on hours.
- **Revision diff on re-booking**: "VAT-7: 2 140,00 → 2 318,40 (+178,40, new cost invoice from X)".
- **Deadline strip + payment status**: due dates (VAT/PIT/ZUS) on the dashboard, "paid" ticks, optional
  desktop/e-mail reminder.
- **Unpaid invoices tracker**: sent but not yet paid by the buyer, days overdue.
- **Hours import**: paste hours or import CSV from a time tracker instead of typing.
- **Contribution bracket tracker**: how close revenue is to the next health-contribution threshold.
- **Corrections (faktury korygujące)** via KSeF, and cancel/“rejected by KSeF” handling.
- **Dark mode** (cheap thanks to tokens; included by default).
- **Anomaly hints**: cost invoice with unusual VAT, duplicate numbers, month with no invoice.
- **Backup to an encrypted archive** with one-click restore.
- **Monitoring** (proposal, mirrors my-portfolio): Prometheus + Grafana + Loki in a compose profile,
  structured logs, health/ready probes, web vitals, Lighthouse budgets. All free, all local.

## Risks I want you to be aware of

- KSeF 2.0 API details come from third-party summaries so far; official docs will be read in Phase 4.
  The test environment hostnames in different sources disagree and must be verified.
- Sending to PRODUCTION is legally binding and irreversible: hence TEST-first, explicit opt-in and
  the parallel-run phase before cutover.
- This app computes tax **estimates**; correctness depends on rules you confirm (Phase 2, 9).
- A self-hosted runner executes workflow code on your PC: it will only ever run on `push` to `main`
  of this repo, never for pull requests or forks.
