"""Tests for data/eval/ground_truth.json — E5c.1 evaluation dataset."""

import json
import pathlib

import pytest

GT_PATH = pathlib.Path(__file__).resolve().parent.parent / "data" / "eval" / "ground_truth.json"

REQUIRED_FIELDS = {
    "id",
    "query",
    "language",
    "expected_agent",
    "expected_skill",
    "expected_subdomain",
    "ground_truth_context",
    "ground_truth_answer",
}

EXPECTED_LANGUAGES = {"en", "nl", "fr"}

EXPECTED_AGENTS = {
    "knowledge",
    "memory",
    "conversation",
    "health",
    "smart_home",
    "care",
    "privacy",
    "safety",
    "profile",
    "network",
    "workflow",
}

MIN_ENTRIES = 100
MIN_PER_AGENT = 5


@pytest.fixture(scope="module")
def ground_truth():
    """Load and return the ground-truth dataset."""
    assert GT_PATH.exists(), f"Ground-truth file not found: {GT_PATH}"
    with open(GT_PATH, encoding="utf-8") as fh:
        data = json.load(fh)
    assert isinstance(data, list), "ground_truth.json must be a JSON array"
    return data


def test_file_loads_and_parses(ground_truth):
    """The file loads as a non-empty JSON list."""
    assert len(ground_truth) > 0


def test_all_required_fields_present(ground_truth):
    """Every entry has all required fields."""
    for entry in ground_truth:
        missing = REQUIRED_FIELDS - set(entry.keys())
        assert not missing, (
            f"Entry {entry.get('id', '???')} is missing fields: {missing}"
        )


def test_minimum_100_entries(ground_truth):
    """Dataset contains at least 100 entries."""
    assert len(ground_truth) >= MIN_ENTRIES, (
        f"Expected >= {MIN_ENTRIES} entries, got {len(ground_truth)}"
    )


def test_all_three_languages_represented(ground_truth):
    """All three languages (en, nl, fr) are present."""
    languages = {e["language"] for e in ground_truth}
    missing = EXPECTED_LANGUAGES - languages
    assert not missing, f"Missing languages: {missing}"


def test_all_agents_covered(ground_truth):
    """Every expected agent appears at least MIN_PER_AGENT times."""
    agent_counts: dict[str, int] = {}
    for entry in ground_truth:
        agent = entry["expected_agent"]
        agent_counts[agent] = agent_counts.get(agent, 0) + 1
    missing = EXPECTED_AGENTS - set(agent_counts.keys())
    assert not missing, f"Missing agents: {missing}"
    for agent in EXPECTED_AGENTS:
        count = agent_counts.get(agent, 0)
        assert count >= MIN_PER_AGENT, (
            f"Agent '{agent}' has only {count} entries (need >= {MIN_PER_AGENT})"
        )


def test_no_duplicate_ids(ground_truth):
    """Every entry has a unique ID."""
    ids = [e["id"] for e in ground_truth]
    seen: set[str] = set()
    duplicates: list[str] = []
    for entry_id in ids:
        if entry_id in seen:
            duplicates.append(entry_id)
        seen.add(entry_id)
    assert not duplicates, f"Duplicate IDs found: {duplicates}"


def test_faiss_dependent_entries(ground_truth):
    """At least 10 entries have non-empty ground_truth_context (FAISS-dependent)."""
    faiss_entries = [e for e in ground_truth if e.get("ground_truth_context")]
    assert len(faiss_entries) >= 10, (
        f"Expected >= 10 FAISS-dependent entries, got {len(faiss_entries)}"
    )


def test_edge_case_entries(ground_truth):
    """At least 10 entries are routing edge cases (id starts with 'edge_')."""
    edge_entries = [e for e in ground_truth if e["id"].startswith("edge_")]
    assert len(edge_entries) >= 10, (
        f"Expected >= 10 edge-case entries, got {len(edge_entries)}"
    )


def test_language_distribution(ground_truth):
    """Each language has a reasonable share (~30+ entries)."""
    lang_counts: dict[str, int] = {}
    for entry in ground_truth:
        lang = entry["language"]
        lang_counts[lang] = lang_counts.get(lang, 0) + 1
    for lang in EXPECTED_LANGUAGES:
        assert lang_counts.get(lang, 0) >= 30, (
            f"Language '{lang}' has only {lang_counts.get(lang, 0)} entries (need >= 30)"
        )


def test_no_empty_queries(ground_truth):
    """No entry has an empty or whitespace-only query."""
    for entry in ground_truth:
        assert entry["query"].strip(), (
            f"Entry {entry['id']} has an empty query"
        )


def test_no_empty_answers(ground_truth):
    """No entry has an empty or whitespace-only ground_truth_answer."""
    for entry in ground_truth:
        assert entry["ground_truth_answer"].strip(), (
            f"Entry {entry['id']} has an empty ground_truth_answer"
        )
