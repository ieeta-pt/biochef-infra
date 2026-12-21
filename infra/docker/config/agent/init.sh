#!/bin/sh
# At every start of a node: its keys, its certificate and its database, each made
# if it is not there, then the file the site list takes in (/data/node.json).
set -eu
mkdir -p /data/runs
[ -e /data/keys/node-signing.pem ] || { mkdir -p -m 700 /data/keys && python -m node.keys init --out /data/keys; }
[ -e "$BIOCHEF_COORDINATOR_CLIENT_CERT" ] || python -m node.keys certificate --out /data/keys
python -m store migrate
# With the next certificate once one waits, or once the current one has expired.
if [ -e "$BIOCHEF_COORDINATOR_CLIENT_CERT.next" ] || ! python -m node.keys export > /data/node.json.new; then
  python -m node.keys renew > /data/node.json.new
fi
mv /data/node.json.new /data/node.json
