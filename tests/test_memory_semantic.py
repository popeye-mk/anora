"""Tests for semantic memory CRUD: memory_set, memory_get, memory_all, memory_forget,
ensure_default_memory_facts, memory_set_many, clear_memory_store."""

import unittest
from unittest.mock import patch, MagicMock

# In-memory store used by the fake load_json / save_json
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
    return "2026-04-01T00:00:00Z"


def _fake_data_path(p):
    return p


_FAKE_CFG = {
    "memory_file": "data/memory.json",
    "semantic_memory_enabled": False,
}
_FAKE_DEFAULTS = {
    "user_name": "Unknown",
    "language": "english",
}


def _mock_runtime():
    state = {"CFG": _FAKE_CFG, "DEFAULT_MEMORY_FACTS": _FAKE_DEFAULTS}
    deps = {
        "audit": _fake_audit,
        "data_path": _fake_data_path,
        "load_json": _fake_load_json,
        "now_ts": _fake_now_ts,
        "save_json": _fake_save_json,
    }
    return state, deps


@patch("anora_core.memory.store._runtime", _mock_runtime)
@patch("anora_core.memory.store.refresh_semantic_memory_index", MagicMock())
class TestSemanticMemory(unittest.TestCase):
    """Unit tests for the semantic memory layer."""

    def setUp(self):
        _fake_store.clear()
        _audit_log.clear()

    # -- memory_set + memory_get round-trip --

    def test_set_and_get_round_trip(self):
        from anora_core.memory.store import memory_set, memory_get

        prev, new = memory_set("colour", "blue", refresh_semantic_index=False)
        self.assertIsNone(prev)
        self.assertEqual(new, "blue")
        self.assertEqual(memory_get("colour"), "blue")

    def test_set_overwrites_previous(self):
        from anora_core.memory.store import memory_set, memory_get

        memory_set("colour", "blue", refresh_semantic_index=False)
        prev, new = memory_set("colour", "red", refresh_semantic_index=False)
        self.assertEqual(prev, "blue")
        self.assertEqual(new, "red")
        self.assertEqual(memory_get("colour"), "red")

    def test_get_missing_key_returns_none(self):
        from anora_core.memory.store import memory_get

        self.assertIsNone(memory_get("nonexistent"))

    # -- memory_all --

    def test_memory_all_returns_full_dict(self):
        from anora_core.memory.store import memory_set, memory_all

        memory_set("a", 1, refresh_semantic_index=False)
        memory_set("b", 2, refresh_semantic_index=False)
        result = memory_all()
        self.assertEqual(result, {"a": 1, "b": 2})

    def test_memory_all_empty_store(self):
        from anora_core.memory.store import memory_all

        self.assertEqual(memory_all(), {})

    # -- memory_forget --

    def test_forget_existing_key(self):
        from anora_core.memory.store import memory_set, memory_forget, memory_get

        memory_set("colour", "blue", refresh_semantic_index=False)
        ok, msg = memory_forget("colour")
        self.assertTrue(ok)
        self.assertIn("colour", msg)
        self.assertIsNone(memory_get("colour"))

    def test_forget_missing_key_is_noop(self):
        from anora_core.memory.store import memory_forget

        ok, msg = memory_forget("nonexistent")
        self.assertFalse(ok)
        self.assertIn("don't have", msg.lower())

    def test_forget_audits_event(self):
        from anora_core.memory.store import memory_set, memory_forget

        memory_set("x", 42, refresh_semantic_index=False)
        _audit_log.clear()
        memory_forget("x")
        types = [e["type"] for e in _audit_log]
        self.assertIn("memory_forget", types)

    # -- ensure_default_memory_facts --

    def test_ensure_defaults_populates_empty_store(self):
        from anora_core.memory.store import ensure_default_memory_facts, memory_all

        ensure_default_memory_facts()
        mem = memory_all()
        self.assertEqual(mem["user_name"], "Unknown")
        self.assertEqual(mem["language"], "english")

    def test_ensure_defaults_does_not_overwrite_existing(self):
        from anora_core.memory.store import memory_set, ensure_default_memory_facts, memory_get

        memory_set("user_name", "Alice", refresh_semantic_index=False)
        ensure_default_memory_facts()
        self.assertEqual(memory_get("user_name"), "Alice")
        # language should have been added
        self.assertEqual(memory_get("language"), "english")

    def test_ensure_defaults_no_save_when_nothing_missing(self):
        from anora_core.memory.store import memory_set, ensure_default_memory_facts

        memory_set("user_name", "Alice", refresh_semantic_index=False)
        memory_set("language", "dutch", refresh_semantic_index=False)
        _audit_log.clear()
        ensure_default_memory_facts()
        # No audit event because nothing changed
        types = [e["type"] for e in _audit_log]
        self.assertNotIn("memory_seeded", types)

    # -- memory_set_many --

    def test_set_many_batch_update(self):
        from anora_core.memory.store import memory_set_many, memory_all

        prev = memory_set_many({"a": 1, "b": 2}, refresh_semantic_index=False)
        self.assertIsNone(prev["a"])
        self.assertIsNone(prev["b"])
        self.assertEqual(memory_all(), {"a": 1, "b": 2})

    # -- clear_memory_store --

    def test_clear_memory_store(self):
        from anora_core.memory.store import memory_set, clear_memory_store, memory_all

        memory_set("a", 1, refresh_semantic_index=False)
        clear_memory_store()
        self.assertEqual(memory_all(), {})


if __name__ == "__main__":
    unittest.main()
