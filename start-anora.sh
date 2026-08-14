#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────
#  Top-level launcher — delegates to scripts/start-anora.sh
#  Run from anywhere: bash /path/to/start-anora.sh [--gui]
# ──────────────────────────────────────────────────────────────
ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
exec bash "$ROOT_DIR/scripts/start-anora.sh" "$@"
