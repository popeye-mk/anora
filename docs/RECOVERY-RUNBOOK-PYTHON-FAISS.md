# Anora Recovery Runbook: Python and FAISS

Status: Active
Last updated: 2026-03-22
Owner: Jarvis maintainers

## 1. Purpose
Use this runbook when Anora fails after Python or FAISS changes.
This guide focuses on safe recovery without losing data in data/.

## 2. What must never be deleted
- data/
- data/memory.json
- data/tasks.json
- data/notes.json
- data/reminders.json
- data/secrets.json
- data/memory_index.faiss
- data/memory_index_metadata.json
- data/memory_index_state.json

## 3. Typical failure signs
- Import error for faiss
- Pip install fails for faiss-cpu
- Semantic memory is much slower than expected
- Startup errors after Python version switch

## 4. Fast triage (2 minutes)
From V:/jarvis in PowerShell:

    .\.venv\Scripts\Activate.ps1
    python --version
    python -c "import sys; print(sys.executable)"
    python -c "import numpy; print('numpy ok')"
    python -c "import faiss; print('faiss ok')"
    python -m pytest -q

Interpretation:
- If faiss import fails but tests pass, system can run with fallback search.
- If tests fail broadly, restore previous environment first.

## 5. Safe backup before any repair
From V:/jarvis in PowerShell:

    Copy-Item data data_backup_YYYYMMDD -Recurse
    if (Test-Path .venv) { Rename-Item .venv .venv_backup_YYYYMMDD }

Replace YYYYMMDD with today date.

## 6. Recovery path A (recommended): rebuild on Python 3.12
Use this for full FAISS support and best performance.

Step A1. Install Python 3.12 (if missing)
- Install from python.org (64-bit).
- Confirm with:

    py -0p

Step A2. Create clean environment in project folder

    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements.txt

Step A3. Validate runtime

    python -c "import numpy; print('numpy ok')"
    python -c "import faiss; print('faiss ok')"
    python -m pytest -q

Step A4. Rebuild FAISS index (optional but recommended)

    python scripts/faiss_memory_manager.py --rebuild
    python scripts/faiss_memory_manager.py --info

## 7. Recovery path B: stay on Python 3.13 with fallback
Use this if you do not want to change Python now.

Step B1. Create clean environment

    py -3.13 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install --upgrade pip
    pip install -r requirements.txt

Step B2. Validate fallback mode

    python -c "import numpy; print('numpy ok')"
    python -c "import faiss"

Expected on many 3.13 setups: faiss import fails. This is acceptable.

Step B3. Run tests

    python -m pytest -q

Expected: tests pass and semantic search uses NumPy fallback.

## 8. Rollback to previous environment (if needed)
If new environment fails and a backup exists:

    Remove-Item .venv -Recurse -Force
    Rename-Item .venv_backup_YYYYMMDD .venv
    .\.venv\Scripts\Activate.ps1
    python -m pytest -q

## 9. Post-recovery checks
- Start app normally and test one voice request.
- Run one memory semantic query.
- Confirm tasks/notes/reminders are still present.
- Confirm no missing files in data/.

## 9.1 One-command FAISS recovery (8-step rollout validation)
Use this single command to validate all 8 FAISS optimization steps:
- Step 1-3: Latency timer, normalization, LRU cache
- Step 4-5: Adaptive threshold, context-aware follow-ups
- Step 6-8: Incremental update, health check, recovery flow

From V:/jarvis in PowerShell:

    .\.venv\Scripts\Activate.ps1
    python scripts/faiss_memory_manager.py --recover --query "what city do i live in"

Expected output:
- 🛟 FAISS One-Command Recovery (rebuilds index)
- Show index info and entry count
- Health result: PASS (if index files exist and model matches)
- Test query returns semantic matches with scores
- Recovery result: PASS

### Testing individual steps:

**Step 7: Health Check Only**

    python scripts/faiss_memory_manager.py --health

**Step 6: Incremental Index Update**

    python scripts/faiss_memory_manager.py --add-item "favorite_food" "chocolate"

**Step 4 + 5: Query with Threshold + Context**

    python scripts/faiss_memory_manager.py --query "and that one?" --recover

## 10. Decision rule
- Choose Python 3.12 if you need FAISS persistence speed and scale.
- Choose Python 3.13 if you prefer latest Python and accept fallback mode.

## 11. Related project docs
- docs/PROJECT-STRUCTURE.txt
- docs/FAISS-IMPLEMENTATION-SUMMARY.md
- docs/FAISS-PERSISTENCE.md
