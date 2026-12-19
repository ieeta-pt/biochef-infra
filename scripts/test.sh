#!/usr/bin/env bash
# `make test`: the whole flow, on what is running: make test T='-k two-silos' picks a setup.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "make test needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
PYTHONDONTWRITEBYTECODE=1 exec uv run --quiet --no-project --python 3.12 --with-requirements tests/requirements.txt \
  pytest tests -p no:cacheprovider --verbose --tb=short --durations=0 --durations-min=5 "$@"
