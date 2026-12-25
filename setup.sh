#!/bin/sh
# Writes the settings of brainy in .env, with random passwords. It never overwrites a .env.
#
#   ./setup.sh                                          your own computer, for programs on it
#   ./setup.sh https://brain.example.com                a server, with the bundled HTTPS
#   ./setup.sh https://example.com/brainy --own-proxy   a server that already has a proxy
#
# With a proxy of your own the login answers under /auth of the same address. If something else
# is already there, give it an address of its own: --login=https://login.example.com
set -eu

cd "$(dirname "$0")"

usage() {
	sed -n '2,10s/^# \{0,1\}//p' "$0"
	exit "$1"
}

fail() {
	for line in "$@"; do echo "setup: $line" >&2; done
	exit 2
}

url=""
login=""
own_proxy=no
for argument in "$@"; do
	case "$argument" in
		-h | --help) usage 0 ;;
		--own-proxy) own_proxy=yes ;;
		--login=https://?*) login="${argument#--login=}" login="${login%/}" ;;
		https://?*) url="${argument%/}" ;;
		*)
			echo "setup: '$argument' is not an https:// address" >&2
			usage 2 >&2
			;;
	esac
done

if [ -e .env ]; then
	echo "setup: .env is already there: change it by hand, or move it away first." >&2
	exit 1
fi

scheme=https
behind_proxy=true
cookies=host
if [ -z "$url" ]; then
	[ -z "$login" ] || fail "--login goes with the address of a server"
	url="http://localhost:8008"
	login_host="localhost:8009"
	profiles="database,login"
	# On your own computer there is no HTTPS, and not every browser keeps secure cookies then.
	scheme=http
	behind_proxy=false
	cookies=danger-insecure
elif [ "$own_proxy" = yes ]; then
	profiles="database,login"
	login_host="${url#https://}"
	login_host="${login_host%%/*}"
	if [ -n "$login" ]; then
		login_host="${login#https://}"
		case "$login_host" in
			*/*) fail "the login takes a whole address, without a path: '$login'" ;;
		esac
	fi
else
	[ -z "$login" ] || fail "--login goes with --own-proxy: the bundled HTTPS already serves both"
	login_host="${url#https://}"
	case "$login_host" in
		*/* | *:*)
			fail "the bundled HTTPS serves a whole address, without a path or a port." \
				"if a proxy of yours serves '$url', add --own-proxy."
			;;
	esac
	profiles="database,login,caddy"
fi

random() {
	od -An -N"${1:-24}" -tx1 /dev/urandom | tr -d ' \n'
}

umask 077
sed \
	-e "s|^BRAINY_PUBLIC_URL=.*|BRAINY_PUBLIC_URL=$url|" \
	-e "s|^COMPOSE_PROFILES=.*|COMPOSE_PROFILES=$profiles|" \
	-e "s|^BRAINY_DB_ADMIN_PASSWORD=.*|BRAINY_DB_ADMIN_PASSWORD=$(random)|" \
	-e "s|^BRAINY_DB_OWNER_PASSWORD=.*|BRAINY_DB_OWNER_PASSWORD=$(random)|" \
	-e "s|^BRAINY_DB_PASSWORD=.*|BRAINY_DB_PASSWORD=$(random)|" \
	-e "s|^BRAINY_DB_LOGIN_PASSWORD=.*|BRAINY_DB_LOGIN_PASSWORD=$(random)|" \
	-e "s|^BRAINY_LOGIN_SCHEME=.*|BRAINY_LOGIN_SCHEME=$scheme|" \
	-e "s|^BRAINY_LOGIN_HOST=.*|BRAINY_LOGIN_HOST=$login_host|" \
	-e "s|^BRAINY_LOGIN_BEHIND_PROXY=.*|BRAINY_LOGIN_BEHIND_PROXY=$behind_proxy|" \
	-e "s|^BRAINY_LOGIN_COOKIES=.*|BRAINY_LOGIN_COOKIES=$cookies|" \
	-e "s|^BRAINY_LOGIN_ADMIN_KEY=.*|BRAINY_LOGIN_ADMIN_KEY=$(random 32)|" \
	-e "s|^BRAINY_LOGIN_ADMIN_PASSWORD=.*|BRAINY_LOGIN_ADMIN_PASSWORD=$(random)|" \
	-e "s|^BRAINY_LOGIN_CLUSTER_SECRET=.*|BRAINY_LOGIN_CLUSTER_SECRET=$(random)|" \
	-e "s|^BRAINY_LOGIN_ENCRYPTION_KEY=.*|BRAINY_LOGIN_ENCRYPTION_KEY=$(head -c 32 /dev/urandom | base64)|" \
	.env.example >.env

echo "Settings written in .env for $url"
echo
echo "Next:"
echo "  docker compose up -d --wait"
echo "  docker compose run --rm admin person add ada@example.com --name Ada"
echo
echo "Then connect your assistant to $url/mcp and sign in: see docs/connect.md."
