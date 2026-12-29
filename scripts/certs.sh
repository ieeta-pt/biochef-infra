#!/usr/bin/env bash
# Makes .local/: the certificates, and the keys that sign in place of production's.
#
#   central/   one for each BioChef name, from mkcert's CA, which this machine trusts
#   silo-a/    for the door of each silo, and ca.pem, the CAs its containers trust
#   silo-b/
#   silo-ca/   the silos' own CA, for a registry inside a silo. This machine does
#              not trust it: it signs a name that is also a real one
#   login/     the mock LS Login's signing key
#   coordinator/  the certificate the studies registry knows the coordinator by
#   studies/   the registry's own certificate for the coordinator, and the key it signs
#              its statements with
#   site-list/ the key `make sitelist` signs the site list with
#              (each with its public half, public.pem)
set -euo pipefail
cd "$(dirname "$0")/.."
. env/local.env

# Containers run as users this machine does not know, so the files are readable.
# The folder is not: nobody else on this machine gets in.
mkdir -p .local/{central,login,silo-a,silo-b,silo-ca,tools,coordinator,studies,site-list}
chmod 700 .local

if [ ! -e .local/trusted ]; then
  echo "Making this machine trust mkcert's local CA. It asks for your password if it does not yet."
  mkcert -install
  touch .local/trusted
fi
root=$(mkcert -CAROOT)/rootCA.pem

# A browser installed as a snap has a list of its own, where mkcert does not look.
# An older certutil writes it: the trust a recent one writes is in a form that the
# older library in these snaps cannot read, and the browser refuses the CA.
lists=() names=
for snap in brave chromium; do
  [ -d "$HOME/snap/$snap/current" ] || continue
  ! cmp -s "$root" ".local/trusted-by-$snap.pem" || continue
  mkdir -p "$HOME/snap/$snap/current/.pki/nssdb"
  lists+=(-v "$(realpath "$HOME/snap/$snap/current/.pki/nssdb"):/lists/$snap")
  names+=" $snap"
done
if [ -n "$names" ]; then
  echo "Making the snap browsers trust it too:$names"
  if docker run --rm "${lists[@]}" -v "$root:/ca.pem:ro" -e OWNER="$(id -u):$(id -g)" \
    debian:bookworm-slim@sha256:e67eeead736ff7bbe258ef088bff683635c561b1fcfefad0806c1df4ab49ce0e sh -ec '
      { apt-get update && apt-get install -y libnss3-tools; } >/dev/null 2>&1
      for list in /lists/*; do
        [ -e "$list/cert9.db" ] || certutil -N -d "sql:$list" --empty-password
        certutil -D -d "sql:$list" -n "mkcert development CA" 2>/dev/null || true
        certutil -A -d "sql:$list" -t C,, -n "mkcert development CA" -i /ca.pem
        chown "$OWNER" "$list" "$list"/*
      done'; then
    for snap in $names; do cp "$root" ".local/trusted-by-$snap.pem"; done
    echo "Restart the browser if it is open."
  else
    echo "That did not work. Import $root in the browser as an authority for websites." >&2
  fi
fi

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

# One for each name, as Caddy gets them in production. With one for all, a browser sends what it
# asks of a name through the connection it has to another, and Caddy answers 421 to that, because
# sites.coordinator. asks for a client certificate. Safari does not ask again. Caddy loads them
# from names/, each with its key in the same file.
mkdir -p .local/central/names
for name in "" login. coordinator. sites.coordinator. studies. site-list. mail.; do
  name=$name$BIOCHEF_DOMAIN
  certificate ".local/central/$name" "$root" "$name"
  cat ".local/central/$name.pem" ".local/central/$name.key" > ".local/central/names/$name.pem"
  chmod 644 ".local/central/names/$name.pem"
done
for silo in silo-a silo-b; do
  certificate ".local/$silo/door" "$root" "$silo.localhost"
  certificate ".local/$silo/registry" "$PWD/.local/silo-ca/rootCA.pem" registry.biochef.app
  cat "$root" .local/silo-ca/rootCA.pem > ".local/$silo/ca.pem"
done
# With the CA of a TRE that `make tre` connected, whose LS Login is asked for its keys.
cat "$root" .local/tre/ca.pem 2>/dev/null > .local/central/ca.pem || true
chmod 644 .local/central/ca.pem

if [ ! -s .local/login/login.jwks ]; then
  image=$(scripts/compose.sh central config --format json | jq -r .services.login.image)
  docker run --rm --network none -v "$PWD/infra/docker/config/login:/config:ro" "$image" \
    java /config/NewKey.java > .local/login/login.jwks
  echo "Made the mock LS Login's signing key"
fi

# The coordinator and the studies registry trust each other's certificate and no other,
# so each signs itself.
pinned() { # pinned <path without extension> <name> <clientAuth|serverAuth>
  ! openssl x509 -checkend 2592000 -noout -in "$1.pem" >/dev/null 2>&1 || return 0
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 \
    -subj "/CN=$2" -addext "subjectAltName=DNS:$2" -addext "basicConstraints=critical,CA:FALSE" \
    -addext "extendedKeyUsage=$3" -keyout "$1.key" -out "$1.pem" 2>/dev/null
  chmod 644 "$1.key"
  echo "Made the certificate of $2"
}
pinned .local/coordinator/client coordinator clientAuth
pinned .local/studies/internal studies-internal serverAuth

# Ed25519, as production's. Made once: a list or statement signed before stays valid.
for signer in studies site-list; do
  [ -s ".local/$signer/key.pem" ] && continue
  openssl genpkey -algorithm ed25519 -out ".local/$signer/key.pem"
  openssl pkey -in ".local/$signer/key.pem" -pubout -out ".local/$signer/public.pem"
  chmod 644 ".local/$signer/key.pem"
  echo "Made the key of the $signer signatures"
done
