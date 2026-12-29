#!/usr/bin/env bash
# `make test`: the whole flow, on what is running: make test T='-k two-silos' picks a setup, and
# make test T='-k editor' runs only the flow done by the editor, in a browser.
set -euo pipefail
cd "$(dirname "$0")/.."
command -v uv >/dev/null || { echo "make test needs uv: https://docs.astral.sh/uv/getting-started/installation/" >&2; exit 1; }
run() { PYTHONDONTWRITEBYTECODE=1 uv run --quiet --no-project --python 3.12 --with-requirements tests/requirements.txt "$@"; }
# The browsers of the editor's test, in this folder and nowhere else. It downloads what is missing,
# the first time or after an update, and nothing when they are there.
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.local/browsers"
ls -d .local/browsers/chromium-* .local/browsers/webkit-* >/dev/null 2>&1 ||
  echo "Downloading Chromium and WebKit for the editor's test into .local/browsers (about 250 MB to download, 700 MB on disk), once."
mkdir -p .local
run playwright install chromium webkit ||
  echo "The browsers did not come. The editor's test cannot run without them, and the others can." >&2
run pytest tests -p no:cacheprovider --verbose --tb=short --durations=0 --durations-min=5 "$@"
