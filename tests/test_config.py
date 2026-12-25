import pytest
from pydantic import ValidationError

from brainy.config import Settings


@pytest.mark.parametrize(
    ("public_url", "mcp_path", "mcp_url"),
    [
        ("http://localhost:8008", "/mcp", "http://localhost:8008/mcp"),
        ("https://brain.example.com/", "/mcp", "https://brain.example.com/mcp"),
        ("https://example.com/brainy", "/brainy/mcp", "https://example.com/brainy/mcp"),
        ("https://203.0.113.7", "/mcp", "https://203.0.113.7/mcp"),
    ],
)
def test_the_public_address_decides_the_path(public_url: str, mcp_path: str, mcp_url: str) -> None:
    settings = Settings(public_url=public_url)

    assert settings.mcp_path == mcp_path
    assert settings.mcp_url == mcp_url


@pytest.mark.parametrize(
    "public_url",
    [
        "brain.example.com",
        "ftp://example.com",
        "https://example.com/mcp",
        "https://example.com/?token=x",
        "https://user:secret@example.com",
    ],
)
def test_a_wrong_public_address_is_refused(public_url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(public_url=public_url)


@pytest.mark.parametrize("issuer", ["login.example.com", "http://login.example.com/", "https://"])
def test_a_login_reached_in_the_open_is_refused(issuer: str) -> None:
    with pytest.raises(ValidationError):
        Settings(login_issuer=issuer)


def test_settings_left_empty_count_as_missing() -> None:
    settings = Settings.model_validate({"login_issuer": "", "login_admin_key": ""})

    assert (settings.login_issuer, settings.login_admin_key) == (None, None)


def test_settings_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRAINY_PUBLIC_URL", "https://example.com")
    monkeypatch.setenv("BRAINY_DATABASE_URL", "postgresql://app:secret@db/brainy")

    monkeypatch.setenv("BRAINY_LOGIN_ISSUER", "http://localhost:8009/auth/v1/")

    settings = Settings()

    assert settings.public_url == "https://example.com"
    assert settings.login_issuer == "http://localhost:8009/auth/v1/"
    assert "secret" not in repr(settings)
