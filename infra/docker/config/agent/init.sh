#!/bin/sh
# Once per silo: the node's keys. At every start: the database, brought up to date.
set -eu
mkdir -p /data/runs
[ -e /data/keys/node-signing.pem ] || { mkdir -p -m 700 /data/keys && python -m node.keys init --out /data/keys; }
python -m store migrate
