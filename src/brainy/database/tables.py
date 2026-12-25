"""The tables, as SQLAlchemy Core sees them. The migrations create them: a change here needs
a migration, and a test compares the two."""

from sqlalchemy import (
    Column,
    DateTime,
    MetaData,
    Table,
    Text,
    Uuid,
    func,
    text,
)

SCHEMA = "brainy"

metadata = MetaData(
    schema=SCHEMA,
    naming_convention={
        "pk": "%(table_name)s_pkey",
        "fk": "%(table_name)s_%(column_0_name)s_fkey",
        "uq": "%(table_name)s_%(column_0_name)s_key",
        "ix": "%(table_name)s_%(column_0_name)s_idx",
        "ck": "%(table_name)s_%(constraint_name)s_check",
    },
)

person = Table(
    "person",
    metadata,
    Column("id", Uuid, primary_key=True, server_default=text("uuidv7()")),
    # What the person signs in with, in lower case. It can change: nothing is tied to it.
    Column("email", Text, nullable=False, unique=True),
    Column("name", Text, nullable=False),
    # Who the person is for the login program. Empty only while the account is being created.
    Column("login_id", Text, unique=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    # Since when brainy is closed to this person, if it is.
    Column("disabled_at", DateTime(timezone=True)),
)
