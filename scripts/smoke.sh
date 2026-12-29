#!/usr/bin/env bash
# `make smoke`: checks that what `make up` started works, and that the silos are
# closed. Every refusal it expects is checked as a refusal.
set -uo pipefail
cd "$(dirname "$0")/.." || exit
# Starts itself again with the addresses that compose.sh works out.
[ "${SMOKE_ENV:-}" ] || SMOKE_ENV=yes exec scripts/compose.sh central env "$0"

ca=.local/central/ca.pem
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
failed=0
check() { # check <name> <expected> <seen>
  if [ "$2" = "$3" ]; then echo "  ✓ $1"; else echo "  ✗ $1: expected '$2', got '$3'"; failed=1; fi
}
status() { curl -sS --cacert $ca -o /dev/null -w '%{http_code}' "$@" 2>&1; }

echo "Central services"
check "the editor answers" 200 "$(status "$EDITOR_URL/")"
curl -sS --cacert $ca -D "$work/headers" -o /dev/null "$EDITOR_URL/"
for header in "strict-transport-security: max-age=" "x-content-type-options: nosniff" "referrer-policy: no-referrer" \
              "content-security-policy: .*wasm-unsafe-eval.*blob:.*frame-ancestors 'none'" \
              "cross-origin-opener-policy: same-origin" "cross-origin-embedder-policy: require-corp"; do
  check "its header ${header%%:*}" yes "$(grep -qi "^$header" "$work/headers" && echo yes || echo no)"
done
check "LS Login names itself by its address" "$LS_LOGIN_ISSUER" \
  "$(curl -sS --cacert $ca "${LS_LOGIN_ISSUER}.well-known/openid-configuration" | jq -r .issuer)"
check "the coordinator reaches its database" ok "$(curl -sS --cacert $ca "$COORDINATOR_URL/healthz" | jq -r .database)"
check "its API for agents is not public" 404 "$(status "$COORDINATOR_URL/api/agent/v1/site-list")"
# The TLS alert 116, certificate_required, with no answer at all: OpenSSL names the
# alert, and the LibreSSL of macOS gives only its number, as reason(1116).
answer=$(curl -sS --cacert $ca -o /dev/null -w '%{http_code}' "$SITES_URL/api/agent/v1/site-list" 2> "$work/refused" || true)
check "nor at sites.coordinator. without a node's certificate" yes \
  "$([ "$answer" = 000 ] && grep -qiE 'certificate required|reason\(1116\)' "$work/refused" && echo yes || echo no)"
# With a certificate for other names too, Safari fails, as certs.sh says.
for address in "$EDITOR_URL" "$COORDINATOR_URL" "$STUDIES_URL" "$LOGIN_URL"; do
  name=${address#https://}; name=${name%:*}
  check "the certificate of $name is for it alone" "DNS:$name" "$(echo |
    openssl s_client -connect "$BIND_HOST:$HTTPS_PORT" -servername "$name" 2>/dev/null |
    openssl x509 -noout -text 2>/dev/null | grep -o 'DNS:[^, ]*' | paste -sd ' ' -)"
done
check "the studies registry answers" 200 "$(status "$STUDIES_URL/healthz")"
cors() { curl -sS --cacert $ca -o /dev/null -D - -X OPTIONS -H "Origin: $1" \
  -H "Access-Control-Request-Method: POST" -H "Access-Control-Request-Headers: authorization,content-type" \
  "$STUDIES_URL/api/v1/studies" | grep -i '^access-control-allow-origin:' | tr -d '\r' | cut -d' ' -f2; }
check "the editor may call it from its page" "$EDITOR_URL" "$(cors "$EDITOR_URL")"
check "another page may not" "" "$(cors https://example.org)"
check "the editor's page may call it, the coordinator and LS Login" yes \
  "$(grep -i '^content-security-policy:' "$work/headers" | grep -F "$STUDIES_URL $COORDINATOR_URL $LOGIN_URL;" >/dev/null && echo yes || echo no)"
check "and read the site list" yes \
  "$(grep -i '^content-security-policy:' "$work/headers" | grep -F " $SITE_LIST_REGISTRY_URL " >/dev/null && echo yes || echo no)"

# What the editor's page asks for first: where everything else is.
settings=$(curl -sS --cacert $ca "$EDITOR_URL/settings.json")
check "the editor's settings.json has its eight values" 8 \
  "$(jq '[.registryUrl, .catalogPackage, .siteListRegistryUrl, .siteListPublicKey, .studiesUrl,
           .coordinatorUrl, .loginIssuer, .loginClientId] | map(select(type == "string" and . != "")) | length' \
     <<< "$settings" 2>/dev/null)"
check "and points at this site list, studies registry, coordinator and LS Login" yes \
  "$(jq -e --arg list "$SITE_LIST_REGISTRY_URL" --arg studies "$STUDIES_URL" --arg coordinator "$COORDINATOR_URL" \
     --arg issuer "$LS_LOGIN_ISSUER" --arg client "$BIOCHEF_EDITOR_CLIENT_ID" \
     '.siteListRegistryUrl == $list and .studiesUrl == $studies and .coordinatorUrl == $coordinator
      and .loginIssuer == $issuer and .loginClientId == $client' <<< "$settings" >/dev/null 2>&1 && echo yes || echo no)"
check "with the key that signs the site list" "$(sed '/^-----/d' .local/site-list/public.pem | tr -d '\n')" \
  "$(jq -r .siteListPublicKey <<< "$settings" 2>/dev/null)"

# The site list, as the editor's page reads it.
list=$SITE_LIST_REGISTRY_URL/v2/biochef-site-list/manifests/latest
allowed() { curl -sS --cacert $ca -o /dev/null -D - -H "Origin: $1" \
  -H 'Accept: application/vnd.oci.image.manifest.v1+json' "$list" |
  grep -i '^access-control-allow-origin:' | tr -d '\r' | cut -d' ' -f2; }
check "the site list opens from the editor's page" 200 \
  "$(status -H "Origin: $EDITOR_URL" -H 'Accept: application/vnd.oci.image.manifest.v1+json' "$list")"
check "which may read it" "$EDITOR_URL" "$(allowed "$EDITOR_URL")"
check "and another page may not" "" "$(allowed https://example.org)"
check "nobody may write it" 405 "$(status -X PUT -H "Origin: $EDITOR_URL" "$list")"
check "nor reach the rest of its registry" 405 "$(status "$SITE_LIST_REGISTRY_URL/v2/_catalog")"
check "the mail server's page answers" 200 "$(status "$MAIL_URL/")"

# The registry's API for the coordinator, asked from the coordinator's own container, with
# its certificate and without it.
internal() { # internal <yes|no>
  scripts/compose.sh central exec -T -e SHOWS="$1" coordinator python - <<'END'
import os, ssl, urllib.request
trust = ssl.create_default_context(cafile="/run/secrets/studies-internal-cert")
if os.environ["SHOWS"] == "yes":
    trust.load_cert_chain("/run/secrets/coordinator-cert", "/run/secrets/coordinator-key")
try:
    url = "https://studies-internal:8081/internal/v1/nodes/silo-a/pending"
    print(urllib.request.urlopen(url, context=trust, timeout=10).status)
except OSError:
    print("refused")
END
}
check "the studies registry's API for the coordinator takes its certificate" 200 "$(internal yes)"
check "and refuses a caller without it" refused "$(internal no)"

ours() { docker ps --filter "label=com.docker.compose.project=$1" --format '{{.Ports}}'; }
port() { (. "env/$1.env"; echo "$DOOR_PORT"); }
published=$( (ours biochef; ours biochef-silo-a; ours biochef-silo-b) | grep -oE '[^ ,]+->' | sort -u | tr -d '\n')
wanted=$(printf '%s\n' "$BIND_HOST:$HTTPS_PORT->" "$BIND_HOST:$(port silo-a)->" "$BIND_HOST:$(port silo-b)->" | sort -u | tr -d '\n')
check "only Caddy and the two doors are published" "$wanted" "$published"

# Every address of the services behind Caddy and of every silo container, on any of
# their networks, for central.py to try.
addresses=
for service in editor:8080 coordinator:8000 studies-api:8080 studies-internal:8081 site-list:5000 \
               coordinator-db:5432 studies-db:5432 login:8080 login-db:3306 mailpit:1025 mailpit:8025; do
  id=$(docker ps -q --filter label=com.docker.compose.project=biochef --filter "label=com.docker.compose.service=${service%%:*}")
  for address in $(docker inspect "$id" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}'); do
    addresses+="${service%%:*},$address,${service##*:} "
  done
done
for silo in silo-a silo-b; do
  for service in agent:8000 egress:3128 registry:443 "door:$(port $silo)"; do
    id=$(docker ps -q --filter "label=com.docker.compose.project=biochef-$silo" --filter "label=com.docker.compose.service=${service%%:*}")
    [ -n "$id" ] || continue
    for address in $(docker inspect "$id" --format '{{range .NetworkSettings.Networks}}{{.IPAddress}} {{end}}'); do
      addresses+="$silo-${service%%:*},$address,${service##*:} "
    done
  done
done
docker run --rm --platform linux/amd64 --network biochef-public -v "$PWD/scripts:/scripts:ro" -v "$PWD/$ca:/ca.pem:ro" \
  -e SSL_CERT_FILE=/ca.pem -e ADDRESSES="$addresses" \
  -e LS_LOGIN_ISSUER -e EDITOR_URL -e COORDINATOR_URL -e STUDIES_URL -e BIOCHEF_EDITOR_CLIENT_ID \
  biochef-agent:make-up python /scripts/smoke/central.py || failed=1

# Logs in at a silo's door as a person does, and prints the status of its page.
enter() { # enter <door> <person>
  local jar="$work/jar-$RANDOM$RANDOM" picker
  picker=$(curl -sS --cacert $ca -c "$jar" -o /dev/null -w '%{redirect_url}' "$1/ui/inbox")
  curl -sSL --cacert $ca -b "$jar" -c "$jar" -o "$work/page" -w '%{http_code}' "$picker&username_hint=$2"
}

for silo in silo-a silo-b; do
  echo "Silo $(tr ab AB <<< "${silo#silo-}")"
  [ $silo = silo-a ] && door=$SILO_A_DOOR_URL other=manager-b || door=$SILO_B_DOOR_URL other=manager-a
  manager=$(. "env/$silo.env"; echo "$DATA_MANAGER")
  check "a person is shown who can log in" yes \
    "$(curl -sSL --cacert $ca -c "$work/list" -b "$work/list" "$door/ui/inbox" | grep "$manager" >/dev/null && echo yes || echo no)"
  check "its page asks for a login" "$LS_LOGIN_ISSUER" \
    "$(curl -sS --cacert $ca -o /dev/null -w '%{redirect_url}' "$door/ui/inbox" | sed 's/authorize?.*//')"
  check "its data manager gets in" 200 "$(enter "$door" "$manager")"
  check "and is named on the page" yes "$(grep -q "${manager%@*}" "$work/page" && echo yes || echo no)"
  check "the other silo's does not" 403 "$(enter "$door" "$other@example.org")"
  check "nor does a researcher" 403 "$(enter "$door" ana@example.org)"
  tar -c -C scripts login.py smoke | scripts/compose.sh $silo exec -T \
    -e TOOLS_FROM -e LS_LOGIN_ISSUER -e EDITOR_URL -e COORDINATOR_URL -e STUDIES_URL agent \
    sh -c 'mkdir -p /tmp/scripts && tar -x -C /tmp/scripts && PYTHONPATH=/tmp/scripts python /tmp/scripts/smoke/silo.py' || failed=1
done

[ $failed = 0 ] || { echo "Something failed: see the ✗ lines." >&2; exit 1; }
echo "Everything works."
