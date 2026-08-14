"""Tests for procedural memory CRUD and validate_critical_memory_files recovery."""

import json
import os
import tempfile
import unittest
from unittest.mock import patch, MagicMock

# ── Fake runtime for procedural CRUD tests ──────────────────────────────

_fake_store: dict = {}
_audit_log: list = []


def _fake_load_json(path, default):
    return dict(_fake_store)


def _fake_save_json(path, data):
    _fake_store.clear()
    _fake_store.update(data)


def _fake_audit(event):
    _audit_log.append(event)


def _fake_now_ts():
    return "2026-04-01T12:00:00Z"


def _fake_data_path(p):
    return p


_FAKE_CFG = {
    "memory_file": "data/memory.json",
    "memory_procedural_file": "data/memory/memory_procedural.json",
    "memory_episodic_file": "data/memory/memory_episodic.json",
    "semantic_memory_enabled": False,
}


def _mock_runtime():
    state = {"CFG": _FAKE_CFG, "DEFAULT_MEMORY_FACTS": {}}
    deps = {
        "audit": _fake_audit,
        "data_path": _fake_data_path,
        "load_json": _fake_load_json,
        "now_ts": _fake_now_ts,
        "save_json": _fake_save_json,
    }
    return state, deps


# ── Procedural CRUD tests ───────────────────────────────────────────────

@patch("anora_core.memory.store._runtime", _mock_runtime)
class TestProceduralMemory(unittest.TestCase):
    """Unit tests for procedural memory CRUD."""

    def setUp(self):
        _fake_store.clear()
        _audit_log.clear()

    def test_set_and_get_round_trip(self):
        from anora_core.memory.store import procedural_set, procedural_get

        proc = procedural_set("morning_routine", "Daily morning tasks", ["check email", "review calendar"])
        self.assertEqual(proc["name"], "morning_routine")
        self.assertEqual(proc["description"], "Daily morning tasks")
        self.assertEqual(proc["steps"], ["check email", "review calendar"])
        self.assertEqual(proc["source"], "learned")
        self.assertEqual(proc["created"], "2026-04-01T12:00:00Z")

        fetched = procedural_get("morning_routine")
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["name"], "morning_routine")

    def test_get_missing_returns_none(self):
        from anora_core.memory.store import procedural_get

        self.assertIsNone(procedural_get("nonexistent"))

    def test_set_overwrites_preserves_created(self):
        from anora_core.memory.store import procedural_set, procedural_get

        procedural_set("routine", "v1", ["step1"])
        # Simulate time passing by checking the updated field
        procedural_set("routine", "v2", ["step1", "step2"])
        fetched = procedural_get("routine")
        self.assertEqual(fetched["description"], "v2")
        self.assertEqual(fetched["steps"], ["step1", "step2"])
        # created timestamp should be preserved from first set
        self.assertEqual(fetched["created"], "2026-04-01T12:00:00Z")

    def test_all_returns_full_dict(self):
        from anora_core.memory.store import procedural_set, procedural_all

        procedural_set("a", "Proc A", ["s1"])
        procedural_set("b", "Proc B", ["s2"])
        result = procedural_all()
        self.assertEqual(len(result), 2)
        self.assertIn("a", result)
        self.assertIn("b", result)

    def test_delete_existing(self):
        from anora_core.memory.store import procedural_set, procedural_delete, procedural_get

        procedural_set("tmp", "Temporary", ["do thing"])
        deleted = procedural_delete("tmp")
        self.assertTrue(deleted)
        self.assertIsNone(procedural_get("tmp"))

    def test_delete_missing_returns_false(self):
        from anora_core.memory.store import procedural_delete

        self.assertFalse(procedural_delete("nonexistent"))

    def test_search_matches_name(self):
        from anora_core.memory.store import procedural_set, procedural_search

        procedural_set("morning_routine", "Wake up tasks", ["alarm", "coffee"])
        procedural_set("backup_files", "Backup procedure", ["copy", "verify"])

        results = procedural_search("morning")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "morning_routine")

    def test_search_matches_description(self):
        from anora_core.memory.store import procedural_set, procedural_search

        procedural_set("proc1", "How to deploy the server", ["build", "push"])
        results = procedural_search("deploy")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["name"], "proc1")

    def test_search_respects_limit(self):
        from anora_core.memory.store import procedural_set, procedural_search

        for i in range(10):
            procedural_set(f"task_{i}", f"task description {i}", [f"step {i}"])

        results = procedural_search("task", limit=3)
        self.assertEqual(len(results), 3)

    def test_search_no_match_returns_empty(self):
        from anora_core.memory.store import procedural_set, procedural_search

        procedural_set("routine", "Morning routine", ["wake up"])
        results = procedural_search("nonexistent_xyz")
        self.assertEqual(results, [])

    def test_set_audits_event(self):
        from anora_core.memory.store import procedural_set

        procedural_set("x", "desc", ["s"], triggered_by="test")
        types = [e["type"] for e in _audit_log]
        self.assertIn("procedural_set", types)

    def test_delete_audits_event(self):
        from anora_core.memory.store import procedural_set, procedural_delete

        procedural_set("x", "desc", ["s"])
        _audit_log.clear()
        procedural_delete("x")
        types = [e["type"] for e in _audit_log]
        self.assertIn("procedural_delete", types)


# ── Validation / recovery tests ─────────────────────────────────────────

class TestValidateMemoryJsonFile(unittest.TestCase):
    """Tests for _validate_memory_json_file — corrupt file recovery."""

    def test_valid_json_dict_returns_data(self):
        from anora_core.memory.store import _validate_memory_json_file

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump({"user_name": "Alice"}, f)
            path = f.name
        try:
            result = _validate_memory_json_file(path, _fake_audit)
            self.assertEqual(result, {"user_name": "Alice"})
        finally:
            os.unlink(path)

    def test_missing_file_creates_empty(self):
        from anora_core.memory.store import _validate_memory_json_file

        path = os.path.join(tempfile.mkdtemp(), "missing.json")
        _audit_log.clear()
        try:
            result = _validate_memory_json_file(path, _fake_audit)
            self.assertEqual(result, {})
            # File should now exist with empty dict
            with open(path, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), {})
            types = [e["type"] for e in _audit_log]
            self.assertIn("memory_file_initialized", types)
        finally:
            if os.path.exists(path):
                os.unlink(path)

    def test_corrupt_file_renamed_and_reinitialized(self):
        from anora_core.memory.store import _validate_memory_json_file

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
            f.write("{invalid json content!!")
            path = f.name
        corrupt_path = f"{path}.corrupt"
        _audit_log.clear()
        try:
            result = _validate_memory_json_file(path, _fake_audit)
            self.assertEqual(result, {})
            # Original file should be reinitialized
            with open(path, "r", encoding="utf-8") as f:
                self.assertEqual(json.load(f), {})
            # Corrupt backup should exist
            self.assertTrue(os.path.exists(corrupt_path))
            types = [e["type"] for e in _audit_log]
            self.assertIn("memory_file_reinitialized", types)
        finally:
            for p in (path, corrupt_path):
                if os.path.exists(p):
                    os.unlink(p)

    def test_non_dict_json_treated_as_corrupt(self):
        from anora_core.memory.store import _validate_memory_json_file

        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump([1, 2, 3], f)  # valid JSON but not a dict
            path = f.name
        corrupt_path = f"{path}.corrupt"
        _audit_log.clear()
        try:
            result = _validate_memory_json_file(path, _fake_audit)
            self.assertEqual(result, {})
            self.assertTrue(os.path.exists(corrupt_path))
            types = [e["type"] for e in _audit_log]
            self.assertIn("memory_file_reinitialized", types)
        finally:
            for p in (path, corrupt_path):
                if os.path.exists(p):
                    os.unlink(p)


if __name__ == "__main__":
    unittest.main()
