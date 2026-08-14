"""Tests for skills/memory_skills.py — remember, forget, learn, recall."""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- Fake anora module ---------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.CFG = {
    "memory_file": "memory.json",
    "pending_file": "pending.json",
    "learn_auto_approve_enabled": False,
    "learn_deduplicate": True,
    "learn_auto_min_confidence": 0.55,
    "learn_max_value_length": 200,
    "internet_fallback_enabled": False,
    "semantic_memory_top_k": 3,
}
_fake_anora.online_quick_answer = MagicMock(return_value=None)
_fake_anora.localized_text = MagicMock(side_effect=lambda *args, **kw: args[0])
_fake_anora.save_config_to_file = MagicMock(return_value=(True, "ok"))

# In-memory stores --------------------------------------------------------

_mem_store: dict = {}
_pending_store: dict = {"items": []}
_procedural_store: dict = {}


def _memory_set(key, value, **_kw):
    _mem_store[key] = value
    return None, value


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
    # Search semantic store by substring match in keys and values.
    sem = []
    for k, v in _mem_store.items():
        if query.lower() in k.lower() or query.lower() in str(v).lower():
            sem.append({"key": k, "value": v})
    return {"semantic": sem[:top_k], "episodic": [], "procedural": []}


def _procedural_all():
    return dict(_procedural_store)


def _procedural_set(name, **kw):
    entry = {"name": name, **kw}
    _procedural_store[name] = entry
    return entry


def _add_pending_fact(key, value, source="auto", confidence=0.5, **_kw):
    key = key.strip().lower().replace(" ", "_")
    if not key or not value:
        return "ignored_invalid"
    # Auto-approve high-confidence explicit facts for test simplicity.
    if source == "explicit" and confidence >= 1.0:
        existing = _mem_store.get(key)
        if existing is not None:
            if str(existing).lower() == str(value).lower():
                return "already_saved"
            return "conflict_with_memory"
        _mem_store[key] = value
        return "approved"
    _pending_store["items"].append({"key": key, "value": value, "source": source})
    return "pending"


def _list_pending():
    return list(_pending_store["items"])


def _clear_pending_facts(**_kw):
    _pending_store["items"].clear()


def _data_path(p):
    return p


def _save_json(path, data):
    pass


def _require_approval(action, desc, speaker):
    return True


def _refresh_semantic_memory_index(**_kw):
    pass


# Inject stubs into sys.modules so real imports resolve to our fakes.

def _find_by_tag(tag):
    return []


def _memory_semantic_search(query, top_k=3):
    results = []
    for k, v in _mem_store.items():
        if query.lower() in k.lower() or query.lower() in str(v).lower():
            results.append({"key": k, "value": v, "score": 0.85})
    return results[:top_k]


def _read_diff_log(cfg=None, limit=50):
    return []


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

# Register all stub modules via conftest-compatible dicts.
_fake_entity_tags = types.ModuleType("anora_core.memory.entity_tags")
_fake_entity_tags.all_tags = lambda: {}

_fake_knowledge = types.ModuleType("anora_core.knowledge")
_fake_knowledge.best_belgium_topic_match = lambda q: (None, 0)
_fake_knowledge.get_belgium_kb_content = lambda t, l="english": None

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.memory": _fake_anora_core_memory,
    "anora_core.memory.entity_tags": _fake_entity_tags,
    "anora_core.memory.learning": _fake_learning,
    "anora_core.knowledge": _fake_knowledge,
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.approval": _fake_approval,
    "anora_core.utils": _fake_utils,
    "anora_core.security": _fake_security,
}

_SKILL_REBINDS = {
    "skills.memory_skills": ["skill_remember", "skill_forget", "skill_learn", "skill_recall", "_parse_teach_input"],
}

# Placeholders — conftest re-imports skills.memory_skills and binds these names.
skill_remember = skill_forget = skill_learn = skill_recall = _parse_teach_input = None


# =========================================================================
# 2B.2  —  skill_remember  +  skill_forget
# =========================================================================

class TestSkillRemember(unittest.TestCase):
    """skill_remember() adds a pending fact via key=value syntax."""

    def setUp(self):
        _mem_store.clear()
        _pending_store["items"].clear()

    def test_valid_key_value(self):
        result = skill_remember("city=Brussels", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("memory saved", result.message.lower())

    def test_missing_equals_sign(self):
        result = skill_remember("just some text", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_empty_args(self):
        result = skill_remember("", MagicMock())
        self.assertFalse(result.ok)

    def test_value_with_equals(self):
        """Values containing '=' should still work (split on first '=')."""
        result = skill_remember("formula=e=mc2", MagicMock())
        self.assertTrue(result.ok)


class TestSkillForget(unittest.TestCase):
    """skill_forget() removes a key from memory."""

    def setUp(self):
        _mem_store.clear()
        _mem_store["city"] = "Brussels"

    def test_forget_existing_key(self):
        result = skill_forget("city", MagicMock())
        self.assertTrue(result.ok)
        self.assertNotIn("city", _mem_store)

    def test_forget_missing_key(self):
        result = skill_forget("nonexistent", MagicMock())
        self.assertFalse(result.ok)

    def test_forget_no_args(self):
        result = skill_forget("", MagicMock())
        self.assertFalse(result.ok)


# =========================================================================
# 2B.3  —  skill_learn  +  skill_recall
# =========================================================================

class TestSkillLearn(unittest.TestCase):
    """skill_learn() teaches a key=value fact with key normalization."""

    def setUp(self):
        _mem_store.clear()
        _pending_store["items"].clear()

    def test_valid_learn(self):
        result = skill_learn("city=London", MagicMock())
        self.assertTrue(result.ok)

    def test_key_normalization(self):
        """Spaces should become underscores, uppercase lowered."""
        result = skill_learn("Favourite Colour=blue", MagicMock())
        self.assertTrue(result.ok)
        # With confidence=1.0 from explicit source, it auto-approves.
        self.assertIn("favourite_colour", _mem_store)

    def test_missing_equals(self):
        result = skill_learn("no equals here", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_empty_key(self):
        result = skill_learn("=some_value", MagicMock())
        self.assertFalse(result.ok)

    def test_empty_value(self):
        result = skill_learn("key=", MagicMock())
        self.assertFalse(result.ok)

    def test_workflow_learning(self):
        result = skill_learn("workflow: deploy=build -> test -> push", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("deploy", _procedural_store)
        self.assertEqual(len(_procedural_store["deploy"]["steps"]), 3)


class TestSkillRecall(unittest.TestCase):
    """skill_recall() retrieves facts from memory stores."""

    def setUp(self):
        _mem_store.clear()
        _mem_store["city"] = "Brussels"
        _mem_store["name"] = "Alice"

    def test_exact_match(self):
        result = skill_recall("city", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Brussels", result.message)

    def test_no_match(self):
        result = skill_recall("nonexistent_key_xyz", MagicMock())
        self.assertTrue(result.ok)
        # Should return the "not found" localized text key.
        self.assertIn("recall_not_found", result.message)

    def test_empty_args(self):
        result = skill_recall("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_semantic_search_fallback(self):
        """When exact key misses, substring search in semantic store kicks in."""
        result = skill_recall("Alice", MagicMock())
        self.assertTrue(result.ok)
        # Should find via semantic search since 'Alice' is a value.
        self.assertIn("recall_semantic_result", result.message)

    def test_key_normalization_spaces(self):
        _mem_store["favourite_colour"] = "blue"
        result = skill_recall("favourite colour", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("blue", result.message)


# =========================================================================
# 3C.3  —  "teach me" mode: natural-language teaching via skill_learn
# =========================================================================

class TestParseTeachInput(unittest.TestCase):
    """_parse_teach_input() extracts (key, value) from natural phrases."""

    # -- English -----------------------------------------------------------

    def test_en_that_x_is_y(self):
        result = _parse_teach_input("that the capital of Belgium is Brussels")
        self.assertIsNotNone(result)
        key, value = result
        self.assertEqual(key, "capital_of_belgium")
        self.assertEqual(value, "Brussels")

    def test_en_x_is_y(self):
        result = _parse_teach_input("my birthday is March 5")
        self.assertIsNotNone(result)
        key, value = result
        self.assertEqual(key, "my_birthday")
        self.assertEqual(value, "March 5")

    def test_en_the_x_is_y(self):
        result = _parse_teach_input("the answer is 42")
        self.assertIsNotNone(result)
        self.assertEqual(result[1], "42")

    # -- Dutch -------------------------------------------------------------

    def test_nl_dat_x_is_y(self):
        result = _parse_teach_input("dat de hoofdstad van België Brussel is")
        self.assertIsNotNone(result)
        key, value = result
        self.assertIn("hoofdstad", key)
        self.assertEqual(value, "Brussel")

    # -- French ------------------------------------------------------------

    def test_fr_que_x_est_y(self):
        result = _parse_teach_input("que la capitale est Bruxelles")
        self.assertIsNotNone(result)
        key, value = result
        self.assertEqual(value, "Bruxelles")

    # -- Non-matches -------------------------------------------------------

    def test_no_match_equals(self):
        """Strings containing '=' should return None (use key=value path)."""
        result = _parse_teach_input("city=London")
        self.assertIsNone(result)

    def test_no_match_empty(self):
        result = _parse_teach_input("")
        self.assertIsNone(result)

    def test_no_match_none(self):
        result = _parse_teach_input(None)
        self.assertIsNone(result)

    def test_no_match_single_word(self):
        result = _parse_teach_input("hello")
        self.assertIsNone(result)

    def test_trailing_punctuation_stripped(self):
        result = _parse_teach_input("that my name is Alice.")
        self.assertIsNotNone(result)
        self.assertEqual(result[1], "Alice")


class TestSkillLearnTeachMe(unittest.TestCase):
    """skill_learn() with natural-language teaching phrases (3C.3)."""

    def setUp(self):
        _mem_store.clear()
        _pending_store["items"].clear()

    def test_teach_en_saves_fact(self):
        result = skill_learn("that the capital of Belgium is Brussels", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("capital_of_belgium", _mem_store)
        self.assertEqual(_mem_store["capital_of_belgium"], "Brussels")

    def test_teach_skips_approval(self):
        """Explicit teaching should auto-approve (confidence=1.0)."""
        result = skill_learn("that my city is Ghent", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Memory saved", result.message)
        self.assertEqual(_mem_store.get("my_city"), "Ghent")

    def test_teach_conflict_reports_error(self):
        _mem_store["my_city"] = "Antwerp"
        result = skill_learn("that my city is Ghent", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("correct", result.message.lower())

    def test_teach_already_saved(self):
        _mem_store["my_city"] = "Ghent"
        result = skill_learn("that my city is Ghent", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("already", result.message.lower())

    def test_key_value_still_works(self):
        """Existing key=value syntax must remain functional."""
        result = skill_learn("city=London", MagicMock())
        self.assertTrue(result.ok)

    def test_workflow_still_works(self):
        """Existing workflow syntax must remain functional."""
        result = skill_learn("workflow: deploy=build -> test -> push", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("deploy", _procedural_store)

    def test_no_teach_match_shows_usage(self):
        """Random text without '=' should show usage hint."""
        result = skill_learn("hello world", MagicMock())
        # "hello world" won't match "X is Y" so should fall through
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)


if __name__ == "__main__":
    unittest.main()
