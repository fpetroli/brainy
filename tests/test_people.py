import json
import re
from typing import Any

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy.ext.asyncio import AsyncEngine

from brainy import people
from brainy.identity import find_person
from brainy.login import LoginAccounts, LoginError


class FakeAccounts:
    """The part of Rauthy's interface that brainy uses."""

    def __init__(self) -> None:
        self.accounts: dict[str, dict[str, Any]] = {}
        self.passwords: dict[str, str] = {}
        self.signed_out: list[str] = []
        self.rules: dict[str, Any] = {}
        self.refuse_passwords = False
        self.client = LoginAccounts(
            "http://login:8080/auth/v1/",
            SecretStr("brainy$key"),
            httpx2.MockTransport(self._answer),
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        assert request.headers["authorization"] == "API-Key brainy$key"
        path = request.url.path.removeprefix("/auth/v1")
        body: dict[str, Any] = json.loads(request.content) if request.content else {}
        match request.method, path.split("/")[1:]:
            case "PUT", ["password_policy"]:
                self.rules = body
                return httpx2.Response(200, json=body)
            case "GET", ["users", "email", email]:
                found = [a for a in self.accounts.values() if a["email"] == email]
                return httpx2.Response(200, json=found[0]) if found else httpx2.Response(404)
            case "POST", ["users"]:
                login_id = f"account-{len(self.accounts)}"
                account = body | {"id": login_id, "enabled": True}
                self.accounts[login_id] = account
                return httpx2.Response(200, json=account)
            case "GET", ["users", login_id]:
                account = self.accounts.get(login_id)
                return httpx2.Response(200, json=account) if account else httpx2.Response(404)
            case "PUT", ["users", login_id]:
                if self.refuse_passwords:
                    return httpx2.Response(400, json={"message": "no"})
                if "password" in body:
                    self.passwords[login_id] = body.pop("password")
                self.accounts[login_id] = body | {"id": login_id}
                return httpx2.Response(200, json=self.accounts[login_id])
            case "DELETE", ["sessions", login_id]:
                self.signed_out.append(login_id)
                return httpx2.Response(200)
            case _:
                return httpx2.Response(405)


@pytest.fixture
def login() -> FakeAccounts:
    return FakeAccounts()


async def _add(engine: AsyncEngine, login: FakeAccounts, email: str, name: str = "") -> str:
    async with engine.begin() as connection:
        password = await people.add_person(connection, email, name, accounts=login.client)
    assert password is not None
    return password


async def test_a_new_person_has_an_account_and_a_temporary_password(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    password = await _add(engine, login, " Ada@Example.com ", "Ada")

    assert re.fullmatch(r"([a-z2-9]{5}-){4}[a-z2-9]{5}", password)
    assert login.passwords == {"account-0": password}
    assert login.accounts["account-0"]["email"] == "ada@example.com"
    found = await find_person(engine, "account-0")
    assert found is not None and found.name == "Ada"
    # Passwords that expire would lock people out: renewing them needs an e-mail.
    assert login.rules["valid_days"] is None


async def test_without_a_name_brainy_uses_the_start_of_the_address(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    await _add(engine, login, "ada.l@example.com")

    found = await find_person(engine, "account-0")
    assert found is not None and found.name == "ada.l"


async def test_a_person_is_added_only_once(engine: AsyncEngine, login: FakeAccounts) -> None:
    password = await _add(engine, login, "ada@example.com")
    with pytest.raises(people.PeopleError, match=r"ada@example\.com is already in brainy"):
        await _add(engine, login, "ADA@example.com")

    assert login.passwords == {"account-0": password}


async def test_if_the_login_refuses_the_person_is_not_added_and_can_be_tried_again(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    login.refuse_passwords = True
    with pytest.raises(LoginError, match="the login refused: 400 no"):
        await _add(engine, login, "ada@example.com")
    async with engine.connect() as connection:
        assert await people.list_people(connection) == []

    login.refuse_passwords = False
    password = await _add(engine, login, "ada@example.com")
    assert login.passwords == {"account-0": password}


async def test_an_administrator_of_the_login_is_not_taken_over(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    login.accounts["root"] = {
        "id": "root",
        "email": "admin@localhost",
        "roles": ["rauthy_admin"],
        "enabled": True,
    }
    with pytest.raises(LoginError, match="administrator of the login"):
        await _add(engine, login, "admin@localhost")

    assert login.passwords == {}


async def test_a_new_password_replaces_the_old_one_and_signs_the_person_out(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    first = await _add(engine, login, "ada@example.com")
    async with engine.begin() as connection:
        second = await people.new_password(connection, "Ada@example.com", login.client)

    assert first != second
    assert login.passwords == {"account-0": second}
    assert login.signed_out == ["account-0"]


async def test_disabling_closes_the_login_too_and_enabling_reopens_both(
    engine: AsyncEngine, login: FakeAccounts
) -> None:
    await _add(engine, login, "ada@example.com")
    for enabled in (False, True):
        async with engine.begin() as connection:
            login_id = await people.set_enabled(connection, "ada@example.com", enabled)
        await login.client.set_enabled(login_id, enabled)

        assert login.accounts["account-0"]["enabled"] is enabled
        assert (await find_person(engine, "account-0") is not None) is enabled
    assert login.signed_out == ["account-0"]


async def test_with_a_login_of_your_own_you_say_who_the_person_is(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        assert await people.add_person(connection, "ada@example.com", login_id="ada-0") is None
        with pytest.raises(people.PeopleError, match="does not manage this login"):
            await people.add_person(connection, "bruno@example.com")

    assert await find_person(engine, "ada-0") is not None


@pytest.mark.parametrize("email", ["", "ada", "@example.com", "ada@", "a@b@c", "ada @example.com"])
async def test_a_wrong_address_is_refused(engine: AsyncEngine, email: str) -> None:
    async with engine.begin() as connection:
        with pytest.raises(people.PeopleError, match="is not an e-mail address"):
            await people.add_person(connection, email, login_id="x")


async def test_nobody_is_changed_by_mistake(engine: AsyncEngine, login: FakeAccounts) -> None:
    async with engine.begin() as connection:
        with pytest.raises(people.PeopleError, match=r"ada@example\.com is not in brainy"):
            await people.set_enabled(connection, "ada@example.com", False)
        with pytest.raises(people.PeopleError, match=r"ada@example\.com is not in brainy"):
            await people.new_password(connection, "ada@example.com", login.client)


async def test_a_login_that_does_not_answer_is_said_without_its_key(engine: AsyncEngine) -> None:
    def down(_: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused")

    accounts = LoginAccounts(
        "http://login:8080", SecretStr("brainy$key"), httpx2.MockTransport(down)
    )
    async with engine.begin() as connection:
        with pytest.raises(LoginError, match="does not answer") as error:
            await people.add_person(connection, "ada@example.com", accounts=accounts)
    assert "brainy$key" not in str(error.value)
