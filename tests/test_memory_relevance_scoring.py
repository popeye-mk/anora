"""
Step 1.5 — Memory relevance scoring tests.

Verifies that the memory relevance threshold (``memory_relevance_threshold``)
correctly gates which FAISS-retrieved memory facts are used in answers.

Coverage:
  - 3 tests: high-relevance memory → used correctly
  - 3 tests: low-relevance memory → correctly ignored
  - 2 tests: no memory match → answer without hallucination
  - 2 tests: multiple memories → only highest-relevance used
"""

import unittest
from typing import Any, Dict, List

from anora_core.memory.relevance import (
    extract_relevant_facts,
    filter_by_relevance,
    get_relevance_threshold,
    score_and_decide,
)


def _cfg(threshold: float = 0.7) -> Dict[str, Any]:
    """Return a minimal config dict with the given threshold."""
    return {"memory_relevance_threshold": threshold}


def _hit(key: str, value: str, score: float) -> Dict[str, Any]:
    """Create a fake FAISS search result."""
    return {"key": key, "value": value, "score": score}


# =========================================================================
# 1. High-relevance memory → used correctly (3 tests)
# =========================================================================

class TestHighRelevanceUsed(unittest.TestCase):
    """Facts with score >= threshold must be included in the answer context."""

    def test_high_score_fact_is_included(self):
        """A single fact at score 0.85 (above 0.7 threshold) is returned."""
        results = [_hit("favorite_color", "blue", 0.85)]
        filtered = filter_by_relevance(results, _cfg(0.7))
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["key"], "favorite_color")
        self.assertAlmostEqual(filtered[0]["score"], 0.85)

    def test_exact_threshold_fact_is_included(self):
        """A fact at exactly the threshold (0.7) is included (>= not >)."""
        results = [_hit("city", "Brussels", 0.70)]
        filtered = filter_by_relevance(results, _cfg(0.7))
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["key"], "city")

    def test_high_relevance_formatted_as_fact_string(self):
        """extract_relevant_facts returns 'key: value' strings for high-score hits."""
        results = [
            _hit("name", "Alice", 0.92),
            _hit("city", "Brussels", 0.88),
        ]
        facts = extract_relevant_facts(results, _cfg(0.7))
        self.assertEqual(len(facts), 2)
        self.assertIn("name: Alice", facts)
        self.assertIn("city: Brussels", facts)


# =========================================================================
# 2. Low-relevance memory → correctly ignored (3 tests)
# =========================================================================

class TestLowRelevanceIgnored(unittest.TestCase):
    """Facts with score < threshold must be silently discarded."""

    def test_below_threshold_fact_is_excluded(self):
        """A fact at score 0.55 (below 0.7 threshold) is filtered out."""
        results = [_hit("random_fact", "something", 0.55)]
        filtered = filter_by_relevance(results, _cfg(0.7))
        self.assertEqual(len(filtered), 0)

    def test_just_below_threshold_is_excluded(self):
        """A fact at 0.699 (just below 0.7) is excluded — strict boundary."""
        results = [_hit("pet", "cat", 0.699)]
        filtered = filter_by_relevance(results, _cfg(0.7))
        self.assertEqual(len(filtered), 0)

    def test_low_relevance_produces_no_fact_strings(self):
        """extract_relevant_facts returns empty list when all scores are low."""
        results = [
            _hit("hobby", "painting", 0.45),
            _hit("food", "pizza", 0.30),
        ]
        facts = extract_relevant_facts(results, _cfg(0.7))
        self.assertEqual(facts, [])


# =========================================================================
# 3. No memory match → answer without hallucination (2 tests)
# =========================================================================

class TestNoMemoryMatch(unittest.TestCase):
    """When no memory results exist, the system must not invent facts."""

    def test_empty_results_returns_empty(self):
        """Empty result list → empty filtered list (no hallucination)."""
        filtered = filter_by_relevance([], _cfg(0.7))
        self.assertEqual(filtered, [])
        facts = extract_relevant_facts([], _cfg(0.7))
        self.assertEqual(facts, [])

    def test_no_match_decision_has_no_context(self):
        """score_and_decide with empty results reports has_context=False."""
        decision = score_and_decide([], _cfg(0.7))
        self.assertFalse(decision["has_context"])
        self.assertEqual(decision["relevant_facts"], [])
        self.assertEqual(decision["ignored_count"], 0)
        self.assertAlmostEqual(decision["top_score"], 0.0)


# =========================================================================
# 4. Multiple memories → only highest-relevance used (2 tests)
# =========================================================================

class TestMultipleMemoriesFiltered(unittest.TestCase):
    """When multiple memories are retrieved, only those above threshold are kept."""

    def test_mixed_scores_only_high_kept(self):
        """Mix of high and low scores → only high-score facts survive."""
        results = [
            _hit("name", "Alice", 0.95),
            _hit("hobby", "painting", 0.40),
            _hit("city", "Brussels", 0.82),
            _hit("random", "noise", 0.20),
        ]
        filtered = filter_by_relevance(results, _cfg(0.7))
        self.assertEqual(len(filtered), 2)
        # Sorted by score descending
        self.assertEqual(filtered[0]["key"], "name")
        self.assertEqual(filtered[1]["key"], "city")

    def test_decision_summary_counts_ignored(self):
        """score_and_decide correctly counts ignored low-relevance facts."""
        results = [
            _hit("name", "Alice", 0.95),
            _hit("hobby", "painting", 0.40),
            _hit("food", "pizza", 0.30),
            _hit("city", "Brussels", 0.82),
        ]
        decision = score_and_decide(results, _cfg(0.7))
        self.assertTrue(decision["has_context"])
        self.assertEqual(len(decision["relevant_facts"]), 2)
        self.assertEqual(decision["ignored_count"], 2)
        self.assertAlmostEqual(decision["top_score"], 0.95)
        self.assertAlmostEqual(decision["threshold"], 0.7)


# =========================================================================
# Bonus: threshold configuration edge cases
# =========================================================================

class TestThresholdConfig(unittest.TestCase):
    """Verify threshold is read correctly from config with safe fallbacks."""

    def test_default_threshold_is_0_7(self):
        """When config key is missing, default threshold is 0.7."""
        self.assertAlmostEqual(get_relevance_threshold({}), 0.7)

    def test_custom_threshold_respected(self):
        """Custom threshold value from config is used."""
        self.assertAlmostEqual(get_relevance_threshold({"memory_relevance_threshold": 0.5}), 0.5)

    def test_threshold_clamped_to_valid_range(self):
        """Threshold is clamped to [0.0, 1.0]."""
        self.assertAlmostEqual(get_relevance_threshold({"memory_relevance_threshold": 1.5}), 1.0)
        self.assertAlmostEqual(get_relevance_threshold({"memory_relevance_threshold": -0.3}), 0.0)

    def test_invalid_threshold_falls_back(self):
        """Non-numeric threshold falls back to default 0.7."""
        self.assertAlmostEqual(get_relevance_threshold({"memory_relevance_threshold": "bad"}), 0.7)


if __name__ == "__main__":
    unittest.main()
