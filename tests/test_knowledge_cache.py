"""Tests for knowledge cache TTL-aware invalidation (Milestone 3B.3)."""
import time
import unittest
from unittest.mock import patch

from anora_core.knowledge import cache as cache_mod
from anora_core.knowledge.cache import (
    knowledge_cache_load,
    knowledge_cache_get,
    knowledge_cache_set,
    knowledge_cache_count,
    invalidate_cache_on_memory_change,
    invalidate_cache_on_kb_update,
    invalidate_expired_web_entries,
    _effective_ttl,
    _WEB_SOURCE_TTL,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fresh_cfg(**overrides):
    """Return a minimal cfg dict that keeps the cache in-memory only."""
    cfg = {
        "knowledge_cache_file": ":memory:",
        "knowledge_cache_ttl_seconds": 86400,
        "knowledge_cache_max_items": 500,
    }
    cfg.update(overrides)
    return cfg


def _reset_cache():
    """Force the module to forget any loaded cache state."""
    cache_mod._knowledge_cache = None
    cache_mod._knowledge_lru.clear()
    cache_mod._knowledge_cache_last_maintain = 0


class CacheTestBase(unittest.TestCase):
    """Base class that resets in-memory cache state before each test."""

    def setUp(self):
        _reset_cache()

    def tearDown(self):
        _reset_cache()


# ---------------------------------------------------------------------------
# Tests: _effective_ttl
# ---------------------------------------------------------------------------


class TestEffectiveTtl(CacheTestBase):
    def test_web_source_capped_at_24h(self):
        entry = {"source_type": "web", "ts": 0}
        # Even if default TTL is 7 days, web should be capped at 24 h
        self.assertEqual(_effective_ttl(entry, 604800), _WEB_SOURCE_TTL)

    def test_web_source_shorter_ttl_preserved(self):
        entry = {"source_type": "web", "ts": 0}
        short_ttl = 3600  # 1 hour — shorter than 24 h
        self.assertEqual(_effective_ttl(entry, short_ttl), short_ttl)

    def test_web_source_zero_default_ttl(self):
        entry = {"source_type": "web", "ts": 0}
        self.assertEqual(_effective_ttl(entry, 0), _WEB_SOURCE_TTL)

    def test_memory_source_uses_default(self):
        entry = {"source_type": "memory", "ts": 0}
        self.assertEqual(_effective_ttl(entry, 604800), 604800)

    def test_kb_source_uses_default(self):
        entry = {"source_type": "kb", "ts": 0}
        self.assertEqual(_effective_ttl(entry, 86400), 86400)

    def test_unknown_source_uses_default(self):
        entry = {"ts": 0}
        self.assertEqual(_effective_ttl(entry, 86400), 86400)


# ---------------------------------------------------------------------------
# Tests: knowledge_cache_set with source_type
# ---------------------------------------------------------------------------


class TestCacheSetSourceType(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_source_type_stored(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("what is python", "A language.", "english", cfg,
                            source_type="web")
        cache = knowledge_cache_load(cfg)
        items = cache.get("items", {})
        self.assertTrue(len(items) > 0)
        entry = next(iter(items.values()))
        self.assertEqual(entry["source_type"], "web")

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_default_source_type_is_unknown(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("what is python", "A language.", "english", cfg)
        cache = knowledge_cache_load(cfg)
        entry = next(iter(cache["items"].values()))
        self.assertEqual(entry["source_type"], "unknown")


# ---------------------------------------------------------------------------
# Tests: invalidate_cache_on_memory_change
# ---------------------------------------------------------------------------


class TestInvalidateOnMemoryChange(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_removes_memory_sourced_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("pref", "Python 3.12", "english", cfg, source_type="memory")
        knowledge_cache_set("what is dns", "Domain Name System", "english", cfg, source_type="web")

        removed = invalidate_cache_on_memory_change(cfg)
        self.assertEqual(removed, 1)

        cache = knowledge_cache_load(cfg)
        sources = [v.get("source_type") for v in cache["items"].values() if isinstance(v, dict)]
        self.assertNotIn("memory", sources)
        self.assertIn("web", sources)

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_noop_when_no_memory_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("q", "a", "english", cfg, source_type="kb")
        removed = invalidate_cache_on_memory_change(cfg)
        self.assertEqual(removed, 0)

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_empty_cache_returns_zero(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_load(cfg)
        removed = invalidate_cache_on_memory_change(cfg)
        self.assertEqual(removed, 0)


# ---------------------------------------------------------------------------
# Tests: invalidate_cache_on_kb_update
# ---------------------------------------------------------------------------


class TestInvalidateOnKbUpdate(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_removes_kb_sourced_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("tax info", "21% VAT", "english", cfg, source_type="kb")
        knowledge_cache_set("news", "Latest headline", "english", cfg, source_type="web")

        removed = invalidate_cache_on_kb_update(cfg)
        self.assertEqual(removed, 1)

        cache = knowledge_cache_load(cfg)
        sources = [v.get("source_type") for v in cache["items"].values() if isinstance(v, dict)]
        self.assertNotIn("kb", sources)
        self.assertIn("web", sources)

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_noop_when_no_kb_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("q", "a", "english", cfg, source_type="memory")
        removed = invalidate_cache_on_kb_update(cfg)
        self.assertEqual(removed, 0)


# ---------------------------------------------------------------------------
# Tests: invalidate_expired_web_entries
# ---------------------------------------------------------------------------


class TestInvalidateExpiredWebEntries(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_removes_old_web_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("weather", "Sunny", "english", cfg, source_type="web")

        # Manually age the entry beyond 24 h
        cache = knowledge_cache_load(cfg)
        for v in cache["items"].values():
            if isinstance(v, dict) and v.get("source_type") == "web":
                v["ts"] = int(time.time()) - _WEB_SOURCE_TTL - 100

        removed = invalidate_expired_web_entries(cfg)
        self.assertEqual(removed, 1)

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_keeps_fresh_web_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("weather", "Rainy", "english", cfg, source_type="web")

        removed = invalidate_expired_web_entries(cfg)
        self.assertEqual(removed, 0)

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_ignores_non_web_entries(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("fact", "Belgium capital is Brussels", "english", cfg, source_type="kb")

        # Age it beyond 24 h — but it's KB, not web
        cache = knowledge_cache_load(cfg)
        for v in cache["items"].values():
            if isinstance(v, dict):
                v["ts"] = int(time.time()) - _WEB_SOURCE_TTL - 100

        removed = invalidate_expired_web_entries(cfg)
        self.assertEqual(removed, 0)


# ---------------------------------------------------------------------------
# Tests: mixed invalidation scenarios
# ---------------------------------------------------------------------------


class TestMixedInvalidation(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_sequential_invalidations(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("mem_q", "mem_a", "english", cfg, source_type="memory")
        knowledge_cache_set("kb_q", "kb_a", "english", cfg, source_type="kb")
        knowledge_cache_set("web_q", "web_a", "english", cfg, source_type="web")

        invalidate_cache_on_memory_change(cfg)
        cache = knowledge_cache_load(cfg)
        self.assertEqual(len(cache["items"]), 2)

        invalidate_cache_on_kb_update(cfg)
        self.assertEqual(len(cache["items"]), 1)

        remaining = next(iter(cache["items"].values()))
        self.assertEqual(remaining["source_type"], "web")

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_lru_cleared_on_invalidation(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        knowledge_cache_set("mem_q", "mem_a", "english", cfg, source_type="memory")

        # Ensure LRU has the entry
        self.assertTrue(len(cache_mod._knowledge_lru) > 0)

        invalidate_cache_on_memory_change(cfg)
        # LRU should be cleared after invalidation
        self.assertEqual(len(cache_mod._knowledge_lru), 0)


# ---------------------------------------------------------------------------
# Tests: backward compatibility — set without source_type
# ---------------------------------------------------------------------------


class TestBackwardCompatibility(CacheTestBase):
    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_old_entries_without_source_type_survive_invalidation(self, _mock_load, _mock_write):
        cfg = _fresh_cfg()
        # Simulate legacy entry (no source_type key)
        cache = knowledge_cache_load(cfg)
        cache["items"]["english:old_query"] = {
            "answer": "old answer",
            "ts": int(time.time()),
        }

        # Neither memory nor KB invalidation should touch it
        self.assertEqual(invalidate_cache_on_memory_change(cfg), 0)
        self.assertEqual(invalidate_cache_on_kb_update(cfg), 0)
        self.assertIn("english:old_query", cache["items"])

    @patch.object(cache_mod, "_defer_json_write")
    @patch.object(cache_mod, "_load_json", return_value={"items": {}})
    def test_effective_ttl_for_legacy_entry(self, _mock_load, _mock_write):
        entry = {"answer": "x", "ts": int(time.time())}
        # No source_type → default TTL
        self.assertEqual(_effective_ttl(entry, 86400), 86400)


if __name__ == "__main__":
    unittest.main()
