#!/usr/bin/env bash
# `make demo`: one study on both silos, from its proposal to its results. Ana and
# Bruno are scripts/researcher.py, in place of the editor; scripts/relay.py passes
# documents on in place of the coordinator. Each silo's data manager approves on its
# own page, and the demo waits for them. `make demo AUTO=1` clicks for them.
set -euo pipefail
cd "$(dirname "$0")/.." || exit
# Starts itself again with the addresses and the secret that compose.sh works out.
[ "${DEMO_ENV:-}" ] || DEMO_ENV=yes exec scripts/compose.sh central env "$0"

mkdir -p .local/demo
researcher() {
  docker run --rm --network biochef-public --user "$(id -u):$(id -g)" \
    -v "$PWD/scripts:/scripts:ro" -v "$PWD/.local/demo:/work" \
    -v "$PWD/.local/site-list/out:/site-list/out:ro" \
    -v "$PWD/.local/site-list/public.pem:/site-list/public.pem:ro" \
    -v "$PWD/.local/studies/public.pem:/studies-public.pem:ro" \
    -v "$PWD/.local/central/ca.pem:/ca.pem:ro" -e SSL_CERT_FILE=/ca.pem -e REQUESTS_CA_BUNDLE=/ca.pem \
    -e STUDIES_URL -e LS_LOGIN_ISSUER -e EDITOR_URL -e BIOCHEF_EDITOR_CLIENT_ID \
    biochef-agent:make-up python /scripts/researcher.py "$@"
}
manager() { # manager <silo> <manager.py arguments>
  local silo=$1; shift
  scripts/compose.sh "$silo" exec -T agent python -c "$(cat scripts/demo/manager.py)" "$@"
}
person() { (. "env/$1.env"; echo "$DATA_MANAGER"); }
# wait_for <seconds> <what> <command…>: the command again, with a relay pass before
# each try, until it succeeds.
wait_for() {
  local deadline=$((SECONDS + $1)) what=$2; shift 2
  until scripts/relay.py --quiet && "$@" >/dev/null 2>&1; do
    [ $SECONDS -lt $deadline ] || { echo "Gave up waiting for $what." >&2; exit 1; }
    sleep 3
  done
}
state() { manager "$1" state "$2" | jq -r "$3"; }
ready() { # ready <silo> <Ana's request> <Bruno's request>
  [ "$(state "$1" "$2" .egress)" = awaiting_review ] && [ "$(state "$1" "$3" .verdict)" = refused ]
}
approved() { researcher show ana --approved; }
results() { for id in "$@"; do ls .local/demo/results/*/"$id.json"; done; }

echo "1. Ana and Bruno log in. Each gets new keys, which an ID token binds to them"
researcher login ana
researcher login bruno

echo
echo "2. At the studies registry, as the editor will do it"
researcher study

echo
echo "3. The study goes to both silos"
scripts/relay.py

echo
echo "4. Each silo's data manager approves the study and its workflow"
if [ "${AUTO:-}" ]; then
  for silo in silo-a silo-b; do
    until manager $silo approve "$(person $silo)"; do
      [ $? = 3 ] || exit 1
      sleep 2
    done
  done
  wait_for 120 "both approvals at the studies registry" approved
else
  cat <<END
   On each page, log in as its data manager, open the study under Inbox, confirm the
   data access committee's approval and approve it, then approve its workflow:
     Silo A   $SILO_A_DOOR_URL   as $(person silo-a)
     Silo B   $SILO_B_DOOR_URL   as $(person silo-b)
   Waiting for both...
END
  wait_for 1800 "both approvals at the studies registry" approved
fi

echo
echo "5. What Bruno sees at the studies registry, each decision checked with the site list"
researcher show bruno

echo
echo "6. Ana and Bruno each send a job request to both silos"
declare -A ana bruno
for silo in silo-a silo-b; do
  ana[$silo]=$(researcher request ana $silo)
  bruno[$silo]=$(researcher request bruno $silo)
done
scripts/relay.py

echo
echo "7. Each silo checks them: LS Login says whose visas are whose"
for silo in silo-a silo-b; do
  wait_for 300 "the runs of $silo" ready $silo "${ana[$silo]}" "${bruno[$silo]}"
  echo "   $silo: Ana's ran, and waits for release. Bruno's was refused:" \
       "$(state $silo "${bruno[$silo]}" .failed_check)"
done

echo
echo "8. Each silo's data manager releases Ana's result"
if [ "${AUTO:-}" ]; then
  for silo in silo-a silo-b; do manager $silo release "$(person $silo)" "${ana[$silo]}"; done
  wait_for 120 "Ana's results" results "${ana[@]}"
else
  cat <<END
   On each page, open Ana's run under Results, check its file and release it.
   Waiting for both...
END
  wait_for 1800 "Ana's results" results "${ana[@]}"
fi

echo
echo "9. Ana opens them: the node signed each, and only her key opens them"
for silo in silo-a silo-b; do researcher open ana $silo "${ana[$silo]}"; done
