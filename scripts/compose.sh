#!/usr/bin/env bash
# docker compose for one part of `make up`, with its files and settings:
#   scripts/compose.sh central|silo-a|silo-b <docker compose arguments>
set -euo pipefail
cd "$(dirname "$0")/.."

unit=$1; shift
[ -f "env/$unit.env" ] || { echo "No env/$unit.env: run make env" >&2; exit 1; }
setting() { (. "env/$1.env"; echo "${!2}"); }

set -a
. env/local.env
. "env/$unit.env"
suffix=; [ "$HTTPS_PORT" = 443 ] || suffix=":$HTTPS_PORT"
EDITOR_URL=https://$BIOCHEF_DOMAIN$suffix
LOGIN_URL=https://login.$BIOCHEF_DOMAIN$suffix
COORDINATOR_URL=https://coordinator.$BIOCHEF_DOMAIN$suffix
SITES_URL=https://sites.coordinator.$BIOCHEF_DOMAIN$suffix
STUDIES_URL=https://studies.$BIOCHEF_DOMAIN$suffix
MAIL_URL=https://mail.$BIOCHEF_DOMAIN$suffix
LS_LOGIN_ISSUER=$LOGIN_URL/oidc/
LS_LOGIN_ORIGIN=$LOGIN_URL
# Whose ID tokens the central services take: this LS Login, and that of a TRE that
# `make tre` connected.
TRE_LS_LOGIN_ISSUER=
[ ! -f .local/tre/env ] || . .local/tre/env
LS_LOGIN_ISSUERS=$(jq -cn '$ARGS.positional | map(select(. != ""))' --args "$LS_LOGIN_ISSUER" "$TRE_LS_LOGIN_ISSUER")
ORIGIN_PORT=$suffix
SITE_LIST_REGISTRY=http://site-list:5000
# The same list, as the editor's page reads it, and the key it checks it with: the
# base64 of the PEM, without its header and footer. Empty until certs.sh makes it,
# which asks this script for an image before that.
SITE_LIST_REGISTRY_URL=https://site-list.$BIOCHEF_DOMAIN$suffix
SITE_LIST_PUBLIC_KEY=$(sed '/^-----/d' .local/site-list/public.pem 2>/dev/null | tr -d '\n' || true)
SILO_A_DOOR_URL=https://silo-a.localhost:$(setting silo-a DOOR_PORT)
SILO_B_DOOR_URL=https://silo-b.localhost:$(setting silo-b DOOR_PORT)

if [ "$unit" = central ]; then
  files=(central local-central)
  configured=(infra/docker/config/{caddy,login} .local/{central,login})
  SILO_A_DOOR_CLIENT_SECRET=$(setting silo-a DOOR_CLIENT_SECRET)
  SILO_B_DOOR_CLIENT_SECRET=$(setting silo-b DOOR_CLIENT_SECRET)
else
  files=(node local-node)
  configured=(infra/docker/config/{agent,egress} "infra/docker/silos/$unit" ".local/$unit")
  SILO=$unit
  SILO_FILES=../silos/$unit
  DOOR_URL=https://$unit.localhost:$DOOR_PORT
  case $TOOLS_FROM in
    public) EGRESS_REGISTRY=registry.biochef.app ;;
    silo) EGRESS_REGISTRY=; files+=(silo-registry) ;;
    *) echo "env/$unit.env: TOOLS_FROM is public or silo, not '$TOOLS_FROM'" >&2; exit 1 ;;
  esac
fi
# Docker Compose does not look inside the files it mounts. This label changes with
# them, so a container restarts when its configuration does.
CONFIG_HASH=$(find "${configured[@]}" env/local.env "env/$unit.env" -type f 2>/dev/null | LC_ALL=C sort |
  while IFS= read -r file; do echo "$file"; cat "$file"; done | openssl dgst -sha256 -r | cut -c1-16)
set +a

# With `env` first, the settings go to that command instead: see smoke.sh.
[ "${1:-}" != env ] || { shift; exec "$@"; }

arguments=()
for file in "${files[@]}"; do arguments+=(-f "infra/docker/compose/$file.yaml"); done
[ "$unit" = central ] || arguments+=(-p "biochef-$unit")
exec docker compose "${arguments[@]}" "$@"
