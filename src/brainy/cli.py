"""The `brainy` command: run the service, update the database, manage people."""

import argparse
import asyncio
import logging
import sys
from collections.abc import Awaitable, Callable, Sequence
from datetime import datetime
from functools import partial

import uvicorn
from pydantic import SecretStr, ValidationError
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncConnection

from brainy import __version__, people
from brainy.app import create_app
from brainy.config import Settings
from brainy.database.engine import create_engine
from brainy.database.migrate import upgrade
from brainy.identity import LoginKeys
from brainy.login import LoginAccounts, LoginError


def main(argv: Sequence[str] | None = None) -> int:
    arguments = _parser().parse_args(argv)
    try:
        settings = Settings()
        logging.basicConfig(
            level=settings.log_level.upper(),
            format="%(asctime)s %(levelname)s %(name)s %(message)s",
        )
        arguments.run(settings, arguments)
    except (people.PeopleError, LoginError, MissingSetting) as error:
        print(f"brainy: {error}", file=sys.stderr)
        return 1
    except ValidationError as error:
        for problem in error.errors():
            print(f"brainy: {problem['msg'].removeprefix('Value error, ')}", file=sys.stderr)
        return 1
    except OperationalError as error:
        print(f"brainy: the database does not answer: {error.orig}", file=sys.stderr)
        return 1
    return 0


class MissingSetting(Exception):
    def __init__(self, name: str) -> None:
        super().__init__(f"{name} is not set")


def _required(value: SecretStr | None, name: str) -> SecretStr:
    if value is None or not value.get_secret_value():
        raise MissingSetting(name)
    return value


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brainy", description="A shared memory for AI assistants."
    )
    parser.add_argument("--version", action="version", version=f"brainy {__version__}")
    commands = parser.add_subparsers(required=True, metavar="COMMAND")

    serve = commands.add_parser("serve", help="run the service")
    serve.set_defaults(run=_serve)

    migrate = commands.add_parser("migrate", help="create or update the database")
    migrate.set_defaults(run=_migrate)

    person = commands.add_parser("person", help="manage people")
    actions = person.add_subparsers(required=True, metavar="ACTION")
    add = actions.add_parser("add", help="add a person and show their temporary password once")
    add.add_argument("email", help="what the person signs in with")
    add.add_argument("--name", help="how brainy calls them; the start of the address if left out")
    add.add_argument(
        "--login-id", help="who the person is in a login program that brainy does not manage"
    )
    add.set_defaults(run=_person_add)
    listing = actions.add_parser("list", help="list the people")
    listing.set_defaults(run=_person_list)
    password = actions.add_parser("password", help="give a new temporary password")
    password.add_argument("email")
    password.set_defaults(run=_person_password)
    for name, enabled, what in [
        ("disable", False, "close brainy to a person, at once; what they wrote stays"),
        ("enable", True, "open brainy again to a person"),
    ]:
        action = actions.add_parser(name, help=what)
        action.add_argument("email")
        action.set_defaults(run=_person_set_enabled, enabled=enabled)
    return parser


def _serve(settings: Settings, _: argparse.Namespace) -> None:
    engine = create_engine(_required(settings.database_url, "BRAINY_DATABASE_URL"))
    if settings.login_issuer is None:
        raise MissingSetting("BRAINY_LOGIN_ISSUER")
    keys = LoginKeys(settings.login_issuer, settings.login_internal_url)
    uvicorn.run(
        create_app(settings, engine, keys),
        host=settings.listen_host,
        port=settings.listen_port,
        log_config=None,
        server_header=False,
    )


def _migrate(settings: Settings, _: argparse.Namespace) -> None:
    upgrade(_required(settings.migration_database_url, "BRAINY_MIGRATION_DATABASE_URL"))
    print("The database is up to date.")


def _person_add(settings: Settings, arguments: argparse.Namespace) -> None:
    accounts = None if arguments.login_id else _accounts(settings)
    password = _in_transaction(
        settings,
        lambda connection: people.add_person(
            connection,
            arguments.email,
            arguments.name,
            accounts=accounts,
            login_id=arguments.login_id,
        ),
    )
    print(f"Added {arguments.email}.", file=sys.stderr)
    if password is not None:
        _show_password(settings, arguments.email, password)


def _person_password(settings: Settings, arguments: argparse.Namespace) -> None:
    accounts = _accounts(settings)
    password = _in_transaction(
        settings, lambda connection: people.new_password(connection, arguments.email, accounts)
    )
    _show_password(settings, arguments.email, password)


def _show_password(settings: Settings, email: str, password: str) -> None:
    say = partial(print, file=sys.stderr)
    say(f"Give this temporary password to {email}: it is not shown again.")
    say(f"  1. In the assistant, add a connector with the address {settings.mcp_url}")
    say("  2. On the page that opens, sign in with the e-mail address and the password.")
    say(f"  3. Then choose a password of your own at {settings.login_issuer}account")
    # The password goes alone to standard output, so that it can be piped.
    print(password)


def _person_list(settings: Settings, _: argparse.Namespace) -> None:
    found = _in_transaction(settings, people.list_people)
    if not found:
        print("There is nobody yet.")
    for info in found:
        state = f"disabled {_day(info.disabled_at)}" if info.disabled_at else "active"
        print(f"{info.email}  {info.name}  added {_day(info.created_at)}  {state}")


def _person_set_enabled(settings: Settings, arguments: argparse.Namespace) -> None:
    login_id = _in_transaction(
        settings,
        lambda connection: people.set_enabled(connection, arguments.email, arguments.enabled),
    )
    print(f"brainy is {'open' if arguments.enabled else 'closed'} for {arguments.email}.")
    if settings.login_admin_key is not None:
        asyncio.run(_accounts(settings).set_enabled(login_id, arguments.enabled))


def _accounts(settings: Settings) -> LoginAccounts:
    if settings.login_admin_key is None:
        raise MissingSetting("BRAINY_LOGIN_ADMIN_KEY")
    url = settings.login_internal_url or settings.login_issuer
    if url is None:
        raise MissingSetting("BRAINY_LOGIN_ISSUER")
    return LoginAccounts(url, settings.login_admin_key)


def _day(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M %Z")


def _in_transaction[T](settings: Settings, action: Callable[[AsyncConnection], Awaitable[T]]) -> T:
    url = _required(settings.database_url, "BRAINY_DATABASE_URL")

    async def run() -> T:
        engine = create_engine(url)
        try:
            async with engine.begin() as connection:
                return await action(connection)
        finally:
            await engine.dispose()

    return asyncio.run(run())
