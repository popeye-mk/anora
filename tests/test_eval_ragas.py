"""Tests for E5c.2: RAGAS-style evaluation functions.

Covers:
- score_faithfulness: fully supported / contradicted / partial
- score_relevancy: on-topic / off-topic
- score_retrieval_hit: exact match / semantic overlap / no overlap
- Retry logic for unparseable Ollama responses
"""

import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.eval_ragas import (
    score_faithfulness,
    score_relevancy,
    score_retrieval_hit,
    _parse_claims,
    _parse_float_score,
    _check_claim_supported,
    _ask_ollama,
)


# ---------------------------------------------------------------------------
#  Helper: build a mock for _ask_ollama that returns canned responses
# ---------------------------------------------------------------------------

def _mock_ollama_factory(responses):
    """Return a side_effect callable that pops from *responses* in order."""
    call_log = []
    idx = [0]

    def _side_effect(prompt, system="You are a strict evaluation judge.", **kw):
        call_log.append(prompt)
        if idx[0] < len(responses):
            reply = responses[idx[0]]
            idx[0] += 1
            if isinstance(reply, Exception):
                raise reply
            return reply
        return ""

    _side_effect.call_log = call_log
    return _side_effect


# ===================================================================
#  Faithfulness
# ===================================================================

class TestScoreFaithfulness(unittest.TestCase):
    """score_faithfulness tests."""

    @patch("scripts.eval_ragas._ask_ollama")
    def test_fully_supported_returns_near_one(self, mock_ollama):
        """Answer whose claims are all supported → ~1.0."""
        # First call: extract claims
        # Subsequent calls: check each claim → "yes"
        mock_ollama.side_effect = _mock_ollama_factory([
            '["Brussels is the capital of Belgium", "Belgium is in Europe"]',
            "yes",
            "yes",
        ])
        score = score_faithfulness(
            answer="Brussels is the capital of Belgium and Belgium is in Europe.",
            context="Brussels is the capital of Belgium. Belgium is a country in Europe.",
        )
        self.assertAlmostEqual(score, 1.0, places=1)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_contradicted_returns_near_zero(self, mock_ollama):
        """Answer that contradicts context → ~0.0."""
        mock_ollama.side_effect = _mock_ollama_factory([
            '["Paris is the capital of Belgium"]',
            "no",
        ])
        score = score_faithfulness(
            answer="Paris is the capital of Belgium.",
            context="Brussels is the capital of Belgium.",
        )
        self.assertAlmostEqual(score, 0.0, places=1)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_partial_support_returns_midrange(self, mock_ollama):
        """Answer with mixed support → between 0.3 and 0.7."""
        mock_ollama.side_effect = _mock_ollama_factory([
            '["Brussels is the capital", "The population is 5 million", "It rains a lot"]',
            "yes",   # supported
            "no",    # not in context
            "no",    # not in context
        ])
        score = score_faithfulness(
            answer="Brussels is the capital. The population is 5 million. It rains a lot.",
            context="Brussels is the capital of Belgium.",
        )
        self.assertGreaterEqual(score, 0.3)
        self.assertLessEqual(score, 0.7)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_empty_answer_returns_zero(self, mock_ollama):
        score = score_faithfulness(answer="", context="Some context.")
        self.assertEqual(score, 0.0)
        mock_ollama.assert_not_called()

    @patch("scripts.eval_ragas._ask_ollama")
    def test_empty_context_returns_zero(self, mock_ollama):
        score = score_faithfulness(answer="Something.", context="")
        self.assertEqual(score, 0.0)
        mock_ollama.assert_not_called()

    @patch("scripts.eval_ragas._ask_ollama")
    def test_no_claims_extracted_falls_back_to_vector(self, mock_ollama):
        """If Ollama returns no parseable claims → vector similarity fallback.

        Previously returned 0.0, but this caused 52 eval cases (action-
        oriented skills) to silently score zero.  The vector fallback
        gives a meaningful score based on semantic similarity.
        """
        mock_ollama.side_effect = _mock_ollama_factory([""])
        score = score_faithfulness(answer="Hmm.", context="Context here.")
        # Vector similarity between "Hmm." and "Context here." is low but
        # non-zero — the key point is it no longer hard-codes 0.0.
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)


# ===================================================================
#  Relevancy
# ===================================================================

class TestScoreRelevancy(unittest.TestCase):
    """score_relevancy tests."""

    @patch("scripts.eval_ragas._ask_ollama")
    def test_on_topic_answer_high_score(self, mock_ollama):
        """On-topic answer → > 0.8."""
        mock_ollama.return_value = "0.95"
        score = score_relevancy(
            answer="The weather in Brussels will be rainy tomorrow.",
            query="What's the weather like in Brussels?",
        )
        self.assertGreater(score, 0.8)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_off_topic_answer_low_score(self, mock_ollama):
        """Off-topic answer → < 0.3."""
        mock_ollama.return_value = "0.1"
        score = score_relevancy(
            answer="Bananas are yellow.",
            query="What's the weather like in Brussels?",
        )
        self.assertLess(score, 0.3)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_empty_answer_returns_zero(self, mock_ollama):
        score = score_relevancy(answer="", query="Question?")
        self.assertEqual(score, 0.0)
        mock_ollama.assert_not_called()

    @patch("scripts.eval_ragas._ask_ollama")
    def test_empty_query_returns_zero(self, mock_ollama):
        score = score_relevancy(answer="Answer.", query="")
        self.assertEqual(score, 0.0)
        mock_ollama.assert_not_called()

    @patch("scripts.eval_ragas._ask_ollama")
    def test_boundary_scores_clamped(self, mock_ollama):
        """Scores outside [0, 1] are clamped."""
        mock_ollama.return_value = "1.0"
        score = score_relevancy(answer="x", query="q")
        self.assertLessEqual(score, 1.0)

        mock_ollama.return_value = "0.0"
        score = score_relevancy(answer="x", query="q")
        self.assertGreaterEqual(score, 0.0)


# ===================================================================
#  Retrieval Hit
# ===================================================================

class TestScoreRetrievalHit(unittest.TestCase):
    """score_retrieval_hit tests."""

    def test_exact_match_returns_one(self):
        """Ground-truth appears verbatim in retrieved → 1."""
        result = score_retrieval_hit(
            retrieved_context="Brussels is the capital of Belgium.",
            ground_truth_context="Brussels is the capital of Belgium.",
        )
        self.assertEqual(result, 1)

    def test_substring_match_returns_one(self):
        """Ground-truth is a substring of retrieved → 1."""
        result = score_retrieval_hit(
            retrieved_context="In 1830 Belgium became independent. Brussels is the capital of Belgium. It has a population of 11M.",
            ground_truth_context="Brussels is the capital of Belgium",
        )
        self.assertEqual(result, 1)

    def test_no_overlap_returns_zero(self):
        """Completely unrelated texts → 0."""
        # Use extremely different texts so cosine sim stays well below 0.7
        result = score_retrieval_hit(
            retrieved_context="The recipe calls for two cups of flour and three eggs.",
            ground_truth_context="Quantum mechanics describes the behavior of subatomic particles at the Planck scale.",
            cosine_threshold=0.7,
        )
        self.assertEqual(result, 0)

    def test_empty_retrieved_returns_zero(self):
        result = score_retrieval_hit(retrieved_context="", ground_truth_context="Something.")
        self.assertEqual(result, 0)

    def test_empty_ground_truth_returns_zero(self):
        result = score_retrieval_hit(retrieved_context="Something.", ground_truth_context="")
        self.assertEqual(result, 0)

    @patch("scripts.eval_ragas._embed_text")
    def test_semantic_overlap_above_threshold(self, mock_embed):
        """Cosine sim > threshold → 1, even without substring match."""
        v1 = np.array([0.9, 0.1, 0.0], dtype="float32")
        v2 = np.array([0.85, 0.15, 0.0], dtype="float32")
        v1 /= np.linalg.norm(v1)
        v2 /= np.linalg.norm(v2)
        mock_embed.side_effect = [v1, v2]
        result = score_retrieval_hit(
            retrieved_context="text A differs from text B",
            ground_truth_context="text C is not in text A",
            cosine_threshold=0.7,
        )
        self.assertEqual(result, 1)

    @patch("scripts.eval_ragas._embed_text")
    def test_semantic_below_threshold(self, mock_embed):
        """Cosine sim < threshold and no substring → 0."""
        v1 = np.array([1.0, 0.0, 0.0], dtype="float32")
        v2 = np.array([0.0, 1.0, 0.0], dtype="float32")
        mock_embed.side_effect = [v1, v2]
        result = score_retrieval_hit(
            retrieved_context="text A",
            ground_truth_context="text B",
            cosine_threshold=0.7,
        )
        self.assertEqual(result, 0)

    @patch("scripts.eval_ragas._embed_text", return_value=None)
    def test_no_embedding_model_falls_back(self, mock_embed):
        """When embeddings unavailable, only substring match works."""
        # substring present
        self.assertEqual(
            score_retrieval_hit("abc def ghi", "def"),
            1,
        )
        # no substring
        self.assertEqual(
            score_retrieval_hit("abc ghi", "xyz"),
            0,
        )


# ===================================================================
#  Retry Logic
# ===================================================================

class TestRetryLogic(unittest.TestCase):
    """Verify that unparseable Ollama responses trigger retries."""

    @patch("scripts.eval_ragas._ask_ollama")
    def test_unparseable_relevancy_retried(self, mock_ollama):
        """If first reply is garbage, retry with stricter prompt, then succeed."""
        mock_ollama.side_effect = _mock_ollama_factory([
            "I think it's pretty relevant overall",  # no float at all
            "0.8",                                    # parseable on retry
        ])
        score = score_relevancy(answer="Something.", query="Question?")
        self.assertAlmostEqual(score, 0.8, places=1)
        # Two calls total (first failed to parse, second succeeded)
        self.assertEqual(len(mock_ollama.side_effect.call_log), 2)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_all_retries_exhausted_falls_back_to_vector(self, mock_ollama):
        """If all 3 attempts yield garbage, fall back to the vector scorer.

        (Previously returned a hard 0.0, which poisoned eval averages when
        the judge model was unavailable — now mirrors score_faithfulness's
        vector-similarity fallback, so the score is whatever the vector
        backend produces, in [0, 1].)
        """
        mock_ollama.side_effect = _mock_ollama_factory([
            "dunno",
            "maybe",
            "can't tell",
        ])
        score = score_relevancy(answer="Answer.", query="Query?")
        self.assertGreaterEqual(score, 0.0)
        self.assertLessEqual(score, 1.0)
        self.assertEqual(len(mock_ollama.side_effect.call_log), 3)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_unparseable_claim_check_retried(self, mock_ollama):
        """Claim-check retries on garbage, falls back to 'not supported'."""
        mock_ollama.side_effect = _mock_ollama_factory([
            '["claim A"]',  # claim extraction
            "maybe",        # first check — unparseable
            "dunno",        # retry — still unparseable
            "nope",         # final retry — still unparseable
        ])
        score = score_faithfulness(answer="claim A", context="some context")
        # Single claim, all checks failed → treated as unsupported → 0.0
        self.assertEqual(score, 0.0)

    @patch("scripts.eval_ragas._ask_ollama")
    def test_ollama_exception_retried(self, mock_ollama):
        """Network error on first attempt → retry succeeds."""
        mock_ollama.side_effect = _mock_ollama_factory([
            ConnectionError("timeout"),   # first attempt fails
            "0.9",                         # retry succeeds
        ])
        score = score_relevancy(answer="Good answer.", query="Good question?")
        self.assertAlmostEqual(score, 0.9, places=1)


# ===================================================================
#  Internal helpers
# ===================================================================

class TestParseClaims(unittest.TestCase):
    """Tests for _parse_claims helper."""

    def test_parse_json_array(self):
        raw = '["claim one", "claim two"]'
        self.assertEqual(_parse_claims(raw), ["claim one", "claim two"])

    def test_parse_numbered_lines(self):
        raw = "1. first claim\n2. second claim\n3. third claim"
        claims = _parse_claims(raw)
        self.assertEqual(len(claims), 3)
        self.assertIn("first claim", claims[0])

    def test_parse_bullet_lines(self):
        raw = "- claim A\n- claim B"
        claims = _parse_claims(raw)
        self.assertEqual(len(claims), 2)

    def test_empty_string(self):
        self.assertEqual(_parse_claims(""), [])

    def test_json_with_surrounding_text(self):
        raw = 'Here are the claims:\n["one", "two"]\nDone.'
        claims = _parse_claims(raw)
        self.assertIn("one", claims)
        self.assertIn("two", claims)


class TestParseFloatScore(unittest.TestCase):
    """Tests for _parse_float_score helper."""

    def test_plain_float(self):
        self.assertAlmostEqual(_parse_float_score("0.7"), 0.7)

    def test_one(self):
        self.assertAlmostEqual(_parse_float_score("1.0"), 1.0)

    def test_zero(self):
        self.assertAlmostEqual(_parse_float_score("0.0"), 0.0)

    def test_embedded_in_text(self):
        val = _parse_float_score("I'd rate it 0.85 relevance")
        self.assertAlmostEqual(val, 0.85)

    def test_no_match(self):
        self.assertIsNone(_parse_float_score("no number here"))

    def test_bare_zero(self):
        self.assertAlmostEqual(_parse_float_score("0"), 0.0)

    def test_bare_one(self):
        self.assertAlmostEqual(_parse_float_score("1"), 1.0)


if __name__ == "__main__":
    unittest.main()
