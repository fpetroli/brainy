# Development

You need [uv](https://docs.astral.sh/uv/), which installs the right Python and the libraries,
and Docker for the test database.

```
docker compose -f compose.test.yaml up -d --wait   # a PostgreSQL in memory, on port 54329
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run pyright
```

`tests/stack/run.sh` installs brainy from nothing in each supported way (bundled HTTPS, behind a
proxy, own computer, own PostgreSQL), adds a person and signs in as an assistant does, from the
address of brainy alone. It works on a copy, on its own ports. If Docker needs `sudo`, run it with
`DOCKER="sudo docker"`; if `python3` is older than 3.11, add `PYTHON=.venv/bin/python`.

## Layout

| Path | What it holds |
|---|---|
| `src/brainy/app.py` | The web application: the MCP endpoint and the health checks |
| `src/brainy/identity.py` | From an access token to a person: the only place that decides who is calling |
| `src/brainy/people.py` | People: adding, disabling, temporary passwords |
| `src/brainy/login.py` | The accounts in the bundled login, for the administration commands |
| `src/brainy/mcp/` | The tools, and the panels assistants can show |
| `src/brainy/database/` | Tables, connections and migrations |
| `src/brainy/cli.py` | The `brainy` command |
| `deploy/` | Caddy, the login, the preparation of PostgreSQL, examples |

## Rules worth knowing

- **Settings** come only from environment variables, and the service keeps nothing between
  requests: this is what lets it run on Compose, on Kubernetes or in several copies.
- **The login is a separate program**, and brainy uses only the standard parts of OAuth: it checks
  signed tokens, and never sees a password. What is special about Rauthy stays in `login.py` and
  `deploy/login`.
- **The service has no key of the login.** Only the administration commands can change accounts:
  they run apart, and nobody reaches them from the network.
- **The service role owns nothing** in the database. A new table needs its grants in the
  migration that creates it.
- **Migrations** are written by hand in `src/brainy/database/migrations/versions`. A test compares
  the result with `tables.py`.
- **A panel** is one page that loads nothing from other sites. It shows text from the service as
  text, never as HTML, and every tool that has a panel also answers with text.
- **No assistant is special.** What every MCP client has, tools that answer with text, must be
  enough to use brainy. Panels and other extensions add to it, never replace it. A client that
  does not know panels also lists the tools meant only for them: never rely on their being hidden.
