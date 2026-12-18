#!/bin/bash
# Writes the mock LS Login's configuration from this folder and starts it. Every
# ${NAME} in a file is replaced by the container's variable of that name.
set -euo pipefail

# The broker and the login run in this container, and only they use this password.
BROKER_PASSWORD=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')
# Visas count from an hour ago: a node ignores one asserted in its future, and
# refuses one older than it accepts.
VISA_ASSERTED=$(($(date +%s) - 3600))
export BROKER_PASSWORD VISA_ASSERTED

conf=/etc/lsaai-mock
render() {
  perl -pe 's/\$\{(\w+)\}/$ENV{$1} \/\/ die "$ARGV: $1 is not set\n"/ge' "$1" > "$2"
}
mkdir -p $conf/clients $conf/userinfos $conf/ga4gh-broker/users
render application.properties $conf/application.properties
render broker.yaml $conf/ga4gh-broker/application.yaml
for file in clients/*.yaml; do render "$file" "$conf/$file"; done
for file in users/*.yaml; do render "$file" "$conf/userinfos/${file##*/}"; done
for file in visas/*.yaml; do render "$file" "$conf/ga4gh-broker/users/${file##*/}"; done
cp /keys/login.jwks $conf/keys.jwks

# It does not try again by itself when its database is still starting.
until (: > /dev/tcp/login-db/3306) 2>/dev/null; do sleep 1; done
exec catalina.sh run
