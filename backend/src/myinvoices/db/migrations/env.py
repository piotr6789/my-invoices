"""Alembic environment: migrations run against the engine handed over by the application."""

from alembic import context
from sqlalchemy import Engine

from myinvoices.db import models  # noqa: F401  (registers the tables on Base.metadata)
from myinvoices.db.base import Base

config = context.config
target_metadata = Base.metadata


def run_migrations_online() -> None:
    engine: Engine | None = config.attributes.get("engine")
    if engine is None:
        raise RuntimeError("migrations must be run through myinvoices.db.session.run_migrations")
    with engine.connect() as connection:
        # SQLite alters a table by rebuilding it, and dropping the old one trips the foreign keys
        # pointing at it. Switch them off (only possible outside a transaction) and verify the
        # references before committing.
        connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        connection.commit()
        try:
            with connection.begin():
                context.configure(
                    connection=connection,
                    target_metadata=target_metadata,
                    render_as_batch=True,  # SQLite cannot alter tables in place
                    compare_type=True,
                )
                with context.begin_transaction():
                    context.run_migrations()
                if connection.exec_driver_sql("PRAGMA foreign_key_check").first() is not None:
                    raise RuntimeError("a migration left broken references")
        finally:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            connection.commit()


run_migrations_online()
