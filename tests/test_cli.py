import pytest

from brainy.cli import main
from tests.conftest import APP_URL


@pytest.fixture(autouse=True)
def database(clean_database: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("BRAINY_DATABASE_URL", APP_URL.get_secret_value())


def test_a_person_is_added_listed_disabled_and_enabled(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["person", "list"]) == 0
    assert capsys.readouterr().out == "There is nobody yet.\n"

    added = ["person", "add", "Ada@example.com", "--name", "Ada", "--login-id", "ada-0"]
    assert main(added) == 0
    assert capsys.readouterr().out == ""  # no password to show: the login is someone else's

    for action, state in [("disable", "disabled 20"), ("enable", "active")]:
        assert main(["person", action, "ada@example.com"]) == 0
        capsys.readouterr()
        assert main(["person", "list"]) == 0
        listed = capsys.readouterr().out
        assert listed.startswith("ada@example.com  Ada  added 20")
        assert state in listed


def test_problems_are_said_in_one_line(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    assert main(["person", "disable", "nobody@example.com"]) == 1
    assert capsys.readouterr().err == "brainy: nobody@example.com is not in brainy\n"

    assert main(["person", "add", "ada@example.com"]) == 1
    assert capsys.readouterr().err == "brainy: BRAINY_LOGIN_ADMIN_KEY is not set\n"

    monkeypatch.setenv("BRAINY_LOGIN_ADMIN_KEY", "brainy$secret-key")
    monkeypatch.setenv("BRAINY_LOGIN_ISSUER", "http://localhost:1/auth/v1/")
    assert main(["person", "add", "ada@example.com"]) == 1
    said = capsys.readouterr().err
    assert said.startswith("brainy: the login does not answer")
    assert "secret-key" not in said

    monkeypatch.setenv("BRAINY_PUBLIC_URL", "example.com")
    assert main(["person", "list"]) == 1
    assert capsys.readouterr().err.startswith("brainy: BRAINY_PUBLIC_URL must be a full address")

    monkeypatch.delenv("BRAINY_PUBLIC_URL")
    monkeypatch.delenv("BRAINY_DATABASE_URL")
    assert main(["person", "list"]) == 1
    assert capsys.readouterr().err == "brainy: BRAINY_DATABASE_URL is not set\n"


def test_the_service_does_not_start_without_a_login(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["serve"]) == 1
    assert capsys.readouterr().err == "brainy: BRAINY_LOGIN_ISSUER is not set\n"
