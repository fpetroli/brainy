"""The service over HTTP, as an assistant calls it."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Any, Literal

import httpx2
import pytest
from mcp import Client
from mcp.client.extension import advertise
from mcp.client.streamable_http import streamable_http_client
from mcp.server.apps import APP_MIME_TYPE, EXTENSION_ID
from mcp.types import Implementation, TextContent, TextResourceContents
from sqlalchemy.ext.asyncio import AsyncEngine

from brainy import __version__, people
from brainy.mcp.server import STATUS_PANEL
from tests.conftest import Serve, SignIn
from tests.fake_login import ISSUER, FakeLogin

LIST_TOOLS: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": "2025-11-25",
}


async def _post(url: str, token: str | None = None, **headers: str) -> httpx2.Response:
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    async with httpx2.AsyncClient() as http:
        return await http.post(url, json=LIST_TOOLS, headers=HEADERS | headers)


@asynccontextmanager
async def _client(
    url: str, token: str, *, mode: Literal["auto", "legacy"] = "auto", panels: bool = False
) -> AsyncGenerator[Client]:
    settings: dict[str, Any] = {"mimeTypes": [APP_MIME_TYPE]}
    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http,
        Client(
            streamable_http_client(url, http_client=http),
            mode=mode,
            client_info=Implementation(name="test-app", version="1.0"),
            extensions=[advertise(EXTENSION_ID, settings)] if panels else [],
        ) as client,
    ):
        yield client


async def test_without_a_valid_token_nothing_answers(serve: Serve, sign_in: SignIn) -> None:
    token = await sign_in("Ada")
    async with serve() as address:
        without = await _post(f"{address}/mcp")
        refused = [
            await _post(f"{address}/mcp", "wrong"),
            await _post(f"{address}/mcp", token[:-4]),
            await _post(f"{address}/mcp", "brainy_" + "x" * 43),
        ]
        ignored = [
            await _post(f"{address}/mcp", Authorization=f"Basic {token}"),
            await _post(f"{address}/mcp?access_token={token}"),
        ]
        accepted = await _post(f"{address}/mcp", token)

    assert {response.status_code for response in [without, *refused, *ignored]} == {401}
    assert accepted.status_code == 200
    # Whoever has no access yet is told where to sign in; whoever has a bad one, also that it is.
    where = 'resource_metadata="http://localhost:8008/.well-known/oauth-protected-resource/mcp"'
    assert without.headers["www-authenticate"] == f'Bearer {where}, scope="openid"'
    for response in refused:
        assert 'error="invalid_token"' in response.headers["www-authenticate"]
        assert where in response.headers["www-authenticate"]


@pytest.mark.parametrize(
    ("public_url", "page", "resource"),
    [
        (
            "https://example.com",
            "/.well-known/oauth-protected-resource/mcp",
            "https://example.com/mcp",
        ),
        (
            "https://example.com/brainy",
            "/.well-known/oauth-protected-resource/brainy/mcp",
            "https://example.com/brainy/mcp",
        ),
    ],
)
async def test_anyone_can_read_where_to_sign_in(
    serve: Serve, public_url: str, page: str, resource: str
) -> None:
    async with serve(public_url=public_url) as address, httpx2.AsyncClient() as http:
        answer = await http.get(f"{address}{page}")

    assert answer.status_code == 200
    # Assistants compare these addresses letter by letter.
    assert answer.json()["resource"] == resource
    assert answer.json()["authorization_servers"] == [ISSUER]
    assert answer.json()["scopes_supported"] == ["openid"]


async def test_a_person_disabled_while_the_service_runs_is_refused(
    serve: Serve, sign_in: SignIn, engine: AsyncEngine
) -> None:
    token = await sign_in("Ada")
    async with serve() as address:
        before = await _post(f"{address}/mcp", token)
        async with engine.begin() as connection:
            await people.set_enabled(connection, "ada@example.com", False)
        after = await _post(f"{address}/mcp", token)

    assert (before.status_code, after.status_code) == (200, 401)


async def test_a_login_that_is_down_is_not_a_refusal(
    serve: Serve, sign_in: SignIn, login: FakeLogin
) -> None:
    token = await sign_in("Ada")
    login.working = False
    async with serve() as address:
        answer = await _post(f"{address}/mcp", token)

    assert answer.status_code == 503


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_the_status_names_the_person_and_the_app(
    serve: Serve, sign_in: SignIn, mode: Literal["auto", "legacy"]
) -> None:
    """With the current protocol, and with the one of apps not updated yet."""
    token = await sign_in("Ada")
    async with serve() as address, _client(f"{address}/mcp", token, mode=mode) as client:
        result = await client.call_tool("connection_status", {})

    status = result.structured_content
    assert status is not None
    assert (status["person"], status["version"]) == ("Ada", __version__)
    [text] = result.content
    assert isinstance(text, TextContent)
    assert text.text.startswith(f"Connected to brainy {__version__} as Ada.")
    if mode == "auto":
        assert status["client"] == "test-app 1.0"


async def test_two_people_at_the_same_time_each_see_themselves(
    serve: Serve, sign_in: SignIn
) -> None:
    ada, bruno = await sign_in("Ada"), await sign_in("Bruno")
    async with (
        serve() as address,
        _client(f"{address}/mcp", ada) as first,
        _client(f"{address}/mcp", bruno) as second,
    ):
        for client, name in [(first, "Ada"), (second, "Bruno"), (first, "Ada")]:
            result = await client.call_tool("connection_status", {})
            assert result.structured_content is not None
            assert result.structured_content["person"] == name


async def test_the_status_has_a_panel_and_a_tool_only_for_it(serve: Serve, sign_in: SignIn) -> None:
    token = await sign_in("Ada")
    async with serve() as address, _client(f"{address}/mcp", token, panels=True) as client:
        tools = {tool.name: tool for tool in (await client.list_tools()).tools}
        page = await client.read_resource(STATUS_PANEL)
        result = await client.call_tool("refresh_connection_status", {})

    assert set(tools) == {"connection_status", "refresh_connection_status"}
    ui = {name: (tool.meta or {})["ui"] for name, tool in tools.items()}
    assert ui["connection_status"] == {"resourceUri": STATUS_PANEL}
    assert ui["refresh_connection_status"] == {"resourceUri": STATUS_PANEL, "visibility": ["app"]}
    [content] = page.contents
    assert isinstance(content, TextResourceContents)
    assert content.mime_type == APP_MIME_TYPE
    assert result.structured_content is not None
    assert result.structured_content["panels"] is True


async def test_the_service_answers_only_under_its_path(serve: Serve, sign_in: SignIn) -> None:
    token = await sign_in("Ada", "https://example.com/brainy/mcp")
    async with serve(public_url="https://example.com/brainy") as address:
        inside = await _post(f"{address}/brainy/mcp", token, Host="example.com")
        outside = await _post(f"{address}/mcp", token, Host="example.com")

    assert (inside.status_code, outside.status_code) == (200, 404)


async def test_requests_for_another_site_are_refused(serve: Serve, sign_in: SignIn) -> None:
    token = await sign_in("Ada", "https://example.com/mcp")
    async with serve(public_url="https://example.com") as address:
        ours = await _post(f"{address}/mcp", token, Host="example.com")
        other_host = await _post(f"{address}/mcp", token, Host="evil.example")
        other_origin = await _post(
            f"{address}/mcp", token, Host="example.com", Origin="https://evil.example"
        )

    assert ours.status_code == 200
    assert other_host.status_code == 421
    assert other_origin.status_code == 403


async def test_the_health_checks_need_no_token(serve: Serve) -> None:
    async with serve(public_url="https://example.com/brainy") as address, httpx2.AsyncClient() as h:
        alive = await h.get(f"{address}/healthz")
        ready = await h.get(f"{address}/readyz")

    assert (alive.status_code, ready.status_code) == (200, 200)
