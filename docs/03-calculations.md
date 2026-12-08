# 03 — Calculation rules

Every rule the domain layer implements, with its confidence. **`unverified`** means "a sensible
assumption or sample value, not yet confirmed by the owner or an official source". Nothing in this
file is filing advice: the app produces **estimates for the owner's own control**.

Code: `backend/src/myinvoices/domain/` (pure, no I/O). Tests: `backend/tests/unit/`.

## Money
| Rule | Confidence |
|---|---|
| All amounts and rates are `Decimal`; floats are rejected (ADR-0003) | design |
| Every amount carries a currency; mixing currencies raises | design |
| Rounding is explicit, `ROUND_HALF_UP`, applied only where a rule below says so | design |

## Invoice (`invoice.py`)
| Rule | Confidence |
|---|---|
| Line net = quantity × unit net price, rounded half-up to the grosz | consistent with the owner's sample invoice; still verify with fractional quantities |
| The invoice VAT is the **sum of every line's own VAT**, each rounded half-up to the grosz (`VatMethod.SUM_OF_LINES`, the default). The alternative `per_rate_sum` (rate × summed nets of a rate, rounded once) is kept as an option; they differ by a grosz or two when line VAT has fractions of a grosz (two lines of 10,10 net at 23%: 4,64 vs 4,65) | **verified against inFakt** (owner's test invoice, 2026-12-01: net 20,20, VAT 4,64, gross 24,84) |
| Gross = net + VAT; totals are listed per rate, highest rate first | unverified |
| A line needs a name, a positive quantity and a non-negative price | design |
| An issued invoice is immutable; a number from another month is rejected | design |
| Payment due date = issue date + payment term (default 14 days, as in the reference invoice) | verified against the owner's sample |
| The accounting month of a sales invoice is the month of its **sale date** (VAT: performance of the service, art. 19a; lump-sum revenue: performance, at the latest the invoice date, art. 14 of the PIT act). Not covered: an invoice issued in an earlier month than the sale, where income tax would follow the issue date | changed 2026-12-08; secondary sources, none of the 51 past invoices had the two dates in different months |
| Amount in words follows Polish grammar (`tysiąc`, `dwa tysiące`, `pięć tysięcy`, ...) and ends with `PLN gr/100` | verified against the owner's sample |

## Numbering (`numbering.py`)
| Rule | Confidence |
|---|---|
| Scheme `n/MM/YYYY`; the sequence restarts every month (next number = highest used in the month + 1) | verified against the owner's history (32 months, each starting at 1 without gaps) |
| Gaps and duplicates inside a month are detected, never silently fixed | design |

## Cost invoices (`cost_invoice.py`)
| Rule | Confidence |
|---|---|
| Identity is the KSeF number; fetching twice never duplicates | design |
| A seller's cash method (`P_16` = 1) is flagged on the month and cost screens; VAT is deductible no earlier than the month of payment (art. 86 ust. 10e), which the app does not track, so the amount is not moved | flag only (2026-12-08); secondary sources |
| The accounting month of a cost invoice is the month it was **received** (the day KSeF assigned its number) | official KSeF documentation; confirmed by the owner that inFakt does the same (2026-12-02) |

## Tax engine (`tax.py`) — sample rules
Rules are configuration (`TaxRules`); `SAMPLE_RULES` are **clearly sample values**, not the owner's.

| Obligation | Rule in the engine | Confidence |
|---|---|---|
| Income tax advance (ryczałt) | Per invoice **line** rate (default `income_tax_rate`). Base of every rate = revenue − social contributions − 50% of health contributions (shared between rates by revenue; contributions actually paid in the month, entered from the eZUS history, otherwise the previous month's scheduled ZUS counts as paid this month), **rounded half-up to whole złoty**; tax = Σ base × rate (grosze), the sum rounded half-up to whole złoty. Costs do **not** reduce it | read off 29 months of inFakt statements and matching them to the grosz; the payment months of contributions are still unconfirmed (unverified) |
| VAT-7 | Σ VAT of issued invoices − `vat_deduction_percent` % × Σ VAT of cost invoices, output and input VAT each rounded half-up to whole złoty before subtracting, as JPK_V7 declares them (matches the October and November 2026 files apart from one telephone invoice). A negative result is a surplus (`payable` = 0) that is carried to the next month: that month subtracts it, and its JPK shows it in `P_39` (included in `P_48`). Taken from the previous month's latest booking, so months are booked in order; a re-booking that changes the surplus flags the next month. Refunds are not supported | formula **verified** against the inFakt purchase register (June 2026 to the grosz); the percentage is per seller: 50% for leasing, fuel and a vehicle supplier, 100% for internet and telephone, 0% for a sports-card benefit. Month attribution of invoices received late in the month is open |
| ZUS | The dated schedule entered by the owner (social, health, Labour Fund), the latest entry effective in the month, so a change of variant within a year is one more entry; the amounts themselves are not computed | design; the amounts come from the owner and eZUS |
| Due dates | ZUS and income tax on the 20th, VAT-7 on the 25th of the following month; a Saturday, Sunday or Polish public holiday moves to the next working day | confirmed by secondary sources (2026-12-08), not read from the statutes |
| Payee accounts | Configuration only (never in code or the repo) | design |
| Health contribution bracket tracker (`health_bracket.py`) | Revenue of the year (net, by issue month) against the thresholds 60 000 / 300 000 zl; 2026 monthly health contribution I 498,35, II 830,58, III 1 495,04 (II and III quoted by the owner's accountant, I derived as 60% of the same base); crossing month projected from the average monthly revenue so far. Informational only: the annual settlement amount comes from eZUS | II and III confirmed by the accountant e-mail, I and the projection unverified |

The owner's own rates, ZUS amounts and accounts are settings in the local database, not code. What is
still open is listed under Phase 10 in `docs/10-roadmap.md`.

A seller rule may also name invoice lines to leave out (matched in the line name); the percentage
is scaled so their VAT is not deducted. Used for a telephone bill's non-telecom fee, as inFakt
books it (owner decision). An invoice's own percentage still wins.

## Annual settlement (`domain/annual.py`, `unverified`)
- PIT-28: revenue per rate, less social contributions and 50% of health contributions **paid in the
  year**, shared between rates by revenue; base and tax in whole zloty; minus the monthly advances.
- Health contribution: the bracket follows the year's revenue less social contributions paid; the
  balance is twelve contributions of that bracket minus those declared for the year's months (April's
  declaration also carries the previous year's settlement, so it counts as no more than May's).
- Paid contributions can be entered per year, because the monthly history may mirror an earlier
  bookkeeper's deductions rather than the actual payments.

## Correcting invoices (`unverified`)
- Numbered `n/KOR/MM/YYYY` by their issue month. They hold the lines before and after; every total,
  the lump-sum revenue and the reports count only the difference.
- A mistake on the original counts in the original's month (FA(3) `TypKorekty` 1), a later change in
  the correction's issue month (`TypKorekty` 2). VAT timing for decreases has further conditions the
  app does not check: the owner confirms the choice.
- Not supported yet: cancelling every line, and changing the buyer.

## JPK files (`integrations/jpk`)
- JPK_V7M(3), JPK_EWP(4) and JPK_FA(4), validated against the vendored official schemas.
- V7M registers keep grosze; the declaration rounds every field to whole zloty on its own. Purchases
  enter with net and VAT times the deduction percentage; the received date when it differs.
- Compared with the accountant's files of two months: identical declarations and documents; one
  purchase row's net differed by a few grosze (its VAT did not).
- Not supported: a VAT refund, exempt and foreign sales.

## Booking and revisions (`booking.py`, `month.py`)
| Rule | Confidence |
|---|---|
| Booking uses only **issued** invoices and **deduplicated** cost invoices of the period | design |
| The inputs are fingerprinted (identities and amounts, order-independent); booking again with the same fingerprint creates nothing (idempotent) | design |
| Changed inputs create revision N+1 with a per-obligation diff and the list of newly included cost invoices; earlier revisions are never modified | design |
| Month status: open → complete (owner action; needs issued invoices and no drafts) → booked → needs re-booking when inputs changed after the latest revision | design |
| Booking is locked while the month is open | design |

## Reports (`services/reports.py`)

| Rule | Confidence |
|---|---|
| A booked month uses its latest booking revision; any other month uses the engine's preview and is labelled "szacunek" | design |
| **In hand** = net revenue − net costs − VAT on costs that cannot be deducted − lump-sum tax − ZUS. VAT-7 is shown but does not reduce the result: it only passes output VAT through, minus the deducted input VAT | design, to confirm with the owner in Phase 10 |
| Effective hourly rate = net of lines whose unit starts with "godz." divided by their hours; flat items are in the revenue but not in the rate | design |
| Previous-year comparison is shown only when the previous year has any invoice or cost | design |
