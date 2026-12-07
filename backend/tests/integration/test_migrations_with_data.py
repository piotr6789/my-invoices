"""Rebuilding a table must keep the rows that point at it (an empty database cannot show that)."""

from pathlib import Path

from alembic import command

from myinvoices.db.session import alembic_config, make_engine, run_migrations


def test_invoices_and_their_lines_survive_the_upgrade(tmp_path: Path) -> None:
    engine = make_engine(tmp_path / "old.sqlite3")
    command.upgrade(alembic_config(engine), "0008")
    with engine.begin() as db:
        db.exec_driver_sql(
            "INSERT INTO contractors (id, name, nip, address, created_at) "
            "VALUES (1, 'Acme', '0000000000', 'ul. 1', '2026-01-01')"  # privacy-ignore
        )
        db.exec_driver_sql(
            "INSERT INTO invoices (id, contractor_id, status, issue_date, sale_date, "
            "payment_term_days, vat_method, created_at, buyer_name, buyer_nip, buyer_address) "
            "VALUES (1, 1, 'draft', '2026-01-31', '2026-01-31', 14, 'sum_of_lines', "
            "'2026-01-31', 'Acme', '0000000000', 'ul. 1')"  # privacy-ignore
        )
        db.exec_driver_sql(
            "INSERT INTO invoice_lines (invoice_id, position, name, quantity, unit, unit_net, "
            "vat_label, vat_percent) VALUES (1, 0, 'Work', '1', '', '10', '23%', '23')"
        )

    run_migrations(engine)

    with engine.connect() as db:
        assert db.exec_driver_sql("SELECT count(*) FROM invoice_lines").scalar() == 1
        assert db.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    engine.dispose()
