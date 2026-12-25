"""Who gets in, and above all who does not."""

import json
import time
from collections.abc import Callable
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm
from sqlalchemy.ext.asyncio import AsyncEngine

from brainy import people
from brainy.config import Settings
from brainy.identity import (
    LoginKeys,
    LoginUnavailable,
    LoginVerifier,
    Principal,
    current_principal,
)
from tests.conftest import SignIn
from tests.fake_login import ISSUER, FakeLogin


@pytest.fixture
def keys(login: FakeLogin) -> LoginKeys:
    return LoginKeys(ISSUER, transport=login.transport)


@pytest.fixture
def verifier(engine: AsyncEngine, keys: LoginKeys) -> LoginVerifier:
    return LoginVerifier(Settings(login_issuer=ISSUER), keys, engine)


async def _person(verifier: LoginVerifier, token: str) -> Principal | None:
    found = await verifier.verify_token(token)
    return None if found is None else found.principal


async def test_an_access_token_leads_to_its_person_and_to_nobody_else(
    verifier: LoginVerifier, sign_in: SignIn
) -> None:
    ada, bruno = await sign_in("Ada"), await sign_in("Bruno")

    first, second = await _person(verifier, ada), await _person(verifier, bruno)

    assert first is not None and first.name == "Ada"
    assert second is not None and second.name == "Bruno"
    assert first.person_id != second.person_id


def _unsigned(login: FakeLogin) -> str:
    claims = jwt.decode(login.token(), options={"verify_signature": False})
    return jwt.encode(claims, "", algorithm="none", headers={"kid": "first", "typ": "at+jwt"})


def _signed_with_the_public_key(login: FakeLogin) -> str:
    """The public key is known to everybody: used as a shared secret, it must open nothing."""
    public = OKPAlgorithm.to_jwk(login.keys["first"].public_key())
    claims = jwt.decode(login.token(), options={"verify_signature": False})
    secret = json.loads(public)["x"]
    return jwt.encode(claims, secret, algorithm="HS256", headers={"kid": "first", "typ": "at+jwt"})


REFUSED: dict[str, Callable[[FakeLogin], str]] = {
    "empty": lambda _: "",
    "not a token": lambda _: "wrong",
    "too long": lambda login: login.token(extra="x" * 9000),
    "altered": lambda login: login.token()[:-4] + "AAAA",
    "signed by someone else": lambda login: login.token(signer=Ed25519PrivateKey.generate()),
    "unknown key": lambda login: login.token(key_id="second", signer=login.keys["first"]),
    "not signed": _unsigned,
    "signed with the public key": _signed_with_the_public_key,
    "for another service": lambda login: login.token(aud="https://other.example/mcp"),
    "for the assistant": lambda login: login.token(aud="https://assistant.example/client.json"),
    "for nobody": lambda login: login.token(aud=None),
    "from another login": lambda login: login.token(iss="https://evil.example/auth/v1/"),
    "expired": lambda login: login.token(exp=int(time.time()) - 60),
    "without an expiry": lambda login: login.token(exp=None),
    "not valid yet": lambda login: login.token(nbf=int(time.time()) + 600),
    "without a person": lambda login: login.token(sub=None),
    "of an empty person": lambda login: login.token(sub=""),
    "of a stranger": lambda login: login.token(sub="id-of-Nobody"),
    "to renew an access": lambda login: login.token(typ="JWT"),
    "without a type": lambda login: login.token(typ=None),
}


@pytest.mark.parametrize("make", REFUSED.values(), ids=REFUSED.keys())
async def test_any_other_token_leads_to_nobody(
    verifier: LoginVerifier, sign_in: SignIn, login: FakeLogin, make: Callable[[FakeLogin], str]
) -> None:
    assert await _person(verifier, await sign_in("Ada")) is not None

    assert await verifier.verify_token(make(login)) is None


async def test_a_disabled_person_is_refused_before_their_token_expires(
    verifier: LoginVerifier, sign_in: SignIn, engine: AsyncEngine
) -> None:
    token = await sign_in("Ada")
    before = await _person(verifier, token)
    async with engine.begin() as connection:
        await people.set_enabled(connection, "ada@example.com", False)
    during = await _person(verifier, token)
    async with engine.begin() as connection:
        await people.set_enabled(connection, "ada@example.com", True)
    after = await _person(verifier, token)

    assert (before is None, during is None, after is None) == (False, True, False)


async def test_the_keys_are_read_once_and_again_when_the_login_changes_them(
    keys: LoginKeys, login: FakeLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keys, "RETRY_AFTER", 0)
    assert await keys.find("first") is not None
    assert await keys.find("first") is not None
    assert len(login.requests) == 2  # the description of the login, then its keys

    login.keys["second"] = Ed25519PrivateKey.generate()
    assert await keys.find("second") is not None

    del login.keys["first"]
    monkeypatch.setattr(keys, "REFRESH_AFTER", 0)
    assert await keys.find("first") is None


async def test_invented_keys_do_not_flood_the_login(keys: LoginKeys, login: FakeLogin) -> None:
    await keys.find("first")
    for number in range(50):
        assert await keys.find(f"invented-{number}") is None

    assert len(login.requests) == 2


async def test_while_the_login_is_down_known_keys_still_work(
    keys: LoginKeys, login: FakeLogin, monkeypatch: pytest.MonkeyPatch
) -> None:
    await keys.find("first")
    login.working = False
    monkeypatch.setattr(keys, "REFRESH_AFTER", 0)
    monkeypatch.setattr(keys, "RETRY_AFTER", 0)

    assert await keys.find("first") is not None


async def test_without_keys_it_is_a_failure_and_not_a_refusal(
    keys: LoginKeys, login: FakeLogin
) -> None:
    """A refusal would make the assistant throw away an access that is still good."""
    login.working = False
    for _ in range(2):
        with pytest.raises(LoginUnavailable):
            await keys.find("first")


async def test_a_login_with_another_name_is_not_believed(keys: LoginKeys, login: FakeLogin) -> None:
    login.issuer = "https://evil.example/"
    with pytest.raises(LoginUnavailable):
        await keys.find("first")


async def test_inside_the_network_the_keys_come_by_the_short_way(login: FakeLogin) -> None:
    inside = LoginKeys(ISSUER, "http://login:8080/auth/v1/", login.transport)

    assert await inside.find("first") is not None
    assert all(address.startswith("http://login:8080/auth/v1/") for address in login.requests)


def test_code_that_needs_a_person_fails_without_one() -> None:
    with pytest.raises(LookupError):
        current_principal()


async def test_a_token_never_ends_up_in_the_log(
    verifier: LoginVerifier, sign_in: SignIn, login: FakeLogin, caplog: Any
) -> None:
    await sign_in("Ada")
    tokens = [login.token(), login.token(sub="id-of-Nobody"), login.token(aud="other")]
    for token in tokens:
        await verifier.verify_token(token)

    assert not any(token in caplog.text for token in tokens)
