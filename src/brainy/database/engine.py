"""Connections to PostgreSQL."""

from pydantic import SecretStr
from sqlalchemy import URL, make_url
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def database_url(value: SecretStr) -> URL:
    """The address with the driver brainy uses, whatever PostgreSQL scheme it was given with."""
    url = make_url(value.get_secret_value())
    if url.get_backend_name() not in ("postgresql", "postgres"):
        raise ValueError("brainy runs on PostgreSQL only")
    return url.set(drivername="postgresql+psycopg")


def create_engine(value: SecretStr) -> AsyncEngine:
    return create_async_engine(
        database_url(value),
        pool_pre_ping=True,
        connect_args={"connect_timeout": 5, "application_name": "brainy"},
    )
