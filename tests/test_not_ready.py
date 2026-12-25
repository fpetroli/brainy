"""The service without a working database: alive, but not ready."""

import httpx2
import pytest
from pydantic import SecretStr

from brainy.app import create_app
from brainy.config import Settings
from brainy.database.engine import create_engine
from brainy.identity import LoginKeys
from tests.fake_login import ISSUER


async def test_without_the_database_the_service_is_alive_but_not_ready(
    caplog: pytest.LogCaptureFixture,
) -> None:
    engine = create_engine(SecretStr("postgresql://brainy_app:secret@localhost:1/brainy"))
    app = create_app(Settings(login_issuer=ISSUER), engine, LoginKeys(ISSUER))
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://localhost"
    ) as http:
        alive = await http.get("/healthz")
        ready = await http.get("/readyz")

    assert alive.status_code == 200
    assert (ready.status_code, ready.json()) == (503, {"status": "database unavailable"})
    assert "secret" not in caplog.text
