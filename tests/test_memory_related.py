"""Tests for E2: Related-memory lookup via shared entity tags."""

import importlib
import os
import tempfile
import unittest
from unittest.mock import patch

import anora_core.memory.entity_tags as _entity_tags_mod

# Ensure we have the real module (not a fake left over from another test).
if not hasattr(_entity_tags_mod, "_tags_path"):
    importlib.reload(_entity_tags_mod)

from anora_core.memory.entity_tags import (
    memory_related,
    save_tags,
    get_tags,
)


class TestMemoryRelated(unittest.TestCase):
    """Tests for memory_related() — finds memories sharing tags with a key."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._tags_file = os.path.join(self._tmpdir, "memory_tags.json")

        # Monkey-patch the path function and I/O.
        import anora_core.memory.entity_tags as mod
        # Guard against test pollution: reload if the module is a fake stub.
        if not hasattr(mod, "_tags_path"):
            importlib.reload(mod)
        self._mod = mod
        self._orig_tags_path = mod._tags_path
        mod._tags_path = lambda: self._tags_file
        self._orig_load = mod.load_json
        self._orig_save = mod.save_json
        mod.load_json = None
        mod.save_json = None

    def tearDown(self):
        self._mod._tags_path = self._orig_tags_path
        self._mod.load_json = self._orig_load
        self._mod.save_json = self._orig_save

        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Core behaviour
    # ------------------------------------------------------------------

    def test_related_returns_keys_sharing_tags(self):
        """boss_name and employer share the 'work' tag."""
        save_tags("boss_name", ["person", "work"])
        save_tags("employer", ["organization", "work"])
        save_tags("city", ["place"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"boss_name": "Jan", "employer": "Acme", "city": "Brussels"}):
            result = memory_related("boss_name")

        self.assertIn("employer", result)
        self.assertEqual(result["employer"], "Acme")
        self.assertNotIn("city", result)

    def test_related_excludes_self(self):
        """The queried key should never appear in the result."""
        save_tags("boss_name", ["person", "work"])
        save_tags("job_title", ["work"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"boss_name": "Jan", "job_title": "Engineer"}):
            result = memory_related("boss_name")

        self.assertNotIn("boss_name", result)
        self.assertIn("job_title", result)

    def test_related_returns_empty_when_no_tags(self):
        """A key with no tags should return an empty dict."""
        result = memory_related("nonexistent_key")
        self.assertEqual(result, {})

    def test_related_returns_empty_when_no_shared_tags(self):
        """Keys with disjoint tags should not match."""
        save_tags("boss_name", ["person", "work"])
        save_tags("city", ["place"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"boss_name": "Jan", "city": "Brussels"}):
            result = memory_related("boss_name")

        self.assertNotIn("city", result)
        self.assertEqual(result, {})

    def test_related_multiple_shared_tags(self):
        """Keys sharing multiple tags should still appear once."""
        save_tags("municipality", ["place", "belgium"])
        save_tags("region", ["place", "belgium"])
        save_tags("hobby", ["interest"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"municipality": "Schaarbeek", "region": "Flanders", "hobby": "cycling"}):
            result = memory_related("municipality")

        self.assertIn("region", result)
        self.assertEqual(result["region"], "Flanders")
        self.assertNotIn("hobby", result)

    def test_related_returns_values(self):
        """Result should contain actual memory values, not just keys."""
        save_tags("boss_name", ["person", "work"])
        save_tags("employer", ["organization", "work"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"boss_name": "Jan", "employer": "Acme Corp"}):
            result = memory_related("boss_name")

        self.assertEqual(result["employer"], "Acme Corp")

    def test_related_skips_keys_not_in_memory(self):
        """If a tagged key was deleted from memory, it should not appear."""
        save_tags("boss_name", ["person", "work"])
        save_tags("old_job", ["work"])  # tag exists but memory fact deleted

        with patch("anora_core.memory.store.memory_all",
                   return_value={"boss_name": "Jan"}):
            result = memory_related("boss_name")

        self.assertNotIn("old_job", result)
        self.assertEqual(result, {})

    # ------------------------------------------------------------------
    # E2 spec example
    # ------------------------------------------------------------------

    def test_e2_spec_example(self):
        """Refactoring plan example: memory_related('boss_name') returns work-related."""
        save_tags("boss_name", ["person", "work"])
        save_tags("employer", ["organization", "work"])
        save_tags("job_title", ["work"])
        save_tags("city", ["place"])

        mem = {
            "boss_name": "Jan",
            "employer": "Acme Corp",
            "job_title": "Engineer",
            "city": "Brussels",
        }
        with patch("anora_core.memory.store.memory_all", return_value=mem):
            result = memory_related("boss_name")

        self.assertIn("employer", result)
        self.assertIn("job_title", result)
        self.assertNotIn("city", result)
        self.assertNotIn("boss_name", result)

    # ------------------------------------------------------------------
    # Tag case insensitivity
    # ------------------------------------------------------------------

    def test_related_tag_matching_is_case_insensitive(self):
        save_tags("k1", ["Work"])
        save_tags("k2", ["work"])

        with patch("anora_core.memory.store.memory_all",
                   return_value={"k1": "v1", "k2": "v2"}):
            result = memory_related("k1")

        self.assertIn("k2", result)

    # ------------------------------------------------------------------
    # Facade import
    # ------------------------------------------------------------------

    def test_importable_from_facade(self):
        """memory_related should be importable from the memory package facade."""
        from anora_core.memory import memory_related as facade_fn
        self.assertIs(facade_fn, memory_related)


if __name__ == "__main__":
    unittest.main()
