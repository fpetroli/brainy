#!/bin/sh
# Installs brainy from nothing in each of the supported ways, and checks that it answers.
#
#     tests/stack/run.sh                     all the ways
#     tests/stack/run.sh standard own_proxy  only these
#     DOCKER="sudo docker" tests/stack/run.sh
#
# It needs Docker with Compose, curl and Python 3.11 or later (PYTHON=python3.12 to choose one).
# It works on a copy, under its own names and ports: a brainy already installed on this machine
# is not touched.
set -eu

DOCKER="${DOCKER:-docker}"
PYTHON="${PYTHON:-python3}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="$(mktemp -d)"
export COMPOSE_PROJECT_NAME=brainy-stack-test
APP_PORT=18008 LOGIN_PORT=18009 HTTP_PORT=18080 HTTPS_PORT=18443 PROXY_PORT=18081

CALL='{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"connection_status","arguments":{}}}'

compose() {
	# `sudo` drops the environment: the project name goes on the command line.
	(cd "$WORK/brainy" && $DOCKER compose -p "$COMPOSE_PROJECT_NAME" "$@")
}

clean() {
	$DOCKER rm -f brainy-stack-proxy brainy-stack-postgres >/dev/null 2>&1 || true
	if [ -f "$WORK/brainy/.env" ]; then
		compose --profile '*' down -v --remove-orphans >/dev/null 2>&1 || true
	fi
	rm -rf "$WORK/brainy"
}
trap 'clean; rm -rf "$WORK"' EXIT

fail() {
	echo "FAILED: $1" >&2
	compose --profile '*' logs --tail 40 >&2 || true
	exit 1
}

# A fresh copy of the repository, set up as a person would.
install() {
	clean
	mkdir "$WORK/brainy"
	tar -C "$ROOT" --exclude=./.git --exclude=./.venv --exclude=./.env -cf - . | tar -C "$WORK/brainy" -xf -
	"$WORK/brainy/setup.sh" "$@" >/dev/null
	cat >>"$WORK/brainy/.env" <<-SETTINGS
		BRAINY_PORT=$APP_PORT
		BRAINY_LOGIN_PORT=$LOGIN_PORT
		BRAINY_HTTP_PORT=$HTTP_PORT
		BRAINY_HTTPS_PORT=$HTTPS_PORT
	SETTINGS
}

start() {
	compose up -d --build --wait >"$WORK/up.log" 2>&1 || { cat "$WORK/up.log" >&2; fail "it does not start"; }
}

admin() {
	compose run --rm -T admin "$@" 2>"$WORK/admin.log" || { cat "$WORK/admin.log" >&2; fail "admin $*"; }
}

add_person() {
	PASSWORD="$(admin person add ada@example.com --name Ada)"
}

# sign_in ADDRESS [options of sign_in.py]: as an assistant does, from the address of brainy alone.
sign_in() {
	address="$1"
	shift
	TOKEN="$("$PYTHON" "$ROOT/tests/stack/sign_in.py" "$@" -- "$address" ada@example.com "$PASSWORD")" ||
		fail "nobody can sign in at $address"
}

# request URL [curl options]: the body goes to $WORK/body, the status is printed.
request() {
	address="$1"
	shift
	curl -sS -o "$WORK/body" -w '%{http_code}' --max-time 20 -X POST "$address" \
		-H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
		-H 'MCP-Protocol-Version: 2025-11-25' -d "$CALL" "$@"
}

expect_status() {
	[ "$2" = "$3" ] || fail "$1: expected $2, got $3 ($(cat "$WORK/body"))"
}

# check URL [curl options]: closed without the token, open with it.
check() {
	address="$1"
	shift
	expect_status "without a token" 401 "$(request "$address" "$@")"
	expect_status "with the token" 200 "$(request "$address" -H "Authorization: Bearer $TOKEN" "$@")"
	grep -q '"person":"Ada"' "$WORK/body" || fail "the answer does not name the person: $(cat "$WORK/body")"
}

# A person who is disabled is out at once, and back in when they are enabled again.
check_disabling() {
	address="$1"
	shift
	admin person disable ada@example.com >/dev/null
	expect_status "a disabled person" 401 "$(request "$address" -H "Authorization: Bearer $TOKEN" "$@")"
	admin person enable ada@example.com >/dev/null
	expect_status "enabled again" 200 "$(request "$address" -H "Authorization: Bearer $TOKEN" "$@")"
}

get_status() {
	curl -sS -o "$WORK/body" -w '%{http_code}' --max-time 20 "$@"
}

# A server of its own: the bundled Caddy gives HTTPS (here with its own certificate authority).
standard() {
	install https://localhost
	start
	add_person
	compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt >"$WORK/root.crt"
	sign_in https://localhost/mcp --cacert "$WORK/root.crt" --port "443=$HTTPS_PORT"
	outside="https://localhost:$HTTPS_PORT"
	check "$outside/mcp" --cacert "$WORK/root.crt"
	expect_status "health check from outside" 404 "$(get_status --cacert "$WORK/root.crt" "$outside/readyz")"
	check_closed "$outside" --cacert "$WORK/root.crt"
	check_caller_address "$outside" --cacert "$WORK/root.crt"
	if "$PYTHON" "$ROOT/tests/stack/sign_in.py" --cacert "$WORK/root.crt" --port "443=$HTTPS_PORT" \
		-- https://localhost/mcp ada@example.com not-the-password >/dev/null 2>"$WORK/body"; then
		fail "anyone can sign in"
	fi
	grep -q "wrong password" "$WORK/body" || fail "a wrong password is refused for another reason: $(cat "$WORK/body")"
	check_disabling "$outside/mcp" --cacert "$WORK/root.crt"
	# The data outlives the containers: the access given before still works.
	compose down >/dev/null 2>&1
	start
	check "$outside/mcp" --cacert "$WORK/root.crt"
}

# What must not be reached from outside, also when the address is written in odd ways.
check_closed() {
	address="$1"
	shift
	for path in admin admin/ admin/users ADMIN %61dmin ./admin oidc/../admin //admin \
		device 'device?code=abcdefgh' oidc/device oidc/device/ oidc/%64evice oidc//device; do
		status="$(get_status --path-as-is "$address/auth/v1/$path" "$@")"
		[ "$status" = 404 ] || [ "$status" = 400 ] || fail "from outside, /auth/v1/$path answers $status"
	done
	status="$(get_status -X POST --path-as-is "$address/auth/v1/oidc/device" -d client_id=x "$@")"
	[ "$status" = 404 ] || fail "from outside, a device code can be asked for ($status)"
}

# The login blocks who tries many passwords by their address: it must not be theirs to choose.
check_caller_address() {
	address="$1"
	shift
	get_status "$address/auth/v1/whoami" -H 'X-Real-IP: 198.51.100.66' -H 'X-Forwarded-For: 198.51.100.66' "$@" >/dev/null
	if grep -q '198\.51\.100\.66' "$WORK/body"; then
		fail "the login believes the address that a caller invents: $(cat "$WORK/body")"
	fi
}

# A server that already has a proxy: brainy answers under a path of that address.
own_proxy() {
	install https://localhost/brainy --own-proxy
	start
	add_person
	openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=localhost -addext subjectAltName=DNS:localhost \
		-keyout "$WORK/brainy/proxy.key" -out "$WORK/brainy/proxy.crt" 2>/dev/null
	chmod a+r "$WORK/brainy/proxy.key"
	{
		echo "server { listen 127.0.0.1:$PROXY_PORT ssl; location / { return 404; }"
		echo "ssl_certificate /etc/nginx/conf.d/proxy.crt; ssl_certificate_key /etc/nginx/conf.d/proxy.key;"
		sed -e "s/127.0.0.1:8008/127.0.0.1:$APP_PORT/" -e "s/127.0.0.1:8009/127.0.0.1:$LOGIN_PORT/" \
			"$ROOT/deploy/examples/nginx.conf"
		echo "}"
	} >"$WORK/brainy/proxy.conf"
	$DOCKER run -d --name brainy-stack-proxy --network host \
		-v "$WORK/brainy/proxy.conf:/etc/nginx/conf.d/default.conf:ro,z" \
		-v "$WORK/brainy/proxy.crt:/etc/nginx/conf.d/proxy.crt:ro,z" \
		-v "$WORK/brainy/proxy.key:/etc/nginx/conf.d/proxy.key:ro,z" nginx:alpine >/dev/null
	sleep 2
	sign_in https://localhost/brainy/mcp --cacert "$WORK/brainy/proxy.crt" --port "443=$PROXY_PORT"
	outside="https://localhost:$PROXY_PORT"
	check "$outside/brainy/mcp" --cacert "$WORK/brainy/proxy.crt"
	check_caller_address "$outside" --cacert "$WORK/brainy/proxy.crt"
	expect_status "outside the path" 404 "$(request "$outside/mcp" --cacert "$WORK/brainy/proxy.crt")"
	check_closed "$outside" --cacert "$WORK/brainy/proxy.crt"
}

# Your own computer: no HTTPS, reachable only from the computer itself.
own_computer() {
	install
	use_test_ports
	start
	add_person
	sign_in "http://localhost:$APP_PORT/mcp"
	check "http://localhost:$APP_PORT/mcp"
	compose port brainy 8008 | grep -q '^127\.0\.0\.1:' || fail "the port is open to the network"
	compose port login 8080 | grep -q '^127\.0\.0\.1:' || fail "the login is open to the network"
}

# On your own computer the ports are part of the addresses.
use_test_ports() {
	sed -i.bak -e "s/localhost:8008/localhost:$APP_PORT/" -e "s/localhost:8009/localhost:$LOGIN_PORT/" \
		"$WORK/brainy/.env"
}

# A PostgreSQL of your own instead of the bundled one, prepared as the guide says.
own_postgres() {
	install
	use_test_ports
	sed -i.bak "s/^COMPOSE_PROFILES=.*/COMPOSE_PROFILES=login/; s/^BRAINY_DB_LOGIN_PASSWORD=.*/BRAINY_DB_LOGIN_PASSWORD=login/" \
		"$WORK/brainy/.env"
	cat >>"$WORK/brainy/.env" <<-SETTINGS
		BRAINY_DATABASE_URL=postgresql://brainy_app:app@own-postgres/brainy
		BRAINY_MIGRATION_DATABASE_URL=postgresql://brainy_owner:owner@own-postgres/brainy
		BRAINY_LOGIN_DB_HOST=own-postgres
	SETTINGS
	compose create --build >"$WORK/up.log" 2>&1 || { cat "$WORK/up.log" >&2; fail "it is not created"; }
	$DOCKER run -d --name brainy-stack-postgres --network "${COMPOSE_PROJECT_NAME}_default" \
		--network-alias own-postgres -e POSTGRES_PASSWORD=admin pgvector/pgvector:1.0.0-pg19-trixie >/dev/null
	until $DOCKER exec brainy-stack-postgres pg_isready -q -h 127.0.0.1 -U postgres; do sleep 1; done
	$DOCKER exec -i -e BRAINY_DB_OWNER_PASSWORD=owner -e BRAINY_DB_PASSWORD=app -e BRAINY_DB_LOGIN_PASSWORD=login \
		brainy-stack-postgres psql -q -U postgres -v ON_ERROR_STOP=1 -f - <"$ROOT/deploy/database/create-roles.sql"
	start
	add_person
	sign_in "http://localhost:$APP_PORT/mcp"
	check "http://localhost:$APP_PORT/mcp"
	[ -z "$(compose ps -q database 2>/dev/null)" ] || fail "the bundled database started anyway"
}

[ $# -gt 0 ] || set -- standard own_proxy own_computer own_postgres
for way in "$@"; do
	printf '%s: ' "$way"
	"$way"
	echo ok
done
