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
| Line net = quantity × unit net price, rounded half-up to the grosz | unverified |
| The invoice VAT has two selectable methods (`VatMethod`, per invoice): **`per_rate_sum`** (default) = rate × the summed line nets of that rate, rounded once to the grosz; **`sum_of_lines`** = sum of every line's own rounded VAT. They differ by a grosz or two only when line VAT has fractions of a grosz (example: two lines of 10,10 net at 23% give 4,65 vs 4,64). **Which one inFakt uses is unverified**: to be settled by one test invoice in inFakt (see OPEN-QUESTIONS), then the default is set and the other method kept as an option | unverified, owner check pending |
| Gross = net + VAT; totals are listed per rate, highest rate first | unverified |
| A line needs a name, a positive quantity and a non-negative price | design |
| An issued invoice is immutable; a number from another month is rejected | design |
| Payment due date = issue date + payment term (default 14 days, as in the reference invoice) | verified against the owner's sample |
| The accounting month of an invoice is the month of its **issue date** (VAT and income tax may in reality depend on sale date or payment date) | unverified |
| Amount in words follows Polish grammar (`tysiąc`, `dwa tysiące`, `pięć tysięcy`, ...) and ends with `PLN gr/100` | verified against the owner's sample |

## Numbering (`numbering.py`)
| Rule | Confidence |
|---|---|
| Scheme `n/MM/YYYY`; the sequence restarts every month (next number = highest used in the month + 1) | unverified (owner to confirm) |
| Gaps and duplicates inside a month are detected, never silently fixed | design |

## Cost invoices (`cost_invoice.py`)
| Rule | Confidence |
|---|---|
| Identity is the KSeF number; fetching twice never duplicates | design |
| The accounting month is the month of the issue date (receipt date may be the right one for VAT deduction) | unverified |

## Tax engine (`tax.py`) — sample rules
Rules are configuration (`TaxRules`); `SAMPLE_RULES` are **clearly sample values**, not the owner's.

| Obligation | Rule in the engine | Confidence |
|---|---|---|
| Income tax advance (ryczałt) | `income_tax_rate` % × net revenue of issued invoices, rounded half-up to the grosz (**owner decision: no rounding to full złoty, everything to two decimals**). Costs do **not** reduce it | unverified (rate 12% is a sample) |
| VAT-7 | Σ VAT of issued invoices − `vat_deduction_percent` % × Σ VAT of cost invoices, rounded half-up to the grosz. A negative result is an overpayment (`payable` = 0) | unverified |
| ZUS | A fixed monthly amount from configuration (sample 2 400 zł; health contribution folded in) | unverified |
| Due dates | ZUS and income tax on the 20th, VAT-7 on the 25th of the following month; a weekend date moves to Monday. Public holidays are not modelled | unverified |
| Payee accounts | Configuration only (never in code or the repo) | design |

Open questions for the owner: the real ryczałt rate(s), the ZUS and health-contribution variant,
whether the health contribution depends on revenue brackets, the meaning of "PPE", the correct
period of a cost invoice for VAT deduction, and holiday handling (`docs/OPEN-QUESTIONS.md`). Owner accepted weekend-only due-date shifting for now.

## Booking and revisions (`booking.py`, `month.py`)
| Rule | Confidence |
|---|---|
| Booking uses only **issued** invoices and **deduplicated** cost invoices of the period | design |
| The inputs are fingerprinted (identities and amounts, order-independent); booking again with the same fingerprint creates nothing (idempotent) | design |
| Changed inputs create revision N+1 with a per-obligation diff and the list of newly included cost invoices; earlier revisions are never modified | design |
| Month status: open → complete (owner action; needs issued invoices and no drafts) → booked → needs re-booking when inputs changed after the latest revision | design |
| Booking is locked while the month is open | design |
