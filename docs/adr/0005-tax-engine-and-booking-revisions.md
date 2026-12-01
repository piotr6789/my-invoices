# ADR-0005: Tax engine behind an interface and immutable booking revisions

- Status: accepted (2026-12-01)

## Context
The owner books a month once all invoices are issued, but cost invoices can arrive from KSeF days
later, after the taxes were already computed. The result must then be corrected without losing what
was computed before, and the real tax rules are not known yet (sample values only).

## Decision
- Tax logic lives behind a `TaxEngine` protocol (`compute(period, invoices, costs)`); the first
  implementation is `LumpSumTaxEngine`, driven entirely by a `TaxRules` configuration object that
  carries a `verified` flag. Replacing sample values with the owner's real rules is a configuration
  change, and a different tax form would be a different engine.
- Booking produces an immutable `BookingRevision` that stores the period, revision number,
  timestamp, the issued invoice numbers, the included cost invoice ids, the computed obligations and
  a **fingerprint** of the inputs (identities and amounts, order-independent).
- `book()` is idempotent: unchanged fingerprint returns the latest revision and creates nothing.
  Changed inputs create revision N+1 plus a per-obligation diff and the newly included costs.
- `month_status()` derives open / complete / booked / needs re-booking from the completion flag,
  the history and the current inputs; it is never stored, so it cannot go stale.
- Obligation amounts are exact to the grosz (two decimals, half-up), never rounded to full złoty (owner decision); a negative VAT balance is kept as an overpayment.
- Time is injected (`booked_at` must be timezone-aware); the domain never reads the clock.

## Alternatives considered
- Recompute taxes on demand and store only the latest result: loses the audit trail and the diff.
- Mutating one booking row: rewrites history; makes comparing before/after impossible.

## Consequences
Persistence (Phase 3/5) stores revisions append-only. Every rule is tagged verified/unverified in
`docs/03-calculations.md`, and the UI keeps saying that the output is an estimate.
