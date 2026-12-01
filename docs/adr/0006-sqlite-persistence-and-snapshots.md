# ADR-0006: SQLite persistence, Alembic migrations and invoice snapshots

- Status: accepted (2026-12-01)

## Context
Phase 3 stores real data for a single user on a single machine. The data is small, must survive
upgrades, must never lose precision, and issued invoices are legal documents that must not change
when a contractor or the seller profile is edited later.

## Decision
- **SQLite** file `myinvoices.sqlite3` in the data directory (outside git, backed up by the deploy
  script before every release). WAL mode and foreign keys on. Access through **SQLAlchemy 2**.
- **Alembic** migrations ship inside the package (`db/migrations`) and run **automatically at
  application start**; the app still starts if migration fails and `/ready` then reports the database
  as unusable, which keeps the previous container running (deploy rollback). A test checks that the
  models and the migrations never diverge and that migrations are idempotent and reversible.
- **Exact decimals**: amounts and quantities are stored as text through a `DecimalText` column type;
  floats are rejected. Currency is implicitly PLN for now.
- **Repositories** are the only place that maps rows to domain objects; the domain stays pure.
- **Snapshots**: an invoice stores copies of the buyer and seller data. Drafts refresh them; at issue
  time they are frozen. Editing a contractor later never alters an issued invoice.
- **Immutability** is enforced twice: in the domain (`Invoice.issue`) and in the repository (issued
  rows cannot be updated or deleted); invoice numbers are unique per month in the database.
- "Copy last month" uses the contractor's most recent invoice instead of a separate template table.

## Alternatives considered
- PostgreSQL: needless operations for one user.
- Storing amounts as integer grosz: exact too, but quantities such as 7.5 hours times prices make
  text decimals simpler to keep identical to the domain's `Decimal`.
- Referencing contractor rows from invoices without snapshots: would let history change silently.

## Consequences
Backups are a copy of one file (plus its WAL). Schema changes always need a migration reviewed in a
PR. Aggregations are done in Python on domain objects, which is fine at this scale.
