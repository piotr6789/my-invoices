# Open questions and ideas for the owner

Answer inline (or in chat); Claude moves resolved items to `PROGRESS.md` / ADRs.

## Resolved (2026-12-01)

1. inFakt: **replace it completely.** Nothing is actually sent to KSeF until the final stage.
2. Tax conditions: Claude uses sample conditions now (clearly labelled); the owner supplies the real ones later.
3. KSeF TEST environment only for now (and no real sends at all until the final stage, see CLAUDE.md).
4. Runner: same approach as `my-offers-agent-ai` (Windows runner, PowerShell workflow, separate prod folder).
5. PDF: cleaner own design with the same information.
6. Auth: none for now (localhost only); a PIN/password is added later.
7. Ideas: copy-last-month, revision diff, deadline strip + paid flags, unpaid tracker: **accepted**.
   Hours import from CSV: **rejected** (hours are typed into inputs by hand).

## Still open

- **Where should monitoring alerts be delivered?** Alerts only show in the hub's Prometheus and Grafana now. E-mail needs an SMTP account, a phone push needs a service such as ntfy; tell me if you want one wired up.

- **Partial VAT deduction on costs** (raised by the sample cost invoices): some purchases may not allow
  100% input-VAT deduction (for example vehicle-related costs are often 50%, some invoices are exempt).
  Tell me which of your cost types are deducted at 100%, 50% or 0%, and how inFakt lets you mark it (per
  invoice, per seller?). The engine currently deducts a flat configurable percentage.
- ~~Which month does a cost invoice belong to?~~ **Resolved from the official KSeF docs (2026-12-01):** the date of receipt is the day the KSeF number was assigned, so cost invoices belong to the month of that date (`acquisitionDate`). It would still be worth confirming once that inFakt counts them the same way.
- **Cash-basis VAT sellers** (`P_16` = 1 on a purchase invoice) may change when you can deduct their VAT.
  Does inFakt treat those invoices differently?

- ~~inFakt VAT rounding check~~ **Resolved 2026-12-01:** inFakt gave 4,64 for two lines of 10,10 net at 23%, so the app sums line VATs (`sum_of_lines`, now the default). Original instructions kept for reference:
  **inFakt VAT rounding check:** create one test invoice (a draft or
  an invoice you will delete) with **two lines of 10,10 zł net at 23% VAT** and look at the VAT total.
  **4,65 zł** means inFakt sums the net per rate first (`per_rate_sum`); **4,64 zł** means it adds the
  line VATs (`sum_of_lines`). Tell me the number and I set the default; if a real past invoice of yours
  ever differed by a grosz from what this app shows, send me its lines too.

- **KSeF authentication** (token vs. certificate) and how/when the owner generates it: needed in Phase 9.
- **Real tax rules**: lump-sum rate(s), ZUS/health variant, meaning of "ppe" (assumed: lump-sum income tax
  advance). Owner supplies them later; sample rates until then. Under lump-sum tax costs do not reduce
  income tax; assumed: costs matter for VAT input and the profit view (to be confirmed).
- **Invoice numbering** `n/MM/YYYY`: assumed restart each month (to be confirmed).
- **Currencies**: assumed PLN only. **UI language**: assumed Polish only.
- **Pay-to accounts**: assumed entered once in Settings and stored locally only.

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
- **Monitoring** (proposal, mirrors my-portfolio; now a separate hub repository, see `docs/11-monitoring.md`): Prometheus + Grafana + Loki,
  structured logs, health/ready probes, web vitals, Lighthouse budgets. All free, all local.

## Risks I want you to be aware of

- KSeF 2.0 API details come from third-party summaries so far; official docs will be read in Phase 4.
  The test environment hostnames in different sources disagree and must be verified.
- Sending to PRODUCTION is legally binding and irreversible: hence TEST-first, explicit opt-in and
  the parallel-run phase before cutover.
- This app computes tax **estimates**; correctness depends on rules you confirm (Phase 2, 9).
- A self-hosted runner executes workflow code on your PC: it will only ever run on `push` to `main`
  of this repo, never for pull requests or forks.
