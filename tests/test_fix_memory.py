"""Tests for anora_core.self_evolving.fix_memory.

Validates that FixMemory can:
- Record fix attempts with metadata
- Update outcomes after validation
- Search for similar past fixes
- Track success rates by category
- Persist to and load from JSON
"""

import json
import os

import pytest

from anora_core.self_evolving.fix_memory import (
    FixMemory,
    FixOutcome,
    FixRecord,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def fix_memory(tmp_path):
    """Create a FixMemory with a temp file."""
    path = str(tmp_path / "fix_history.json")
    return FixMemory(history_path=path)


@pytest.fixture
def sample_fix():
    """Create a sample FixRecord."""
    return FixRecord(
        category="test_fix",
        description="Fixed import error in test_skill_care.py",
        file_path="tests/test_skill_care.py",
        diff_summary="Changed 'from anora import X' to 'from anora_core import X'",
        model_used="qwen2.5-coder:7b",
        triggered_by="auto_diagnosis",
    )


@pytest.fixture
def sample_outcome():
    """Create a sample FixOutcome."""
    return FixOutcome(
        success=True,
        tests_before=4789,
        tests_after=4790,
        tests_broken=0,
        validation_method="pytest",
        notes="All tests pass after fix",
    )


# ---------------------------------------------------------------------------
# FixRecord tests
# ---------------------------------------------------------------------------

class TestFixRecord:
    """Tests for the FixRecord dataclass."""

    def test_auto_generates_id(self):
        record = FixRecord(category="test_fix", description="test")
        assert record.fix_id
        assert len(record.fix_id) == 12

    def test_auto_generates_timestamp(self):
        record = FixRecord(category="test_fix", description="test")
        assert record.timestamp
        assert "T" in record.timestamp  # ISO format

    def test_unique_ids(self):
        r1 = FixRecord(category="test_fix", description="test1")
        r2 = FixRecord(category="test_fix", description="test2")
        assert r1.fix_id != r2.fix_id

    def test_to_dict_round_trip(self, sample_fix, sample_outcome):
        sample_fix.outcome = sample_outcome
        d = sample_fix.to_dict()
        restored = FixRecord.from_dict(d)
        assert restored.fix_id == sample_fix.fix_id
        assert restored.category == sample_fix.category
        assert restored.description == sample_fix.description
        assert restored.outcome is not None
        assert restored.outcome.success is True

    def test_succeeded_property(self, sample_fix, sample_outcome):
        assert sample_fix.succeeded is False  # No outcome yet
        sample_fix.outcome = sample_outcome
        assert sample_fix.succeeded is True

    def test_succeeded_false_on_failure(self, sample_fix):
        sample_fix.outcome = FixOutcome(success=False)
        assert sample_fix.succeeded is False

    def test_embedding_text(self, sample_fix):
        text = sample_fix.embedding_text
        assert "test_fix" in text
        assert "import error" in text
        assert "test_skill_care" in text


# ---------------------------------------------------------------------------
# FixOutcome tests
# ---------------------------------------------------------------------------

class TestFixOutcome:
    """Tests for the FixOutcome dataclass."""

    def test_auto_generates_timestamp(self):
        outcome = FixOutcome(success=True)
        assert outcome.timestamp
        assert "T" in outcome.timestamp

    def test_to_dict_round_trip(self, sample_outcome):
        d = sample_outcome.to_dict()
        restored = FixOutcome.from_dict(d)
        assert restored.success is True
        assert restored.tests_before == 4789
        assert restored.tests_after == 4790
        assert restored.validation_method == "pytest"


# ---------------------------------------------------------------------------
# Recording tests
# ---------------------------------------------------------------------------

class TestRecordFix:
    """Tests for recording fixes."""

    def test_record_fix_persists(self, fix_memory, sample_fix):
        fix_id = fix_memory.record_fix(sample_fix)
        assert fix_id == sample_fix.fix_id

        # Verify persisted
        loaded = fix_memory.get_fix(fix_id)
        assert loaded is not None
        assert loaded.description == sample_fix.description

    def test_record_fix_generates_unique_id(self, fix_memory):
        r1 = FixRecord(category="test_fix", description="fix 1")
        r2 = FixRecord(category="test_fix", description="fix 2")
        id1 = fix_memory.record_fix(r1)
        id2 = fix_memory.record_fix(r2)
        assert id1 != id2

    def test_record_multiple_fixes(self, fix_memory):
        for i in range(5):
            fix_memory.record_fix(FixRecord(
                category="test_fix",
                description=f"Fix number {i}",
            ))
        all_fixes = fix_memory.get_all()
        assert len(all_fixes) == 5

    def test_record_fix_writes_to_disk(self, fix_memory, sample_fix):
        fix_memory.record_fix(sample_fix)
        assert os.path.exists(fix_memory._path)
        with open(fix_memory._path, "r") as f:
            data = json.load(f)
        assert len(data) == 1
        assert data[0]["category"] == "test_fix"


# ---------------------------------------------------------------------------
# Outcome update tests
# ---------------------------------------------------------------------------

class TestUpdateOutcome:
    """Tests for updating fix outcomes."""

    def test_update_outcome_success(self, fix_memory, sample_fix, sample_outcome):
        fix_id = fix_memory.record_fix(sample_fix)
        result = fix_memory.update_outcome(fix_id, sample_outcome)
        assert result is True

        loaded = fix_memory.get_fix(fix_id)
        assert loaded.outcome is not None
        assert loaded.outcome.success is True
        assert loaded.outcome.tests_after == 4790

    def test_update_outcome_failure(self, fix_memory, sample_fix):
        fix_id = fix_memory.record_fix(sample_fix)
        outcome = FixOutcome(
            success=False,
            tests_before=4790,
            tests_after=4788,
            tests_broken=2,
            notes="Fix broke 2 tests",
        )
        result = fix_memory.update_outcome(fix_id, outcome)
        assert result is True

        loaded = fix_memory.get_fix(fix_id)
        assert loaded.outcome.success is False
        assert loaded.outcome.tests_broken == 2

    def test_update_outcome_not_found(self, fix_memory):
        result = fix_memory.update_outcome("nonexistent", FixOutcome(success=True))
        assert result is False


# ---------------------------------------------------------------------------
# Search tests
# ---------------------------------------------------------------------------

class TestSearchSimilarFixes:
    """Tests for searching similar past fixes."""

    def test_search_similar_fixes(self, fix_memory):
        fix_memory.record_fix(FixRecord(
            category="test_fix",
            description="Fixed import error in test_skill_care.py",
            file_path="tests/test_skill_care.py",
        ))
        fix_memory.record_fix(FixRecord(
            category="skill_fix",
            description="Fixed routing bug in smart_home skill",
            file_path="skills/smart_home.py",
        ))
        fix_memory.record_fix(FixRecord(
            category="test_fix",
            description="Fixed import error in test_skill_health.py",
            file_path="tests/test_skill_health.py",
        ))

        results = fix_memory.search_similar_fixes("import error in test file")
        assert len(results) >= 2
        # Import error fixes should rank higher
        assert "import" in results[0].description.lower()

    def test_search_empty_query(self, fix_memory):
        results = fix_memory.search_similar_fixes("")
        assert results == []

    def test_search_empty_history(self, fix_memory):
        results = fix_memory.search_similar_fixes("anything")
        assert results == []

    def test_search_respects_top_k(self, fix_memory):
        for i in range(10):
            fix_memory.record_fix(FixRecord(
                category="test_fix",
                description=f"Fix test number {i}",
            ))
        results = fix_memory.search_similar_fixes("fix test", top_k=3)
        assert len(results) <= 3


# ---------------------------------------------------------------------------
# Retrieval tests
# ---------------------------------------------------------------------------

class TestRetrieval:
    """Tests for getting fixes."""

    def test_get_fix_found(self, fix_memory, sample_fix):
        fix_id = fix_memory.record_fix(sample_fix)
        loaded = fix_memory.get_fix(fix_id)
        assert loaded is not None
        assert loaded.fix_id == fix_id

    def test_get_fix_not_found(self, fix_memory):
        result = fix_memory.get_fix("nonexistent")
        assert result is None

    def test_get_recent_ordered_by_time(self, fix_memory):
        ids = []
        for i in range(5):
            fix = FixRecord(category="test_fix", description=f"Fix {i}")
            ids.append(fix_memory.record_fix(fix))

        recent = fix_memory.get_recent(limit=3)
        assert len(recent) == 3
        # Most recent should be first (highest timestamp)
        assert recent[0].timestamp >= recent[1].timestamp
        assert recent[1].timestamp >= recent[2].timestamp

    def test_get_recent_with_limit(self, fix_memory):
        for i in range(10):
            fix_memory.record_fix(FixRecord(
                category="test_fix",
                description=f"Fix {i}",
            ))
        recent = fix_memory.get_recent(limit=5)
        assert len(recent) == 5


# ---------------------------------------------------------------------------
# Statistics tests
# ---------------------------------------------------------------------------

class TestStatistics:
    """Tests for fix statistics."""

    def test_get_success_rate_by_category(self, fix_memory):
        # Record some fixes with outcomes
        for i in range(3):
            fix = FixRecord(category="test_fix", description=f"Test fix {i}")
            fix_id = fix_memory.record_fix(fix)
            fix_memory.update_outcome(fix_id, FixOutcome(success=True))

        for i in range(2):
            fix = FixRecord(category="test_fix", description=f"Failed fix {i}")
            fix_id = fix_memory.record_fix(fix)
            fix_memory.update_outcome(fix_id, FixOutcome(success=False))

        fix = FixRecord(category="skill_fix", description="Skill fix")
        fix_id = fix_memory.record_fix(fix)
        fix_memory.update_outcome(fix_id, FixOutcome(success=True))

        rates = fix_memory.get_success_rate()
        assert rates["test_fix"] == pytest.approx(0.6)
        assert rates["skill_fix"] == pytest.approx(1.0)

    def test_get_stats_counts(self, fix_memory):
        fix1 = FixRecord(category="test_fix", description="Fix 1", model_used="qwen2.5-coder:7b")
        fix2 = FixRecord(category="skill_fix", description="Fix 2", model_used="claude")
        fix3 = FixRecord(category="test_fix", description="Fix 3", model_used="qwen2.5-coder:7b")

        id1 = fix_memory.record_fix(fix1)
        id2 = fix_memory.record_fix(fix2)
        fix_memory.record_fix(fix3)

        fix_memory.update_outcome(id1, FixOutcome(success=True))
        fix_memory.update_outcome(id2, FixOutcome(success=False))

        stats = fix_memory.get_stats()
        assert stats["total_fixes"] == 3
        assert stats["successful"] == 1
        assert stats["failed"] == 1
        assert stats["pending_validation"] == 1
        assert stats["by_model"]["qwen2.5-coder:7b"] == 2
        assert stats["by_model"]["claude"] == 1
        assert stats["by_category"]["test_fix"] == 2
        assert stats["by_category"]["skill_fix"] == 1

    def test_empty_history_stats(self, fix_memory):
        stats = fix_memory.get_stats()
        assert stats["total_fixes"] == 0
        assert stats["successful"] == 0
        assert stats["success_rate"] == 0.0


# ---------------------------------------------------------------------------
# Persistence tests
# ---------------------------------------------------------------------------

class TestPersistence:
    """Tests for JSON persistence."""

    def test_survives_reload(self, tmp_path):
        path = str(tmp_path / "fix_history.json")

        # Write with one instance
        fm1 = FixMemory(history_path=path)
        fix = FixRecord(category="test_fix", description="Persistent fix")
        fix_id = fm1.record_fix(fix)
        fm1.update_outcome(fix_id, FixOutcome(success=True))

        # Read with a new instance
        fm2 = FixMemory(history_path=path)
        loaded = fm2.get_fix(fix_id)
        assert loaded is not None
        assert loaded.description == "Persistent fix"
        assert loaded.outcome.success is True

    def test_handles_missing_file(self, tmp_path):
        path = str(tmp_path / "nonexistent.json")
        fm = FixMemory(history_path=path)
        assert fm.get_all() == []

    def test_handles_corrupt_file(self, tmp_path):
        path = str(tmp_path / "corrupt.json")
        with open(path, "w") as f:
            f.write("not valid json{{{")
        fm = FixMemory(history_path=path)
        assert fm.get_all() == []

    def test_clear_removes_all(self, fix_memory):
        for i in range(3):
            fix_memory.record_fix(FixRecord(
                category="test_fix",
                description=f"Fix {i}",
            ))
        assert len(fix_memory.get_all()) == 3
        fix_memory.clear()
        assert len(fix_memory.get_all()) == 0
