"""Shared fixtures. The tests run on a real PostgreSQL, prepared like the real one:

docker compose -f compose.test.yaml up -d --wait
"""

import asyncio
import os
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

import pytest
import uvicorn
from pydantic import SecretStr
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from brainy.app import create_app
from brainy.config import Settings
from brainy.database.engine import create_engine, database_url
from brainy.database.migrate import upgrade
from brainy.database.tables import SCHEMA, metadata
from brainy.identity import LoginKeys
from brainy.people import add_person
from tests.fake_login import ISSUER, FakeLogin

SERVER = os.environ.get("BRAINY_TEST_SERVER", "localhost:54329")
OWNER_URL = SecretStr(f"postgresql://brainy_owner:test@{SERVER}/brainy")
APP_URL = SecretStr(f"postgresql://brainy_app:test@{SERVER}/brainy")

type SignIn = Callable[..., Awaitable[str]]
type Serve = Callable[..., AbstractAsyncContextManager[str]]


@pytest.fixture(autouse=True)
def no_settings_from_outside(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in list(os.environ):
        if name.startswith("BRAINY_") and name != "BRAINY_TEST_SERVER":
            monkeypatch.delenv(name)


@pytest.fixture(scope="session")
def migrated_database() -> None:
    """The database created from nothing by the migrations, once per run."""
    owner = create_sync_engine(database_url(OWNER_URL))
    with owner.begin() as connection:
        connection.execute(text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
    owner.dispose()
    upgrade(OWNER_URL)


@pytest.fixture
def clean_database(migrated_database: None) -> None:
    owner = create_sync_engine(database_url(OWNER_URL))
    names = ", ".join(str(table) for table in metadata.sorted_tables)
    with owner.begin() as connection:
        connection.execute(text(f"TRUNCATE {names}"))
    owner.dispose()


@pytest.fixture
async def engine(clean_database: None) -> AsyncGenerator[AsyncEngine]:
    """The database as the service sees it."""
    engine = create_engine(APP_URL)
    yield engine
    await engine.dispose()


@pytest.fixture
def login() -> FakeLogin:
    return FakeLogin()


@pytest.fixture
def sign_in(engine: AsyncEngine, login: FakeLogin) -> SignIn:
    """Adds a person and gives the access token their assistant would have after they sign in."""

    async def add(name: str, resource: str = "http://localhost:8008/mcp") -> str:
        login_id = f"id-of-{name}"
        async with engine.begin() as connection:
            await add_person(connection, f"{name.lower()}@example.com", name, login_id=login_id)
        return login.token(sub=login_id, aud=resource)

    return add


@pytest.fixture
def serve(engine: AsyncEngine, login: FakeLogin) -> Serve:
    """Runs the real service on a free port and gives its address."""

    @asynccontextmanager
    async def run(**settings: str) -> AsyncGenerator[str]:
        app = create_app(
            Settings.model_validate({"login_issuer": ISSUER, **settings}),
            engine,
            LoginKeys(ISSUER, transport=login.transport),
        )
        server = uvicorn.Server(uvicorn.Config(app, port=0, log_config=None))
        task = asyncio.create_task(server.serve())
        while not server.started:
            if task.done():
                task.result()
            await asyncio.sleep(0.01)
        port = server.servers[0].sockets[0].getsockname()[1]
        try:
            yield f"http://127.0.0.1:{port}"
        finally:
            server.should_exit = True
            await task

    return run
