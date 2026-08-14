"""Tests for scripts/eval_mrr.py — Mean Reciprocal Rank evaluation."""
from __future__ import annotations

import json
import os
import tempfile

import pytest

from scripts.eval_mrr import (
    _find_rank,
    compute_mrr,
    compute_mrr_by_language,
)


# ---------------------------------------------------------------------------
#  Helpers
# ---------------------------------------------------------------------------

def _make_result(value: str, score: float = 1.0) -> dict:
    """Build a single FAISS-style result dict."""
    return {"key": "mem", "value": value, "score": score}


def _make_case(
    id_: str,
    query: str,
    ground_truth_context: str,
    language: str = "en",
) -> dict:
    return {
        "id": id_,
        "query": query,
        "language": language,
        "expected_agent": "test",
        "expected_skill": "test",
        "expected_subdomain": "test",
        "ground_truth_context": ground_truth_context,
        "ground_truth_answer": "answer",
    }


# ---------------------------------------------------------------------------
#  Test: perfect retrieval → MRR = 1.0
# ---------------------------------------------------------------------------

class TestPerfectRetrieval:
    """When the ground-truth is always rank 1, MRR must be 1.0."""

    def test_mrr_equals_one(self):
        cases = [
            _make_case("q1", "What's X?", "X is important"),
            _make_case("q2", "What's Y?", "Y is great"),
        ]

        def perfect_search(query: str):
            mapping = {
                "What's X?": "X is important",
                "What's Y?": "Y is great",
            }
            return [_make_result(mapping.get(query, ""))]

        mrr = compute_mrr(cases, perfect_search)
        assert mrr == pytest.approx(1.0)


# ---------------------------------------------------------------------------
#  Test: result at rank 2 → reciprocal_rank = 0.5
# ---------------------------------------------------------------------------

class TestRankTwo:
    """Ground-truth at rank 2 should yield reciprocal_rank = 0.5."""

    def test_reciprocal_rank_half(self):
        cases = [_make_case("q1", "What's X?", "X is important")]

        def rank2_search(_query: str):
            return [
                _make_result("unrelated noise"),
                _make_result("X is important"),
            ]

        mrr = compute_mrr(cases, rank2_search)
        assert mrr == pytest.approx(0.5)


# ---------------------------------------------------------------------------
#  Test: result not found → reciprocal_rank = 0.0
# ---------------------------------------------------------------------------

class TestNotFound:
    """When the ground-truth never appears, reciprocal_rank = 0."""

    def test_reciprocal_rank_zero(self):
        cases = [_make_case("q1", "What's X?", "X is important")]

        def empty_search(_query: str):
            return [_make_result("totally unrelated content that doesn't match at all")]

        mrr = compute_mrr(cases, empty_search)
        assert mrr == pytest.approx(0.0)


# ---------------------------------------------------------------------------
#  Test: MRR averages correctly across queries
# ---------------------------------------------------------------------------

class TestMRRAveraging:
    """MRR = mean of reciprocal ranks."""

    def test_average_of_mixed_ranks(self):
        # Case 1: rank 1 → rr = 1.0
        # Case 2: not found → rr = 0.0
        # MRR = (1.0 + 0.0) / 2 = 0.5
        cases = [
            _make_case("q1", "exact match", "exact match"),
            _make_case("q2", "no match", "something else entirely"),
        ]

        def mixed_search(query: str):
            if query == "exact match":
                return [_make_result("exact match")]
            return [_make_result("nothing relevant here at all not even close")]

        mrr = compute_mrr(cases, mixed_search)
        assert mrr == pytest.approx(0.5)

    def test_three_queries_average(self):
        # rank 1 → 1.0, rank 2 → 0.5, rank 3 → 0.333...
        # MRR = (1.0 + 0.5 + 0.333) / 3 ≈ 0.611
        cases = [
            _make_case("q1", "A", "A answer"),
            _make_case("q2", "B", "B answer"),
            _make_case("q3", "C", "C answer"),
        ]

        def ranked_search(query: str):
            if query == "A":
                return [_make_result("A answer")]
            elif query == "B":
                return [_make_result("filler"), _make_result("B answer")]
            else:
                return [
                    _make_result("filler1"),
                    _make_result("filler2"),
                    _make_result("C answer"),
                ]

        mrr = compute_mrr(cases, ranked_search)
        expected = (1.0 + 0.5 + 1.0 / 3) / 3
        assert mrr == pytest.approx(expected, abs=1e-6)


# ---------------------------------------------------------------------------
#  Test: by_language splits correctly
# ---------------------------------------------------------------------------

class TestByLanguage:
    """compute_mrr_by_language groups results per language."""

    def test_language_split(self):
        cases = [
            _make_case("en1", "english query", "english ctx", language="en"),
            _make_case("nl1", "dutch query", "dutch ctx", language="nl"),
            _make_case("fr1", "french query", "french ctx", language="fr"),
        ]

        def lang_search(query: str):
            # Perfect retrieval for English and Dutch, miss for French
            if "english" in query:
                return [_make_result("english ctx")]
            if "dutch" in query:
                return [_make_result("dutch ctx")]
            return [_make_result("completely wrong result no match")]

        result = compute_mrr_by_language(cases, lang_search)
        assert "en" in result
        assert "nl" in result
        assert "fr" in result
        assert result["en"] == pytest.approx(1.0)
        assert result["nl"] == pytest.approx(1.0)
        assert result["fr"] == pytest.approx(0.0)

    def test_missing_language_omitted(self):
        # Only English cases with ground_truth_context
        cases = [
            _make_case("en1", "q", "ctx", language="en"),
            # French case has no ground_truth_context → skipped
            {
                "id": "fr1",
                "query": "q",
                "language": "fr",
                "ground_truth_context": "",
                "ground_truth_answer": "",
            },
        ]

        def search(_q: str):
            return [_make_result("ctx")]

        result = compute_mrr_by_language(cases, search)
        assert "en" in result
        assert "fr" not in result


# ---------------------------------------------------------------------------
#  Test: cases without ground_truth_context are skipped
# ---------------------------------------------------------------------------

class TestSkipEmpty:
    """Eval cases with empty ground_truth_context should be skipped."""

    def test_empty_context_skipped(self):
        cases = [
            _make_case("q1", "query", ""),  # empty → skip
            _make_case("q2", "real query", "real context"),
        ]

        def search(_q: str):
            return [_make_result("real context")]

        mrr = compute_mrr(cases, search)
        assert mrr == pytest.approx(1.0)

    def test_all_empty_returns_zero(self):
        cases = [_make_case("q1", "q", "")]

        def search(_q: str):
            return []

        mrr = compute_mrr(cases, search)
        assert mrr == pytest.approx(0.0)


# ---------------------------------------------------------------------------
#  Test: detail logging
# ---------------------------------------------------------------------------

class TestDetailLogging:
    """Per-query rank detail is written to JSON."""

    def test_detail_file_written(self, tmp_path):
        detail_path = str(tmp_path / "mrr_detail.json")
        cases = [_make_case("q1", "query", "context")]

        def search(_q: str):
            return [_make_result("context")]

        compute_mrr(cases, search, detail_path=detail_path)
        assert os.path.exists(detail_path)

        with open(detail_path, encoding="utf-8") as fh:
            details = json.load(fh)
        assert len(details) == 1
        assert details[0]["id"] == "q1"
        assert details[0]["rank"] == 1
        assert details[0]["reciprocal_rank"] == pytest.approx(1.0)

    def test_by_language_detail_file(self, tmp_path):
        detail_path = str(tmp_path / "mrr_lang_detail.json")
        cases = [
            _make_case("en1", "q", "ctx", language="en"),
            _make_case("nl1", "q", "ctx", language="nl"),
        ]

        def search(_q: str):
            return [_make_result("ctx")]

        compute_mrr_by_language(cases, search, detail_path=detail_path)
        assert os.path.exists(detail_path)

        with open(detail_path, encoding="utf-8") as fh:
            details = json.load(fh)
        assert len(details) == 2
        langs = {d["language"] for d in details}
        assert langs == {"en", "nl"}
