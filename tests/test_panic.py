"""Tests for anora_core.safety.panic — panic word engine."""

import json
import os
import tempfile
import unittest

from anora_core.safety.panic import (
    DEFAULT_WORDS,
    check_panic_trigger,
    load_panic_config,
    register_panic_word,
    remove_panic_word,
    save_panic_config,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TempConfigMixin:
    """Provide a fresh temp config path for each test."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self.config_path = os.path.join(self._tmpdir, "panic_config.json")


# ---------------------------------------------------------------------------
# load / save
# ---------------------------------------------------------------------------

class TestLoadSaveConfig(_TempConfigMixin, unittest.TestCase):
    """Tests for load_panic_config and save_panic_config."""

    def test_load_creates_default_when_missing(self):
        """First load on a non-existent path creates the file with defaults."""
        cfg = load_panic_config(self.config_path)
        self.assertIn("words", cfg)
        self.assertTrue(os.path.isfile(self.config_path))

    def test_default_config_has_all_three_languages(self):
        """Default config must have at least one EN, one NL, one FR word."""
        cfg = load_panic_config(self.config_path)
        words = cfg["words"]
        # English
        self.assertIn("red alert", words)
        self.assertIn("code red", words)
        self.assertIn("panic", words)
        # Dutch
        self.assertIn("code rood", words)
        self.assertIn("noodgeval", words)
        self.assertIn("paniek", words)
        # French
        self.assertIn("code rouge", words)
        self.assertIn("alerte rouge", words)
        self.assertIn("panique", words)

    def test_save_and_reload_roundtrip(self):
        cfg = {"words": {"test word": "test_proto"}}
        save_panic_config(self.config_path, cfg)
        loaded = load_panic_config(self.config_path)
        self.assertEqual(loaded["words"]["test word"], "test_proto")

    def test_load_repairs_missing_words_key(self):
        """If the JSON exists but lacks 'words', an empty dict is used."""
        with open(self.config_path, "w", encoding="utf-8") as fh:
            json.dump({"other": 1}, fh)
        cfg = load_panic_config(self.config_path)
        self.assertIsInstance(cfg["words"], dict)


# ---------------------------------------------------------------------------
# check_panic_trigger
# ---------------------------------------------------------------------------

class TestCheckPanicTrigger(_TempConfigMixin, unittest.TestCase):
    """Tests for check_panic_trigger."""

    def _write(self, words: dict):
        save_panic_config(self.config_path, {"words": words})

    # -- exact matches --

    def test_exact_match_en(self):
        self._write({"red alert": "intruder"})
        self.assertEqual(check_panic_trigger("red alert", self.config_path), "intruder")

    def test_exact_match_nl(self):
        self._write({"code rood": "intruder"})
        self.assertEqual(check_panic_trigger("code rood", self.config_path), "intruder")

    def test_exact_match_fr(self):
        self._write({"alerte rouge": "intruder"})
        self.assertEqual(check_panic_trigger("alerte rouge", self.config_path), "intruder")

    def test_match_inside_sentence(self):
        self._write({"panic": "medical"})
        result = check_panic_trigger("oh no panic everyone", self.config_path)
        self.assertEqual(result, "medical")

    # -- no match --

    def test_normal_speech_returns_none(self):
        self._write(DEFAULT_WORDS)
        self.assertIsNone(check_panic_trigger("what is the weather today", self.config_path))

    def test_empty_utterance_returns_none(self):
        self._write(DEFAULT_WORDS)
        self.assertIsNone(check_panic_trigger("", self.config_path))

    def test_empty_words_returns_none(self):
        self._write({})
        self.assertIsNone(check_panic_trigger("red alert", self.config_path))

    # -- case insensitive --

    def test_case_insensitive_upper(self):
        self._write({"red alert": "intruder"})
        self.assertEqual(check_panic_trigger("RED ALERT", self.config_path), "intruder")

    def test_case_insensitive_mixed(self):
        self._write({"code rood": "intruder"})
        self.assertEqual(check_panic_trigger("Code Rood", self.config_path), "intruder")

    # -- partial word must NOT match --

    def test_partial_word_no_match_suffix(self):
        """'red alerting' must NOT match 'red alert'."""
        self._write({"red alert": "intruder"})
        self.assertIsNone(check_panic_trigger("red alerting now", self.config_path))

    def test_partial_word_no_match_prefix(self):
        """'antipanic' must NOT match 'panic'."""
        self._write({"panic": "medical"})
        self.assertIsNone(check_panic_trigger("antipanic mode", self.config_path))

    def test_partial_word_no_match_embedded(self):
        """'panicking' must NOT match 'panic'."""
        self._write({"panic": "medical"})
        self.assertIsNone(check_panic_trigger("she was panicking", self.config_path))

    # -- multiple panic words: first match wins --

    def test_multiple_words_first_match_wins(self):
        """When utterance contains two panic words, the first match is returned.

        'First match' is the longest phrase that matches (sorted longest-first).
        """
        self._write({
            "panic": "medical",
            "code red": "intruder",
        })
        # "code red" is longer → matched first even though "panic" is also present
        result = check_panic_trigger("code red and panic", self.config_path)
        self.assertEqual(result, "intruder")

    def test_multiple_words_shorter_if_longer_absent(self):
        self._write({
            "panic": "medical",
            "code red": "intruder",
        })
        result = check_panic_trigger("total panic here", self.config_path)
        self.assertEqual(result, "medical")

    # -- boundary cases --

    def test_phrase_at_start_of_utterance(self):
        self._write({"panic": "medical"})
        self.assertEqual(check_panic_trigger("panic now", self.config_path), "medical")

    def test_phrase_at_end_of_utterance(self):
        self._write({"panic": "medical"})
        self.assertEqual(check_panic_trigger("oh no panic", self.config_path), "medical")

    def test_phrase_with_punctuation_boundary(self):
        self._write({"panic": "medical"})
        self.assertEqual(check_panic_trigger("help! panic!", self.config_path), "medical")


# ---------------------------------------------------------------------------
# register / remove
# ---------------------------------------------------------------------------

class TestRegisterRemove(_TempConfigMixin, unittest.TestCase):
    """Tests for register_panic_word and remove_panic_word."""

    def test_register_adds_new_word(self):
        load_panic_config(self.config_path)  # create defaults
        register_panic_word("lockdown", "intruder", self.config_path)
        cfg = load_panic_config(self.config_path)
        self.assertIn("lockdown", cfg["words"])
        self.assertEqual(cfg["words"]["lockdown"], "intruder")

    def test_register_lowercases(self):
        load_panic_config(self.config_path)
        register_panic_word("LOCKDOWN", "intruder", self.config_path)
        cfg = load_panic_config(self.config_path)
        self.assertIn("lockdown", cfg["words"])

    def test_register_strips_whitespace(self):
        load_panic_config(self.config_path)
        register_panic_word("  alarm  ", "fire", self.config_path)
        cfg = load_panic_config(self.config_path)
        self.assertIn("alarm", cfg["words"])

    def test_register_overwrites_existing(self):
        load_panic_config(self.config_path)
        register_panic_word("panic", "fire", self.config_path)
        cfg = load_panic_config(self.config_path)
        self.assertEqual(cfg["words"]["panic"], "fire")

    def test_remove_deletes_word(self):
        load_panic_config(self.config_path)
        remove_panic_word("panic", self.config_path)
        cfg = load_panic_config(self.config_path)
        self.assertNotIn("panic", cfg["words"])

    def test_remove_nonexistent_no_error(self):
        load_panic_config(self.config_path)
        remove_panic_word("does not exist", self.config_path)  # should not raise

    def test_register_then_trigger(self):
        """End-to-end: register a custom word then trigger it."""
        load_panic_config(self.config_path)
        register_panic_word("mayday", "fire", self.config_path)
        result = check_panic_trigger("mayday mayday", self.config_path)
        self.assertEqual(result, "fire")

    def test_remove_then_no_trigger(self):
        """After removing a word it must no longer trigger."""
        load_panic_config(self.config_path)
        remove_panic_word("panic", self.config_path)
        self.assertIsNone(check_panic_trigger("panic", self.config_path))


if __name__ == "__main__":
    unittest.main()
