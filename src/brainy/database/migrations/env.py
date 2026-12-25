"""Alembic's entry point: runs the migrations as the owner of the tables."""

from alembic import context
from sqlalchemy import create_engine, pool, text

from brainy.database.tables import SCHEMA, metadata

# Any fixed number does: whoever holds this lock is the one migrating.
MIGRATION_LOCK = 7_246_969


def run() -> None:
    engine = create_engine(context.config.attributes["url"], poolclass=pool.NullPool)
    with engine.begin() as connection:
        connection.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": MIGRATION_LOCK})
        connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        context.configure(
            connection=connection,
            target_metadata=metadata,
            version_table_schema=SCHEMA,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
