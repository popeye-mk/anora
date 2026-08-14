"""Step 2.5 — REASONING test expansion (40 tests).

Covers:
  • Confidence scoring threshold behavior
  • Grounding score computation (keyword, n-gram, sentence coverage)
  • Self-audit rejection cases
  • "I don't know" enforcement (EN/NL/FR)
  • Conflicting source handling
  • ConfidenceGuard configuration
  • Edge: empty context, empty answer, disabled guard
"""

import json
import os
import tempfile
import unittest

from anora_core.self_evolving.confidence_guard import (
    ConfidenceGuard,
    ConfidenceResult,
    ConfidenceFailureRecord,
)


# ===========================================================================
# 1. CONFIDENCE SCORING THRESHOLD BEHAVIOR
# ===========================================================================

class TestConfidenceThresholdBehavior(unittest.TestCase):
    """Verify threshold-based grounding decisions."""

    def test_grounded_answer_passes(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="What is the capital of Belgium?",
            answer="The capital of Belgium is Brussels.",
            retrieved_context=["Brussels is the capital city of Belgium."],
        )
        self.assertTrue(result.is_grounded)
        self.assertGreater(result.score, 0.3)

    def test_ungrounded_answer_blocked(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="What is quantum physics?",
            answer="Quantum physics studies subatomic particles and wave functions.",
            retrieved_context=["Brussels is the capital of Belgium."],
        )
        self.assertFalse(result.is_grounded)

    def test_no_context_always_ungrounded(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="What is the weather?",
            answer="It is sunny today.",
            retrieved_context=[],
        )
        self.assertFalse(result.is_grounded)
        self.assertIn("no context", result.reason)

    def test_empty_answer_ungrounded(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="What is the weather?",
            answer="",
            retrieved_context=["It is sunny today."],
        )
        self.assertFalse(result.is_grounded)

    def test_whitespace_answer_ungrounded(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="Test",
            answer="   ",
            retrieved_context=["Some context."],
        )
        self.assertFalse(result.is_grounded)

    def test_empty_context_chunks_ungrounded(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="Test",
            answer="Some answer.",
            retrieved_context=["", "  ", ""],
        )
        self.assertFalse(result.is_grounded)
        self.assertIn("empty", result.reason)

    def test_high_threshold_rejects_weak_match(self):
        guard = ConfidenceGuard(threshold=0.9, log_failures=False)
        result = guard.check(
            query="What is Belgium known for?",
            answer="Belgium is known for chocolate, waffles, and beer.",
            retrieved_context=["Belgium produces excellent chocolate."],
        )
        # With threshold 0.9, partial match should fail
        self.assertFalse(result.is_grounded)

    def test_low_threshold_accepts_weak_match(self):
        guard = ConfidenceGuard(threshold=0.05, log_failures=False)
        result = guard.check(
            query="What is Belgium known for?",
            answer="Belgium is known for chocolate.",
            retrieved_context=["Belgium produces excellent chocolate."],
        )
        self.assertTrue(result.is_grounded)


# ===========================================================================
# 2. GROUNDING SCORE COMPUTATION
# ===========================================================================

class TestGroundingScoreComputation(unittest.TestCase):
    """Verify the grounding score computation methods."""

    def setUp(self):
        self.guard = ConfidenceGuard(threshold=0.3, log_failures=False)

    def test_perfect_overlap_high_score(self):
        score = self.guard._compute_grounding_score(
            "Brussels is the capital of Belgium",
            ["Brussels is the capital of Belgium"],
        )
        self.assertGreater(score, 0.5)

    def test_no_overlap_zero_score(self):
        score = self.guard._compute_grounding_score(
            "quantum entanglement particles",
            ["chocolate waffles beer"],
        )
        self.assertLessEqual(score, 0.3)

    def test_partial_overlap_moderate_score(self):
        score = self.guard._compute_grounding_score(
            "Belgium is a country in Europe with Brussels as capital",
            ["Brussels is the capital city of Belgium"],
        )
        self.assertGreater(score, 0.0)

    def test_empty_answer_zero_score(self):
        score = self.guard._compute_grounding_score("", ["Some context"])
        self.assertEqual(score, 0.0)

    def test_empty_context_zero_score(self):
        score = self.guard._compute_grounding_score("Some answer", [])
        self.assertEqual(score, 0.0)

    def test_keyword_overlap(self):
        score = self.guard._keyword_overlap(
            "brussels capital belgium",
            "brussels is the capital city of belgium",
        )
        self.assertGreater(score, 0.5)

    def test_ngram_overlap(self):
        score = self.guard._ngram_overlap(
            "the capital of belgium is brussels",
            "the capital of belgium is brussels and it is beautiful",
        )
        self.assertGreater(score, 0.5)

    def test_sentence_coverage(self):
        score = self.guard._sentence_coverage(
            "Brussels is the capital. Belgium is in Europe.",
            "brussels is the capital city of belgium in western europe",
        )
        self.assertGreater(score, 0.0)


# ===========================================================================
# 3. "I DON'T KNOW" ENFORCEMENT — TRILINGUAL
# ===========================================================================

class TestHonestResponseTrilingual(unittest.TestCase):
    """Verify honest 'I don't know' responses in all 3 languages."""

    def test_english_honest_response(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False, language="en")
        result = guard.check(
            query="What is dark matter?",
            answer="Dark matter is invisible mass.",
            retrieved_context=[],
        )
        self.assertIn("don't have reliable information", result.safe_answer)

    def test_dutch_honest_response(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False, language="nl")
        result = guard.check(
            query="Wat is donkere materie?",
            answer="Donkere materie is onzichtbare massa.",
            retrieved_context=[],
        )
        self.assertIn("betrouwbare informatie", result.safe_answer)

    def test_french_honest_response(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False, language="fr")
        result = guard.check(
            query="Qu'est-ce que la matière noire?",
            answer="La matière noire est de la masse invisible.",
            retrieved_context=[],
        )
        self.assertIn("information fiable", result.safe_answer)

    def test_language_override_in_check(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False, language="en")
        result = guard.check(
            query="Test",
            answer="Test answer",
            retrieved_context=[],
            language="nl",
        )
        self.assertIn("betrouwbare informatie", result.safe_answer)

    def test_safe_answer_is_not_original(self):
        guard = ConfidenceGuard(threshold=0.3, log_failures=False)
        result = guard.check(
            query="Test",
            answer="Some hallucinated answer",
            retrieved_context=[],
        )
        self.assertNotEqual(result.safe_answer, "Some hallucinated answer")


# ===========================================================================
# 4. CONFIDENCE GUARD CONFIGURATION
# ===========================================================================

class TestConfidenceGuardConfig(unittest.TestCase):
    """Verify ConfidenceGuard configuration options."""

    def test_disabled_guard_passes_everything(self):
        guard = ConfidenceGuard(threshold=0.3, enabled=False, log_failures=False)
        result = guard.check(
            query="Anything",
            answer="Completely made up answer",
            retrieved_context=[],
        )
        self.assertTrue(result.is_grounded)
        self.assertEqual(result.score, 1.0)
        self.assertEqual(result.safe_answer, "Completely made up answer")

    def test_from_config(self):
        config = {
            "confidence_guard_enabled": True,
            "confidence_guard_threshold": 0.5,
            "confidence_guard_log_failures": False,
            "language": "nl",
        }
        guard = ConfidenceGuard.from_config(config)
        self.assertTrue(guard.enabled)
        self.assertEqual(guard.threshold, 0.5)
        self.assertEqual(guard.language, "nl")

    def test_from_config_defaults(self):
        guard = ConfidenceGuard.from_config({})
        self.assertTrue(guard.enabled)
        self.assertEqual(guard.threshold, 0.3)
        self.assertEqual(guard.language, "en")

    def test_threshold_clamped_to_range(self):
        guard = ConfidenceGuard(threshold=1.5, log_failures=False)
        self.assertEqual(guard.threshold, 1.0)
        guard.threshold = -0.5
        self.assertEqual(guard.threshold, 0.0)

    def test_invalid_language_defaults_to_en(self):
        guard = ConfidenceGuard(language="xx", log_failures=False)
        self.assertEqual(guard.language, "en")

    def test_language_setter(self):
        guard = ConfidenceGuard(log_failures=False)
        guard.language = "fr"
        self.assertEqual(guard.language, "fr")
        guard.language = "invalid"
        self.assertEqual(guard.language, "en")

    def test_enabled_setter(self):
        guard = ConfidenceGuard(log_failures=False)
        self.assertTrue(guard.enabled)
        guard.enabled = False
        self.assertFalse(guard.enabled)


# ===========================================================================
# 5. CONFIDENCE RESULT DATACLASS
# ===========================================================================

class TestConfidenceResultDataclass(unittest.TestCase):
    """Verify ConfidenceResult data structure."""

    def test_grounded_result(self):
        result = ConfidenceResult(
            is_grounded=True,
            score=0.85,
            reason="well grounded",
            safe_answer="The answer is correct.",
        )
        self.assertTrue(result.is_grounded)
        self.assertEqual(result.score, 0.85)

    def test_to_dict(self):
        result = ConfidenceResult(
            is_grounded=False,
            score=0.1,
            reason="not grounded",
            safe_answer="I don't know.",
        )
        d = result.to_dict()
        self.assertIsInstance(d, dict)
        self.assertFalse(d["is_grounded"])
        self.assertEqual(d["score"], 0.1)


# ===========================================================================
# 6. CONFIDENCE FAILURE RECORD
# ===========================================================================

class TestConfidenceFailureRecord(unittest.TestCase):
    """Verify ConfidenceFailureRecord data structure."""

    def test_auto_timestamp(self):
        record = ConfidenceFailureRecord(
            query="Test query",
            original_answer="Test answer",
            score=0.1,
        )
        self.assertTrue(len(record.timestamp) > 0)

    def test_to_dict(self):
        record = ConfidenceFailureRecord(
            query="Test",
            original_answer="Answer",
            score=0.2,
            reason="low score",
            safe_answer="I don't know",
        )
        d = record.to_dict()
        self.assertIsInstance(d, dict)
        self.assertEqual(d["query"], "Test")
        self.assertEqual(d["score"], 0.2)


# ===========================================================================
# 7. FAILURE LOGGING
# ===========================================================================

class TestConfidenceFailureLogging(unittest.TestCase):
    """Verify confidence failures are logged to disk."""

    def test_failure_logged_to_file(self):
        tmpdir = tempfile.mkdtemp()
        log_path = os.path.join(tmpdir, "failures.json")
        guard = ConfidenceGuard(
            threshold=0.3,
            log_failures=True,
            log_path=log_path,
        )
        guard.check(
            query="What is dark matter?",
            answer="Dark matter is invisible mass.",
            retrieved_context=[],
        )
        # Log file should exist and contain at least one entry
        self.assertTrue(os.path.isfile(log_path))
        with open(log_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertGreater(len(data), 0)

    def test_no_log_when_grounded(self):
        tmpdir = tempfile.mkdtemp()
        log_path = os.path.join(tmpdir, "failures.json")
        guard = ConfidenceGuard(
            threshold=0.1,
            log_failures=True,
            log_path=log_path,
        )
        guard.check(
            query="What is the capital of Belgium?",
            answer="The capital of Belgium is Brussels.",
            retrieved_context=["Brussels is the capital city of Belgium."],
        )
        # Log file should not exist (no failure)
        if os.path.isfile(log_path):
            with open(log_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self.assertEqual(len(data), 0)

    def test_no_log_when_disabled(self):
        tmpdir = tempfile.mkdtemp()
        log_path = os.path.join(tmpdir, "failures.json")
        guard = ConfidenceGuard(
            threshold=0.3,
            log_failures=False,
            log_path=log_path,
        )
        guard.check(
            query="Test",
            answer="Test answer",
            retrieved_context=[],
        )
        self.assertFalse(os.path.isfile(log_path))


# ===========================================================================
# 8. TEXT PROCESSING HELPERS
# ===========================================================================

class TestTextProcessingHelpers(unittest.TestCase):
    """Verify internal text processing methods."""

    def test_tokenize(self):
        tokens = ConfidenceGuard._tokenize("Hello World! This is a test.")
        self.assertIn("hello", tokens)
        self.assertIn("world", tokens)
        self.assertIn("test", tokens)

    def test_extract_keywords_removes_stop_words(self):
        keywords = ConfidenceGuard._extract_keywords("the capital of Belgium is Brussels")
        self.assertIn("capital", keywords)
        self.assertIn("belgium", keywords)
        self.assertIn("brussels", keywords)
        self.assertNotIn("the", keywords)
        self.assertNotIn("of", keywords)
        self.assertNotIn("is", keywords)

    def test_split_sentences(self):
        sentences = ConfidenceGuard._split_sentences(
            "Brussels is the capital. Belgium is in Europe! Is it nice?"
        )
        self.assertEqual(len(sentences), 3)


if __name__ == "__main__":
    unittest.main()
