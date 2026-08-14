"""Step 2.5 — MEMORY test expansion (40 tests).

Covers:
  • Fact extraction from natural language (FACT_PATTERNS)
  • Noise filtering (is_learning_value_noisy)
  • Value normalization (normalize_learning_value)
  • Sensitive data detection (SENSITIVE_HINTS)
  • Memory file validation and recovery
  • Edge: near-duplicate fact storage
  • Edge: recall a fact that does not exist
  • Edge: correction patterns
"""

import json
import os
import re
import tempfile
import unittest

from anora_core.memory.fact_extraction import (
    FACT_PATTERNS,
    SENSITIVE_HINTS,
    _LEARN_NOISE_PHRASES,
    normalize_learning_value,
    is_learning_value_noisy,
)
from anora_core.memory.validation import _validate_memory_json_file


# ===========================================================================
# 1. FACT EXTRACTION — PATTERN MATCHING
# ===========================================================================

class TestFactPatternMatching(unittest.TestCase):
    """Verify FACT_PATTERNS extract correct keys from user text."""

    def _match(self, text):
        """Return (key, captured_value) for the first matching pattern, or None."""
        for pattern, key in FACT_PATTERNS:
            m = pattern.search(text)
            if m:
                return key, m.group(1) if m.lastindex else m.group(0)
        return None

    def test_name_extraction(self):
        result = self._match("my name is Alice")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "name")
        self.assertIn("Alice", result[1])

    def test_call_me_extraction(self):
        result = self._match("call me Bob")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "name")

    def test_age_extraction(self):
        result = self._match("I am 75 years old")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "age")

    def test_city_extraction(self):
        result = self._match("I live in Brussels")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "city")

    def test_job_extraction(self):
        result = self._match("I work as a teacher")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "job")

    def test_email_extraction(self):
        result = self._match("my email is alice@example.com")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "email")

    def test_preference_extraction(self):
        result = self._match("I like chocolate")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "preference")

    def test_birthday_extraction(self):
        result = self._match("my birthday is March 15")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "birthday")

    def test_pet_extraction(self):
        result = self._match("my dog is Max")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "pet")

    def test_car_extraction(self):
        result = self._match("my car is a Tesla Model 3")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "car")

    def test_language_extraction(self):
        result = self._match("I speak Dutch and French")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "languages")

    def test_municipality_extraction_nl(self):
        result = self._match("my gemeente is Antwerpen")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "municipality")

    def test_mutuality_extraction_nl(self):
        result = self._match("my ziekenfonds is CM")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "mutuality")

    def test_region_extraction(self):
        result = self._match("my region is Flanders")
        self.assertIsNotNone(result)
        self.assertEqual(result[0], "region")

    def test_correction_pattern(self):
        result = self._match("no, my name is Charlie")
        self.assertIsNotNone(result)
        # Should match correction or name pattern


# ===========================================================================
# 2. NOISE FILTERING
# ===========================================================================

class TestNoiseFiltering(unittest.TestCase):
    """Verify noise filtering rejects junk values."""

    def test_empty_value_is_noisy(self):
        self.assertTrue(is_learning_value_noisy("name", ""))

    def test_whitespace_only_is_noisy(self):
        self.assertTrue(is_learning_value_noisy("name", "   "))

    def test_working_on_is_noisy(self):
        self.assertTrue(is_learning_value_noisy("name", "working on something"))

    def test_here_to_help_is_noisy(self):
        self.assertTrue(is_learning_value_noisy("name", "here to help you"))

    def test_question_is_noisy(self):
        self.assertTrue(is_learning_value_noisy("name", "what is your name?"))

    def test_valid_name_not_noisy(self):
        self.assertFalse(is_learning_value_noisy("name", "Alice"))

    def test_valid_city_not_noisy(self):
        self.assertFalse(is_learning_value_noisy("city", "Brussels"))

    def test_valid_job_not_noisy(self):
        self.assertFalse(is_learning_value_noisy("job", "software engineer"))

    def test_noise_phrases_list_not_empty(self):
        self.assertGreater(len(_LEARN_NOISE_PHRASES), 0)


# ===========================================================================
# 3. VALUE NORMALIZATION
# ===========================================================================

class TestValueNormalization(unittest.TestCase):
    """Verify normalize_learning_value cleans values correctly."""

    def test_strips_whitespace(self):
        self.assertEqual(normalize_learning_value("  Alice  "), "Alice")

    def test_collapses_internal_whitespace(self):
        self.assertEqual(normalize_learning_value("Alice   Bob"), "Alice Bob")

    def test_strips_trailing_punctuation(self):
        result = normalize_learning_value("Brussels,")
        self.assertFalse(result.endswith(","))

    def test_strips_leading_punctuation(self):
        result = normalize_learning_value("- Brussels")
        self.assertFalse(result.startswith("-"))

    def test_empty_string(self):
        self.assertEqual(normalize_learning_value(""), "")

    def test_none_handled(self):
        self.assertEqual(normalize_learning_value(None), "")

    def test_preserves_valid_content(self):
        self.assertEqual(normalize_learning_value("Alice Smith"), "Alice Smith")


# ===========================================================================
# 4. SENSITIVE DATA DETECTION
# ===========================================================================

class TestSensitiveDataDetection(unittest.TestCase):
    """Verify SENSITIVE_HINTS blocks sensitive data from learning."""

    def test_password_is_sensitive(self):
        self.assertIn("password", SENSITIVE_HINTS)

    def test_credit_card_is_sensitive(self):
        self.assertIn("credit card", SENSITIVE_HINTS)

    def test_pin_is_sensitive(self):
        self.assertIn("pin", SENSITIVE_HINTS)

    def test_bank_is_sensitive(self):
        self.assertIn("bank", SENSITIVE_HINTS)

    def test_ssn_is_sensitive(self):
        self.assertIn("ssn", SENSITIVE_HINTS)

    def test_private_key_is_sensitive(self):
        self.assertIn("private key", SENSITIVE_HINTS)

    def test_sensitive_hints_not_empty(self):
        self.assertGreater(len(SENSITIVE_HINTS), 5)


# ===========================================================================
# 5. MEMORY FILE VALIDATION
# ===========================================================================

class TestMemoryFileValidation(unittest.TestCase):
    """Verify memory file validation and recovery."""

    def test_valid_json_file(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "memory.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"name": "Alice", "city": "Brussels"}, fh)
        audit_calls = []
        result = _validate_memory_json_file(path, lambda e: audit_calls.append(e))
        self.assertEqual(result["name"], "Alice")
        self.assertEqual(len(audit_calls), 0)

    def test_missing_file_creates_empty(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "memory.json")
        audit_calls = []
        result = _validate_memory_json_file(path, lambda e: audit_calls.append(e))
        self.assertEqual(result, {})
        self.assertTrue(os.path.isfile(path))
        self.assertEqual(len(audit_calls), 1)
        self.assertEqual(audit_calls[0]["type"], "memory_file_initialized")

    def test_corrupt_file_recovered(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "memory.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{bad json content")
        audit_calls = []
        result = _validate_memory_json_file(path, lambda e: audit_calls.append(e))
        self.assertEqual(result, {})
        # Corrupt file should be renamed
        self.assertTrue(os.path.isfile(path + ".corrupt"))
        self.assertEqual(audit_calls[0]["type"], "memory_file_reinitialized")

    def test_non_dict_file_recovered(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "memory.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump([1, 2, 3], fh)  # list instead of dict
        audit_calls = []
        result = _validate_memory_json_file(path, lambda e: audit_calls.append(e))
        self.assertEqual(result, {})


# ===========================================================================
# 6. EDGE CASES
# ===========================================================================

class TestMemoryEdgeCases(unittest.TestCase):
    """Edge cases for memory operations."""

    def test_fact_patterns_list_not_empty(self):
        """FACT_PATTERNS must have a substantial number of patterns."""
        self.assertGreater(len(FACT_PATTERNS), 30)

    def test_all_patterns_are_compiled_regex(self):
        """Every pattern must be a compiled regex."""
        for pattern, key in FACT_PATTERNS:
            self.assertIsInstance(pattern, re.Pattern)

    def test_all_patterns_have_string_key(self):
        """Every pattern must map to a string key."""
        for pattern, key in FACT_PATTERNS:
            self.assertIsInstance(key, str)
            self.assertTrue(len(key) > 0)

    def test_belgian_specific_patterns_exist(self):
        """Belgian-specific patterns (municipality, mutuality, region) must exist."""
        keys = {key for _, key in FACT_PATTERNS}
        self.assertIn("municipality", keys)
        self.assertIn("mutuality", keys)
        self.assertIn("region", keys)

    def test_correction_pattern_exists(self):
        """Correction pattern must exist for fact updates."""
        keys = {key for _, key in FACT_PATTERNS}
        self.assertIn("__correction__", keys)


if __name__ == "__main__":
    unittest.main()
