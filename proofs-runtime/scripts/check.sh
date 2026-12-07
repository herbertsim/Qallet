#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$1")/.."
export LEAN_NUM_THREADS=1 CARGO_NET_OFFLINE=true MATHLIB_NO_CACHE_ON_UPDATE=1
export npm_config_offline=true npm_config_ignore_scripts=true PYTHONDONTWRITEBYTECODE=1
python3 ../proofs/scripts/lint.py
mkdir -p .lake/tmp
export TMPDIR="$PWD/.lake/tmp"
python3 scripts/check.py
