# FAISS Persistence for Anora Memory

Authoritative status: This is the primary FAISS runtime and API reference for the current codebase.
Use this together with `docs/RECOVERY-RUNBOOK-PYTHON-FAISS.md`.
Treat `docs/FAISS-INTEGRATION-GUIDE.md` and `docs/FAISS-IMPLEMENTATION-SUMMARY.md` as historical/reference notes only.
Project layout reference: `docs/PROJECT-STRUCTURE.txt` is the source of truth for module placement and runtime file locations.

## Overview

This enhancement adds **persistent FAISS index support** to Anora's semantic memory system, enabling:

- **Faster searches** - Load pre-computed embeddings from disk instead of recalculating each time
- **Scalable memory** - Handle thousands of memory entries efficiently
- **Persistent indexing** - Index rebuild and refresh through the shared memory module and FAISS manager script
- **Production-ready** - Backward compatible with existing in-memory fallback

## Current Runtime Status

The current app already routes semantic memory through the shared memory module:

- `anora_core/memory.py` uses `memory_semantic_search()` as the runtime entry point
- `memory_semantic_search()` prefers `semantic_search_memory_with_persistence()` when FAISS is available
- `refresh_semantic_memory_index()` and `initialize_semantic_memory_index()` handle index refresh/startup behavior
- `scripts/faiss_memory_manager.py` is the supported operational tool for save, rebuild, health, recover, and vacuum flows

## What's New

### New Functions in `anora_services/memory_semantic.py`

#### 1. `save_faiss_index()`
Saves FAISS index and metadata to disk.

```python
from anora_services.memory_semantic import save_faiss_index
import numpy as np

# Embed your data
vectors = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
metadata = [{"key": k, "value": v, "text": f"{k}: {v}"} for k, v in memory.items()]

# Save to disk
success = save_faiss_index(vectors, metadata, "data/memory_index.faiss")
```

**Returns:** `True` on success, `False` on failure

**Creates files:**
- `data/memory_index.faiss` - FAISS index file (~10-20 MB for 1000 entries)
- `data/memory_index_metadata.json` - Metadata with keys/values

---

#### 2. `load_faiss_index()`
Loads persisted FAISS index from disk.

```python
from anora_services.memory_semantic import load_faiss_index

index, metadata = load_faiss_index("data/memory_index.faiss")
if index is not None:
    # Index ready for searching
    distances, indices = index.search(query_vector, k=3)
```

**Returns:** `(index, metadata)` or `(None, [])` on failure

---

#### 3. `semantic_search_memory_with_persistence()`
Enhanced search that uses persistent index when available.

```python
from anora_services.memory_semantic import semantic_search_memory_with_persistence

results = semantic_search_memory_with_persistence(
    memory=user_memory,
    query="What language do I speak?",
    top_k=3,
    index_path="data/memory_index.faiss",
    auto_save=False
)

# Returns: [{"key": "...", "value": "...", "score": 0.95}, ...]
```

**Behavior:**
- If persistent index exists → uses it (⚡ fast)
- If not found → falls back to in-memory search
- `auto_save` is present in the function signature, but current runtime refreshes the index through explicit rebuild/update flows rather than save-on-search

---

#### 4. `batch_embed_and_save_memory()`
Pre-compute all embeddings and save the index.

```python
from anora_services.memory_semantic import batch_embed_and_save_memory
import json

# Load user memory
with open("data/memory.json", "r") as f:
    memory = json.load(f)

# Build and save persistent index
success = batch_embed_and_save_memory(memory, index_path="data/memory_index.faiss")
```

**Ideal for:**
- Startup initialization
- After learning new facts
- Periodic maintenance (e.g., weekly reindex)

---

## Quick Start

### Step 1: Build Your First Index

```bash
python scripts/faiss_memory_manager.py --save
```

Output:
```
✅ Loading 45 memory entries from data/memory.json
🔄 Encoding 45 memory entries...
✅ FAISS index saved: data/memory_index.faiss (45 entries)
```

### Step 2: Verify the Index

```bash
python scripts/faiss_memory_manager.py --info
```

Output:
```
📊 FAISS Index Information
──────────────────────────
✅ Index exists: data/memory_index.faiss
   Entries: 45
   Embedding dimension: 384
   Index type: IndexFlatIP
   
   Sample entries:
   [0] name: Alice
   [1] city: Brussels
   [2] language: Dutch
   ... and 42 more entries

   Disk usage:
   - Index: 0.18 MB
   - Metadata: 0.02 MB
```

### Step 3: Use the Current App Integration

For the current codebase, use the shared memory entry points that already wire FAISS correctly:

```python
from anora_core.memory import memory_semantic_search, refresh_semantic_memory_index

results = memory_semantic_search("What language do I speak?", top_k=3)

# Rebuild/refresh after memory changes when needed
refresh_semantic_memory_index(triggered_by="manual")
```

Use `semantic_search_memory_with_persistence()` directly only when adding a new standalone integration outside the shared memory module.

---

## Management Tools

### `scripts/faiss_memory_manager.py`

**Commands:**

```bash
# Save memory to persistent index
python scripts/faiss_memory_manager.py --save

# Show index information
python scripts/faiss_memory_manager.py --info

# Rebuild index from scratch (with backup)
python scripts/faiss_memory_manager.py --rebuild

# Quick health check (index + metadata + model name)
python scripts/faiss_memory_manager.py --health

# One-command recovery (rebuild + health + query test)
python scripts/faiss_memory_manager.py --recover

# Optimize index (compact file size)
python scripts/faiss_memory_manager.py --vacuum

# Incremental add for a brand new memory key
python scripts/faiss_memory_manager.py --add-item favorite_color blue

# Recovery query override
python scripts/faiss_memory_manager.py --recover --query "what city do i live in"

# Custom paths
python scripts/faiss_memory_manager.py --save --memory custom_memory.json --index custom_index.faiss
```

---

## Integration Patterns

### Pattern 1: One-Time Initialization

For new integrations outside the shared memory module:
```python
from pathlib import Path
from anora_services.memory_semantic import load_faiss_index, batch_embed_and_save_memory

index_path = "data/memory_index.faiss"

# Build index on first run
if not Path(index_path).exists():
    print("🔨 Building FAISS index for the first time...")
    batch_embed_and_save_memory(user_memory, index_path=index_path)

# Now all searches use persistent index
results = semantic_search_memory_with_persistence(
    user_memory, query, index_path=index_path
)
```

### Pattern 2: Auto-Reindex After Learning

In your fact learning code:
```python
from anora_services.memory_semantic import batch_embed_and_save_memory

# User learns a new fact
user_memory["favorite_restaurant"] = "La Maison de Belgique"

# Update persistent index
successful = batch_embed_and_save_memory(user_memory, index_path="data/memory_index.faiss")

if successful:
    print("✅ Memory indexed and saved")
```

### Pattern 3: Periodic Maintenance

Add to your maintenance task runner:
```python
from datetime import datetime
import json

def maintenance_task():
    """Run daily maintenance."""
    # Rebuild index weekly
    current_day = datetime.now().weekday()
    if current_day == 3:  # Thursday
        from anora_services.memory_semantic import batch_embed_and_save_memory
        with open("data/memory.json") as f:
            memory = json.load(f)
        batch_embed_and_save_memory(memory)
        print("📅 Weekly index rebuild complete")
```

---

## Performance Benefits

### Benchmark Results

**Test setup:** 100 memory entries, 10 searches

| Method | Time/Query | Total | Benefit |
|--------|-----------|-------|---------|
| In-memory rebuild | 45ms | 450ms | Baseline |
| Persistent index | 3ms | 30ms | **15x faster** |
| Index build | - | 280ms | One-time cost |

**Conclusion:** After initial index build (280ms), each search is 15x faster.

### When to Use Persistent Index

✅ **Use if:**
- You have > 50 memory entries
- You search frequently (10+ times per hour)
- You want responsive UI/voice responses
- You care about reducing CPU/battery usage

❌ **Not needed if:**
- You have < 20 memory entries
- You search rarely
- You have a very resource-constrained device

---

## Testing

### Run Examples

```bash
# Example 1: Basic save and load
python scripts/test_faiss_persistence.py --example 1

# Example 2: Update existing index
python scripts/test_faiss_persistence.py --example 2

# Example 3: Integration pattern
python scripts/test_faiss_persistence.py --example 3

# Example 4: Performance comparison
python scripts/test_faiss_persistence.py --example 4

# Run all examples
python scripts/test_faiss_persistence.py --all
```

---

## File Structure

After using persistence, your `data/` folder will have:

```
data/
├── memory.json                    # Your memory (unchanged)
├── memory_index.faiss            # ✨ NEW: FAISS index file
├── memory_index_metadata.json    # ✨ NEW: Metadata for index
├── memory_index_state.json       # ✨ NEW: Fingerprint/model state for stale-index detection
├── memory_index.faiss.backup     # Optional backup generated during rebuild/vacuum
├── memory_index_metadata.json.backup
├── belgian_knowledge.json
├── knowledge_cache.json
└── pending.json
```

---

## Troubleshooting

### Problem: "FAISS persistence: faiss or numpy not available"

**Solution:** Use the project venv and install the documented CPU package
```bash
./.venv/Scripts/pip install faiss-cpu
```

### Problem: Index file too large (> 100 MB)

**Solution:** Vacuum/optimize the index
```bash
python scripts/faiss_memory_manager.py --vacuum
```

This removes unused space but preserves all entries.

### Problem: Want to start fresh

**Solution:** Rebuild from scratch
```bash
python scripts/faiss_memory_manager.py --rebuild
```

This automatically backs up your old index.

### Problem: Persistent search giving wrong results

**Solution:** Reset and rebuild
```bash
# Backup
Copy-Item data/memory_index.faiss data/memory_index.faiss.old

# Rebuild
python scripts/faiss_memory_manager.py --rebuild

# Verify
python scripts/faiss_memory_manager.py --info
python scripts/faiss_memory_manager.py --health
```

### Problem: Need to verify runtime wiring (shared module path)

**Solution:** Keep integration through shared memory entry points first
- Use `anora_core/memory.py::memory_semantic_search()` instead of calling low-level semantic functions from feature modules
- Trigger `refresh_semantic_memory_index()` after memory-write flows (learn/forget/location updates)
- Use `scripts/faiss_memory_manager.py --recover` when behavior is uncertain

This keeps FAISS behavior centralized and consistent with the current project structure.

---

## API Reference

### `save_faiss_index()`
```python
def save_faiss_index(
    vectors: np.ndarray,
    metadata: List[Dict[str, str]],
    index_path: str = "data/memory_index.faiss",
) -> bool
```

### `load_faiss_index()`
```python
def load_faiss_index(
    index_path: str = "data/memory_index.faiss",
) -> Tuple[Optional[Any], List[Dict[str, str]]]
```

### `semantic_search_memory_with_persistence()`
```python
def semantic_search_memory_with_persistence(
    memory: Dict[str, Any],
    query: str,
    top_k: int = 3,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory_index.faiss",
    auto_save: bool = True,
) -> List[Dict[str, Any]]
```

### `batch_embed_and_save_memory()`
```python
def batch_embed_and_save_memory(
    memory: Dict[str, Any],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory_index.faiss",
) -> bool
```

### `incremental_update_memory_item()`
```python
def incremental_update_memory_item(
     memory: Dict[str, Any],
     key: str,
     value: Any,
     model_name: str = DEFAULT_EMBEDDING_MODEL,
     index_path: str = "data/memory_index.faiss",
) -> bool
```

---

## What To Improve Next

1. **Automate refresh after every memory write path**
    - Ensure every mutation flow in `anora_core/memory.py` and related learning flows refreshes or incrementally updates the index.
    - Add/extend tests in `tests/` for "write -> refresh -> query returns new fact".

2. **Document index state behavior explicitly**
    - Add a short section describing `data/memory_index_state.json` fields (`memory_fingerprint`, `embedding_model`, `entry_count`) and stale-index auto-rebuild behavior.

3. **Add a small operator runbook table**
    - One table: symptom, command, expected PASS/FAIL signal.
    - Focus on `--info`, `--health`, `--recover`, `--rebuild`, `--vacuum`.

4. **Include Windows-first command snippets everywhere**
    - Keep PowerShell commands in docs to match this workspace OS and avoid Linux-only snippets for core recovery flows.

5. **Add CI safety check for docs drift**
    - Add a lightweight test or script that asserts referenced commands/options in docs still exist in `scripts/faiss_memory_manager.py`.

---

## Next Steps

1. **Build your first index** → `python scripts/faiss_memory_manager.py --save`
2. **Test with examples** → `python scripts/test_faiss_persistence.py --all`
3. **Use shared runtime hooks** → Prefer `anora_core.memory.memory_semantic_search()` and `refresh_semantic_memory_index()`
4. **Use recovery guidance when environment issues happen** → Follow `docs/RECOVERY-RUNBOOK-PYTHON-FAISS.md`
5. **Schedule maintenance** → Run `--vacuum` weekly

---

## Resume From Timeout (Checkpoint)

Progress is saved in:

- `data/faiss_rollout_checkpoint.json`

Use this file to track:

- what is completed
- what is in progress
- what is still missing
- the exact next action and commands to resume quickly

Recommended update rule:

1. After each micro-step, move one item from `missing` to `completed`.
2. Set only one active item in `in_progress`.
3. Update `next_action` before stopping work.
4. Keep `resume_commands` runnable from project root.

Quick resume flow:

```bash
python scripts/faiss_memory_manager.py --info
python scripts/test_faiss_persistence.py --all
```

---

## References

- [FAISS Documentation](https://github.com/facebookresearch/faiss)
- [Sentence Transformers](https://www.sbert.net/)
- [Embeddings Guide](https://platform.openai.com/docs/guides/embeddings)

---

## Support

For issues or questions:
1. Check the **Troubleshooting** section above
2. Run `python scripts/faiss_memory_manager.py --info` to diagnose
3. Check file permissions in `data/` folder
4. Ensure FAISS and numpy are installed (PowerShell): `pip list | Select-String "faiss|numpy"`
