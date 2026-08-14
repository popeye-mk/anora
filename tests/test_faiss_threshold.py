"""Tests for E5.3 — FAISS threshold hardening.

Verifies tiered scoring (inject / hint / discard), FAISS score logging,
and config-driven thresholds.
"""

import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from anora_services.memory_scorer import (
    FaissSnippets,
    _get_semantic_memory_snippets,
    _log_faiss_score,
    _FAISS_SCORE_LOG_PATH,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_hits(*scores):
    """Return fake FAISS result dicts with the given scores."""
    return [
        {"key": f"key{i}", "value": f"value{i}", "score": s}
        for i, s in enumerate(scores)
    ]


def _cfg(min_score=0.60, inject_score=0.75, logging_enabled=True):
    return {
        "semantic_memory_min_score": min_score,
        "semantic_memory_inject_score": inject_score,
        "faiss_score_logging_enabled": logging_enabled,
        "embedding_model": "test-model",
        "semantic_memory_index_path": "test.faiss",
    }


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestFaissThresholdTiering(unittest.TestCase):
    """Test the three-tier scoring behaviour."""

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_score_above_inject_is_firm(self, mock_search, mock_log):
        """Score >= 0.75 should appear in firm list."""
        mock_search.return_value = _make_hits(0.85)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 3)
        self.assertIsInstance(result, FaissSnippets)
        self.assertEqual(len(result.firm), 1)
        self.assertEqual(len(result.hints), 0)
        self.assertIn("key0: value0", result.firm)

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_score_in_hint_range(self, mock_search, mock_log):
        """Score 0.60–0.74 should appear in hints list."""
        mock_search.return_value = _make_hits(0.68)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 3)
        self.assertEqual(len(result.firm), 0)
        self.assertEqual(len(result.hints), 1)
        self.assertIn("key0: value0", result.hints)

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_score_below_min_discarded(self, mock_search, mock_log):
        """Score < 0.60 should be discarded entirely."""
        mock_search.return_value = _make_hits(0.40)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 3)
        self.assertEqual(len(result.firm), 0)
        self.assertEqual(len(result.hints), 0)

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_mixed_scores_sorted_into_tiers(self, mock_search, mock_log):
        """Multiple results at different score tiers are sorted properly."""
        mock_search.return_value = _make_hits(0.90, 0.70, 0.55, 0.80, 0.62)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 5)
        self.assertEqual(len(result.firm), 2)   # 0.90, 0.80
        self.assertEqual(len(result.hints), 2)  # 0.70, 0.62
        # 0.55 discarded

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_exact_boundary_inject(self, mock_search, mock_log):
        """Score == 0.75 should be firm (>=)."""
        mock_search.return_value = _make_hits(0.75)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 3)
        self.assertEqual(len(result.firm), 1)
        self.assertEqual(len(result.hints), 0)

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_exact_boundary_hint(self, mock_search, mock_log):
        """Score == 0.60 should be hint (>=)."""
        mock_search.return_value = _make_hits(0.60)
        result = _get_semantic_memory_snippets("test query", {"a": "b"}, _cfg(), 3)
        self.assertEqual(len(result.firm), 0)
        self.assertEqual(len(result.hints), 1)


class TestFaissThresholdConfigurable(unittest.TestCase):
    """Test that thresholds respect config values."""

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_custom_thresholds(self, mock_search, mock_log):
        """Custom min_score=0.40 and inject_score=0.60 change tiers."""
        mock_search.return_value = _make_hits(0.65, 0.50, 0.35)
        cfg = _cfg(min_score=0.40, inject_score=0.60)
        result = _get_semantic_memory_snippets("q", {"a": "b"}, cfg, 5)
        self.assertEqual(len(result.firm), 1)   # 0.65 >= 0.60
        self.assertEqual(len(result.hints), 1)  # 0.50 >= 0.40
        # 0.35 discarded


class TestFaissScoreLogging(unittest.TestCase):
    """Test FAISS score log file writes."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._orig_path = _FAISS_SCORE_LOG_PATH

    def tearDown(self):
        import anora_services.memory_scorer as ms
        ms._FAISS_SCORE_LOG_PATH = self._orig_path
        log_file = os.path.join(self._tmpdir, "faiss_scores.log")
        if os.path.exists(log_file):
            os.remove(log_file)
        if os.path.exists(self._tmpdir):
            os.rmdir(self._tmpdir)

    def test_log_entry_written(self):
        """Log line written with correct format."""
        import anora_services.memory_scorer as ms
        log_file = os.path.join(self._tmpdir, "faiss_scores.log")
        ms._FAISS_SCORE_LOG_PATH = log_file

        _log_faiss_score("what is my name", 0.82, "inject", _cfg())

        self.assertTrue(os.path.exists(log_file))
        with open(log_file, encoding="utf-8") as f:
            line = f.read().strip()
        parts = line.split(" | ")
        self.assertEqual(len(parts), 4)
        self.assertIn("what is my name", parts[1])
        self.assertEqual(parts[2], "0.8200")
        self.assertEqual(parts[3], "inject")

    def test_log_disabled(self):
        """No log written when faiss_score_logging_enabled is false."""
        import anora_services.memory_scorer as ms
        log_file = os.path.join(self._tmpdir, "faiss_scores.log")
        ms._FAISS_SCORE_LOG_PATH = log_file

        _log_faiss_score("query", 0.70, "hint", _cfg(logging_enabled=False))

        self.assertFalse(os.path.exists(log_file))

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_log_action_inject(self, mock_search, mock_log):
        """Firm hits → action 'inject' in log."""
        mock_search.return_value = _make_hits(0.85)
        _get_semantic_memory_snippets("q", {"a": "b"}, _cfg(), 3)
        mock_log.assert_called_once()
        args = mock_log.call_args[0]
        self.assertEqual(args[2], "inject")

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_log_action_hint(self, mock_search, mock_log):
        """Only hint-range hits → action 'hint' in log."""
        mock_search.return_value = _make_hits(0.65)
        _get_semantic_memory_snippets("q", {"a": "b"}, _cfg(), 3)
        mock_log.assert_called_once()
        args = mock_log.call_args[0]
        self.assertEqual(args[2], "hint")

    @patch("anora_services.memory_scorer._log_faiss_score")
    @patch("anora_services.memory_scorer._semantic_search_persistent", None)
    @patch("anora_services.memory_scorer._semantic_search_memory")
    @patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", True)
    def test_log_action_discard(self, mock_search, mock_log):
        """All scores below min → action 'discard' in log."""
        mock_search.return_value = _make_hits(0.30)
        _get_semantic_memory_snippets("q", {"a": "b"}, _cfg(), 3)
        mock_log.assert_called_once()
        args = mock_log.call_args[0]
        self.assertEqual(args[2], "discard")


class TestFaissSnippetsReturnType(unittest.TestCase):
    """Ensure empty/edge cases return valid FaissSnippets."""

    def test_no_semantic_search(self):
        """When FAISS unavailable, returns empty FaissSnippets."""
        with patch("anora_services.memory_scorer._SEMANTIC_SEARCH_AVAILABLE", False):
            result = _get_semantic_memory_snippets("q", {"a": "b"}, _cfg(), 3)
        self.assertIsInstance(result, FaissSnippets)
        self.assertEqual(result.firm, [])
        self.assertEqual(result.hints, [])

    def test_empty_memory(self):
        """Empty memory dict returns empty FaissSnippets."""
        result = _get_semantic_memory_snippets("q", {}, _cfg(), 3)
        self.assertIsInstance(result, FaissSnippets)
        self.assertEqual(result.firm, [])
        self.assertEqual(result.hints, [])


if __name__ == "__main__":
    unittest.main()
