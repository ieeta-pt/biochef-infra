#!/usr/bin/env bash
# `make tre TRE_DIR=…`: connects a TRE that runs on this machine to the central services,
# as one more node. `make tre-off` takes it off. Its folder has a Makefile with:
#
#   biochef-env    prints TRE_NODE, TRE_LS_LOGIN_ISSUER and TRE_CA, the file of its CA
#   biochef-up     starts its agent, polling SITES_URL, with the site list key SITE_LIST_KEY.
#                  SITES_URL answers on the Docker network BIOCHEF_NETWORK, and the TRE's
#                  LS Login has to on BIOCHEF_SERVICES_NETWORK, for the central services
#   biochef-site   prints its node's file for the site list
#   biochef-down   takes its agent off the coordinator
#
# and, for `make test`, biochef/site.py (tests/sites.py says what is in it).
set -euo pipefail
cd "$(dirname "$0")/.."
[ "${TRE_ENV:-}" ] || TRE_ENV=yes exec scripts/compose.sh central env "$0" "$@"
tre() { make --no-print-directory -s -C "$TRE_DIR" "$@"; }

if [ "${1:-}" = off ]; then
  [ -f .local/tre/env ] || { echo "No TRE is connected."; exit 0; }
  . .local/tre/env
  tre biochef-down
  rm -r .local/tre
else
  [ -n "${1:-}" ] || { echo "usage: make tre TRE_DIR=<the TRE's folder>" >&2; exit 1; }
  TRE_DIR=$(realpath "$1")
  mkdir -p .local/tre
  { echo "TRE_DIR=$TRE_DIR"; tre biochef-env; } > .local/tre/env.new
  . .local/tre/env.new
  : "${TRE_NODE:?}" "${TRE_LS_LOGIN_ISSUER:?}" "${TRE_CA:?}"
  cp "$TRE_CA" .local/tre/ca.pem
  tre biochef-up BIOCHEF_NETWORK=biochef-public BIOCHEF_SERVICES_NETWORK=biochef_central \
    SITES_URL="$SITES_URL" EDITOR_URL="$EDITOR_URL" \
    SITE_LIST_KEY="$PWD/.local/site-list/public.pem" AGENT_IMAGE=biochef-agent:make-up
  mv .local/tre/env.new .local/tre/env
fi
scripts/certs.sh
# The settings changed: the central services take or drop the TRE's LS Login.
env -u TRE_ENV scripts/compose.sh central up --detach --wait coordinator studies-api
scripts/sitelist.sh
[ "${1:-}" = off ] && echo "The TRE is off the site list." || echo "$TRE_NODE is on the site list. make test runs on it too."
