#!/bin/sh
# Starts Caddy for the address in BRAINY_PUBLIC_URL, choosing the right kind of certificate.
set -eu

fail() {
	echo "caddy: $1" >&2
	exit 1
}

url="${BRAINY_PUBLIC_URL:-}"
case "$url" in
	https://*) SITE_HOST="${url#https://}" ;;
	*) fail "BRAINY_PUBLIC_URL must start with https:// when the bundled Caddy is on (it is '$url')" ;;
esac
SITE_HOST="${SITE_HOST%/}"

case "$SITE_HOST" in
	"") fail "BRAINY_PUBLIC_URL has no host" ;;
	*/*) fail "the bundled Caddy serves a whole address, not a path like '$url'" ;;
	*:*) fail "the bundled Caddy serves the standard port: take the port out of '$url'" ;;
	localhost | *.localhost | *.local | *.internal) SITE_CERTIFICATE=internal ;;
	*[!0-9.]*) SITE_CERTIFICATE=domain ;;
	*) SITE_CERTIFICATE=ip ;;
esac

export SITE_HOST SITE_CERTIFICATE
exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile
