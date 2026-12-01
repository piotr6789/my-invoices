# ADR-0003: Money is `Decimal` with an explicit currency

- Status: accepted (2026-12-01)

## Decision
All amounts, quantities and rates are `Decimal`. `Money` is an immutable value object carrying a
`Currency`; floats are rejected at construction, mixing currencies raises, and rounding is explicit
(`ROUND_HALF_UP`) and applied only where a rule says so (e.g. VAT per invoice line, to full grosz).
The same type later backs the tax engine.

## Consequences
Property tests (hypothesis) cover arithmetic invariants. Persistence stores amounts as exact decimals
(string/integer-minor-units, decided with the DB layer in Phase 3).
