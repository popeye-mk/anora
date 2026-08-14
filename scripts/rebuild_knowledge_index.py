#!/usr/bin/env python3
"""Rebuild the FAISS knowledge index without losing personal memories.

E+0.8c — Knowledge ingestion pipeline.  Re-indexes all knowledge_base.db
content (E+0.8a) and seed files from data/knowledge/seeds/ (E+0.8b) into
the FAISS memory index.  Personal memory entries (keys that do NOT start
with ``kb:`` or ``seed:``) are preserved unchanged.

Usage:
    python scripts/rebuild_knowledge_index.py            # full rebuild
    python scripts/rebuild_knowledge_index.py --dry-run  # preview only
    python scripts/rebuild_knowledge_index.py --verify   # check result
    python scripts/rebuild_knowledge_index.py --stats    # print counts
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, _PROJECT_ROOT)

_logger = logging.getLogger(__name__)

_INDEX_PATH = os.path.join(_PROJECT_ROOT, "data", "memory", "memory_index.faiss")
_META_PATH = _INDEX_PATH.replace(".faiss", "_metadata.json")
_STATE_PATH = _INDEX_PATH.replace(".faiss", "_state.json")


def _safe_print(msg: str) -> None:
    """Print safely even on terminals that choke on Unicode."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        msg.encode(encoding)
        print(msg)
    except Exception:
        print(msg.encode("ascii", "replace").decode("ascii"))


# ---------------------------------------------------------------------------
# Core rebuild
# ---------------------------------------------------------------------------

def rebuild_knowledge_index(
    *,
    dry_run: bool = False,
    index_path: str = _INDEX_PATH,
) -> bool:
    """Clear kb:/seed: entries, re-index KB + seeds, keep personal memories.

    Returns ``True`` on success, ``False`` on error.
    """
    # Reuse the heavy lifting from index_kb_to_faiss which already:
    #  - reads knowledge_base.db
    #  - reads all seed JSON files
    #  - strips old kb:/seed: entries from the existing index
    #  - preserves personal memory vectors
    #  - embeds new knowledge entries
    #  - merges and saves
    from scripts.index_kb_to_faiss import (
        read_all_kb_entries,
        read_all_seed_entries,
        _SEEDS_DIR,
        _DB_PATH,
    )
    from anora_services.memory_semantic import (
        DEFAULT_EMBEDDING_MODEL,
        load_faiss_index,
        save_faiss_index,
        _get_model,
        _save_index_state,
        _PERSISTENT_INDEX_CACHE,
    )
    import numpy as np

    meta_path = index_path.replace(".faiss", "_metadata.json")

    start = time.perf_counter()

    # 1. Read knowledge sources
    _safe_print("Step 1/5: Reading knowledge_base.db ...")
    kb_entries = read_all_kb_entries(_DB_PATH)
    _safe_print(f"          {len(kb_entries)} KB entries found.")

    _safe_print("Step 2/5: Reading seed files ...")
    seed_entries = read_all_seed_entries(_SEEDS_DIR)
    _safe_print(f"          {len(seed_entries)} seed entries found.")

    knowledge_entries = kb_entries + seed_entries
    if not knowledge_entries:
        _safe_print("ERROR: No KB or seed entries to index.")
        return False

    if dry_run:
        _safe_print("\n--- DRY RUN ---")
        _safe_print(f"Would index {len(kb_entries)} KB + {len(seed_entries)} seed entries.")

        # Show what personal entries would be kept
        _, existing_meta = load_faiss_index(index_path)
        personal = [m for m in existing_meta
                     if not m.get("key", "").startswith(("kb:", "seed:"))]
        _safe_print(f"Would preserve {len(personal)} personal memory entries.")
        _safe_print("Nothing written.")
        return True

    # 3. Load existing index, separate personal entries
    _safe_print("Step 3/5: Loading existing index, preserving personal memories ...")
    existing_index, existing_meta = load_faiss_index(index_path)

    personal_vectors = None
    personal_meta: List[Dict[str, str]] = []

    if existing_index is not None and existing_meta:
        keep_indices = [
            i for i, m in enumerate(existing_meta)
            if not m.get("key", "").startswith(("kb:", "seed:"))
        ]
        old_kb_seed = len(existing_meta) - len(keep_indices)
        _safe_print(f"          Removing {old_kb_seed} old kb/seed entries.")
        _safe_print(f"          Preserving {len(keep_indices)} personal entries.")

        if keep_indices:
            n = existing_index.ntotal
            all_vecs = np.zeros((n, existing_index.d), dtype="float32")
            for i in range(n):
                all_vecs[i] = existing_index.reconstruct(i)
            personal_vectors = all_vecs[keep_indices]
            personal_meta = [existing_meta[i] for i in keep_indices]
    else:
        _safe_print("          No existing index — starting fresh.")

    # 4. Embed new knowledge entries
    _safe_print("Step 4/5: Embedding knowledge entries ...")
    model = _get_model(DEFAULT_EMBEDDING_MODEL)
    if model is None:
        _safe_print("ERROR: Could not load embedding model.")
        return False

    texts = [e["text"] for e in knowledge_entries]
    knowledge_vectors = model.encode(
        texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
        batch_size=64,
        show_progress_bar=False,
    )

    # Combine personal + knowledge
    if personal_vectors is not None and len(personal_vectors) > 0:
        combined_vectors = np.vstack([personal_vectors, knowledge_vectors]).astype("float32")
        combined_meta = personal_meta + knowledge_entries
    else:
        combined_vectors = knowledge_vectors.astype("float32")
        combined_meta = list(knowledge_entries)

    # 5. Save
    _safe_print("Step 5/5: Saving FAISS index ...")
    saved = save_faiss_index(combined_vectors, combined_meta, index_path)
    if not saved:
        _safe_print("ERROR: Failed to save FAISS index.")
        return False

    # Update state file
    import hashlib
    fp_data = json.dumps(
        {e["key"]: e["value"][:50] for e in combined_meta},
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(fp_data.encode("utf-8")).hexdigest()
    _save_index_state(index_path, {
        "memory_fingerprint": fingerprint,
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
        "entry_count": len(combined_meta),
        "kb_entry_count": len(kb_entries),
        "seed_entry_count": len(seed_entries),
        "personal_entry_count": len(personal_meta),
    })

    # Invalidate in-process cache
    cache_key = f"{index_path}|{DEFAULT_EMBEDDING_MODEL}"
    _PERSISTENT_INDEX_CACHE.pop(cache_key, None)

    elapsed = time.perf_counter() - start
    _safe_print(f"\nDone in {elapsed:.1f}s.")
    _safe_print(f"  Personal memories: {len(personal_meta)}")
    _safe_print(f"  KB entries:        {len(kb_entries)}")
    _safe_print(f"  Seed entries:      {len(seed_entries)}")
    _safe_print(f"  Total:             {len(combined_meta)}")
    return True


# ---------------------------------------------------------------------------
# Stats / verify
# ---------------------------------------------------------------------------

def print_index_stats(index_path: str = _INDEX_PATH) -> bool:
    """Print a breakdown of what's in the FAISS index."""
    from anora_services.memory_semantic import load_faiss_index

    index, metadata = load_faiss_index(index_path)
    if index is None:
        _safe_print("No FAISS index found.")
        return False

    kb = [m for m in metadata if m.get("key", "").startswith("kb:")]
    seed = [m for m in metadata if m.get("key", "").startswith("seed:")]
    personal = [m for m in metadata
                if not m.get("key", "").startswith(("kb:", "seed:"))]

    _safe_print(f"FAISS index: {index_path}")
    _safe_print(f"  Total entries:     {len(metadata)}")
    _safe_print(f"  Personal memories: {len(personal)}")
    _safe_print(f"  KB entries:        {len(kb)}")
    _safe_print(f"  Seed entries:      {len(seed)}")

    # Breakdown by seed domain
    if seed:
        domains: Dict[str, int] = {}
        for m in seed:
            parts = m["key"].split(":")
            domain = parts[1] if len(parts) >= 2 else "unknown"
            domains[domain] = domains.get(domain, 0) + 1
        _safe_print("  Seed domains:")
        for d, cnt in sorted(domains.items()):
            _safe_print(f"    {d}: {cnt}")

    return True


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild FAISS knowledge index (KB + seeds), preserving personal memories"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Preview what would happen without writing anything",
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="Verify KB/seed entries are searchable (delegates to index_kb_to_faiss --verify)",
    )
    parser.add_argument(
        "--stats", action="store_true",
        help="Print index content breakdown",
    )
    args = parser.parse_args()

    if args.stats:
        return 0 if print_index_stats() else 1

    if args.verify:
        from scripts.index_kb_to_faiss import verify_kb_in_index
        return 0 if verify_kb_in_index() else 1

    return 0 if rebuild_knowledge_index(dry_run=args.dry_run) else 1


if __name__ == "__main__":
    sys.exit(main())
