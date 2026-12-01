# 00 — Vision and requirements

## Problem
A B2B contractor invoices one or two companies per month for hours worked. The job is repetitive:
same contractors, only hours/rates change; then invoices go to KSeF, cost invoices are pulled from
KSeF, and the monthly VAT, income tax and ZUS have to be known and paid on time. inFakt does this,
but the owner uses a small fraction of it and wants an own, private, nicer tool.

## Scope (what is in)
1. Contractor registry (entered once).
2. Invoice creation from the previous month, editing hours/line items/rates/VAT.
3. PDF visualization of the invoice (inFakt-like structure).
4. Sending to KSeF, status, KSeF number, UPO.
5. Lists: all issued invoices; all invoices fetched from KSeF (costs).
6. KSeF fetch on app start and on demand.
7. Month closing → booking → tax computation, with re-booking after late invoices.
8. Obligations per month (ZUS, lump-sum income tax, VAT-7) with type, amount, due date, pay-to account.
9. Monthly and yearly summaries.

## Out of scope (for now)
Payroll, fixed assets, multi-user, mobile app, foreign-currency invoices, annual tax return filing,
sending declarations to the tax office, bank integration.

## Reference invoice structure (from the owner's inFakt sample, kept locally, not in the repo)
Header: KSeF number + QR code, title "e-Faktura", invoice number `n/MM/YYYY`, issue date, sale date.
Parties: seller (name, address, NIP, phone), buyer (name, address, NIP). Payment: method, due date
(issue + 14 days in the sample), bank name, SWIFT, account number. Lines: no., name, quantity, unit,
net unit price, net value, VAT rate, VAT amount, gross. Totals: net, VAT, gross, per-VAT-rate summary,
total due, paid, remaining, amount in words. Signature boxes. Footer.
Typical lines: hourly development work (quantity = hours) and a fixed-price on-call item.

## Non-functional
- **Smooth**: skeleton loaders, transitions, no blocking spinners, performance budgets in CI.
- **Private**: local only, no credentials or real data in git.
- **Reliable**: idempotent sync, immutable booking revisions, backups, health-gated deploys.
- **Showpiece**: professional README, docs, ADRs, CI badges, clean history.

## Visual direction
Based on `my-portfolio`'s design system (tokens, cards, pills, segmented controls, skeletons), with a
**light pastel blue** palette instead of purple: soft sky/powder blue primary, near-white blue-tinted
backgrounds, calm gain/loss colors, plenty of whitespace, very few icons. Dark theme via tokens.
