"""Settings of the service. They come only from environment variables (`BRAINY_*`), so the
same image runs unchanged under Docker Compose, Kubernetes or a plain process."""

from functools import cached_property
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["debug", "info", "warning", "error"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="BRAINY_", extra="ignore")

    public_url: str = "http://localhost:8008"
    """The address people give their assistant, without `/mcp`. Its path, if any, is the path the
    service answers under: `https://example.com/brainy` serves `/brainy/mcp`."""

    database_url: SecretStr | None = None
    """PostgreSQL as the service role: it owns nothing and row-level rules apply to it."""

    migration_database_url: SecretStr | None = None
    """PostgreSQL as the owner of the tables. Only `brainy migrate` uses it."""

    login_issuer: str | None = None
    """Who signs the access tokens: the public address of the login program, exactly as it calls
    itself, like `https://example.com/auth/v1/`."""

    login_internal_url: str | None = None
    """The same login program, reached from inside the network. Only when it differs."""

    login_admin_key: SecretStr | None = None
    """Lets the administration commands create accounts in the bundled login program. The service
    must not have it."""

    listen_host: str = "127.0.0.1"
    listen_port: int = Field(default=8008, ge=1, le=65535)
    log_level: LogLevel = "info"

    @model_validator(mode="after")
    def _check_public_url(self) -> Self:
        parts = urlsplit(self.public_url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("BRAINY_PUBLIC_URL must be a full address, like https://example.com")
        if parts.query or parts.fragment or parts.username or parts.password:
            raise ValueError("BRAINY_PUBLIC_URL takes only scheme, host, port and path")
        if parts.path.rstrip("/").endswith("/mcp"):
            raise ValueError("BRAINY_PUBLIC_URL goes without /mcp: the service adds it")
        return self

    @field_validator("login_issuer", "login_internal_url", "login_admin_key", mode="before")
    @classmethod
    def _empty_is_unset(cls, value: object) -> object:
        return value or None

    @field_validator("login_issuer")
    @classmethod
    def _check_login_issuer(cls, value: str | None) -> str | None:
        if value is not None:
            parts = urlsplit(value)
            local = parts.hostname in ("localhost", "127.0.0.1", "::1")
            if not parts.hostname or parts.scheme not in (
                ("https", "http") if local else ("https",)
            ):
                raise ValueError("BRAINY_LOGIN_ISSUER must be a full https:// address")
        return value

    @cached_property
    def base_path(self) -> str:
        """The path the service answers under: empty, or like `/brainy`."""
        return urlsplit(self.public_url).path.rstrip("/")

    @cached_property
    def mcp_path(self) -> str:
        return f"{self.base_path}/mcp"

    @cached_property
    def mcp_url(self) -> str:
        """The address to give an assistant."""
        parts = urlsplit(self.public_url)
        return f"{parts.scheme}://{parts.netloc}{self.mcp_path}"

    @cached_property
    def allowed_hosts(self) -> list[str]:
        """The `Host` headers the MCP endpoint accepts: its public address and this machine."""
        netloc = urlsplit(self.public_url).netloc
        local = ["localhost", "127.0.0.1", "[::1]"]
        return [netloc, *local, *(f"{name}:*" for name in local)]

    @cached_property
    def allowed_origins(self) -> list[str]:
        parts = urlsplit(self.public_url)
        return [
            f"{parts.scheme}://{parts.netloc}",
            "http://localhost:*",
            "http://127.0.0.1:*",
        ]
