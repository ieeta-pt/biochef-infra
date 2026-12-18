#!/usr/bin/env bash
# `make sitelist`, and the end of `make up`: the site list, from the file each
# silo's agent writes at every start, signed with .local/site-list/key.pem, then
# published to the site-list registry, where the studies registry reads it.
set -euo pipefail
cd "$(dirname "$0")/.."

work=.local/site-list
rm -rf "$work/nodes" "$work/out"
mkdir -p "$work/nodes"
for silo in silo-a silo-b; do
  scripts/compose.sh $silo exec -T agent cat /data/node.json > "$work/nodes/$silo.json"
done

registry=$(scripts/compose.sh central ps --quiet site-list)
[ -n "$registry" ] || { echo "The site-list registry is not running: run make up" >&2; exit 1; }
# In the registry's own network namespace, where it is 127.0.0.1 and needs no login.
hub=(docker run --rm --network "container:$registry" --user "$(id -u):$(id -g)" -e HOME=/tmp
     -v "$PWD/$work:/work" biochef-hub:make-up sitelist)
"${hub[@]}" build /work/nodes --output /work/out --private-key /work/key.pem >/dev/null
"${hub[@]}" publish /work/out --registry 127.0.0.1:5000 --public-key /work/public.pem
