"""The people of brainy: what the administration commands do, and later the console.

A person is in two places: here, with what they may see, and in the login program, with their
password. The two are tied by the identifier the login gives to the account, never by the
e-mail address: it can change, and having the same one does not make two people the same.
"""

import secrets
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from brainy.database.tables import person
from brainy.login import LoginAccounts

# Without the characters that people mistake for one another when they copy by hand.
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


class PeopleError(Exception):
    """A request that cannot be done, with a message for whoever asked."""


@dataclass(frozen=True, slots=True)
class PersonInfo:
    """A person as an administrator sees them."""

    email: str
    name: str
    created_at: datetime
    disabled_at: datetime | None


def temporary_password() -> str:
    """Five groups of five characters, like `k7mzq-…`: about 120 random bits."""
    return "-".join("".join(secrets.choice(_ALPHABET) for _ in range(5)) for _ in range(5))


def _normal(email: str) -> str:
    email = email.strip().lower()
    local, _, domain = email.partition("@")
    if not local or not domain or "@" in domain or any(c.isspace() for c in email):
        raise PeopleError(f"{email!r} is not an e-mail address")
    return email


async def add_person(
    connection: AsyncConnection,
    email: str,
    name: str | None = None,
    *,
    accounts: LoginAccounts | None = None,
    login_id: str | None = None,
) -> str | None:
    """Adds a person with their account, and returns its temporary password: it is not stored,
    so it can be shown only now. With `login_id`, the account is already in a login program that
    brainy does not manage, and there is no password to return."""
    email = _normal(email)
    if accounts is None and not login_id:
        raise PeopleError("brainy does not manage this login: say who the person is in it")
    password = None
    try:
        # First here, so that a person who is already in brainy leaves the login untouched.
        await connection.execute(
            insert(person).values(email=email, name=(name or "").strip() or email.split("@")[0])
        )
        if not login_id:
            assert accounts is not None  # noqa: S101
            password = temporary_password()
            login_id = await accounts.create(email, password)
        await connection.execute(
            update(person).where(person.c.email == email).values(login_id=login_id)
        )
    except IntegrityError as error:
        raise PeopleError(f"{email} is already in brainy") from error
    return password


async def new_password(connection: AsyncConnection, email: str, accounts: LoginAccounts) -> str:
    """A new temporary password in place of the one the person has."""
    password = temporary_password()
    await accounts.set_password(await _login_id(connection, email), password)
    return password


async def set_enabled(connection: AsyncConnection, email: str, enabled: bool) -> str:
    """Closes or reopens brainy for a person, from their next request on; what they wrote stays.
    Returns who they are at the login, for the same change to be made there: after this one is
    saved, so that nothing that goes wrong there can leave brainy open."""
    login_id = await _login_id(connection, email)
    await connection.execute(
        update(person)
        .where(person.c.login_id == login_id)
        .values(disabled_at=None if enabled else func.coalesce(person.c.disabled_at, func.now()))
    )
    return login_id


async def list_people(connection: AsyncConnection) -> list[PersonInfo]:
    rows = await connection.execute(
        select(person.c.email, person.c.name, person.c.created_at, person.c.disabled_at).order_by(
            person.c.email
        )
    )
    return [PersonInfo(**row) for row in rows.mappings()]


async def _login_id(connection: AsyncConnection, email: str) -> str:
    email = _normal(email)
    login_id = await connection.scalar(select(person.c.login_id).where(person.c.email == email))
    if login_id is None:
        raise PeopleError(f"{email} is not in brainy")
    return login_id
