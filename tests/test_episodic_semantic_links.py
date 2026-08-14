"""Tests for E4: Link episodic to semantic memory."""

import json
import os
import tempfile
import time
import unittest
from unittest.mock import patch, MagicMock

from anora_core.memory.entity_tags import (
    link_episode_to_semantic,
    save_episodic_links,
    get_episodic_links,
    episodic_linked_to,
    save_tags,
    EPISODIC_LINKS_FILE,
)


class TestLinkEpisodeToSemantic(unittest.TestCase):
    """Tests for link_episode_to_semantic() — pure matching logic."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._tags_file = os.path.join(self._tmpdir, "memory_tags.json")
        self._links_file = os.path.join(self._tmpdir, "episodic_links.json")

        import anora_core.memory.entity_tags as mod
        self._mod = mod
        self._orig_tags_path = mod._tags_path
        self._orig_links_path = mod._links_path
        mod._tags_path = lambda: self._tags_file
        mod._links_path = lambda: self._links_file
        self._orig_load = mod.load_json
        self._orig_save = mod.save_json
        mod.load_json = None
        mod.save_json = None

    def tearDown(self):
        self._mod._tags_path = self._orig_tags_path
        self._mod._links_path = self._orig_links_path
        self._mod.load_json = self._orig_load
        self._mod.save_json = self._orig_save

        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Value substring matching
    # ------------------------------------------------------------------

    def test_value_found_in_summary(self):
        """Semantic value 'Brussels' appears in episodic summary."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"city": "Brussels"}):
            save_tags("city", ["place", "belgium"])
            result = link_episode_to_semantic("discussed weather in Brussels")

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "city")
        self.assertEqual(result[0]["value"], "Brussels")
        self.assertIn("place", result[0]["tags"])

    def test_value_match_case_insensitive(self):
        """Matching is case-insensitive."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"city": "Brussels"}):
            result = link_episode_to_semantic("talked about BRUSSELS today")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "city")

    def test_short_value_not_matched(self):
        """Values shorter than 2 chars are not matched by substring rule."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"x": "A"}):
            result = link_episode_to_semantic("A quick chat about B")
        self.assertEqual(len(result), 0)

    def test_multiple_values_matched(self):
        """Multiple semantic facts can match a single summary."""
        mem = {"city": "Brussels", "boss_name": "Jan"}
        with patch("anora_core.memory.store.memory_all", return_value=mem):
            save_tags("city", ["place"])
            save_tags("boss_name", ["person", "work"])
            result = link_episode_to_semantic("discussed Jan's project in Brussels")

        keys = [r["key"] for r in result]
        self.assertIn("city", keys)
        self.assertIn("boss_name", keys)

    # ------------------------------------------------------------------
    # Value token overlap matching
    # ------------------------------------------------------------------

    def test_value_token_overlap(self):
        """A word from the value appears in the summary."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"employer": "Acme Corporation"}):
            result = link_episode_to_semantic("started at Acme last week")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "employer")

    def test_short_tokens_ignored(self):
        """Tokens shorter than 3 chars are not matched."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"code": "Go"}):
            result = link_episode_to_semantic("Go to the store")
        # "Go" is only 2 chars — no token overlap
        self.assertEqual(len(result), 0)

    # ------------------------------------------------------------------
    # Key name matching
    # ------------------------------------------------------------------

    def test_key_name_found_in_summary(self):
        """Normalised key name appears in summary."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"birth_year": "1990"}):
            result = link_episode_to_semantic("asked about birth year")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "birth_year")

    def test_short_key_not_matched(self):
        """Keys shorter than 3 chars after normalisation are skipped."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"id": "42"}):
            result = link_episode_to_semantic("user id was mentioned")
        self.assertEqual(len(result), 0)

    # ------------------------------------------------------------------
    # Tag-based matching
    # ------------------------------------------------------------------

    def test_shared_tags_link_episode_to_fact(self):
        """Episode tag 'belgium' matches a semantic fact tagged 'belgium'."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"municipality": "Etterbeek"}):
            save_tags("municipality", ["belgium", "place"])
            result = link_episode_to_semantic(
                "asked about local tax rules",
                episode_tags=["belgium"],
            )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "municipality")

    def test_no_tag_overlap_no_match(self):
        """If no tags overlap and no text match, nothing links."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"pet_name": "Buddy"}):
            save_tags("pet_name", ["pet"])
            result = link_episode_to_semantic(
                "discussed tax filing",
                episode_tags=["belgium"],
            )
        self.assertEqual(len(result), 0)

    # ------------------------------------------------------------------
    # Edge cases
    # ------------------------------------------------------------------

    def test_empty_memory_returns_empty(self):
        """No semantic memory → no links."""
        with patch("anora_core.memory.store.memory_all", return_value={}):
            result = link_episode_to_semantic("anything at all")
        self.assertEqual(result, [])

    def test_empty_summary_returns_empty(self):
        """Empty summary string → no links."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"city": "Brussels"}):
            result = link_episode_to_semantic("")
        self.assertEqual(len(result), 0)

    def test_none_value_handled(self):
        """None value in memory doesn't crash."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"nullkey": None}):
            result = link_episode_to_semantic("some text")
        self.assertEqual(len(result), 0)

    def test_results_sorted_by_key(self):
        """Results are sorted alphabetically by key."""
        mem = {"zebra": "stripe", "alpha": "beta_long_name"}
        with patch("anora_core.memory.store.memory_all", return_value=mem):
            result = link_episode_to_semantic("stripe alpha beta_long_name zebra")
        keys = [r["key"] for r in result]
        self.assertEqual(keys, sorted(keys))

    def test_dedup_same_key(self):
        """A key matching by multiple rules only appears once."""
        with patch("anora_core.memory.store.memory_all",
                   return_value={"city": "Brussels"}):
            save_tags("city", ["place", "belgium"])
            result = link_episode_to_semantic(
                "discussed Brussels city affairs",
                episode_tags=["place"],
            )
        # "city" matches by value substring AND key name AND tag — still 1 entry
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["key"], "city")


class TestEpisodicLinksIndex(unittest.TestCase):
    """Tests for the reverse index: semantic key → episode IDs."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._links_file = os.path.join(self._tmpdir, "episodic_links.json")
        self._tags_file = os.path.join(self._tmpdir, "memory_tags.json")

        import anora_core.memory.entity_tags as mod
        self._mod = mod
        self._orig_links_path = mod._links_path
        self._orig_tags_path = mod._tags_path
        mod._links_path = lambda: self._links_file
        mod._tags_path = lambda: self._tags_file
        self._orig_load = mod.load_json
        self._orig_save = mod.save_json
        mod.load_json = None
        mod.save_json = None

    def tearDown(self):
        self._mod._links_path = self._orig_links_path
        self._mod._tags_path = self._orig_tags_path
        self._mod.load_json = self._orig_load
        self._mod.save_json = self._orig_save

        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_save_and_retrieve_links(self):
        save_episodic_links("ep_100", ["city", "boss_name"])
        self.assertEqual(episodic_linked_to("city"), ["ep_100"])
        self.assertEqual(episodic_linked_to("boss_name"), ["ep_100"])

    def test_multiple_episodes_linked_to_same_key(self):
        save_episodic_links("ep_100", ["city"])
        save_episodic_links("ep_200", ["city"])
        self.assertEqual(episodic_linked_to("city"), ["ep_100", "ep_200"])

    def test_no_duplicate_episode_ids(self):
        save_episodic_links("ep_100", ["city"])
        save_episodic_links("ep_100", ["city"])
        self.assertEqual(episodic_linked_to("city"), ["ep_100"])

    def test_get_episodic_links_returns_linked_keys(self):
        save_episodic_links("ep_100", ["city", "boss_name"])
        result = get_episodic_links("ep_100")
        self.assertEqual(result, ["boss_name", "city"])

    def test_get_episodic_links_unknown_id(self):
        self.assertEqual(get_episodic_links("ep_999"), [])

    def test_episodic_linked_to_unknown_key(self):
        self.assertEqual(episodic_linked_to("nonexistent"), [])

    def test_empty_keys_list_no_op(self):
        save_episodic_links("ep_100", [])
        self.assertEqual(get_episodic_links("ep_100"), [])


class TestEpisodicAddLinking(unittest.TestCase):
    """Integration: episodic_add() auto-links to semantic memory."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._ep_file = os.path.join(self._tmpdir, "episodic.json")
        self._tags_file = os.path.join(self._tmpdir, "tags.json")
        self._links_file = os.path.join(self._tmpdir, "links.json")

        import anora_core.memory.entity_tags as tags_mod
        self._tags_mod = tags_mod
        self._orig_tags_path = tags_mod._tags_path
        self._orig_links_path = tags_mod._links_path
        tags_mod._tags_path = lambda: self._tags_file
        tags_mod._links_path = lambda: self._links_file
        self._orig_tag_load = tags_mod.load_json
        self._orig_tag_save = tags_mod.save_json
        tags_mod.load_json = None
        tags_mod.save_json = None

    def tearDown(self):
        self._tags_mod._tags_path = self._orig_tags_path
        self._tags_mod._links_path = self._orig_links_path
        self._tags_mod.load_json = self._orig_tag_load
        self._tags_mod.save_json = self._orig_tag_save

        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def _make_runtime(self, mem_data=None):
        """Build a mock runtime for episodic_add."""
        state = {
            "CFG": {"memory_episodic_file": self._ep_file,
                    "memory_file": "unused"},
        }
        stored = {"episodes": []}

        def fake_load(path, default=None):
            if path == self._ep_file:
                return list(stored["episodes"])
            return default

        def fake_save(path, data):
            if path == self._ep_file:
                stored["episodes"] = data

        deps = {
            "load_json": fake_load,
            "save_json": fake_save,
            "now_ts": lambda: "2026-04-02T10:00:00",
            "audit": lambda evt: None,
        }
        return state, deps, stored

    def test_episodic_add_links_to_semantic(self):
        """episodic_add stores linked_entities in episode details."""
        state, deps, stored = self._make_runtime()

        save_tags("city", ["place", "belgium"])

        with (
            patch("anora_core.memory.store._runtime", return_value=(state, deps)),
            patch("anora_core.memory.store.memory_all",
                  return_value={"city": "Brussels"}),
        ):
            from anora_core.memory.store import episodic_add
            ep = episodic_add("conversation", "discussed weather in Brussels")

        self.assertIn("linked_entities", ep["details"])
        linked = ep["details"]["linked_entities"]
        self.assertTrue(len(linked) >= 1)
        keys = [le["key"] for le in linked]
        self.assertIn("city", keys)

    def test_episodic_add_saves_reverse_index(self):
        """episodic_add updates the reverse link index."""
        state, deps, stored = self._make_runtime()

        save_tags("city", ["place"])

        with (
            patch("anora_core.memory.store._runtime", return_value=(state, deps)),
            patch("anora_core.memory.store.memory_all",
                  return_value={"city": "Brussels"}),
        ):
            from anora_core.memory.store import episodic_add
            ep = episodic_add("conversation", "discussed weather in Brussels")

        # Check the reverse index was updated.
        linked_eps = episodic_linked_to("city")
        self.assertIn(ep["id"], linked_eps)

    def test_episodic_add_no_links_when_no_match(self):
        """No linked_entities when summary doesn't match any semantic fact."""
        state, deps, stored = self._make_runtime()

        with (
            patch("anora_core.memory.store._runtime", return_value=(state, deps)),
            patch("anora_core.memory.store.memory_all",
                  return_value={"pet_name": "Buddy"}),
        ):
            from anora_core.memory.store import episodic_add
            ep = episodic_add("conversation", "discussed tax filing today")

        self.assertNotIn("linked_entities", ep.get("details", {}))

    def test_episodic_add_linking_error_does_not_block(self):
        """If linking raises, the episode is still stored."""
        state, deps, stored = self._make_runtime()

        with (
            patch("anora_core.memory.store._runtime", return_value=(state, deps)),
            patch("anora_core.memory.entity_tags.link_episode_to_semantic",
                  side_effect=RuntimeError("boom")),
        ):
            from anora_core.memory.store import episodic_add
            ep = episodic_add("conversation", "discussed weather in Brussels")

        # Episode was still stored despite linking error.
        self.assertIn("id", ep)
        self.assertEqual(len(stored["episodes"]), 1)


class TestImportFromFacade(unittest.TestCase):
    """Verify new functions are importable from the memory facade."""

    def test_link_episode_to_semantic_importable(self):
        from anora_core.memory import link_episode_to_semantic
        self.assertTrue(callable(link_episode_to_semantic))

    def test_save_episodic_links_importable(self):
        from anora_core.memory import save_episodic_links
        self.assertTrue(callable(save_episodic_links))

    def test_get_episodic_links_importable(self):
        from anora_core.memory import get_episodic_links
        self.assertTrue(callable(get_episodic_links))

    def test_episodic_linked_to_importable(self):
        from anora_core.memory import episodic_linked_to
        self.assertTrue(callable(episodic_linked_to))


if __name__ == "__main__":
    unittest.main()
