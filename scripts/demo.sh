#!/usr/bin/env bash
# `make demo`: one study on both silos, from its proposal to its results, with you as each
# silo's data manager. Ana and Bruno are scripts/researcher.py, in place of the editor.
# `make test` does the same with nobody clicking.
set -euo pipefail
cd "$(dirname "$0")/.." || exit
# Starts itself again with the addresses that compose.sh works out.
[ "${DEMO_ENV:-}" ] || DEMO_ENV=yes exec scripts/compose.sh central env "$0"

mkdir -p .local/demo
researcher() {
  docker run --rm --platform linux/amd64 --network biochef-public --user "$(id -u):$(id -g)" \
    -v "$PWD/scripts:/scripts:ro" -v "$PWD/.local/demo:/work" \
    -v "$PWD/.local/site-list/out:/site-list/out:ro" \
    -v "$PWD/.local/site-list/public.pem:/site-list/public.pem:ro" \
    -v "$PWD/.local/central/ca.pem:/ca.pem:ro" -e SSL_CERT_FILE=/ca.pem -e REQUESTS_CA_BUNDLE=/ca.pem \
    -e STUDIES_URL -e COORDINATOR_URL -e LS_LOGIN_ISSUER -e EDITOR_URL -e BIOCHEF_EDITOR_CLIENT_ID \
    biochef-agent:make-up python /scripts/researcher.py "$@"
}
person() { (. "env/$1.env"; echo "$DATA_MANAGER"); }
wait_for() { # wait_for <seconds> <what> <command…>
  local deadline=$((SECONDS + $1)) what=$2; shift 2
  until "$@" >/dev/null 2>&1; do
    [ $SECONDS -lt $deadline ] || { echo "Gave up waiting for $what." >&2; exit 1; }
    sleep 3
  done
}

echo "1. Ana and Bruno log in at LS Login, as the editor's users"
researcher login ana
researcher login bruno

echo
echo "2. At the studies registry"
researcher study

cat <<END

3. Each silo gets the study from the coordinator, within seconds. On each page, log in as
   its data manager, open the study under Inbox, confirm the data access committee's
   approval and approve it, then approve its workflow:
     Silo A   $SILO_A_DOOR_URL   as $(person silo-a)
     Silo B   $SILO_B_DOOR_URL   as $(person silo-b)
   Waiting for both...
END
wait_for 1800 "both approvals at the studies registry" researcher show ana --approved
researcher show bruno

echo
echo "4. Ana and Bruno each send a job to both silos, through the coordinator"
ana=$(researcher submit ana)
bruno=$(researcher submit bruno)
wait_for 300 "the silos' checks of Bruno's job" researcher job bruno "$bruno" refused
echo "Bruno's, whose visa is for another dataset:"
researcher job bruno "$bruno"
wait_for 300 "Ana's runs" researcher job ana "$ana" barrier_1 partial_delivered
echo "Ana's:"
researcher job ana "$ana"

cat <<END

5. On each page, click Ana's request under Requests, open its run, look at its file and
   release it.
   Waiting for both...
END
wait_for 1800 "Ana's results" researcher job ana "$ana" partial_delivered

echo
echo "6. Ana opens them: the node signed each, and only her key opens them"
researcher open ana "$ana"
