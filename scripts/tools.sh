#!/usr/bin/env bash
# Downloads the signed tools of registry.biochef.app to .local/tools/tools.tar, for
# a silo with TOOLS_FROM=silo. Without --refresh, an existing tar is kept.
set -euo pipefail
cd "$(dirname "$0")/.."

[ "${1:-}" = --refresh ] || [ ! -s .local/tools/tools.tar ] || exit 0
echo "Downloading the signed tools for the silo's own registry (about 180 MB)"
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/.local/tools:/work" \
  -v "$PWD/biochef-recipes/signing/biochef-catalog-public-key.jwk.json:/catalog-key.jwk:ro" \
  biochef-hub:make-up mirror --from registry.biochef.app --to tools.tar --catalog-public-jwk /catalog-key.jwk
