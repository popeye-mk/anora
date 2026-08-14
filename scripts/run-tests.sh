#!/usr/bin/env bash
#
# run-tests.sh — one-command local test gate for Anora.
#
# Gives a reliable GREEN / RED for the whole suite (or a subset), using the
# project's own .venv (Python 3.12) so results match the real runtime. Writes
# a timestamped log to data/reports/ and exits non-zero on any failure, so you
# can wire it into a pre-backup habit ("green before you bundle").
#
# Usage:
#   ./scripts/run-tests.sh                 # full suite
#   ./scripts/run-tests.sh tests/test_self_audit.py   # a subset (args pass to pytest)
#   ./scripts/run-tests.sh -k negation     # any pytest args work
#
# Notes:
#   - Tests needing an absent optional dep (spaCy, espeak, Windows-only paths)
#     are SKIPPED, not failed — so GREEN is trustworthy across machines.
#   - Skips are expected and fine; only failures/errors turn the gate RED.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Prefer the project venv (real Python 3.12 + deps); fall back to system python
# if the venv can't import pytest (e.g. a stale/broken venv symlink).
PY=""
for cand in ".venv/bin/python" ".venv/bin/python3" "python3" "python"; do
    if command -v "$cand" >/dev/null 2>&1 || [ -x "$cand" ]; then
        if "$cand" -c "import pytest" >/dev/null 2>&1; then
            PY="$cand"
            break
        fi
    fi
done

if [ -z "$PY" ]; then
    echo "ERROR: no Python with pytest found (tried .venv then system)."
    echo "       Activate the venv, or: python3 -m pip install -r requirements.lock"
    exit 3
fi

mkdir -p data/reports
REPORT="data/reports/test-run-$(date +%Y%m%d_%H%M%S).log"

echo "Anora test gate"
echo "  python : $("$PY" --version 2>&1)  ($PY)"
echo "  args   : ${*:-<full suite>}"
echo "  report : $REPORT"
echo "---------------------------------------------------------------"

# -q quiet, --tb=short readable tracebacks, -ra summary of skips/failures.
# Disable the cache plugin for deterministic, side-effect-free runs.
"$PY" -m pytest "$@" -q -ra --tb=short -p no:cacheprovider 2>&1 | tee "$REPORT"
rc=${PIPESTATUS[0]}

echo "---------------------------------------------------------------"
case "$rc" in
    0) echo "✅ TEST GATE: GREEN — all collected tests passed." ;;
    5) echo "⚠️  TEST GATE: no tests were collected (check your args)." ;;
    *) echo "❌ TEST GATE: RED — failures/errors above (pytest exit $rc)." ;;
esac
echo "   Full log: $REPORT"
exit "$rc"
