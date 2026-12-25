"""The MCP server and its tools.

For now it holds one tool with its panel, to check the whole road from an assistant to the
database and back.
"""

from datetime import UTC, datetime
from typing import Annotated

from mcp.server.apps import Apps, client_supports_apps
from mcp.server.auth.provider import TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import AnyHttpUrl, BaseModel, Field

from brainy import __version__
from brainy.config import Settings
from brainy.identity import current_principal
from brainy.mcp.panels import load_panel

INSTRUCTIONS = (
    "brainy is the person's own memory for their projects. This version only checks the "
    "connection: use `connection_status` when the person asks whether brainy is connected."
)

STATUS_PANEL = "ui://brainy/connection-status.html"

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class ConnectionStatus(BaseModel):
    version: str = Field(description="Version of brainy")
    person: str = Field(description="The person who signed in")
    client: str | None = Field(description="The app that is calling, as it declares itself")
    protocol: str | None = Field(description="Version of the MCP protocol in use")
    panels: bool = Field(description="Whether the app declares that it shows panels")
    checked_at: datetime


StatusResult = Annotated[CallToolResult, ConnectionStatus]


def build_server(settings: Settings, verifier: TokenVerifier) -> MCPServer:
    if settings.login_issuer is None:
        raise ValueError("the service does not run without a login")
    apps = Apps()
    apps.add_html_resource(
        STATUS_PANEL,
        load_panel("connection_status"),
        name="connection_status_panel",
        title="brainy connection",
        prefers_border=False,
    )

    @apps.tool(
        resource_uri=STATUS_PANEL,
        name="connection_status",
        title="Connection status",
        annotations=READ_ONLY,
    )
    async def connection_status(ctx: Context) -> StatusResult:
        """Check that brainy is connected: returns its version, the person it recognises and the
        app that is calling. Changes nothing."""
        return _status(ctx)

    @apps.tool(
        resource_uri=STATUS_PANEL,
        visibility=["app"],
        name="refresh_connection_status",
        title="Refresh the connection status",
        annotations=READ_ONLY,
    )
    async def refresh_connection_status(ctx: Context) -> StatusResult:
        """For the panel's button only: the same check as `connection_status`."""
        return _status(ctx)

    # The service configures logging, not the library.
    return MCPServer(
        name="brainy",
        title="brainy",
        version=__version__,
        instructions=INSTRUCTIONS,
        extensions=[apps],
        token_verifier=verifier,
        auth=AuthSettings(
            issuer_url=AnyHttpUrl(settings.login_issuer),
            resource_server_url=AnyHttpUrl(settings.mcp_url),
            validate_token_resource=True,
            # brainy needs to know only who the person is; what they may see is its own matter.
            scopes_supported=["openid"],
        ),
        log_level=None,
    )


def _status(ctx: Context) -> CallToolResult:
    status = ConnectionStatus(
        version=__version__,
        person=current_principal().name,
        client=_client_name(ctx),
        protocol=ctx.protocol_version,
        panels=client_supports_apps(ctx),
        checked_at=datetime.now(UTC),
    )
    # Apps that show no panels get the same facts as text.
    summary = (
        f"Connected to brainy {status.version} as {status.person}. "
        f"App: {status.client or 'not declared'}. Protocol: {status.protocol or 'not declared'}."
    )
    return CallToolResult(
        content=[TextContent(type="text", text=summary)],
        structured_content=status.model_dump(mode="json"),
    )


def _client_name(ctx: Context) -> str | None:
    """The app's own name for itself, or its `User-Agent`. Informative only: a client can write
    anything here, so nothing is decided on it."""
    params = ctx.session.client_params
    if params is not None:
        info = params.client_info
        return f"{info.title or info.name} {info.version}".strip()
    return (ctx.headers or {}).get("user-agent")
