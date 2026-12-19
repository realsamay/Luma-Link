#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -x .venv/bin/luma-link ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -e .
fi
exec .venv/bin/luma-link "$@"
