"""Tests for E5c.6 Part A — Multilingual retrieval equivalence.

Covers:
- test identical queries return same results
- test equivalence percentage calculated
- test output file written
"""
from __future__ import annotations

import json
import os
import tempfile

import pytest

from scripts.eval_multilingual_retrieval import (
    compute_equivalence,
    evaluate_triplet,
    find_triplets,
    load_ground_truth,
    write_output,
)


# ---------------------------------------------------------------------------
#  Helpers
# ---------------------------------------------------------------------------

def _make_case(id_: str, query: str, language: str) -> dict:
    return {
        "id": id_,
        "query": query,
        "language": language,
        "expected_agent": "test",
        "expected_skill": "test",
        "expected_subdomain": "test",
        "ground_truth_context": "",
        "ground_truth_answer": "",
    }


def _make_result(key: str, value: str = "", score: float = 0.9) -> dict:
    return {"key": key, "value": value, "score": score}


def _make_triplet(suffix: str, en_query: str, nl_query: str, fr_query: str) -> list:
    """Create three eval-case dicts forming one complete triplet."""
    return [
        _make_case(f"en_{suffix}", en_query, "en"),
        _make_case(f"nl_{suffix}", nl_query, "nl"),
        _make_case(f"fr_{suffix}", fr_query, "fr"),
    ]


# ---------------------------------------------------------------------------
#  Tests: find_triplets
# ---------------------------------------------------------------------------

class TestFindTriplets:
    """Triplet detection from ground truth cases."""

    def test_finds_complete_triplet(self):
        cases = _make_triplet("safety_001", "call help", "bel hulp", "appelez aide")
        triplets = find_triplets(cases)
        assert len(triplets) == 1
        assert "en" in triplets[0]
        assert "nl" in triplets[0]
        assert "fr" in triplets[0]

    def test_skips_incomplete_triplet(self):
        cases = [
            _make_case("en_safety_001", "call help", "en"),
            _make_case("nl_safety_001", "bel hulp", "nl"),
            # No French entry
        ]
        triplets = find_triplets(cases)
        assert len(triplets) == 0

    def test_respects_max_triplets(self):
        cases = []
        for i in range(5):
            cases.extend(_make_triplet(f"test_{i:03d}", f"en_{i}", f"nl_{i}", f"fr_{i}"))
        triplets = find_triplets(cases, max_triplets=3)
        assert len(triplets) == 3

    def test_multiple_triplets(self):
        cases = (
            _make_triplet("safety_001", "help", "hulp", "aide")
            + _make_triplet("care_001", "check in", "inchecken", "vérifier")
        )
        triplets = find_triplets(cases)
        assert len(triplets) == 2


# ---------------------------------------------------------------------------
#  Tests: identical queries return same results
# ---------------------------------------------------------------------------

class TestIdenticalQueriesReturnSameResults:
    """When the search function returns the same docs for all languages,
    the triplet should be marked equivalent."""

    def test_same_results_equivalent(self):
        triplet_cases = _make_triplet("test_001", "help me", "help mij", "aidez moi")
        triplets = find_triplets(triplet_cases)
        assert len(triplets) == 1

        def constant_search(_query: str):
            return [
                _make_result("doc_a"),
                _make_result("doc_b"),
                _make_result("doc_c"),
            ]

        detail = evaluate_triplet(triplets[0], constant_search, top_k=3)
        assert detail["equivalent"] is True

    def test_different_results_not_equivalent(self):
        triplet_cases = _make_triplet("test_001", "help me", "help mij", "aidez moi")
        triplets = find_triplets(triplet_cases)

        call_count = [0]

        def rotating_search(_query: str):
            call_count[0] += 1
            if call_count[0] == 1:
                return [_make_result("doc_a"), _make_result("doc_b")]
            elif call_count[0] == 2:
                return [_make_result("doc_a"), _make_result("doc_b")]
            else:
                return [_make_result("doc_x"), _make_result("doc_y")]

        detail = evaluate_triplet(triplets[0], rotating_search, top_k=2)
        assert detail["equivalent"] is False


# ---------------------------------------------------------------------------
#  Tests: equivalence percentage calculated
# ---------------------------------------------------------------------------

class TestEquivalencePercentage:
    """compute_equivalence should correctly calculate the percentage."""

    def test_all_matching(self):
        cases = (
            _make_triplet("t_001", "a", "b", "c")
            + _make_triplet("t_002", "d", "e", "f")
        )
        triplets = find_triplets(cases)

        def constant_search(_q: str):
            return [_make_result("same_doc")]

        pct, details = compute_equivalence(triplets, constant_search, top_k=3)
        assert pct == pytest.approx(1.0)
        assert len(details) == 2
        assert all(d["equivalent"] for d in details)

    def test_none_matching(self):
        cases = _make_triplet("t_001", "a", "b", "c")
        triplets = find_triplets(cases)

        counter = [0]

        def unique_search(_q: str):
            counter[0] += 1
            return [_make_result(f"unique_{counter[0]}")]

        pct, details = compute_equivalence(triplets, unique_search, top_k=3)
        assert pct == pytest.approx(0.0)

    def test_partial_matching(self):
        cases = (
            _make_triplet("t_001", "a", "b", "c")
            + _make_triplet("t_002", "d", "e", "f")
        )
        triplets = find_triplets(cases)

        # First triplet: same results; second triplet: different results
        call_count = [0]

        def mixed_search(query: str):
            call_count[0] += 1
            # calls 1-3 (first triplet): same doc
            if call_count[0] <= 3:
                return [_make_result("doc_same")]
            # calls 4-6 (second triplet): different docs each time
            return [_make_result(f"doc_{call_count[0]}")]

        pct, details = compute_equivalence(triplets, mixed_search, top_k=3)
        assert pct == pytest.approx(0.5)

    def test_empty_triplets(self):
        pct, details = compute_equivalence([], lambda _: [], top_k=3)
        assert pct == pytest.approx(0.0)
        assert details == []


# ---------------------------------------------------------------------------
#  Tests: output file written
# ---------------------------------------------------------------------------

class TestOutputFileWritten:
    """write_output must produce a valid JSON file with expected fields."""

    def test_output_written(self, tmp_path):
        output_path = str(tmp_path / "multilingual_equivalence.json")
        details = [
            {"suffix_id": "t_001", "equivalent": True, "per_language": {}},
            {"suffix_id": "t_002", "equivalent": False, "per_language": {}},
        ]
        write_output(0.5, details, output_path=output_path)

        assert os.path.exists(output_path)
        with open(output_path, encoding="utf-8") as fh:
            data = json.load(fh)

        assert data["equivalence_pct"] == pytest.approx(0.5)
        assert data["total_triplets"] == 2
        assert data["matching_triplets"] == 1
        assert data["target"] == 0.80
        assert data["pass"] is False
        assert len(data["details"]) == 2

    def test_output_creates_directories(self, tmp_path):
        output_path = str(tmp_path / "sub" / "dir" / "out.json")
        write_output(1.0, [], output_path=output_path)
        assert os.path.exists(output_path)

    def test_pass_when_above_target(self, tmp_path):
        output_path = str(tmp_path / "pass.json")
        details = [{"suffix_id": "t", "equivalent": True, "per_language": {}}]
        write_output(0.85, details, output_path=output_path)

        with open(output_path, encoding="utf-8") as fh:
            data = json.load(fh)
        assert data["pass"] is True


# ---------------------------------------------------------------------------
#  Tests: load_ground_truth
# ---------------------------------------------------------------------------

class TestLoadGroundTruth:
    """Ground truth file loading."""

    def test_load_valid_file(self, tmp_path):
        gt_path = str(tmp_path / "gt.json")
        cases = [_make_case("en_test_001", "hello", "en")]
        with open(gt_path, "w", encoding="utf-8") as fh:
            json.dump(cases, fh)
        loaded = load_ground_truth(gt_path)
        assert len(loaded) == 1
        assert loaded[0]["id"] == "en_test_001"

    def test_load_invalid_format_raises(self, tmp_path):
        gt_path = str(tmp_path / "gt.json")
        with open(gt_path, "w", encoding="utf-8") as fh:
            json.dump({"not": "a list"}, fh)
        with pytest.raises(ValueError, match="JSON array"):
            load_ground_truth(gt_path)
