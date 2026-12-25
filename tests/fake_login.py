"""A login program that signs whatever a test asks: to check what the service accepts, and above
all what it refuses. The real one is tried by `tests/stack/run.sh`."""

import json
import time
from typing import Any

import httpx2
import jwt
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from jwt.algorithms import OKPAlgorithm

ISSUER = "https://login.example.com/auth/v1/"


class FakeLogin:
    def __init__(self) -> None:
        self.keys = {"first": Ed25519PrivateKey.generate()}
        self.issuer = ISSUER
        self.working = True
        self.requests: list[str] = []
        self.transport = httpx2.MockTransport(self._answer)

    def token(
        self,
        *,
        key_id: str = "first",
        typ: str | None = "at+jwt",
        signer: Any = None,
        **claims: Any,
    ) -> str:
        """An access token like Rauthy's. A claim set to None is left out."""
        now = int(time.time())
        payload = {
            "iss": ISSUER,
            "aud": "http://localhost:8008/mcp",
            "sub": "id-of-Ada",
            "iat": now,
            "nbf": now,
            "exp": now + 1800,
            "client_id": "https://assistant.example/client.json",
            "scope": "openid",
        } | claims
        return jwt.encode(
            {name: value for name, value in payload.items() if value is not None},
            signer or self.keys[key_id],
            algorithm="EdDSA",
            headers={"kid": key_id, "typ": typ},
        )

    def _answer(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(str(request.url))
        if not self.working:
            raise httpx2.ConnectError("no answer")
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx2.Response(
                200, json={"issuer": self.issuer, "jwks_uri": f"{ISSUER}oidc/certs"}
            )
        if request.url.path.endswith("/oidc/certs"):
            return httpx2.Response(200, json={"keys": [self._public(kid) for kid in self.keys]})
        return httpx2.Response(404)

    def _public(self, key_id: str) -> dict[str, Any]:
        public: dict[str, Any] = json.loads(OKPAlgorithm.to_jwk(self.keys[key_id].public_key()))
        return public | {"kid": key_id, "alg": "EdDSA", "use": "sig"}
