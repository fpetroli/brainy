"""Signs a person in as an assistant and a browser would do together, and prints the access token.

It starts from the address of brainy alone, and finds the rest by itself: if a step of the road
from "add a connector" to "connected" breaks, it breaks here. Only the standard library, so that
it runs wherever Python is.

    python3 sign_in.py https://localhost/mcp ada@example.com PASSWORD
"""

import argparse
import base64
import hashlib
import html
import http.client
import http.cookies
import json
import re
import secrets
import ssl
import sys
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import SplitResult, parse_qs, urlencode, urlsplit

RETURN_TO = "http://127.0.0.1:43117/callback"


@dataclass
class Answer:
    status: int
    headers: http.client.HTTPMessage
    text: str

    def json(self) -> dict[str, Any]:
        return json.loads(self.text)


@dataclass
class Browser:
    """Requests over HTTP(S). `ports` says where an address really answers: the tests do not use
    the standard ports, the addresses that brainy gives do."""

    ports: dict[int, int]
    tls: ssl.SSLContext
    cookies: dict[str, str] = field(default_factory=dict[str, str])

    def request(self, method: str, url: str, body: str | None = None, **headers: str) -> Answer:
        parts = urlsplit(url)
        host, asked = parts.hostname or "", parts.port or (443 if parts.scheme == "https" else 80)
        port = self.ports.get(asked, asked)
        if parts.scheme == "https":
            connection = http.client.HTTPSConnection(host, port, timeout=30, context=self.tls)
        else:
            connection = http.client.HTTPConnection(host, port, timeout=30)
        sent = {name.replace("_", "-"): value for name, value in headers.items()}
        sent |= {"Host": parts.netloc, "User-Agent": "brainy-stack-test"}
        if self.cookies:
            sent["Cookie"] = "; ".join(f"{name}={value}" for name, value in self.cookies.items())
        try:
            connection.request(method, f"{parts.path}?{parts.query}", body, sent)
            answer = connection.getresponse()
            text = answer.read().decode()
        finally:
            connection.close()
        for line in answer.headers.get_all("set-cookie") or []:
            for name, cookie in http.cookies.SimpleCookie(line).items():
                self.cookies[name] = cookie.value
        return Answer(answer.status, answer.headers, text)


def expect(condition: bool, what: str, answer: Answer | None = None) -> None:
    if not condition:
        detail = f" ({answer.status} {answer.text[:300]})" if answer else ""
        sys.exit(f"sign in: {what}{detail}")


def discover(browser: Browser, address: str) -> dict[str, Any]:
    """From the address of brainy to its login, by the pointers of the MCP specification."""
    refused = browser.request("POST", address, "{}", Content_Type="application/json")
    challenge = refused.headers.get("www-authenticate", "")
    pointer = re.search(r'resource_metadata="([^"]+)"', challenge)
    expect(refused.status == 401 and pointer is not None, "brainy does not ask to sign in", refused)
    assert pointer is not None
    page = browser.request("GET", pointer[1])
    expect(page.status == 200, "brainy does not say where to sign in", page)
    expect(page.json()["resource"] == address, "brainy gives another address as its own", page)
    issuer = str(page.json()["authorization_servers"][0])
    parts = urlsplit(issuer)
    where = f"/.well-known/oauth-authorization-server{parts.path.rstrip('/')}"
    login = browser.request("GET", _origin(parts) + where)
    expect(login.status == 200, "the login does not describe itself", login)
    found = login.json()
    expect(found["issuer"] == issuer, "the login calls itself something else", login)
    expect("S256" in found["code_challenge_methods_supported"], "the login has no PKCE", login)
    expect(found["client_id_metadata_document_supported"], "no client documents", login)
    return found


def _origin(parts: SplitResult) -> str:
    return f"{parts.scheme}://{parts.netloc}"


def register(browser: Browser, login: dict[str, Any]) -> str:
    client = {
        "client_name": "Stack test",
        "redirect_uris": [RETURN_TO],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "none",
    }
    answer = browser.request(
        "POST", login["registration_endpoint"], json.dumps(client), Content_Type="application/json"
    )
    expect(answer.status == 201, "the assistant cannot register", answer)
    return answer.json()["client_id"]


def prove_work(challenge: str) -> str:
    """The login makes every attempt cost some computing, against who tries many passwords."""
    version, difficulty = challenge[0], int(challenge[2:4])
    expect(version == "2", f"unknown proof of work: {challenge[:4]}")
    zeros, solved = difficulty - 2, challenge
    for turn in range(4):
        counter = 0
        while int.from_bytes(hashlib.sha256(f"{solved}{counter}".encode()).digest()) >> (
            256 - zeros
        ):
            counter += 1
        solved += f"{counter}" if turn == 3 else f"{counter}:"
    return solved


def template(page: str, name: str) -> str:
    found = re.search(rf'<template id="{name}">(.*?)</template>', page, re.DOTALL)
    expect(found is not None, f"the login page has no {name}")
    assert found is not None
    return html.unescape(found[1]).strip()


def sign_in(browser: Browser, address: str, email: str, password: str, **extra: str) -> str:
    login = discover(browser, address)
    client_id = register(browser, login)
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    asked = {
        "client_id": client_id,
        "redirect_uri": RETURN_TO,
        "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
        "code_challenge_method": "S256",
        "state": "a-state",
        "resource": address,
    }
    query = urlencode(asked | {"response_type": "code", "scope": "openid"})
    page = browser.request("GET", f"{login['authorization_endpoint']}?{query}")
    expect(page.status == 200, "the login page does not open", page)
    consent = json.loads(template(page.text, "tpl_consent_content"))

    base = str(login["issuer"]).rstrip("/")
    origin = _origin(urlsplit(base))
    csrf = template(page.text, "tpl_csrf_token")

    def submit(form: dict[str, Any]) -> Answer:
        work = prove_work(browser.request("POST", f"{base}/pow", Origin=origin).text)
        form = (
            asked | {"email": email, "password": password, "scopes": ["openid"], "pow": work} | form
        )
        return browser.request(
            "POST", login["authorization_endpoint"], json.dumps(form),
            Content_Type="application/json", Origin=origin, X_CSRF_Token=csrf, **extra,
        )  # fmt: skip

    without_consent = submit({})
    expect("InvalidCredentials" not in without_consent.text, "wrong password", without_consent)
    expect(
        "location" not in without_consent.headers and "consent_required" in without_consent.text,
        "the login gives an access without asking the person",
        without_consent,
    )
    done = submit(
        {"consent": {"content_hash": consent["content_hash"], "accepted_scopes": ["openid"]}}
    )
    expect("location" in done.headers, "the login refuses the person", done)
    back = parse_qs(urlsplit(done.headers["location"]).query)
    expect(done.headers["location"].startswith(RETURN_TO), "it returns somewhere else", done)
    expect(back.get("iss") == [login["issuer"]], "it does not say who answers", done)

    exchange = {
        "grant_type": "authorization_code",
        "code": back["code"][0],
        "redirect_uri": RETURN_TO,
        "client_id": client_id,
        "code_verifier": verifier,
        "resource": address,
    }
    tokens = browser.request(
        "POST", login["token_endpoint"], urlencode(exchange),
        Content_Type="application/x-www-form-urlencoded",
    )  # fmt: skip
    expect(tokens.status == 200, "the assistant gets no access", tokens)
    expect("refresh_token" in tokens.json(), "the access cannot be renewed", tokens)
    return tokens.json()["access_token"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("address")
    parser.add_argument("email")
    parser.add_argument("password")
    parser.add_argument("--cacert", help="certificate authority to trust")
    parser.add_argument("--port", action="append", default=[], metavar="STANDARD=REAL")
    arguments = parser.parse_args()
    ports = {int(a): int(b) for a, b in (pair.split("=") for pair in arguments.port)}
    browser = Browser(ports, ssl.create_default_context(cafile=arguments.cacert))
    print(sign_in(browser, arguments.address, arguments.email, arguments.password))


if __name__ == "__main__":
    main()
