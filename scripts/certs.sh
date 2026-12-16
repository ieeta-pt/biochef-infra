#!/usr/bin/env bash
# Makes .local/: the certificates, and the key the mock LS Login signs with.
#
#   central/   for the BioChef names, from mkcert's CA, which this machine trusts
#   silo-a/    for the door of each silo, and ca.pem, the CAs its containers trust
#   silo-b/
#   silo-ca/   the silos' own CA, for a registry inside a silo. This machine does
#              not trust it: it signs a name that is also a real one
#   login/     the mock LS Login's signing key
set -euo pipefail
cd "$(dirname "$0")/.."
. env/local.env

# Containers run as users this machine does not know, so the files are readable.
# The folder is not: nobody else on this machine gets in.
mkdir -p .local/{central,login,silo-a,silo-b,silo-ca,tools}
chmod 700 .local

if [ ! -e .local/trusted ]; then
  echo "Making this machine trust mkcert's local CA. It asks for your password if it does not yet."
  mkcert -install
  touch .local/trusted
fi
root=$(mkcert -CAROOT)/rootCA.pem

# certificate <path without extension> <CA file> <names...>; it is kept while the
# CA and the names are the same and it has a month left.
certificate() {
  local path=$1 ca=$2; shift 2
  if [ -f "$path.pem" ] && [ "$(cat "$path.names" 2>/dev/null)" = "$*" ] &&
     openssl verify -CAfile "$ca" "$path.pem" >/dev/null 2>&1 &&
     openssl x509 -checkend 2592000 -noout -in "$path.pem" >/dev/null; then return; fi
  CAROOT=$(dirname "$ca") mkcert -cert-file "$path.pem" -key-file "$path.key" "$@" >/dev/null 2>&1
  chmod 644 "$path.key"
  echo "$*" > "$path.names"
  echo "Made a certificate for $*"
}

certificate .local/central/site "$root" "$BIOCHEF_DOMAIN" "*.$BIOCHEF_DOMAIN"
for silo in silo-a silo-b; do
  certificate ".local/$silo/door" "$root" "$silo.localhost"
  certificate ".local/$silo/registry" "$PWD/.local/silo-ca/rootCA.pem" registry.biochef.app
  cat "$root" .local/silo-ca/rootCA.pem > ".local/$silo/ca.pem"
done
cp "$root" .local/central/ca.pem
chmod 644 .local/central/ca.pem

if [ ! -s .local/login/login.jwks ]; then
  image=$(scripts/compose.sh central config --format json | jq -r .services.login.image)
  docker run --rm --network none -v "$PWD/infra/docker/config/login:/config:ro" "$image" \
    java /config/NewKey.java > .local/login/login.jwks
  echo "Made the mock LS Login's signing key"
fi
