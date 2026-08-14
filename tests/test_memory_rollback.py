"""
Tests for Memory Rollback and History (Step 3.4)
=================================================

8 tests covering:
- 3 tests: rollback restores correct previous fact
- 2 tests: rollback when no history → graceful message
- 3 tests: memory history shows correct last N entries
"""

import json
import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- In-memory stores for testing -----------------------------------------

_mem_store: dict = {}
_diff_log_entries: list = []


def _memory_set(key, value, **_kw):
    old = _mem_store.get(key)
    _mem_store[key] = value
    return old, value


def _memory_get(key, default=None):
    return _mem_store.get(key, default)


def _memory_all():
    return dict(_mem_store)


def _memory_forget(key):
    if key not in _mem_store:
        return False, "I don't have that in memory."
    del _mem_store[key]
    return True, f"Forgot {key}."


def _clear_memory_store(**_kw):
    _mem_store.clear()


def _episodic_all():
    return []


def _episodic_recent(n=10):
    return []


def _export_memory_text(path):
    return True, "exported"


def _memory_query_all_stores(query, top_k=5):
    return {"semantic": [], "episodic": [], "procedural": []}


def _procedural_all():
    return {}


def _procedural_set(name, **kw):
    return {"name": name, **kw}


def _find_by_tag(tag):
    return []


def _memory_semantic_search(query, top_k=3):
    return []


def _read_diff_log(cfg, limit=50):
    """Return the last *limit* entries from the in-memory diff log."""
    return _diff_log_entries[-limit:]


def _log_memory_diff(key, old_value, new_value, user_confirmed, cfg):
    _diff_log_entries.append({
        "timestamp": "2026-05-17T20:00:00+00:00",
        "key": key,
        "old_fact": str(old_value) if old_value is not None else None,
        "new_fact": str(new_value),
        "user_confirmed": user_confirmed,
    })
    return True


def _add_pending_fact(key, value, source="auto", confidence=0.5, **_kw):
    key = key.strip().lower().replace(" ", "_")
    if not key or not value:
        return "ignored_invalid"
    if source == "explicit" and confidence >= 1.0:
        existing = _mem_store.get(key)
        if existing is not None:
            if str(existing).lower() == str(value).lower():
                return "already_saved"
            return "conflict_with_memory"
        _mem_store[key] = value
        return "approved"
    return "pending"


def _list_pending():
    return []


def _clear_pending_facts(**_kw):
    pass


def _data_path(p):
    return p


def _save_json(path, data):
    pass


def _require_approval(action, desc, speaker):
    return True


# --- Fake anora module ----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.CFG = {
    "memory_file": "memory.json",
    "pending_file": "pending.json",
    "learn_auto_approve_enabled": False,
    "internet_fallback_enabled": False,
    "semantic_memory_top_k": 3,
    "response_language": "english",
    "memory_write_protection_enabled": True,
    "memory_overwrite_similarity_threshold": 0.85,
    "memory_diff_log_path": "data/memory/memory_diff_log.jsonl",
}
_fake_anora.online_quick_answer = MagicMock(return_value=None)
_fake_anora.localized_text = MagicMock(side_effect=lambda *args, **kw: args[0])
_fake_anora.save_config_to_file = MagicMock(return_value=(True, "ok"))

# --- Fake modules for sys.modules injection ------------------------------

_fake_anora_core_memory = types.ModuleType("anora_core.memory")
for _name, _fn in [
    ("clear_memory_store", _clear_memory_store),
    ("episodic_all", _episodic_all),
    ("episodic_recent", _episodic_recent),
    ("export_memory_text", _export_memory_text),
    ("find_by_tag", _find_by_tag),
    ("memory_all", _memory_all),
    ("memory_forget", _memory_forget),
    ("memory_get", _memory_get),
    ("memory_query_all_stores", _memory_query_all_stores),
    ("memory_semantic_search", _memory_semantic_search),
    ("memory_set", _memory_set),
    ("procedural_all", _procedural_all),
    ("procedural_set", _procedural_set),
    ("read_diff_log", _read_diff_log),
]:
    setattr(_fake_anora_core_memory, _name, _fn)

_fake_learning = types.ModuleType("anora_core.memory.learning")
_fake_learning.add_pending_fact = _add_pending_fact
_fake_learning.clear_pending_facts = _clear_pending_facts
_fake_learning.list_pending = _list_pending

_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.require_approval = _require_approval

_fake_utils = types.ModuleType("anora_core.utils")
_fake_utils.data_path = _data_path
_fake_utils.save_json = _save_json

_fake_security = types.ModuleType("anora_core.security")
_fake_security.audit = MagicMock()

_fake_entity_tags = types.ModuleType("anora_core.memory.entity_tags")
_fake_entity_tags.all_tags = lambda: {}

_fake_knowledge = types.ModuleType("anora_core.knowledge")
_fake_knowledge.best_belgium_topic_match = lambda q: (None, 0)
_fake_knowledge.get_belgium_kb_content = lambda t, l="english": None

_fake_write_protection = types.ModuleType("anora_core.memory.write_protection")
_fake_write_protection.check_overwrite_conflict = lambda *a, **kw: None
_fake_write_protection.get_confirmation_prompt = lambda *a, **kw: ""
_fake_write_protection.is_user_confirmation = lambda *a, **kw: None
_fake_write_protection.log_memory_diff = _log_memory_diff
_fake_write_protection.read_diff_log = _read_diff_log

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.memory": _fake_anora_core_memory,
    "anora_core.memory.entity_tags": _fake_entity_tags,
    "anora_core.memory.learning": _fake_learning,
    "anora_core.memory.write_protection": _fake_write_protection,
    "anora_core.knowledge": _fake_knowledge,
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.approval": _fake_approval,
    "anora_core.utils": _fake_utils,
    "anora_core.security": _fake_security,
}

_SKILL_REBINDS = {
    "skills.memory_skills": [
        "skill_memory_rollback",
        "skill_memory_history",
    ],
}

# Placeholders — conftest re-imports skills.memory_skills and binds these names.
skill_memory_rollback = skill_memory_history = None


# ============================================================================
# GROUP 1: Rollback restores correct previous fact (3 tests)
# ============================================================================

class TestMemoryRollbackRestore(unittest.TestCase):
    """Rollback should restore the previous fact from the diff log."""

    def setUp(self):
        _mem_store.clear()
        _diff_log_entries.clear()

    def test_rollback_restores_previous_value(self):
        """Rollback an update: old value is restored in memory."""
        # Set up: memory has "name" = "Bob" (was changed from "Stefan")
        _mem_store["name"] = "Bob"
        _diff_log_entries.append({
            "timestamp": "2026-05-17T19:00:00+00:00",
            "key": "name",
            "old_fact": "Stefan",
            "new_fact": "Bob",
            "user_confirmed": True,
        })

        result = skill_memory_rollback(None, None)
        self.assertTrue(result.ok)
        self.assertIn("Stefan", result.message)
        # Memory should now have the old value
        self.assertEqual(_mem_store.get("name"), "Stefan")

    def test_rollback_removes_new_fact_when_old_was_none(self):
        """Rollback a new fact (old_fact=None): key is deleted from memory."""
        # Set up: "city" was added as a new fact
        _mem_store["city"] = "Brussels"
        _diff_log_entries.append({
            "timestamp": "2026-05-17T19:00:00+00:00",
            "key": "city",
            "old_fact": None,
            "new_fact": "Brussels",
            "user_confirmed": False,
        })

        result = skill_memory_rollback(None, None)
        self.assertTrue(result.ok)
        # The key should be removed from memory
        self.assertNotIn("city", _mem_store)

    def test_rollback_uses_last_entry_only(self):
        """Rollback only undoes the most recent change, not earlier ones."""
        _mem_store["colour"] = "green"
        # Two entries: first changed blue→red, then red→green
        _diff_log_entries.append({
            "timestamp": "2026-05-17T18:00:00+00:00",
            "key": "colour",
            "old_fact": "blue",
            "new_fact": "red",
            "user_confirmed": True,
        })
        _diff_log_entries.append({
            "timestamp": "2026-05-17T19:00:00+00:00",
            "key": "colour",
            "old_fact": "red",
            "new_fact": "green",
            "user_confirmed": True,
        })

        result = skill_memory_rollback(None, None)
        self.assertTrue(result.ok)
        # Should restore to "red" (the old_fact of the last entry), not "blue"
        self.assertEqual(_mem_store.get("colour"), "red")
        self.assertIn("red", result.message)


# ============================================================================
# GROUP 2: Rollback when no history → graceful message (2 tests)
# ============================================================================

class TestMemoryRollbackNoHistory(unittest.TestCase):
    """Rollback with empty diff log should return a graceful message."""

    def setUp(self):
        _mem_store.clear()
        _diff_log_entries.clear()

    def test_rollback_empty_log_english(self):
        """Rollback with no history returns a graceful English message."""
        _fake_anora.CFG["response_language"] = "english"

        result = skill_memory_rollback(None, None)
        self.assertFalse(result.ok)
        self.assertIn("no memory changes", result.message.lower())

    def test_rollback_empty_log_dutch(self):
        """Rollback with no history returns a graceful Dutch message."""
        _fake_anora.CFG["response_language"] = "dutch"

        result = skill_memory_rollback(None, None)
        self.assertFalse(result.ok)
        self.assertIn("geen", result.message.lower())

        # Reset language
        _fake_anora.CFG["response_language"] = "english"


# ============================================================================
# GROUP 3: Memory history shows correct last N entries (3 tests)
# ============================================================================

class TestMemoryHistory(unittest.TestCase):
    """Memory history should display the last N changes from the diff log."""

    def setUp(self):
        _mem_store.clear()
        _diff_log_entries.clear()

    def test_memory_history_shows_entries(self):
        """Memory history displays recent changes."""
        _diff_log_entries.extend([
            {
                "timestamp": "2026-05-17T18:00:00+00:00",
                "key": "name",
                "old_fact": None,
                "new_fact": "Stefan",
                "user_confirmed": False,
            },
            {
                "timestamp": "2026-05-17T19:00:00+00:00",
                "key": "city",
                "old_fact": None,
                "new_fact": "Brussels",
                "user_confirmed": False,
            },
            {
                "timestamp": "2026-05-17T20:00:00+00:00",
                "key": "name",
                "old_fact": "Stefan",
                "new_fact": "Bob",
                "user_confirmed": True,
            },
        ])

        result = skill_memory_history(None, None)
        self.assertTrue(result.ok)
        # Should mention all 3 entries
        self.assertIn("name", result.message)
        self.assertIn("city", result.message)
        self.assertIn("Stefan", result.message)
        self.assertIn("Brussels", result.message)
        self.assertIn("Bob", result.message)
        # Header should mention count
        self.assertIn("3", result.message)

    def test_memory_history_empty_log(self):
        """Memory history with no entries returns a graceful message."""
        _fake_anora.CFG["response_language"] = "english"

        result = skill_memory_history(None, None)
        self.assertTrue(result.ok)
        self.assertIn("no memory changes", result.message.lower())

    def test_memory_history_respects_count_arg(self):
        """Memory history respects the count argument to limit entries."""
        # Add 5 entries
        for i in range(5):
            _diff_log_entries.append({
                "timestamp": f"2026-05-17T{18+i:02d}:00:00+00:00",
                "key": f"fact_{i}",
                "old_fact": None,
                "new_fact": f"value_{i}",
                "user_confirmed": False,
            })

        # Request only 2 entries
        result = skill_memory_history("2", None)
        self.assertTrue(result.ok)
        # Should show "2 memory change(s)" in header
        self.assertIn("2", result.message)
        # Should contain the last 2 entries (fact_3 and fact_4)
        self.assertIn("fact 4", result.message)
        self.assertIn("fact 3", result.message)
        # Should NOT contain earlier entries
        self.assertNotIn("fact 0", result.message)
        self.assertNotIn("fact 1", result.message)


if __name__ == "__main__":
    unittest.main()
