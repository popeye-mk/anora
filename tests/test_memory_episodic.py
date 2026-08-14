"""Tests for episodic memory: episodic_add, episodic_all, episodic_search, episodic_recent."""

import unittest
from unittest.mock import patch, MagicMock

# In-memory store used by the fake load_json / save_json
_fake_store: list = []
_audit_log: list = []


def _fake_load_json(path, default):
    return list(_fake_store)


def _fake_save_json(path, data):
    _fake_store.clear()
    _fake_store.extend(data)


def _fake_audit(event):
    _audit_log.append(event)


def _fake_now_ts():
    return "2026-04-01T00:00:00Z"


def _fake_data_path(p):
    return p


_FAKE_CFG = {
    "memory_file": "data/memory.json",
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


@patch("anora_core.memory.store._runtime", _mock_runtime)
class TestEpisodicMemory(unittest.TestCase):
    """Unit tests for the episodic memory layer."""

    def setUp(self):
        _fake_store.clear()
        _audit_log.clear()

    # -- episodic_add --

    def test_add_returns_episode_with_required_fields(self):
        from anora_core.memory.store import episodic_add

        ep = episodic_add("test_event", "Something happened")
        self.assertIn("id", ep)
        self.assertTrue(ep["id"].startswith("ep_"))
        self.assertEqual(ep["timestamp"], "2026-04-01T00:00:00Z")
        self.assertEqual(ep["type"], "test_event")
        self.assertEqual(ep["summary"], "Something happened")
        self.assertEqual(ep["details"], {})
        self.assertEqual(ep["tags"], [])

    def test_add_stores_details_and_tags(self):
        from anora_core.memory.store import episodic_add

        ep = episodic_add(
            "weather_check",
            "Checked weather in Brussels",
            details={"city": "Brussels", "temp": 18},
            tags=["weather", "brussels"],
        )
        self.assertEqual(ep["details"], {"city": "Brussels", "temp": 18})
        self.assertEqual(ep["tags"], ["weather", "brussels"])

    def test_add_persists_to_store(self):
        from anora_core.memory.store import episodic_add, episodic_all

        episodic_add("e1", "First event")
        episodic_add("e2", "Second event")
        all_eps = episodic_all()
        self.assertEqual(len(all_eps), 2)

    def test_add_newest_first(self):
        from anora_core.memory.store import episodic_add, episodic_all

        episodic_add("e1", "First")
        episodic_add("e2", "Second")
        all_eps = episodic_all()
        # Most recent insert is at index 0
        self.assertEqual(all_eps[0]["type"], "e2")
        self.assertEqual(all_eps[1]["type"], "e1")

    def test_add_audits_event(self):
        from anora_core.memory.store import episodic_add

        episodic_add("login", "User logged in", triggered_by="auth")
        types = [e["type"] for e in _audit_log]
        self.assertIn("episodic_add", types)
        self.assertEqual(_audit_log[-1]["event_type"], "login")
        self.assertEqual(_audit_log[-1]["triggered_by"], "auth")

    # -- episodic_all on empty store --

    def test_all_returns_empty_list(self):
        from anora_core.memory.store import episodic_all

        self.assertEqual(episodic_all(), [])

    # -- episodic_search --

    def test_search_matches_summary_keyword(self):
        from anora_core.memory.store import episodic_add, episodic_search

        episodic_add("e1", "Weather check in Brussels")
        episodic_add("e2", "Task reminder about taxes")
        episodic_add("e3", "Checked weather forecast")

        results = episodic_search("weather")
        self.assertEqual(len(results), 2)
        summaries = [r["summary"] for r in results]
        self.assertIn("Weather check in Brussels", summaries)
        self.assertIn("Checked weather forecast", summaries)

    def test_search_matches_tag(self):
        from anora_core.memory.store import episodic_add, episodic_search

        episodic_add("e1", "Some event", tags=["brussels", "travel"])
        episodic_add("e2", "Other event", tags=["work"])

        results = episodic_search("brussels")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["type"], "e1")

    def test_search_respects_limit(self):
        from anora_core.memory.store import episodic_add, episodic_search

        for i in range(10):
            episodic_add("e", f"weather report {i}")

        results = episodic_search("weather", limit=3)
        self.assertEqual(len(results), 3)

    def test_search_no_match_returns_empty(self):
        from anora_core.memory.store import episodic_add, episodic_search

        episodic_add("e1", "Weather in Brussels")
        results = episodic_search("nonexistent_xyz")
        self.assertEqual(results, [])

    # -- episodic_recent --

    def test_recent_returns_latest_n(self):
        from anora_core.memory.store import episodic_add, episodic_recent

        for i in range(5):
            episodic_add("e", f"Event {i}")

        recent = episodic_recent(limit=3)
        self.assertEqual(len(recent), 3)
        # Newest first — last added is index 0
        self.assertEqual(recent[0]["summary"], "Event 4")

    def test_recent_returns_all_when_fewer_than_limit(self):
        from anora_core.memory.store import episodic_add, episodic_recent

        episodic_add("e", "Only event")
        recent = episodic_recent(limit=10)
        self.assertEqual(len(recent), 1)


if __name__ == "__main__":
    unittest.main()
