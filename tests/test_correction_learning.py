"""Tests for correction learning (3C.1).

Verifies that ``detect_and_apply_correction`` correctly identifies user
corrections in EN / NL / FR and persists them to memory.
"""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import anora
from anora_core.memory.learning import (
    CorrectionResult,
    detect_and_apply_correction,
    _CORRECTION_PATTERNS,
    _extract_correction_key,
)


class TestCorrectionPatterns(unittest.TestCase):
    """Unit tests for pattern matching — no disk I/O needed."""

    def _match(self, text):
        for pattern, lang in _CORRECTION_PATTERNS:
            m = pattern.match(text.strip())
            if m:
                return m.group(1).strip().rstrip(".!?"), lang
        return None, None

    # -- English patterns --------------------------------------------------

    def test_en_no_its(self):
        val, lang = self._match("no, it's Brussels")
        self.assertEqual(val, "Brussels")
        self.assertEqual(lang, "en")

    def test_en_no_it_is(self):
        val, lang = self._match("No, it is 42")
        self.assertEqual(val, "42")
        self.assertEqual(lang, "en")

    def test_en_thats_not_right(self):
        val, lang = self._match("that's not right, it's Antwerp")
        self.assertEqual(val, "Antwerp")
        self.assertEqual(lang, "en")

    def test_en_actually_its(self):
        val, lang = self._match("actually, it's 30")
        self.assertEqual(val, "30")
        self.assertEqual(lang, "en")

    def test_en_actually_bare(self):
        val, lang = self._match("actually, Brussels")
        self.assertEqual(val, "Brussels")
        self.assertEqual(lang, "en")

    def test_en_thats_wrong(self):
        val, lang = self._match("no, that's wrong, it's Ghent")
        self.assertEqual(val, "Ghent")
        self.assertEqual(lang, "en")

    def test_en_wrong_its(self):
        val, lang = self._match("wrong, it's 5")
        self.assertEqual(val, "5")
        self.assertEqual(lang, "en")

    # -- Dutch patterns ----------------------------------------------------

    def test_nl_nee_het_is(self):
        val, lang = self._match("nee, het is Brussel")
        self.assertEqual(val, "Brussel")
        self.assertEqual(lang, "nl")

    def test_nl_dat_klopt_niet(self):
        val, lang = self._match("dat klopt niet, het is Gent")
        self.assertEqual(val, "Gent")
        self.assertEqual(lang, "nl")

    def test_nl_eigenlijk(self):
        val, lang = self._match("eigenlijk, het is Antwerpen")
        self.assertEqual(val, "Antwerpen")
        self.assertEqual(lang, "nl")

    def test_nl_fout(self):
        val, lang = self._match("fout, het is 10")
        self.assertEqual(val, "10")
        self.assertEqual(lang, "nl")

    # -- French patterns ---------------------------------------------------

    def test_fr_non_cest(self):
        val, lang = self._match("non, c'est Bruxelles")
        self.assertEqual(val, "Bruxelles")
        self.assertEqual(lang, "fr")

    def test_fr_ce_nest_pas(self):
        val, lang = self._match("ce n'est pas correct, c'est Anvers")
        self.assertEqual(val, "Anvers")
        self.assertEqual(lang, "fr")

    def test_fr_en_fait(self):
        val, lang = self._match("en fait, c'est 7")
        self.assertEqual(val, "7")
        self.assertEqual(lang, "fr")

    # -- Non-correction input should NOT match -----------------------------

    def test_no_match_regular_sentence(self):
        val, _ = self._match("What is the weather today?")
        self.assertIsNone(val)

    def test_no_match_empty(self):
        val, _ = self._match("")
        self.assertIsNone(val)

    def test_no_match_yes(self):
        val, _ = self._match("yes, that's correct")
        self.assertIsNone(val)


class TestExtractCorrectionKey(unittest.TestCase):
    """Key extraction heuristic from the last assistant answer."""

    def test_your_x_is(self):
        key = _extract_correction_key("Your name is Stefan.")
        self.assertEqual(key, "name")

    def test_key_equals(self):
        key = _extract_correction_key("age = 25")
        self.assertEqual(key, "age")

    def test_key_colon(self):
        key = _extract_correction_key("city: Antwerp")
        self.assertEqual(key, "city")

    def test_fallback(self):
        key = _extract_correction_key("I don't know what you mean.")
        self.assertEqual(key, "correction")

    def test_empty(self):
        key = _extract_correction_key("")
        self.assertEqual(key, "correction")

    def test_none(self):
        key = _extract_correction_key(None)
        self.assertEqual(key, "correction")


class TestDetectAndApplyCorrection(unittest.TestCase):
    """Integration tests against real memory files."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.memory_path = Path(self.temp_dir.name) / "memory.json"
        self.pending_path = Path(self.temp_dir.name) / "pending.json"

        self.orig_memory_file = anora.CFG["memory_file"]
        self.orig_pending_file = anora.CFG["pending_file"]

        anora.CFG["memory_file"] = str(self.memory_path)
        anora.CFG["pending_file"] = str(self.pending_path)

        anora.save_json(str(self.memory_path), {"name": "Stefan"})
        anora.save_json(str(self.pending_path), {"items": []})

    def tearDown(self):
        anora.CFG["memory_file"] = self.orig_memory_file
        anora.CFG["pending_file"] = self.orig_pending_file
        self.temp_dir.cleanup()

    # -- Successful corrections --------------------------------------------

    def test_en_correction_updates_memory(self):
        with patch("anora.audit"):
            result = detect_and_apply_correction(
                "no, it's Alexander",
                "Your name is Stefan.",
            )
        self.assertIsNotNone(result)
        self.assertIsInstance(result, CorrectionResult)
        self.assertEqual(result.corrected_key, "name")
        self.assertEqual(result.new_value, "Alexander")
        self.assertEqual(result.old_value, "Stefan")
        self.assertEqual(result.language, "en")
        self.assertTrue(result.stored)
        self.assertGreaterEqual(result.confidence, 0.9)

        mem = anora.load_json(str(self.memory_path), {})
        self.assertEqual(mem["name"], "Alexander")

    def test_nl_correction_stores_fact(self):
        with patch("anora.audit"):
            result = detect_and_apply_correction(
                "nee, het is Brussel",
                "Your city is Antwerp.",
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.language, "nl")
        self.assertEqual(result.new_value, "Brussel")

    def test_fr_correction_stores_fact(self):
        with patch("anora.audit"):
            result = detect_and_apply_correction(
                "non, c'est Bruxelles",
                "Your city is Anvers.",
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.language, "fr")
        self.assertEqual(result.new_value, "Bruxelles")

    def test_correction_with_no_prior_value(self):
        anora.save_json(str(self.memory_path), {})
        with patch("anora.audit"):
            result = detect_and_apply_correction(
                "actually, it's 30",
                "Your age is unknown.",
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.corrected_key, "age")
        self.assertEqual(result.new_value, "30")
        self.assertIsNone(result.old_value)
        self.assertTrue(result.stored)

    def test_correction_audited(self):
        with patch("anora.audit") as audit_mock:
            detect_and_apply_correction(
                "no, it's Alexander",
                "Your name is Stefan.",
            )
        audit_types = [c.args[0]["type"] for c in audit_mock.call_args_list]
        self.assertIn("correction_applied", audit_types)

    # -- No correction detected --------------------------------------------

    def test_none_for_regular_text(self):
        result = detect_and_apply_correction(
            "What is the weather?",
            "Your name is Stefan.",
        )
        self.assertIsNone(result)

    def test_none_for_empty_text(self):
        result = detect_and_apply_correction("", "anything")
        self.assertIsNone(result)

    def test_none_for_whitespace(self):
        result = detect_and_apply_correction("   ", "anything")
        self.assertIsNone(result)

    def test_none_for_none_text(self):
        result = detect_and_apply_correction(None, "anything")
        self.assertIsNone(result)

    # -- Fallback key when last_answer is vague ----------------------------

    def test_fallback_key_correction(self):
        with patch("anora.audit"):
            result = detect_and_apply_correction(
                "no, it's 42",
                "I'm not sure about that.",
            )
        self.assertIsNotNone(result)
        self.assertEqual(result.corrected_key, "correction")
        self.assertEqual(result.new_value, "42")


if __name__ == "__main__":
    unittest.main()
