#!/usr/bin/env bash
# Says what `make up` needs and this machine does not have, before anything starts.
set -uo pipefail
cd "$(dirname "$0")/.." || exit

problems=0
problem() { echo "✗ $*" >&2; problems=$((problems + 1)); }
at_least() { [ "$(printf '%s\n%s\n' "$1" "$2" | sort -V | head -1)" = "$1" ]; }

for tool in openssl jq curl; do
  command -v $tool >/dev/null || problem "$tool is not installed"
done
command -v mkcert >/dev/null || problem "mkcert is not installed: https://github.com/FiloSottile/mkcert#installation"

if ! command -v docker >/dev/null; then
  problem "Docker is not installed: https://docs.docker.com/engine/install/"
elif ! docker=$(docker version --format '{{.Server.Version}}' 2>/dev/null); then
  problem "Docker does not answer: start it, or add your user to the docker group"
else
  at_least 27 "$docker" || problem "Docker is $docker, and 27 or later is needed"
  compose=$(docker compose version --short 2>/dev/null) || compose=0
  at_least 2.30 "${compose#v}" || problem "Docker Compose is ${compose#v}, and 2.30 or later is needed"
fi

for module in app agent coordinator hub recipes; do
  [ -e "biochef-$module/.git" ] || { problem "The submodules are not here: git submodule update --init"; break; }
done

# A port one of our own containers publishes is fine.
busy() {
  (: > "/dev/tcp/$BIND_HOST/$1") 2>/dev/null || return 1
  ! docker ps --filter "publish=$1" --format '{{.Label "com.docker.compose.project"}}' 2>/dev/null |
    grep -xE 'biochef|biochef-silo-[ab]' >/dev/null
}
if [ -f env/local.env ]; then
  . env/local.env
  ports="$HTTPS_PORT:env/local.env $(. env/silo-a.env; echo "$DOOR_PORT"):env/silo-a.env $(. env/silo-b.env; echo "$DOOR_PORT"):env/silo-b.env"
  for port in $ports; do
    ! busy "${port%%:*}" || {
      holder=$(docker ps --filter "publish=${port%%:*}" --format '{{.Names}}' 2>/dev/null | head -1)
      problem "Port ${port%%:*} is in use${holder:+ by the container $holder}: free it, or change it in ${port#*:}"
    }
  done
fi

[ $problems -eq 0 ] || { echo "Nothing was started." >&2; exit 1; }
