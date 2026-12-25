"""The web application: the MCP endpoint behind the login, and two health checks."""

import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from brainy.config import Settings
from brainy.database.migrate import current_version, expected_version
from brainy.identity import LoginKeys, LoginVerifier, SayLoginIsDown
from brainy.mcp.server import build_server

logger = logging.getLogger(__name__)


def create_app(settings: Settings, engine: AsyncEngine, keys: LoginKeys) -> Starlette:
    """The service keeps nothing in memory between requests: any number of copies can run side
    by side on the same database."""
    server = build_server(settings, LoginVerifier(settings, keys, engine))
    mcp_app = server.streamable_http_app(
        streamable_http_path=settings.mcp_path,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=settings.allowed_hosts, allowed_origins=settings.allowed_origins
        ),
    )
    mcp_app.add_middleware(SayLoginIsDown)
    version = expected_version()

    async def healthz(_: Request) -> JSONResponse:
        """The process is alive. It does not look at the database: restarting would not fix it."""
        return JSONResponse({"status": "ok"})

    async def readyz(_: Request) -> JSONResponse:
        """The service can work: the database answers and has the version this code expects."""
        try:
            async with engine.connect() as connection:
                found = await current_version(connection)
        except SQLAlchemyError, OSError:
            logger.exception("the database does not answer")
            return JSONResponse({"status": "database unavailable"}, status_code=503)
        if found != version:
            logger.error("database at version %s, this code expects %s", found, version)
            return JSONResponse({"status": "database not migrated"}, status_code=503)
        return JSONResponse({"status": "ok"})

    @asynccontextmanager
    async def lifespan(_: Starlette) -> AsyncGenerator[None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            logger.info("the address for assistants is %s", settings.mcp_url)
            yield
        await engine.dispose()

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            Route("/readyz", readyz),
            # The MCP endpoint, closed without a valid access token, and the public page that
            # tells assistants where to sign in.
            Mount("", mcp_app),
        ],
        lifespan=lifespan,
    )
