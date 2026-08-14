#!/usr/bin/env bash
#
# backup-anora.sh — local, offline backup of the Anora repo to a git bundle.
#
# What it does:
#   1. Commits any pending changes (timestamped message).
#   2. Bundles the ENTIRE repo history (all commits + tags) into one file.
#   3. Verifies the bundle is complete.
#   4. Writes it to your external drive (and keeps the last 10 there).
#
# A .bundle is a full clone-in-a-file. To restore anywhere:
#   git clone anora_YYYYMMDD_HHMMSS.bundle anora-restored
#
# Usage (from anywhere):
#   ./scripts/backup-anora.sh /path/to/dest  # e.g. an external drive
#
set -euo pipefail

# Repo root = parent of this script's dir.
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEST="${1:-}"
if [ -z "$DEST" ]; then
    echo "Usage: $0 /path/to/backup/destination (e.g. an external drive)" >&2
    exit 2
fi
KEEP_LAST=10

cd "$REPO_ROOT"
[ -d .git ] || { echo "ERROR: no .git in $REPO_ROOT" >&2; exit 1; }

ts="$(date +%Y%m%d_%H%M%S)"

# 1. Commit pending changes, if any.
git add -A
if git diff --cached --quiet; then
    echo "No pending changes to commit."
else
    git commit -q -m "backup: working snapshot $ts"
    echo "Committed pending changes."
fi

# 2. Check the destination drive is actually mounted/writable.
if ! mkdir -p "$DEST" 2>/dev/null; then
    echo "ERROR: cannot write to '$DEST' — is the backup drive plugged in?" >&2
    exit 1
fi

# 3. Bundle straight to the drive + verify.
bundle="$DEST/anora_${ts}.bundle"
git bundle create "$bundle" --all >/dev/null
if git bundle verify "$bundle" >/dev/null 2>&1; then
    size="$(du -h "$bundle" | cut -f1)"
    echo "Backup OK -> $bundle ($size)"
else
    echo "ERROR: bundle verification FAILED — do not rely on this file." >&2
    exit 1
fi

# 4. Keep only the newest $KEEP_LAST bundles on the drive.
ls -1t "$DEST"/anora_*.bundle 2>/dev/null | tail -n +$((KEEP_LAST + 1)) | xargs -r rm -f

echo "Done. Safe to unplug the drive once the file finishes writing."
