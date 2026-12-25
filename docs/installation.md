# Installation

brainy runs in containers. Docker Compose starts them on one machine:

| Container | What it does | Optional |
|---|---|---|
| `brainy` | The service assistants talk to | no |
| `migrate` | Creates or updates the database, then exits | no |
| `database` | PostgreSQL 19 with pgvector | yes: use a server of your own |
| `login` | Where people sign in: accounts, passwords, and the accesses given to assistants. It is [Rauthy](https://github.com/sebadob/rauthy) | yes: use a login of your own |
| `caddy` | Receives HTTPS from the internet and looks after the certificate | yes: use a proxy of your own, or none |

All settings are in `.env`, which `setup.sh` writes. Every line is explained in
[`.env.example`](../.env.example). On Windows, run `setup.sh` from Git Bash or WSL.

## Choose your case

It depends on where your assistant connects from. claude.ai, the Claude desktop app, the phone
and ChatGPT connect **from the servers of who makes them**, so they need a brainy that answers from
the internet over HTTPS. Claude Code, OpenCode and Codex connect from the computer they run on.

| Where | Command | Address to give | Which assistants |
|---|---|---|---|
| A server | `./setup.sh https://brain.example.com` | `https://brain.example.com/mcp` | all |
| A server that already has a proxy | `./setup.sh https://example.com/brainy --own-proxy` | `https://example.com/brainy/mcp` | all |
| Your own computer | `./setup.sh` | `http://localhost:8008/mcp` | those that run on that computer |

Then start it, and check that every container runs:

```
docker compose up -d --wait
docker compose ps
```

### A server

- The domain must point to the server, and ports 80 and 443 must be open and free.
- Caddy requests the certificate at the first start and renews it.
- Without a domain there are two ways. The server's public IPv4 address, `./setup.sh https://203.0.113.7`,
  works with every assistant **except ChatGPT**, which does not call addresses made of numbers. Or a free
  name that leads to that address, such as `./setup.sh https://203-0-113-7.sslip.io`, which works with
  all: whoever runs that service could redirect the name, so prefer a domain of your own for
  anything you care about.
- Let's Encrypt gives plain IP addresses certificates that last about six days: Caddy renews them,
  but a server that stays off for a week needs a minute to get a new one.
- Choose the address with some care: if it changes later, everyone connects their assistants again.
  To change it, set `BRAINY_PUBLIC_URL` and `BRAINY_LOGIN_HOST` in `.env`, then run
  `docker compose down` and `docker compose up -d --wait`. People keep their accounts and passwords.

### A server that already has a proxy

Only one program can listen on port 443. With `--own-proxy` the bundled Caddy stays off, and
brainy listens on `127.0.0.1:8008` and the login on `127.0.0.1:8009`. For nginx, use
[`deploy/examples/nginx.conf`](../deploy/examples/nginx.conf). With another proxy:

- pass the requests on **without changing the path or the `Host` header**;
- to brainy go `/brainy/mcp` and `/.well-known/oauth-protected-resource/brainy/mcp`;
- to the login go `/auth/`, and the paths that start with `/.well-known/oauth-authorization-server`
  and `/.well-known/openid-configuration`;
- keep closed `/auth/v1/admin`, `/auth/v1/device` and `/auth/v1/oidc/device`, with what is under them:
  the administration of the login, and a way to sign in that strangers could abuse with a link;
- set the header `X-Real-IP` to the caller's address, **replacing** the one they may have sent. The
  login blocks whoever tries many passwords by that address.

The login always answers under `/auth`. If something else is already there, give it an address of
its own: `./setup.sh https://example.com/brainy --own-proxy --login=https://login.example.com`.

### Your own computer

brainy is reachable only from the computer itself, so nothing travels on a network. You still sign
in, on a page at `http://localhost:8009`.

## A PostgreSQL of your own

brainy needs PostgreSQL 19 with pgvector 1.0. It can be a managed service.

1. Prepare the server once, as an administrator:

   ```
   export BRAINY_DB_OWNER_PASSWORD=... BRAINY_DB_PASSWORD=... BRAINY_DB_LOGIN_PASSWORD=...
   psql "postgresql://admin@db.example.com/postgres" -v ON_ERROR_STOP=1 -f deploy/database/create-roles.sql
   ```

2. In `.env`, take `database` out of `COMPOSE_PROFILES`, and set `BRAINY_DATABASE_URL`,
   `BRAINY_MIGRATION_DATABASE_URL`, `BRAINY_LOGIN_DB_HOST` and `BRAINY_DB_LOGIN_PASSWORD`.

The service uses the role `brainy_app`, which owns nothing. Only `migrate` uses the owner. The login
has a role and a database of its own, `brainy_login`.

## A login of your own

If your organization already has a login program, brainy can trust that one. It must:

- speak OAuth 2.1 with PKCE, and describe itself under `/.well-known/` (OpenID Connect discovery);
- let assistants introduce themselves, with a client ID metadata document or by registering;
- give access tokens signed with a private key, of type `at+jwt`, meant for the address of brainy
  that ends in `/mcp` (the `resource` that assistants ask for).

In `.env`, take `login` out of `COMPOSE_PROFILES`, set `BRAINY_LOGIN_ISSUER` to the exact name it
gives itself and `BRAINY_LOGIN_INTERNAL_URL` and `BRAINY_LOGIN_ADMIN_KEY` to nothing. Accounts and
passwords are managed there: brainy only needs to know who the person is, by the subject (`sub`)
of their tokens.

```
docker compose run --rm admin person add ada@example.com --name Ada --login-id SUBJECT
```

## Kubernetes and other platforms

There are no ready-made files for Kubernetes yet, but nothing in brainy depends on Compose:

- the image has two commands: `serve`, and `migrate` to run before each new version;
- settings are only environment variables (`BRAINY_PUBLIC_URL`, `BRAINY_DATABASE_URL`,
  `BRAINY_LOGIN_ISSUER`, `BRAINY_LOG_LEVEL`; `BRAINY_MIGRATION_DATABASE_URL` for `migrate`);
- the service keeps nothing on disk or in memory between requests, so several copies can run;
- `/healthz` says that the process is alive, `/readyz` that it can work. Both on port 8008,
  without the path of the public address;
- the login is an image of its own, with [its guide for Kubernetes](https://sebadob.github.io/rauthy/):
  `compose.yaml` and `deploy/login/config.toml` hold the settings brainy needs;
- the administration commands are the same image, run once with `BRAINY_LOGIN_ADMIN_KEY`. Do not give
  that key to the service: it is the one part that everybody can call;
- your ingress takes the place of Caddy: [`Caddyfile`](../deploy/caddy/Caddyfile) says what to publish.

## People

Each person signs in with their e-mail address and a password. brainy sends no e-mail: the address
is only a name that nobody else has.

```
docker compose run --rm admin person add ada@example.com --name Ada
docker compose run --rm admin person list
docker compose run --rm admin person password ada@example.com
docker compose run --rm admin person disable ada@example.com
docker compose run --rm admin person enable ada@example.com
```

- `add` shows a temporary password, once. Give it to the person, and ask them to choose their own on
  the account page, `https://brain.example.com/auth/v1/account`: nothing forces them to.
- `password` gives a new one to who forgot it, and signs them out everywhere. "Forgot password?" on
  the sign-in page cannot help: it would send an e-mail.
- `disable` closes brainy to a person at once. What they wrote stays.

Passwords have at least 14 characters and do not expire. After several wrong ones the login answers
more and more slowly, then blocks the address they come from for a while.

## What to keep safe

- `.env` holds every password and key. Without `BRAINY_LOGIN_ENCRYPTION_KEY` a copy of the database
  is not enough to bring the login back: keep a copy of `.env` too, apart and protected.
- The two databases, `brainy` and `brainy_login`, go together: a person is in both.

## Updating

```
git pull
docker compose down
docker compose up -d --build --wait
```

`migrate` updates the database before the new version starts. Nobody has to sign in again.

## Problems

| What you see | What to look at |
|---|---|
| `brainy` or `migrate` does not start | `docker compose logs migrate brainy` |
| No certificate | `docker compose logs caddy`; ports 80 and 443 must be reachable from the internet |
| `port is already allocated` | Another program uses 80 or 443: use `--own-proxy`, or stop it |
| The sign-in page does not open | `docker compose logs login`; behind your own proxy, the paths listed above |
| Signed in, but the assistant is refused (401) | `person list`: the person may be disabled. Behind your own proxy, `BRAINY_PUBLIC_URL` must be the address the assistant uses, letter by letter |
| 429 on the sign-in page | Too many wrong passwords from that address: wait, from a minute up to a day |
| 421 `Invalid Host header` | The address used is not the one in `BRAINY_PUBLIC_URL`, or the proxy changes `Host` |
