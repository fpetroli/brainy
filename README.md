# brainy

A shared memory for AI assistants. brainy is a service you install yourself: your assistant reads
and writes your projects' knowledge through it. It speaks the open
[Model Context Protocol](https://modelcontextprotocol.io), so it is not tied to one assistant:
Claude, OpenCode, Codex and others connect to the same memory.

> **Status: under construction.** This version only proves the road from the assistant to the database:
> a person signs in, and one tool answers. There is no memory to use yet.

## What you need

A machine with [Docker](https://docs.docker.com/engine/install/) and Compose: a server, a
virtual machine, or your own computer (Linux, macOS or Windows, Intel or ARM). Nothing else:
Python, PostgreSQL, the login and the web server come inside the containers.

People who only *use* a brainy that is already installed need nothing on their computer.

## Install

```
git clone https://github.com/fpetroli/brainy.git
cd brainy
./setup.sh https://brain.example.com
docker compose up -d --wait
```

`setup.sh` writes the settings in `.env`, with random passwords. Without an address it sets
brainy up for your own computer, where only programs on that computer can reach it. The other ways, such as
behind a proxy you already have, are in the [installation guide](docs/installation.md).

Then add yourself. The command shows a temporary password, once:

```
docker compose run --rm admin person add ada@example.com --name Ada
```

Last, [connect your assistant](docs/connect.md): give it the address
`https://brain.example.com/mcp`, and sign in on the page that opens.

## Documentation

- [Installation](docs/installation.md): the ways to install, people, updates, problems
- [Connecting an assistant](docs/connect.md): each app, step by step
- [Development](docs/development.md): how the code is laid out, and how to run the tests
