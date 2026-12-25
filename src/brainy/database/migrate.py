"""Creating and updating the database: the migrations travel inside the package."""

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from brainy.database.engine import database_url
from brainy.database.tables import SCHEMA


def _config() -> Config:
    config = Config()
    config.set_main_option("script_location", "brainy.database:migrations")
    config.set_main_option("path_separator", "os")
    return config


def upgrade(owner_url: SecretStr) -> None:
    """Bring the database to the version this code expects. Safe to run again, and by several
    copies at once: they take turns."""
    config = _config()
    config.attributes["url"] = database_url(owner_url)
    command.upgrade(config, "head")


def expected_version() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    if head is None:
        raise RuntimeError("the package contains no migrations")
    return head


async def current_version(connection: AsyncConnection) -> str | None:
    exists = await connection.scalar(
        text("SELECT to_regclass(:table)"), {"table": f"{SCHEMA}.alembic_version"}
    )
    if exists is None:
        return None
    return await connection.scalar(text(f"SELECT version_num FROM {SCHEMA}.alembic_version"))  # noqa: S608
