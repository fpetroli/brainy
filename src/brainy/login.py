"""The accounts in the login program that brainy brings along (Rauthy). Only the administration
commands use this: the service that answers assistants does not have the key it needs."""

from typing import Any
from urllib.parse import quote

import httpx2
from pydantic import SecretStr


class LoginError(Exception):
    """The login program refused a request, or does not answer."""


# Long, and nothing else: rules about digits and symbols, or changing it every few months, make
# people choose worse passwords. An expired password would also need an e-mail to be renewed.
PASSWORD_RULES: dict[str, int | None] = {
    "length_min": 14,
    "length_max": 128,
    "include_lower_case": None,
    "include_upper_case": None,
    "include_digits": None,
    "include_special": None,
    "valid_days": None,
    "not_recently_used": None,
}


class LoginAccounts:
    def __init__(
        self, url: str, key: SecretStr, transport: httpx2.AsyncBaseTransport | None = None
    ) -> None:
        self._url = url.rstrip("/")
        self._key = key
        self._transport = transport

    async def create(self, email: str, password: str) -> str:
        """Creates the account and returns its identifier. An account left by an interrupted
        attempt is taken over; one that has privileges in the login is not."""
        await self._call("PUT", "/password_policy", PASSWORD_RULES)
        account = await self._call(
            "GET", f"/users/email/{quote(email, safe='')}", missing_is_none=True
        )
        if account is None:
            account = await self._call(
                "POST", "/users", {"email": email, "language": "en", "roles": []}
            )
            assert account is not None  # noqa: S101
        elif _roles(account):
            raise LoginError(f"{email} is an administrator of the login: use another address")
        await self._change(account, password=password, enabled=True)
        return account["id"]

    async def set_password(self, login_id: str, password: str) -> None:
        """Also signs the person out everywhere: whoever had the old password is out too."""
        await self._change(await self._account(login_id), password=password)
        await self._sign_out(login_id)

    async def set_enabled(self, login_id: str, enabled: bool) -> None:
        """Without it the login lets nobody in, and no access can be renewed."""
        await self._change(await self._account(login_id), enabled=enabled)
        if not enabled:
            await self._sign_out(login_id)

    async def _sign_out(self, login_id: str) -> None:
        await self._call("DELETE", f"/sessions/{quote(login_id, safe='')}")

    async def _account(self, login_id: str) -> dict[str, Any]:
        account = await self._call(
            "GET", f"/users/{quote(login_id, safe='')}", missing_is_none=True
        )
        if account is None:
            raise LoginError("the login has no account for this person any more")
        return account

    async def _change(self, account: dict[str, Any], **changes: Any) -> None:
        """The login replaces the whole account at every change: what stays is sent again."""
        kept = ("email", "language", "groups", "user_expires")
        body = {name: account[name] for name in kept if account.get(name) is not None}
        body |= {"roles": _roles(account), "enabled": account["enabled"], "email_verified": True}
        await self._call("PUT", f"/users/{quote(account['id'], safe='')}", body | changes)

    async def _call(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        missing_is_none: bool = False,
    ) -> dict[str, Any] | None:
        headers = {"Authorization": f"API-Key {self._key.get_secret_value()}"}
        try:
            async with httpx2.AsyncClient(timeout=15, transport=self._transport) as http:
                answer = await http.request(method, self._url + path, json=body, headers=headers)
        except httpx2.HTTPError as error:
            raise LoginError(f"the login does not answer: {error}") from error
        if missing_is_none and answer.status_code == 404:
            return None
        if answer.is_error:
            raise LoginError(f"the login refused: {answer.status_code} {_reason(answer)}")
        return answer.json() if answer.content else None


def _roles(account: dict[str, Any]) -> list[str]:
    return [role for role in account.get("roles", []) if role]


def _reason(answer: httpx2.Response) -> str:
    try:
        return str(answer.json()["message"])
    except ValueError, KeyError, TypeError:
        return answer.text[:200]
