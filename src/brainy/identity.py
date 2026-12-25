"""Who is calling. This module is the only place that turns a request into a person.

People sign in at the login program, which gives their assistant an access token: a signed
statement of who they are, for this service only, that expires soon. Here the signature is
checked and the token's subject is looked up among the people of brainy. No password ever
arrives here, and no token is stored.
"""

import logging
import time
from dataclasses import dataclass
from typing import Any, override
from uuid import UUID

import anyio
import httpx2
import jwt
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken, TokenVerifier
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from brainy.config import Settings
from brainy.database.tables import person

logger = logging.getLogger(__name__)

# Signatures made with a private key that only the login program has. The ones made with a
# shared secret are left out on purpose: whoever can check them could also forge them.
ALGORITHMS = ("EdDSA", "RS256", "RS384", "RS512", "ES256", "ES384", "PS256")
MAX_TOKEN_LENGTH = 8192


@dataclass(frozen=True, slots=True)
class Principal:
    """The person a request acts for."""

    person_id: UUID
    name: str


class PersonToken(AccessToken):
    """A checked access token, with the person it stands for."""

    principal: Principal


def current_principal() -> Principal:
    """The person of the request being served. Fails if nobody was identified: code that needs
    a person never runs without one."""
    token = get_access_token()
    if not isinstance(token, PersonToken):
        raise LookupError("no person was identified for this request")
    return token.principal


class LoginUnavailable(Exception):
    """The login program does not answer, or not as expected."""


class LoginKeys:
    """The public keys of the login program, fetched from it and kept for a while."""

    REFRESH_AFTER = 3600.0
    """Seconds after which the keys are read again, so that a withdrawn one stops working."""
    RETRY_AFTER = 10.0
    """At most one reading in this many seconds, whatever keys the requests name."""

    def __init__(
        self,
        issuer: str,
        internal_url: str | None = None,
        transport: httpx2.AsyncBaseTransport | None = None,
    ) -> None:
        self.issuer = issuer
        self.base_url = internal_url or issuer
        self._transport = transport
        self._keys: dict[str, jwt.PyJWK] = {}
        self._read_at = float("-inf")
        self._tried_at = float("-inf")
        self._lock = anyio.Lock()

    async def find(self, key_id: str) -> jwt.PyJWK | None:
        now = time.monotonic()
        if key_id not in self._keys or now - self._read_at > self.REFRESH_AFTER:
            await self._refresh(key_id, now)
        return self._keys.get(key_id)

    async def _refresh(self, key_id: str, now: float) -> None:
        async with self._lock:
            if self._read_at >= now or now - self._tried_at < self.RETRY_AFTER:
                # Another request has just read them, or tried to.
                if not self._keys:
                    raise LoginUnavailable("the keys of the login are not available yet")
                return
            self._tried_at = now
            try:
                self._keys = await self._read()
                self._read_at = time.monotonic()
            except (httpx2.HTTPError, ValueError, KeyError, jwt.PyJWTError) as error:
                logger.error("cannot read the keys of the login at %s: %s", self.base_url, error)
                if key_id not in self._keys:
                    raise LoginUnavailable("the login does not answer") from error

    async def _read(self) -> dict[str, jwt.PyJWK]:
        async with httpx2.AsyncClient(timeout=5, transport=self._transport) as http:
            found = await http.get(f"{self.base_url.rstrip('/')}/.well-known/openid-configuration")
            found.raise_for_status()
            description: dict[str, Any] = found.json()
            if description["issuer"] != self.issuer:
                raise ValueError(f"it calls itself {description['issuer']}, not {self.issuer}")
            # The login gives its public addresses: inside the same network there is a shorter way.
            address = str(description["jwks_uri"]).replace(self.issuer, self.base_url, 1)
            answer = await http.get(address)
            answer.raise_for_status()
        keys = jwt.PyJWKSet.from_dict(answer.json()).keys
        return {key.key_id: key for key in keys if key.key_id and key.algorithm_name in ALGORITHMS}


class LoginVerifier(TokenVerifier):
    """Accepts only access tokens signed by the login program, for this service, not expired, and
    of a person who is in brainy now."""

    def __init__(self, settings: Settings, keys: LoginKeys, engine: AsyncEngine) -> None:
        self.resource = settings.mcp_url
        self.keys = keys
        self.engine = engine

    @override
    async def verify_token(self, token: str) -> PersonToken | None:
        claims = await self._claims(token)
        if claims is None:
            return None
        principal = await find_person(self.engine, claims["sub"])
        if principal is None:
            logger.warning("the login recognises %s, but brainy does not", claims["sub"])
            return None
        return PersonToken(
            token=token,
            client_id=str(claims.get("client_id") or claims.get("azp") or ""),
            scopes=str(claims.get("scope", "")).split(),
            expires_at=int(claims["exp"]),
            resource=self.resource,
            subject=claims["sub"],
            claims={"iss": claims["iss"]},
            principal=principal,
        )

    async def _claims(self, token: str) -> dict[str, Any] | None:
        if len(token) > MAX_TOKEN_LENGTH:
            return None
        try:
            header = jwt.get_unverified_header(token)
            # The login signs other statements with the same keys, such as the ones to renew an
            # access: only an access token opens brainy (RFC 9068).
            kind = str(header.get("typ", "")).lower().removeprefix("application/")
            key_id = header.get("kid")
            if kind != "at+jwt" or not isinstance(key_id, str):
                return None
            key = await self.keys.find(key_id)
            if key is None:
                return None
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=[key.algorithm_name],
                audience=self.resource,
                issuer=self.keys.issuer,
                leeway=10,
                options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError:
            return None
        return claims if claims["sub"] else None


class SayLoginIsDown:
    """Answers 503 when the login cannot be asked for its keys. A 401 would make the assistant
    throw away an access that may still be good."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await self.app(scope, receive, send)
        except LoginUnavailable:
            answer = JSONResponse(
                {"error": "The login does not answer. Try again in a moment."},
                status_code=503,
                headers={"Retry-After": "15"},
            )
            await answer(scope, receive, send)


async def find_person(engine: AsyncEngine, login_id: str) -> Principal | None:
    """The person with this identity at the login, unless they were disabled. Asked at every
    request, so disabling someone has effect at once, even if their token has not expired."""
    async with engine.connect() as connection:
        row = (
            await connection.execute(
                select(person.c.id, person.c.name).where(
                    person.c.login_id == login_id, person.c.disabled_at.is_(None)
                )
            )
        ).one_or_none()
    return None if row is None else Principal(person_id=row.id, name=row.name)
