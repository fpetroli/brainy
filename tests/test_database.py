import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncEngine

from brainy.database.engine import database_url
from brainy.database.migrate import current_version, expected_version, upgrade
from brainy.database.tables import SCHEMA, metadata
from tests.conftest import OWNER_URL


def _only_our_schema(name: str | None, kind: str, _: object) -> bool:
    return kind != "schema" or name == SCHEMA


def test_the_migrations_create_the_tables_the_code_expects(migrated_database: None) -> None:
    owner = create_sync_engine(database_url(OWNER_URL))
    with owner.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={
                "include_schemas": True,
                "include_name": _only_our_schema,
                "version_table_schema": SCHEMA,
                "compare_type": True,
            },
        )
        differences = compare_metadata(context, metadata)
    owner.dispose()

    assert differences == []


async def test_migrating_again_changes_nothing(engine: AsyncEngine) -> None:
    upgrade(OWNER_URL)

    async with engine.connect() as connection:
        assert await current_version(connection) == expected_version()


async def test_the_service_role_owns_nothing_and_cannot_skip_the_rules(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        role = (
            await connection.execute(
                text(
                    "SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb "
                    "FROM pg_roles WHERE rolname = current_user"
                )
            )
        ).one()
        owned = await connection.scalar(
            text(
                "SELECT count(*) FROM pg_class "
                "WHERE pg_get_userbyid(relowner) = current_user AND relkind IN ('r', 'p', 'v')"
            )
        )

    assert tuple(role) == (False, False, False, False)
    assert owned == 0


@pytest.mark.parametrize(
    "statement",
    [
        "DELETE FROM brainy.person",
        "UPDATE brainy.person SET id = uuidv7()",
        "UPDATE brainy.person SET email = 'someone@else.example'",
        "CREATE TABLE brainy.extra (id int)",
        "CREATE TABLE public.extra (id int)",
        "ALTER TABLE brainy.person DISABLE ROW LEVEL SECURITY",
    ],
)
async def test_the_service_role_cannot(engine: AsyncEngine, statement: str) -> None:
    with pytest.raises(ProgrammingError):
        async with engine.begin() as connection:
            await connection.execute(text(statement))
