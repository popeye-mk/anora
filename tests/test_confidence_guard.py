"""Tests for anora_core.self_evolving.confidence_guard.

Validates that ConfidenceGuard correctly:
- Passes grounded answers through
- Blocks ungrounded answers
- Returns honest "I don't know" responses in EN/NL/FR
- Handles empty context
- Respects threshold configuration
- Can be disabled by config
- Logs failures to disk
- Computes grounding scores correctly
"""

from __future__ import annotations

import json
import os
import tempfile
from unittest.mock import patch

import pytest

from anora_core.self_evolving.confidence_guard import (
    ConfidenceGuard,
    ConfidenceResult,
    ConfidenceFailureRecord,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def guard():
    """Default ConfidenceGuard with logging disabled."""
    return ConfidenceGuard(threshold=0.3, log_failures=False)


@pytest.fixture
def guard_with_log(tmp_path):
    """ConfidenceGuard with logging to a temp file."""
    log_path = str(tmp_path / "confidence_failures.json")
    return ConfidenceGuard(
        threshold=0.3,
        log_failures=True,
        log_path=log_path,
    )


@pytest.fixture
def grounded_data():
    """A query/answer/context triple where the answer IS grounded."""
    return {
        "query": "What is the capital of Belgium?",
        "answer": "The capital of Belgium is Brussels.",
        "context": [
            "Brussels is the capital city of Belgium.",
            "Belgium is a country in Western Europe.",
        ],
    }


@pytest.fixture
def ungrounded_data():
    """A query/answer/context triple where the answer is NOT grounded."""
    return {
        "query": "What is quantum entanglement?",
        "answer": "Quantum entanglement is a phenomenon where two particles become linked and instantaneously affect each other regardless of distance.",
        "context": [
            "Brussels is the capital city of Belgium.",
            "The weather in Antwerp is rainy today.",
        ],
    }


# ---------------------------------------------------------------------------
# Basic grounding tests
# ---------------------------------------------------------------------------


class TestGroundedAnswer:
    """Tests for answers that ARE grounded in context."""

    def test_grounded_answer_passes(self, guard, grounded_data):
        result = guard.check(
            query=grounded_data["query"],
            answer=grounded_data["answer"],
            retrieved_context=grounded_data["context"],
        )
        assert result.is_grounded
        assert result.score > 0.0
        assert result.safe_answer == grounded_data["answer"]

    def test_grounded_answer_has_positive_score(self, guard, grounded_data):
        result = guard.check(
            query=grounded_data["query"],
            answer=grounded_data["answer"],
            retrieved_context=grounded_data["context"],
        )
        assert result.score >= guard.threshold

    def test_exact_context_match_high_score(self, guard):
        """When answer is nearly identical to context, score should be high."""
        context = ["The Eiffel Tower is 330 meters tall and located in Paris."]
        answer = "The Eiffel Tower is 330 meters tall and located in Paris."
        result = guard.check("How tall is the Eiffel Tower?", answer, context)
        assert result.is_grounded
        assert result.score >= 0.5

    def test_partial_context_match(self, guard):
        """Answer partially supported by context."""
        context = [
            "Python is a programming language created by Guido van Rossum.",
            "Python was first released in 1991.",
        ]
        answer = "Python is a programming language created by Guido van Rossum in 1991."
        result = guard.check("What is Python?", answer, context)
        assert result.is_grounded


class TestUngroundedAnswer:
    """Tests for answers that are NOT grounded in context."""

    def test_ungrounded_answer_blocked(self, guard, ungrounded_data):
        result = guard.check(
            query=ungrounded_data["query"],
            answer=ungrounded_data["answer"],
            retrieved_context=ungrounded_data["context"],
        )
        assert not result.is_grounded
        assert result.score < guard.threshold

    def test_empty_context_always_fails(self, guard):
        result = guard.check(
            query="What is the meaning of life?",
            answer="The meaning of life is 42.",
            retrieved_context=[],
        )
        assert not result.is_grounded
        assert result.score == 0.0
        assert "no context retrieved" in result.reason

    def test_none_like_context_fails(self, guard):
        """Context list with only empty strings should fail."""
        result = guard.check(
            query="What is the meaning of life?",
            answer="The meaning of life is 42.",
            retrieved_context=["", "  ", ""],
        )
        assert not result.is_grounded
        assert "empty" in result.reason.lower()

    def test_empty_answer_fails(self, guard):
        result = guard.check(
            query="What is the meaning of life?",
            answer="",
            retrieved_context=["Some context here."],
        )
        assert not result.is_grounded


# ---------------------------------------------------------------------------
# Safe answer tests (honest responses)
# ---------------------------------------------------------------------------


class TestSafeAnswer:
    """Tests for the honest 'I don't know' responses."""

    def test_safe_answer_is_honest_not_rude(self, guard):
        result = guard.check(
            query="What is dark matter?",
            answer="Dark matter is invisible stuff in space.",
            retrieved_context=[],
        )
        assert not result.is_grounded
        # Should NOT contain rude dismissals
        safe = result.safe_answer.lower()
        assert "i don't know" not in safe or "reliable" in safe
        # Should offer to help
        assert "search" in safe or "skill" in safe or "cherche" in safe or "opzoek" in safe

    def test_safe_answer_trilingual_en(self, guard):
        result = guard.check(
            query="What is dark matter?",
            answer="Dark matter is invisible.",
            retrieved_context=[],
            language="en",
        )
        assert "reliable information" in result.safe_answer
        assert "search" in result.safe_answer.lower() or "skill" in result.safe_answer.lower()

    def test_safe_answer_trilingual_nl(self, guard):
        result = guard.check(
            query="Wat is donkere materie?",
            answer="Donkere materie is onzichtbaar.",
            retrieved_context=[],
            language="nl",
        )
        assert "betrouwbare informatie" in result.safe_answer
        assert "opzoek" in result.safe_answer.lower() or "skill" in result.safe_answer.lower()

    def test_safe_answer_trilingual_fr(self, guard):
        result = guard.check(
            query="Qu'est-ce que la matière noire?",
            answer="La matière noire est invisible.",
            retrieved_context=[],
            language="fr",
        )
        assert "fiable" in result.safe_answer
        assert "cherche" in result.safe_answer.lower() or "compétence" in result.safe_answer.lower()

    def test_safe_answer_includes_topic(self, guard):
        """When query has a clear topic, the safe answer should mention it."""
        result = guard.check(
            query="What is quantum computing?",
            answer="Quantum computing uses qubits.",
            retrieved_context=[],
            language="en",
        )
        assert "quantum computing" in result.safe_answer.lower()


# ---------------------------------------------------------------------------
# Configuration tests
# ---------------------------------------------------------------------------


class TestConfiguration:
    """Tests for ConfidenceGuard configuration."""

    def test_threshold_configurable(self):
        guard = ConfidenceGuard(threshold=0.8)
        assert guard.threshold == 0.8

    def test_threshold_clamped_to_valid_range(self):
        guard = ConfidenceGuard(threshold=1.5)
        assert guard.threshold == 1.0
        guard2 = ConfidenceGuard(threshold=-0.5)
        assert guard2.threshold == 0.0

    def test_disabled_by_config_passes_everything(self):
        guard = ConfidenceGuard(enabled=False)
        result = guard.check(
            query="Anything",
            answer="Totally made up answer with no basis.",
            retrieved_context=[],
        )
        assert result.is_grounded
        assert result.score == 1.0
        assert result.safe_answer == "Totally made up answer with no basis."

    def test_from_config_dict(self):
        config = {
            "confidence_guard_enabled": True,
            "confidence_guard_threshold": 0.5,
            "confidence_guard_log_failures": False,
            "language": "nl",
        }
        guard = ConfidenceGuard.from_config(config)
        assert guard.enabled
        assert guard.threshold == 0.5
        assert guard.language == "nl"

    def test_from_config_with_overrides(self):
        config = {
            "confidence_guard_enabled": True,
            "confidence_guard_threshold": 0.5,
        }
        guard = ConfidenceGuard.from_config(config, threshold=0.7, enabled=False)
        assert not guard.enabled
        assert guard.threshold == 0.7

    def test_from_config_defaults(self):
        guard = ConfidenceGuard.from_config({})
        assert guard.enabled
        assert guard.threshold == 0.3

    def test_language_setter_validates(self):
        guard = ConfidenceGuard()
        guard.language = "nl"
        assert guard.language == "nl"
        guard.language = "invalid"
        assert guard.language == "en"  # falls back to en


# ---------------------------------------------------------------------------
# Failure logging tests
# ---------------------------------------------------------------------------


class TestFailureLogging:
    """Tests for confidence failure logging."""

    def test_failure_logged_to_disk(self, guard_with_log):
        guard_with_log.check(
            query="What is dark matter?",
            answer="Dark matter is invisible.",
            retrieved_context=[],
        )
        log = guard_with_log.get_failure_log()
        assert len(log) >= 1
        assert log[0]["query"] == "What is dark matter?"

    def test_multiple_failures_logged(self, guard_with_log):
        for i in range(5):
            guard_with_log.check(
                query=f"Question {i}",
                answer=f"Answer {i} with no basis.",
                retrieved_context=[],
            )
        log = guard_with_log.get_failure_log()
        assert len(log) == 5

    def test_failure_log_has_correct_fields(self, guard_with_log):
        guard_with_log.check(
            query="Test query",
            answer="Test answer",
            retrieved_context=[],
        )
        log = guard_with_log.get_failure_log()
        assert len(log) >= 1
        entry = log[0]
        assert "timestamp" in entry
        assert "query" in entry
        assert "original_answer" in entry
        assert "score" in entry
        assert "reason" in entry

    def test_failure_stats(self, guard_with_log):
        for i in range(3):
            guard_with_log.check(
                query=f"Question {i}",
                answer=f"Answer {i}",
                retrieved_context=[],
            )
        stats = guard_with_log.get_failure_stats()
        assert stats["total_failures"] == 3
        assert "common_reasons" in stats

    def test_no_log_when_disabled(self, tmp_path):
        log_path = str(tmp_path / "should_not_exist.json")
        guard = ConfidenceGuard(log_failures=False, log_path=log_path)
        guard.check("Q", "A", [])
        assert not os.path.exists(log_path)

    def test_score_logged_to_fix_memory_when_below_threshold(self, guard_with_log):
        """When score is below threshold, the failure should be logged."""
        guard_with_log.check(
            query="What is the speed of light?",
            answer="The speed of light is very fast.",
            retrieved_context=["Belgium is in Europe."],
        )
        log = guard_with_log.get_failure_log()
        # Should have logged at least one failure
        assert len(log) >= 1


# ---------------------------------------------------------------------------
# Grounding score computation tests
# ---------------------------------------------------------------------------


class TestGroundingScore:
    """Tests for the grounding score computation."""

    def test_identical_text_high_score(self, guard):
        text = "The quick brown fox jumps over the lazy dog."
        score = guard._compute_grounding_score(text, [text])
        assert score >= 0.8

    def test_no_overlap_low_score(self, guard):
        answer = "Quantum mechanics describes subatomic particles."
        context = ["The recipe calls for flour, sugar, and eggs."]
        score = guard._compute_grounding_score(answer, context)
        assert score < 0.3

    def test_partial_overlap_medium_score(self, guard):
        answer = "Brussels is the capital of Belgium and home to the EU."
        context = ["Brussels is the capital city of Belgium."]
        score = guard._compute_grounding_score(answer, context)
        assert 0.2 < score < 0.9

    def test_empty_answer_zero_score(self, guard):
        score = guard._compute_grounding_score("", ["Some context."])
        assert score == 0.0

    def test_empty_context_zero_score(self, guard):
        score = guard._compute_grounding_score("Some answer.", [])
        assert score == 0.0


# ---------------------------------------------------------------------------
# Text processing tests
# ---------------------------------------------------------------------------


class TestTextProcessing:
    """Tests for internal text processing helpers."""

    def test_tokenize(self):
        tokens = ConfidenceGuard._tokenize("Hello, World! This is a test.")
        assert "hello" in tokens
        assert "world" in tokens
        assert "test" in tokens

    def test_extract_keywords_removes_stop_words(self):
        keywords = ConfidenceGuard._extract_keywords(
            "The quick brown fox jumps over the lazy dog"
        )
        assert "the" not in keywords
        assert "over" not in keywords
        assert "quick" in keywords
        assert "brown" in keywords
        assert "fox" in keywords

    def test_split_sentences(self):
        sentences = ConfidenceGuard._split_sentences(
            "First sentence. Second sentence! Third sentence?"
        )
        assert len(sentences) == 3

    def test_extract_topic_from_query(self):
        topic = ConfidenceGuard._extract_topic("What is quantum computing?")
        assert "quantum computing" in topic.lower()

    def test_extract_topic_dutch(self):
        topic = ConfidenceGuard._extract_topic("Wat is kwantumcomputing?")
        assert "kwantumcomputing" in topic.lower()


# ---------------------------------------------------------------------------
# ConfidenceResult dataclass tests
# ---------------------------------------------------------------------------


class TestConfidenceResult:
    """Tests for the ConfidenceResult dataclass."""

    def test_to_dict(self):
        result = ConfidenceResult(
            is_grounded=True,
            score=0.85,
            reason="test",
            safe_answer="test answer",
        )
        d = result.to_dict()
        assert d["is_grounded"] is True
        assert d["score"] == 0.85
        assert d["reason"] == "test"
        assert d["safe_answer"] == "test answer"


class TestConfidenceFailureRecord:
    """Tests for the ConfidenceFailureRecord dataclass."""

    def test_auto_timestamp(self):
        record = ConfidenceFailureRecord(query="test")
        assert record.timestamp  # should be auto-set

    def test_to_dict(self):
        record = ConfidenceFailureRecord(
            query="test query",
            original_answer="test answer",
            score=0.1,
            reason="low score",
        )
        d = record.to_dict()
        assert d["query"] == "test query"
        assert d["score"] == 0.1
