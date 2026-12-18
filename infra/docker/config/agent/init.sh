#!/bin/sh
# At every start of a node: its keys, its certificate and its database, each made
# if it is not there, then the file the site list takes in (/data/node.json).
set -eu
mkdir -p /data/runs
[ -e /data/keys/node-signing.pem ] || { mkdir -p -m 700 /data/keys && python -m node.keys init --out /data/keys; }
[ -e "$BIOCHEF_COORDINATOR_CLIENT_CERT" ] || python -m node.keys certificate --out /data/keys
[ -z "${BIOCHEF_COORDINATOR_OUTBOX_DIR:-}" ] || mkdir -p "$BIOCHEF_COORDINATOR_OUTBOX_DIR"
python -m store migrate
python -m node.keys export > /data/node.json.new
mv /data/node.json.new /data/node.json
