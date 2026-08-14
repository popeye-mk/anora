"""Tests for E+0.8c — rebuild_knowledge_index.py.

Verifies the knowledge ingestion pipeline:
  * Preserves personal memory entries
  * Indexes all KB content
  * Indexes all seed files
  * Search returns domain-relevant results after rebuild
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_seed_file(seeds_dir: str, domain: str, entries: list) -> str:
    """Write a seed JSON file and return its path."""
    path = os.path.join(seeds_dir, f"{domain}.json")
    data = {"domain": domain, "description": f"Seed for {domain}", "entries": entries}
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


def _make_tiny_kb(db_path: str) -> None:
    """Create a minimal knowledge_base.db with a few entries."""
    import sqlite3
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS belgium_kb_content "
        "(topic TEXT, language TEXT, content TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS belgium_kb_keywords "
        "(topic TEXT, keyword TEXT)"
    )
    conn.execute(
        "INSERT INTO belgium_kb_content VALUES "
        "('Doctor Appointments', 'en', 'How to schedule a doctor in Belgium.')"
    )
    conn.execute(
        "INSERT INTO belgium_kb_keywords VALUES "
        "('Doctor Appointments', 'healthcare')"
    )
    # topics table (optional for this test — skip complex sub-tables)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS topics "
        "(topic_id INTEGER PRIMARY KEY, slug TEXT, title TEXT, content TEXT, category TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS topic_keywords (topic_id INTEGER, keyword TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS topic_languages (topic_id INTEGER, language_code TEXT)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS follow_up_questions "
        "(topic_id INTEGER, question TEXT, answer TEXT, display_order INTEGER)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS procedure_steps "
        "(topic_id INTEGER, step_number INTEGER, title TEXT, details TEXT)"
    )
    conn.execute(
        "INSERT INTO topics VALUES (1, 'test-topic', 'Test Topic', 'Test content', 'Health')"
    )
    conn.commit()
    conn.close()


# Check if FAISS + numpy + sentence-transformers are available
try:
    import numpy as np
    import faiss
    from sentence_transformers import SentenceTransformer
    _DEPS_OK = True
except Exception:
    _DEPS_OK = False

_skip_reason = "Requires numpy, faiss, and sentence-transformers"


@unittest.skipUnless(_DEPS_OK, _skip_reason)
class TestRebuildKnowledgeIndex(unittest.TestCase):
    """Integration-style tests using a temp FAISS index."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="anora_rebuild_test_")
        self.index_path = os.path.join(self.tmpdir, "memory_index.faiss")
        self.meta_path = self.index_path.replace(".faiss", "_metadata.json")
        self.state_path = self.index_path.replace(".faiss", "_state.json")

        # Create a tiny DB
        self.db_path = os.path.join(self.tmpdir, "knowledge_base.db")
        _make_tiny_kb(self.db_path)

        # Create seed files
        self.seeds_dir = os.path.join(self.tmpdir, "seeds")
        os.makedirs(self.seeds_dir)
        _make_seed_file(self.seeds_dir, "health", [
            {"id": "bp_basics", "text": "Blood pressure tracking helps monitor cardiovascular health."},
            {"id": "weight_log", "text": "Log your weight daily for trend analysis."},
        ])
        _make_seed_file(self.seeds_dir, "safety", [
            {"id": "scam_detect", "text": "Recognise common phone and email scam patterns."},
        ])

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _seed_personal_memory(self):
        """Create a FAISS index with some personal memory entries."""
        from anora_services.memory_semantic import (
            save_faiss_index, DEFAULT_EMBEDDING_MODEL, _get_model,
        )
        model = _get_model(DEFAULT_EMBEDDING_MODEL)
        personal_entries = [
            {"key": "favourite_colour", "value": "blue", "text": "favourite_colour: blue"},
            {"key": "location", "value": "Beringen", "text": "location: Beringen"},
        ]
        texts = [e["text"] for e in personal_entries]
        vectors = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
        save_faiss_index(vectors, personal_entries, self.index_path)
        return personal_entries

    def _run_rebuild(self, dry_run=False):
        """Run the rebuild with patched paths."""
        from scripts.rebuild_knowledge_index import rebuild_knowledge_index
        with patch("scripts.rebuild_knowledge_index._INDEX_PATH", self.index_path), \
             patch("scripts.index_kb_to_faiss._DB_PATH", self.db_path), \
             patch("scripts.index_kb_to_faiss._SEEDS_DIR", self.seeds_dir), \
             patch("scripts.index_kb_to_faiss._INDEX_PATH", self.index_path):
            return rebuild_knowledge_index(dry_run=dry_run, index_path=self.index_path)

    # ------------------------------------------------------------------
    # Test: preserves personal memory entries
    # ------------------------------------------------------------------
    def test_preserves_personal_memory_entries(self):
        personal = self._seed_personal_memory()
        ok = self._run_rebuild()
        self.assertTrue(ok)

        from anora_services.memory_semantic import load_faiss_index
        _, metadata = load_faiss_index(self.index_path)

        personal_keys = {e["key"] for e in personal}
        found_personal = [m for m in metadata if m["key"] in personal_keys]
        self.assertEqual(len(found_personal), len(personal),
                         "All personal memory entries must survive rebuild")

        for orig in personal:
            match = [m for m in found_personal if m["key"] == orig["key"]]
            self.assertEqual(len(match), 1)
            self.assertEqual(match[0]["value"], orig["value"])

    # ------------------------------------------------------------------
    # Test: indexes all KB content
    # ------------------------------------------------------------------
    def test_indexes_all_kb_content(self):
        ok = self._run_rebuild()
        self.assertTrue(ok)

        from anora_services.memory_semantic import load_faiss_index
        _, metadata = load_faiss_index(self.index_path)

        kb_entries = [m for m in metadata if m["key"].startswith("kb:")]
        # We inserted 1 belgium_kb_content row + 1 topic → at least 2 kb entries
        self.assertGreaterEqual(len(kb_entries), 2,
                                "KB content must be present in index")

    # ------------------------------------------------------------------
    # Test: indexes all seed files
    # ------------------------------------------------------------------
    def test_indexes_all_seed_files(self):
        ok = self._run_rebuild()
        self.assertTrue(ok)

        from anora_services.memory_semantic import load_faiss_index
        _, metadata = load_faiss_index(self.index_path)

        seed_entries = [m for m in metadata if m["key"].startswith("seed:")]
        # 2 health seeds + 1 safety seed = 3
        self.assertEqual(len(seed_entries), 3,
                         "All seed entries must be indexed")

        domains = {m["key"].split(":")[1] for m in seed_entries}
        self.assertIn("health", domains)
        self.assertIn("safety", domains)

    # ------------------------------------------------------------------
    # Test: search returns domain-relevant results
    # ------------------------------------------------------------------
    def test_search_returns_domain_relevant_results(self):
        ok = self._run_rebuild()
        self.assertTrue(ok)

        from anora_services.memory_semantic import load_faiss_index, _get_model, DEFAULT_EMBEDDING_MODEL
        index, metadata = load_faiss_index(self.index_path)
        self.assertIsNotNone(index)

        model = _get_model(DEFAULT_EMBEDDING_MODEL)
        # Search for health-related content
        qvec = model.encode(
            ["blood pressure cardiovascular"],
            convert_to_numpy=True,
            normalize_embeddings=True,
        )
        distances, indices = index.search(qvec.astype("float32"), 3)
        top_key = metadata[indices[0][0]]["key"]
        self.assertTrue(
            top_key.startswith("seed:health:") or top_key.startswith("kb:"),
            f"Health query should return health/kb content, got {top_key}",
        )

    # ------------------------------------------------------------------
    # Test: old kb/seed entries are replaced on second rebuild
    # ------------------------------------------------------------------
    def test_rebuild_replaces_old_knowledge(self):
        ok1 = self._run_rebuild()
        self.assertTrue(ok1)

        from anora_services.memory_semantic import load_faiss_index
        _, meta1 = load_faiss_index(self.index_path)
        count1 = len(meta1)

        # Rebuild again — total should stay the same (not double)
        ok2 = self._run_rebuild()
        self.assertTrue(ok2)
        _, meta2 = load_faiss_index(self.index_path)
        self.assertEqual(len(meta2), count1,
                         "Rebuild must replace, not duplicate, knowledge entries")

    # ------------------------------------------------------------------
    # Test: dry run writes nothing
    # ------------------------------------------------------------------
    def test_dry_run_writes_nothing(self):
        self._seed_personal_memory()
        from anora_services.memory_semantic import load_faiss_index
        _, meta_before = load_faiss_index(self.index_path)

        ok = self._run_rebuild(dry_run=True)
        self.assertTrue(ok)

        _, meta_after = load_faiss_index(self.index_path)
        self.assertEqual(len(meta_after), len(meta_before),
                         "Dry run must not change the index")

    # ------------------------------------------------------------------
    # Test: state file updated after rebuild
    # ------------------------------------------------------------------
    def test_state_file_updated(self):
        ok = self._run_rebuild()
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(self.state_path))

        with open(self.state_path, "r", encoding="utf-8") as fh:
            state = json.load(fh)
        self.assertIn("kb_entry_count", state)
        self.assertIn("seed_entry_count", state)
        self.assertIn("personal_entry_count", state)
        self.assertGreater(state["kb_entry_count"], 0)
        self.assertGreater(state["seed_entry_count"], 0)


@unittest.skipUnless(_DEPS_OK, _skip_reason)
class TestPrintIndexStats(unittest.TestCase):
    """Test the --stats helper."""

    def test_stats_no_index(self):
        from scripts.rebuild_knowledge_index import print_index_stats
        result = print_index_stats("/nonexistent/path.faiss")
        self.assertFalse(result)


class TestConfigKey(unittest.TestCase):
    """Verify knowledge_index_auto_rebuild exists in CONFIG_SCHEMA."""

    def test_config_schema_has_key(self):
        from anora_core.config.schema import CONFIG_SCHEMA
        self.assertIn("knowledge_index_auto_rebuild", CONFIG_SCHEMA)
        meta = CONFIG_SCHEMA["knowledge_index_auto_rebuild"]
        self.assertEqual(meta["default"], False)
        self.assertEqual(meta["type"], "bool")

    def test_config_json_has_key(self):
        config_path = os.path.join(ROOT, "data", "anora_config.json")
        with open(config_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertIn("knowledge_index_auto_rebuild", cfg)
        self.assertFalse(cfg["knowledge_index_auto_rebuild"])


if __name__ == "__main__":
    unittest.main()
