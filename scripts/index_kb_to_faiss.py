#!/usr/bin/env python3
"""Index knowledge_base.db content into the FAISS memory index.

E+0.8a — Reads all Belgium KB content, topics, follow-up questions and
procedure steps from the SQLite knowledge base, embeds them using the same
SentenceTransformer model used for personal memories, and merges them into
the existing FAISS index.

Usage:
    python scripts/index_kb_to_faiss.py           # index KB into FAISS
    python scripts/index_kb_to_faiss.py --dry-run  # show what would be indexed
    python scripts/index_kb_to_faiss.py --verify   # verify KB entries in index
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Tuple

_PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, _PROJECT_ROOT)

_logger = logging.getLogger(__name__)

# Paths
_DB_PATH = os.path.join(_PROJECT_ROOT, "data", "knowledge", "knowledge_base.db")
if not os.path.isfile(_DB_PATH):
    _DB_PATH = os.path.join(_PROJECT_ROOT, "data", "knowledge_base.db")

_INDEX_PATH = os.path.join(_PROJECT_ROOT, "data", "memory", "memory_index.faiss")
_META_PATH = _INDEX_PATH.replace(".faiss", "_metadata.json")
_STATE_PATH = _INDEX_PATH.replace(".faiss", "_state.json")


def _safe_print(msg: str) -> None:
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        msg.encode(encoding)
        print(msg)
    except Exception:
        print(msg.encode("ascii", "replace").decode("ascii"))


# ---------------------------------------------------------------------------
# 1. Read knowledge_base.db
# ---------------------------------------------------------------------------

def _read_belgium_kb_content(conn: sqlite3.Connection) -> List[Dict[str, str]]:
    """Read all rows from belgium_kb_content, join keywords per topic."""
    rows = conn.execute(
        "SELECT topic, language, content FROM belgium_kb_content"
    ).fetchall()

    # Build keyword map: topic -> [keywords]
    kw_rows = conn.execute(
        "SELECT topic, keyword FROM belgium_kb_keywords"
    ).fetchall()
    kw_map: Dict[str, List[str]] = {}
    for topic, keyword in kw_rows:
        kw_map.setdefault(topic, []).append(keyword)

    entries: List[Dict[str, str]] = []
    for topic, language, content in rows:
        # Normalise language to short code
        lang_code = _lang_code(language)
        # Build a slug from the topic name
        slug = topic.lower().replace(" ", "-")
        key = f"kb:{slug}:{lang_code}"

        # Prepend topic keywords to text for better matching
        keywords = kw_map.get(topic, [])
        kw_str = ", ".join(keywords) if keywords else ""
        text = f"{topic} ({kw_str}): {content}" if kw_str else f"{topic}: {content}"

        entries.append({"key": key, "value": content, "text": text})

    return entries


def _read_topics_with_details(conn: sqlite3.Connection) -> List[Dict[str, str]]:
    """Read topics table with follow_up_questions and procedure_steps."""
    topics = conn.execute(
        "SELECT topic_id, slug, title, content, category FROM topics"
    ).fetchall()

    # Keywords per topic
    kw_rows = conn.execute(
        "SELECT topic_id, keyword FROM topic_keywords"
    ).fetchall()
    kw_map: Dict[int, List[str]] = {}
    for tid, keyword in kw_rows:
        kw_map.setdefault(tid, []).append(keyword)

    # Languages per topic
    lang_rows = conn.execute(
        "SELECT topic_id, language_code FROM topic_languages"
    ).fetchall()
    lang_map: Dict[int, List[str]] = {}
    for tid, lang_code in lang_rows:
        lang_map.setdefault(tid, []).append(lang_code)

    # Follow-up questions
    fq_rows = conn.execute(
        "SELECT topic_id, question, answer FROM follow_up_questions "
        "ORDER BY topic_id, display_order"
    ).fetchall()
    fq_map: Dict[int, List[Tuple[str, str]]] = {}
    for tid, question, answer in fq_rows:
        fq_map.setdefault(tid, []).append((question, answer))

    # Procedure steps
    ps_rows = conn.execute(
        "SELECT topic_id, step_number, title, details FROM procedure_steps "
        "ORDER BY topic_id, step_number"
    ).fetchall()
    ps_map: Dict[int, List[Tuple[int, str, str]]] = {}
    for tid, step_num, title, details in ps_rows:
        ps_map.setdefault(tid, []).append((step_num, title, details))

    entries: List[Dict[str, str]] = []

    for topic_id, slug, title, content, category in topics:
        keywords = kw_map.get(topic_id, [])
        kw_str = ", ".join(keywords) if keywords else ""
        langs = lang_map.get(topic_id, ["en"])

        # Main topic entry
        key = f"kb:topic:{slug}"
        text = (
            f"[{category}] {title} ({kw_str}): {content}"
            if kw_str
            else f"[{category}] {title}: {content}"
        )
        entries.append({"key": key, "value": content, "text": text})

        # Follow-up Q&A entries
        for question, answer in fq_map.get(topic_id, []):
            fq_key = f"kb:fq:{slug}"
            fq_text = f"[{category}] {title} - Q: {question} A: {answer}"
            entries.append({"key": fq_key, "value": answer, "text": fq_text})

        # Procedure step entries
        steps = ps_map.get(topic_id, [])
        if steps:
            # Combine all steps into one entry per topic for cohesion
            steps_text_parts = [
                f"Step {sn}: {st} - {sd}" for sn, st, sd in steps
            ]
            steps_combined = "; ".join(steps_text_parts)
            ps_key = f"kb:steps:{slug}"
            ps_text = f"[{category}] {title} - Procedure: {steps_combined}"
            entries.append({
                "key": ps_key,
                "value": steps_combined,
                "text": ps_text,
            })

    return entries


def _lang_code(language: str) -> str:
    """Map language name/code to short code."""
    lang = language.strip().lower()
    mapping = {
        "english": "en", "en": "en",
        "dutch": "nl", "nl": "nl", "nederlands": "nl",
        "french": "fr", "fr": "fr", "français": "fr", "francais": "fr",
    }
    return mapping.get(lang, lang[:2] if lang else "en")


# ---------------------------------------------------------------------------
# 1b. Read domain-specific seed knowledge files
# ---------------------------------------------------------------------------

_SEEDS_DIR = os.path.join(_PROJECT_ROOT, "data", "knowledge", "seeds")


def read_all_seed_entries(seeds_dir: str = _SEEDS_DIR) -> List[Dict[str, str]]:
    """Read all seed JSON files from *seeds_dir* and return FAISS-ready entries.

    Each seed file contains a ``domain`` string and an ``entries`` list.
    Each entry has an ``id`` and ``text``.  The resulting metadata key is
    ``seed:<domain>:<id>`` so seed entries can be distinguished from personal
    memories and Belgium KB content.
    """
    if not os.path.isdir(seeds_dir):
        _safe_print(f"  No seeds directory found at {seeds_dir} — skipping.")
        return []

    entries: List[Dict[str, str]] = []
    for filename in sorted(os.listdir(seeds_dir)):
        if not filename.endswith(".json"):
            continue
        filepath = os.path.join(seeds_dir, filename)
        try:
            with open(filepath, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            _safe_print(f"  WARNING: Could not read seed file {filename}: {exc}")
            continue

        domain = data.get("domain", filename.replace(".json", ""))
        description = data.get("description", "")
        seed_entries = data.get("entries", [])

        for item in seed_entries:
            entry_id = item.get("id", "")
            text = item.get("text", "")
            if not text:
                continue
            key = f"seed:{domain}:{entry_id}"
            # Prepend domain label for better embedding context
            labelled_text = f"[{domain}] {text}"
            entries.append({"key": key, "value": text, "text": labelled_text})

    return entries


def read_all_kb_entries(db_path: str = _DB_PATH) -> List[Dict[str, str]]:
    """Read all knowledge base entries from SQLite, ready for embedding."""
    if not os.path.isfile(db_path):
        _safe_print(f"ERROR: Knowledge base not found: {db_path}")
        return []

    conn = sqlite3.connect(db_path)
    try:
        entries: List[Dict[str, str]] = []

        # Belgium KB content (126 entries across 3 languages)
        entries.extend(_read_belgium_kb_content(conn))

        # Topics with follow-ups and procedure steps
        entries.extend(_read_topics_with_details(conn))

        return entries
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Merge into existing FAISS index
# ---------------------------------------------------------------------------

def _load_existing_index() -> Tuple[Optional[Any], List[Dict[str, str]]]:
    """Load the existing FAISS index and metadata."""
    from anora_services.memory_semantic import load_faiss_index
    return load_faiss_index(_INDEX_PATH)


def _remove_kb_and_seed_entries(metadata: List[Dict[str, str]]) -> List[int]:
    """Return indices of entries that are neither KB nor seed (entries to keep)."""
    keep_indices = []
    for i, entry in enumerate(metadata):
        key = entry.get("key", "")
        if not key.startswith("kb:") and not key.startswith("seed:"):
            keep_indices.append(i)
    return keep_indices


# Keep old name as alias for backward compatibility
_remove_kb_entries = _remove_kb_and_seed_entries


def index_kb_to_faiss(dry_run: bool = False) -> bool:
    """Main function: read KB, embed, merge into FAISS index."""
    import numpy as np
    import faiss as faiss_lib
    from anora_services.memory_semantic import (
        DEFAULT_EMBEDDING_MODEL,
        load_faiss_index,
        save_faiss_index,
        _get_model,
        _save_index_state,
        _PERSISTENT_INDEX_CACHE,
    )

    # Step 1: Read KB entries
    _safe_print(f"Reading knowledge base from {_DB_PATH}...")
    kb_entries = read_all_kb_entries()
    _safe_print(f"  Found {len(kb_entries)} KB entries to index.")

    # Step 1b: Read seed knowledge entries
    _safe_print(f"Reading seed knowledge from {_SEEDS_DIR}...")
    seed_entries = read_all_seed_entries()
    _safe_print(f"  Found {len(seed_entries)} seed entries to index.")

    knowledge_entries = kb_entries + seed_entries
    if not knowledge_entries:
        _safe_print("ERROR: No KB or seed entries found.")
        return False

    if dry_run:
        _safe_print("\n--- DRY RUN: entries that would be indexed ---")
        for entry in knowledge_entries:
            _safe_print(f"  {entry['key']}: {entry['text'][:80]}...")
        _safe_print(f"\nTotal: {len(knowledge_entries)} entries "
                    f"({len(kb_entries)} KB + {len(seed_entries)} seed) "
                    f"(dry run, nothing written)")
        return True

    # Step 2: Load existing FAISS index
    existing_index, existing_meta = load_faiss_index(_INDEX_PATH)

    # Step 3: Separate personal memory entries from old KB/seed entries
    keep_indices = _remove_kb_and_seed_entries(existing_meta)
    replaced = len(existing_meta) - len(keep_indices)
    _safe_print(
        f"  Existing index: {len(existing_meta)} entries "
        f"({replaced} old KB/seed entries will be replaced, "
        f"{len(keep_indices)} personal entries preserved)"
    )

    # Step 4: Load embedding model
    _safe_print(f"  Loading embedding model: {DEFAULT_EMBEDDING_MODEL}...")
    model = _get_model(DEFAULT_EMBEDDING_MODEL)
    if model is None:
        _safe_print("ERROR: Could not load embedding model.")
        return False

    # Step 5: Extract existing personal memory vectors
    personal_vectors = None
    personal_meta: List[Dict[str, str]] = []
    if existing_index is not None and keep_indices:
        # Reconstruct vectors from existing index
        n_existing = existing_index.ntotal
        all_old_vectors = np.zeros(
            (n_existing, existing_index.d), dtype="float32"
        )
        for i in range(n_existing):
            all_old_vectors[i] = existing_index.reconstruct(i)

        personal_vectors = all_old_vectors[keep_indices]
        personal_meta = [existing_meta[i] for i in keep_indices]

    # Step 6: Embed knowledge entries (KB + seeds)
    _safe_print(f"  Embedding {len(knowledge_entries)} knowledge entries "
                f"({len(kb_entries)} KB + {len(seed_entries)} seed)...")
    knowledge_texts = [entry["text"] for entry in knowledge_entries]
    knowledge_vectors = model.encode(
        knowledge_texts,
        convert_to_numpy=True,
        normalize_embeddings=True,
        batch_size=64,
        show_progress_bar=False,
    )

    # Step 7: Combine personal + knowledge vectors and metadata
    if personal_vectors is not None and len(personal_vectors) > 0:
        combined_vectors = np.vstack([personal_vectors, knowledge_vectors]).astype("float32")
        combined_meta = personal_meta + knowledge_entries
    else:
        combined_vectors = knowledge_vectors.astype("float32")
        combined_meta = list(knowledge_entries)

    _safe_print(
        f"  Combined index: {len(combined_meta)} entries "
        f"({len(personal_meta)} personal + {len(kb_entries)} KB + {len(seed_entries)} seed)"
    )

    # Step 8: Save the merged index
    _safe_print("  Saving FAISS index...")
    saved = save_faiss_index(combined_vectors, combined_meta, _INDEX_PATH)
    if not saved:
        _safe_print("ERROR: Failed to save FAISS index.")
        return False

    # Step 9: Update state file with a synthetic fingerprint
    # Use a fingerprint that includes KB content so validation can detect staleness
    import hashlib
    fp_data = json.dumps(
        {e["key"]: e["value"][:50] for e in combined_meta},
        sort_keys=True,
        separators=(",", ":"),
    )
    fingerprint = hashlib.sha256(fp_data.encode("utf-8")).hexdigest()
    _save_index_state(_INDEX_PATH, {
        "memory_fingerprint": fingerprint,
        "embedding_model": DEFAULT_EMBEDDING_MODEL,
        "entry_count": len(combined_meta),
        "kb_entry_count": len(kb_entries),
        "seed_entry_count": len(seed_entries),
        "personal_entry_count": len(personal_meta),
    })

    # Invalidate in-process cache
    cache_key = f"{_INDEX_PATH}|{DEFAULT_EMBEDDING_MODEL}"
    _PERSISTENT_INDEX_CACHE.pop(cache_key, None)

    _safe_print(f"\nDone! FAISS index now has {len(combined_meta)} entries.")
    _safe_print(f"  Personal memories: {len(personal_meta)}")
    _safe_print(f"  KB entries:        {len(kb_entries)}")
    _safe_print(f"  Seed entries:      {len(seed_entries)}")
    return True


# ---------------------------------------------------------------------------
# 3. Verify KB entries are searchable
# ---------------------------------------------------------------------------

def verify_kb_in_index() -> bool:
    """Verify that KB content is in the FAISS index and searchable."""
    from anora_services.memory_semantic import load_faiss_index, _get_model, DEFAULT_EMBEDDING_MODEL
    import numpy as np

    _safe_print("Loading FAISS index...")
    index, metadata = load_faiss_index(_INDEX_PATH)
    if index is None:
        _safe_print("ERROR: No FAISS index found.")
        return False

    kb_count = sum(1 for m in metadata if m.get("key", "").startswith("kb:"))
    seed_count = sum(1 for m in metadata if m.get("key", "").startswith("seed:"))
    personal_count = len(metadata) - kb_count - seed_count
    _safe_print(f"  Total entries: {len(metadata)}")
    _safe_print(f"  KB entries:    {kb_count}")
    _safe_print(f"  Seed entries:  {seed_count}")
    _safe_print(f"  Personal:      {personal_count}")

    if kb_count == 0 and seed_count == 0:
        _safe_print("ERROR: No KB or seed entries found in FAISS index. Run indexing first.")
        return False

    # Test search queries
    model = _get_model(DEFAULT_EMBEDDING_MODEL)
    if model is None:
        _safe_print("ERROR: Could not load embedding model.")
        return False

    test_queries = [
        # Belgium KB queries
        ("doctor appointment", "kb:"),
        ("pharmacy on call", "kb:"),
        ("garbage collection", "kb:"),
        ("tax deadline Belgium", "kb:"),
        ("Belgian school holidays by community autumn carnival", "kb:"),
        ("municipality registration", "kb:"),
        ("healthcare Belgium", "kb:"),
        ("bank account opening", "kb:"),
        # Seed domain queries (one per domain)
        ("blood pressure tracking vitals", "seed:health:"),
        ("scam detection emergency help", "seed:safety:"),
        ("medication management elderly", "seed:care:"),
        ("turn on lights Home Assistant", "seed:smart_home:"),
        ("encryption vault documents", "seed:privacy:"),
        ("task reminder notes", "seed:workflow:"),
        ("remember recall forget memory", "seed:memory:"),
        ("conversation history language", "seed:conversation:"),
        ("Anora response tones warm conversational encouragement", "seed:profile:"),
    ]

    _safe_print("\nSearch verification:")
    all_ok = True
    for query, expected_prefix in test_queries:
        qvec = model.encode([query], convert_to_numpy=True, normalize_embeddings=True)
        distances, indices = index.search(qvec.astype("float32"), 3)

        top_key = metadata[indices[0][0]]["key"] if indices[0][0] >= 0 else "N/A"
        top_score = float(distances[0][0])
        is_kb = top_key.startswith(expected_prefix)

        status = "OK" if is_kb else "MISS"
        if not is_kb:
            all_ok = False
        _safe_print(
            f"  [{status}] \"{query}\" -> {top_key} (score={top_score:.3f})"
        )

    if all_ok:
        _safe_print("\nAll verification queries return KB content.")
    else:
        _safe_print("\nSome queries did not return KB content as top result.")
    return all_ok


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(
        description="Index knowledge_base.db content into FAISS memory index"
    )
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Show what would be indexed without writing anything",
    )
    parser.add_argument(
        "--verify", action="store_true",
        help="Verify KB entries are present and searchable in FAISS index",
    )
    args = parser.parse_args()

    if args.verify:
        return 0 if verify_kb_in_index() else 1

    return 0 if index_kb_to_faiss(dry_run=args.dry_run) else 1


if __name__ == "__main__":
    sys.exit(main())
