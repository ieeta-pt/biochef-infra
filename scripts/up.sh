#!/usr/bin/env bash
# `make up`: the certificates, the images, the central services, then each silo.
set -euo pipefail
cd "$(dirname "$0")/.."

scripts/certs.sh

echo "Building the images"
# Attestations would stamp the time in every image, and one that did not change
# would restart its container.
BUILDX_NO_DEFAULT_ATTESTATIONS=1 docker compose -f infra/docker/compose/images.yaml build --quiet
! grep -q '^TOOLS_FROM=silo' env/silo-?.env || scripts/tools.sh

for unit in central silo-a silo-b; do
  echo "Starting $unit"
  scripts/compose.sh "$unit" up --detach --wait --quiet-pull --remove-orphans
done
echo "Signing the site list"
scripts/sitelist.sh

scripts/compose.sh silo-a env bash -c 'cat <<END

  The editor              $EDITOR_URL
  Silo A, data manager    $SILO_A_DOOR_URL   log in as Manager A
  Silo B, data manager    $SILO_B_DOOR_URL   log in as Manager B

  make smoke checks it all. make demo runs a study. make down stops it.
END'
