"""Tests for anora_core.self_evolving.repair_engine.

Validates that RepairEngine correctly:
- Classifies issues as repairable / skippable / needs-human
- Reads affected files and gathers context
- Generates fixes via CodeGenerator
- Validates fixes via SafetyGuard
- Applies fixes with backup
- Rolls back on test regression
- Records outcomes in FixMemory
- Handles batch repairs
- Handles special cases (stale index)

All tests use mocked components -- no real Ollama/pytest calls.
"""

import os
import textwrap
from unittest.mock import MagicMock, patch

import pytest

from anora_core.self_evolving.code_generator import (
    CodeGenerator,
    Complexity,
    GenerationResult,
)
from anora_core.self_evolving.diagnosis import Issue
from anora_core.self_evolving.fix_memory import FixMemory, FixOutcome, FixRecord
from anora_core.self_evolving.repair_engine import (
    BatchRepairReport,
    RepairAttempt,
    RepairEngine,
    RepairReport,
    _HUMAN_APPROVAL_CATEGORIES,
    _INFO_ONLY_CATEGORIES,
    _REPAIRABLE_CATEGORIES,
)
from anora_core.self_evolving.safety_guard import SafetyGuard, SafetyVerdict
from anora_core.self_evolving.test_runner import TestRunResult, TestRunner


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal project for testing."""
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_example.py").write_text(
        textwrap.dedent("""\
            def test_hello():
                assert True
        """),
        encoding="utf-8",
    )

    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "greeting.py").write_text(
        textwrap.dedent("""\
            def skill_hello(args, speaker):
                return "Hello!"

            SKILLS = [{"name": "hello", "fn": skill_hello, "aliases": ["hi"]}]
        """),
        encoding="utf-8",
    )

    data_dir = tmp_path / "data" / "self_evolving"
    data_dir.mkdir(parents=True)

    return tmp_path


@pytest.fixture
def mock_generator():
    """Create a mock CodeGenerator."""
    gen = MagicMock(spec=CodeGenerator)
    gen.generate_fix.return_value = GenerationResult(
        code="# fixed\ndef test_hello():\n    assert True\n",
        explanation="Fixed the test",
        model_used="qwen2.5-coder:7b",
        model_tier="code",
        success=True,
    )
    return gen


@pytest.fixture
def mock_guard(tmp_project):
    """Create a real SafetyGuard (uses tmp filesystem)."""
    return SafetyGuard(str(tmp_project))


@pytest.fixture
def mock_test_runner():
    """Create a mock TestRunner."""
    runner = MagicMock(spec=TestRunner)
    runner.run_file.return_value = TestRunResult(
        passed=10, failed=0, errors=0, total=10,
    )
    runner.run_tests.return_value = TestRunResult(
        passed=10, failed=0, errors=0, total=10,
    )
    return runner


@pytest.fixture
def mock_fix_memory(tmp_project):
    """Create a real FixMemory with tmp path."""
    path = os.path.join(str(tmp_project), "data/self_evolving/fix_history.json")
    return FixMemory(path)


@pytest.fixture
def mock_self_awareness():
    """Create a mock SelfAwareness."""
    sa = MagicMock()
    sa.ensure_index.return_value = True
    sa.what_tests_cover.return_value = []
    sa.fix_memory = MagicMock()
    return sa


@pytest.fixture
def engine(tmp_project, mock_generator, mock_guard, mock_test_runner,
           mock_fix_memory, mock_self_awareness):
    """Create a RepairEngine with all mocked components."""
    return RepairEngine(
        project_root=str(tmp_project),
        data_dir=str(tmp_project / "data" / "self_evolving"),
        max_attempts=3,
        run_tests=True,
        auto_rollback=True,
        code_generator=mock_generator,
        safety_guard=mock_guard,
        test_runner=mock_test_runner,
        fix_memory=mock_fix_memory,
        self_awareness=mock_self_awareness,
    )


def _make_issue(
    category="test_failure",
    severity="critical",
    summary="Test failed: tests/test_example.py::test_hello",
    file_path="tests/test_example.py",
    details="AssertionError: assert False",
    issue_id="DIAG-0001",
    **kwargs,
):
    """Helper to create test Issue objects."""
    return Issue(
        issue_id=issue_id,
        category=category,
        severity=severity,
        summary=summary,
        details=details,
        file_path=file_path,
        **kwargs,
    )


# ---------------------------------------------------------------------------
# RepairAttempt tests
# ---------------------------------------------------------------------------


class TestRepairAttempt:
    """Tests for RepairAttempt dataclass."""

    def test_default_values(self):
        a = RepairAttempt()
        assert a.attempt_number == 0
        assert a.applied is False
        assert a.rolled_back is False

    def test_to_dict(self):
        a = RepairAttempt(
            attempt_number=1,
            model_used="qwen2.5-coder:7b",
            model_tier="code",
            applied=True,
        )
        d = a.to_dict()
        assert d["attempt_number"] == 1
        assert d["model_used"] == "qwen2.5-coder:7b"
        assert d["applied"] is True

    def test_to_dict_with_generation_result(self):
        a = RepairAttempt(
            generation_result=GenerationResult(success=True),
        )
        d = a.to_dict()
        assert d["generation_success"] is True

    def test_to_dict_with_safety_verdict(self):
        a = RepairAttempt(
            safety_verdict=SafetyVerdict(safe=True),
        )
        d = a.to_dict()
        assert d["safety_safe"] is True

    def test_to_dict_no_results(self):
        a = RepairAttempt()
        d = a.to_dict()
        assert d["generation_success"] is False
        assert d["safety_safe"] is False


# ---------------------------------------------------------------------------
# RepairReport tests
# ---------------------------------------------------------------------------


class TestRepairReport:
    """Tests for RepairReport dataclass."""

    def test_default_values(self):
        r = RepairReport()
        assert r.success is False
        assert r.skipped is False
        assert r.needs_human is False

    def test_to_dict(self):
        r = RepairReport(
            issue_id="DIAG-0001",
            success=True,
            model_used="qwen2.5-coder:7b",
            fix_id="abc123",
            tests_before=100,
            tests_after=101,
        )
        d = r.to_dict()
        assert d["issue_id"] == "DIAG-0001"
        assert d["success"] is True
        assert d["tests_before"] == 100

    def test_to_dict_truncates_long_fields(self):
        r = RepairReport(
            diff_summary="x" * 1000,
            explanation="y" * 1000,
        )
        d = r.to_dict()
        assert len(d["diff_summary"]) <= 500
        assert len(d["explanation"]) <= 500


# ---------------------------------------------------------------------------
# BatchRepairReport tests
# ---------------------------------------------------------------------------


class TestBatchRepairReport:
    """Tests for BatchRepairReport dataclass."""

    def test_default_values(self):
        b = BatchRepairReport()
        assert b.total_issues == 0
        assert b.repaired == 0
        assert b.success_rate == 0.0

    def test_success_rate_calculation(self):
        b = BatchRepairReport(repaired=3, failed=1)
        assert b.success_rate == 0.75

    def test_success_rate_no_attempts(self):
        b = BatchRepairReport(repaired=0, failed=0, skipped=5)
        assert b.success_rate == 0.0

    def test_to_dict(self):
        b = BatchRepairReport(
            total_issues=5,
            repaired=3,
            failed=1,
            skipped=1,
        )
        d = b.to_dict()
        assert d["total_issues"] == 5
        assert d["success_rate"] == 0.75

    def test_summary_text(self):
        b = BatchRepairReport(
            total_issues=5,
            repaired=3,
            failed=1,
            skipped=1,
            needs_human=0,
            total_duration_seconds=10.5,
        )
        text = b.summary_text()
        assert "5 issues" in text
        assert "Repaired: 3" in text
        assert "Failed: 1" in text


# ---------------------------------------------------------------------------
# Issue classification tests
# ---------------------------------------------------------------------------


class TestIssueClassification:
    """Tests for issue repairable/skippable classification."""

    def test_test_failure_is_repairable(self, engine):
        issue = _make_issue(category="test_failure")
        assert engine.can_repair(issue) is True

    def test_import_error_is_repairable(self, engine):
        issue = _make_issue(category="import_error")
        assert engine.can_repair(issue) is True

    def test_stale_index_is_repairable(self, engine):
        issue = _make_issue(category="stale_index")
        assert engine.can_repair(issue) is True

    def test_ragas_regression_not_repairable(self, engine):
        issue = _make_issue(category="ragas_regression")
        assert engine.can_repair(issue) is False

    def test_coverage_gap_not_repairable(self, engine):
        issue = _make_issue(category="coverage_gap")
        assert engine.can_repair(issue) is False

    def test_weak_score_not_repairable(self, engine):
        issue = _make_issue(category="weak_score")
        assert engine.can_repair(issue) is False

    def test_unknown_category_not_repairable(self, engine):
        issue = _make_issue(category="unknown_thing")
        assert engine.can_repair(issue) is False


# ---------------------------------------------------------------------------
# repair_issue: skip scenarios
# ---------------------------------------------------------------------------


class TestRepairIssueSkip:
    """Tests for issues that should be skipped."""

    def test_skip_non_repairable(self, engine):
        issue = _make_issue(category="weak_score")
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert "Informational" in report.skip_reason

    def test_skip_human_approval_needed(self, engine):
        issue = _make_issue(category="ragas_regression")
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert report.needs_human is True

    def test_skip_coverage_gap(self, engine):
        issue = _make_issue(category="coverage_gap")
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert report.needs_human is True

    def test_skip_no_file_path(self, engine):
        issue = _make_issue(
            category="test_failure",
            file_path="",
            summary="Something failed",
        )
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert "Could not determine" in report.skip_reason

    def test_skip_file_not_found(self, engine):
        issue = _make_issue(
            category="test_failure",
            file_path="nonexistent/file.py",
        )
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert "Could not read" in report.skip_reason

    def test_skip_protected_file(self, engine):
        issue = _make_issue(
            category="test_failure",
            file_path="anora_core/config/schema.py",
        )
        report = engine.repair_issue(issue)
        assert report.skipped is True
        assert report.needs_human is True


# ---------------------------------------------------------------------------
# repair_issue: stale index
# ---------------------------------------------------------------------------


class TestRepairStaleIndex:
    """Tests for stale index repair."""

    def test_stale_index_repair_success(self, engine, mock_self_awareness):
        mock_self_awareness.ensure_index.return_value = True
        issue = _make_issue(category="stale_index", summary="Index is stale")
        report = engine.repair_issue(issue)
        assert report.success is True
        assert report.explanation == "Rebuilt codebase index"

    def test_stale_index_repair_failure(self, engine, mock_self_awareness):
        mock_self_awareness.ensure_index.side_effect = RuntimeError("disk full")
        issue = _make_issue(category="stale_index", summary="Index is stale")
        report = engine.repair_issue(issue)
        assert report.success is False
        assert "disk full" in report.explanation


# ---------------------------------------------------------------------------
# repair_issue: successful repair
# ---------------------------------------------------------------------------


class TestRepairIssueSuccess:
    """Tests for successful repair scenarios."""

    def test_successful_repair(self, engine, mock_generator, mock_test_runner):
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.success is True
        assert report.model_used == "qwen2.5-coder:7b"
        assert len(report.attempts) >= 1
        assert report.fix_id != ""

    def test_fix_recorded_in_memory(self, engine, mock_fix_memory):
        issue = _make_issue()
        report = engine.repair_issue(issue)
        records = mock_fix_memory.get_all()
        assert len(records) >= 1

    def test_outcome_recorded(self, engine, mock_fix_memory):
        issue = _make_issue()
        report = engine.repair_issue(issue)
        records = mock_fix_memory.get_all()
        if records:
            last = records[-1]
            assert last.outcome is not None

    def test_tests_before_and_after(self, engine, mock_test_runner):
        mock_test_runner.run_file.return_value = TestRunResult(
            passed=50, failed=0, errors=0, total=50,
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.tests_before == 50
        if report.success:
            assert report.tests_after == 50


# ---------------------------------------------------------------------------
# repair_issue: generation failure
# ---------------------------------------------------------------------------


class TestRepairGenerationFailure:
    """Tests for when code generation fails."""

    def test_generation_fails(self, engine, mock_generator):
        mock_generator.generate_fix.return_value = GenerationResult(
            success=False,
            error="Model timeout",
            model_used="qwen2.5-coder:7b",
            model_tier="code",
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.success is False
        assert len(report.attempts) == 3  # max_attempts

    def test_generation_empty_code(self, engine, mock_generator):
        mock_generator.generate_fix.return_value = GenerationResult(
            code="",
            success=True,
            model_used="qwen2.5-coder:7b",
            model_tier="code",
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.success is False


# ---------------------------------------------------------------------------
# repair_issue: safety rejection
# ---------------------------------------------------------------------------


class TestRepairSafetyRejection:
    """Tests for when SafetyGuard rejects a fix."""

    def test_syntax_error_rejected(self, engine, mock_generator):
        mock_generator.generate_fix.return_value = GenerationResult(
            code="def foo(\n",  # Invalid syntax
            explanation="Tried to fix",
            model_used="qwen2.5-coder:7b",
            model_tier="code",
            success=True,
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.success is False
        assert len(report.attempts) >= 1
        safety_failures = [
            a for a in report.attempts
            if a.safety_verdict and not a.safety_verdict.safe
        ]
        assert len(safety_failures) >= 1


# ---------------------------------------------------------------------------
# repair_issue: test regression and rollback
# ---------------------------------------------------------------------------


class TestRepairRollback:
    """Tests for rollback on test regression."""

    def test_rollback_on_test_failure(self, engine, mock_generator, mock_test_runner):
        # baseline (1 call) + per-attempt calls (up to 3) = 4 calls needed
        mock_test_runner.run_file.side_effect = [
            TestRunResult(passed=10, failed=0, errors=0, total=10),  # baseline
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 1
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 2
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 3
        ]
        issue = _make_issue()
        report = engine.repair_issue(issue)
        rolled_back = [a for a in report.attempts if a.rolled_back]
        assert len(rolled_back) >= 1

    def test_rollback_on_fewer_passing(self, engine, mock_generator, mock_test_runner):
        mock_test_runner.run_file.side_effect = [
            TestRunResult(passed=10, failed=0, errors=0, total=10),  # baseline
            TestRunResult(passed=8, failed=0, errors=0, total=8),    # attempt 1
            TestRunResult(passed=8, failed=0, errors=0, total=8),    # attempt 2
            TestRunResult(passed=8, failed=0, errors=0, total=8),    # attempt 3
        ]
        issue = _make_issue()
        report = engine.repair_issue(issue)
        rolled_back = [a for a in report.attempts if a.rolled_back]
        assert len(rolled_back) >= 1

    def test_no_rollback_when_disabled(self, tmp_project, mock_generator,
                                        mock_test_runner, mock_fix_memory,
                                        mock_self_awareness):
        mock_test_runner.run_file.side_effect = [
            TestRunResult(passed=10, failed=0, errors=0, total=10),  # baseline
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 1
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 2
            TestRunResult(passed=8, failed=2, errors=0, total=10),   # attempt 3
        ]
        engine = RepairEngine(
            project_root=str(tmp_project),
            auto_rollback=False,
            code_generator=mock_generator,
            safety_guard=SafetyGuard(str(tmp_project)),
            test_runner=mock_test_runner,
            fix_memory=mock_fix_memory,
            self_awareness=mock_self_awareness,
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        rolled_back = [a for a in report.attempts if a.rolled_back]
        assert len(rolled_back) == 0


# ---------------------------------------------------------------------------
# repair_issue: no tests mode
# ---------------------------------------------------------------------------


class TestRepairNoTests:
    """Tests for repair without running tests."""

    def test_repair_without_tests(self, tmp_project, mock_generator,
                                   mock_fix_memory, mock_self_awareness):
        engine = RepairEngine(
            project_root=str(tmp_project),
            run_tests=False,
            code_generator=mock_generator,
            safety_guard=SafetyGuard(str(tmp_project)),
            test_runner=MagicMock(spec=TestRunner),
            fix_memory=mock_fix_memory,
            self_awareness=mock_self_awareness,
        )
        issue = _make_issue()
        report = engine.repair_issue(issue)
        assert report.success is True
        assert report.tests_before == 0
        assert report.tests_after == 0


# ---------------------------------------------------------------------------
# repair_all: batch repair
# ---------------------------------------------------------------------------


class TestRepairAll:
    """Tests for batch repair operations."""

    def test_batch_repair_multiple_issues(self, engine):
        issue1 = _make_issue(issue_id="DIAG-0001", summary="Test 1 failed")
        issue2 = _make_issue(issue_id="DIAG-0002", summary="Test 2 failed")
        batch = engine.repair_all([issue1, issue2])
        assert batch.total_issues == 2
        assert len(batch.reports) == 2

    def test_batch_counts_skipped(self, engine):
        issues = [
            _make_issue(category="weak_score"),
            _make_issue(category="coverage_gap"),
        ]
        batch = engine.repair_all(issues)
        assert batch.skipped == 2
        assert batch.repaired == 0

    def test_batch_respects_max_repairs(self, engine):
        issues = [_make_issue() for _ in range(20)]
        batch = engine.repair_all(issues, max_repairs=3)
        assert batch.repaired <= 3

    def test_batch_sorts_by_severity(self, engine, mock_generator):
        issues = [
            _make_issue(severity="info", category="stale_index"),
            _make_issue(severity="critical", category="test_failure"),
            _make_issue(severity="warning", category="import_error",
                        file_path="tests/test_example.py"),
        ]
        batch = engine.repair_all(issues)
        # Critical should be processed first
        assert batch.reports[0].issue_category in ("test_failure", "stale_index")

    def test_batch_summary_text(self):
        batch = BatchRepairReport(
            total_issues=5,
            repaired=3,
            failed=1,
            skipped=1,
            total_duration_seconds=15.0,
        )
        text = batch.summary_text()
        assert "5 issues" in text
        assert "Repaired: 3" in text

    def test_batch_counts_needs_human(self, engine):
        issues = [
            _make_issue(category="ragas_regression"),
            _make_issue(category="coverage_gap"),
        ]
        batch = engine.repair_all(issues)
        assert batch.needs_human == 2


# ---------------------------------------------------------------------------
# File path inference tests
# ---------------------------------------------------------------------------


class TestFilePathInference:
    """Tests for _infer_file_path()."""

    def test_infer_from_pytest_nodeid(self, engine):
        issue = _make_issue(
            file_path="",
            summary="Test failed: tests/test_example.py::test_hello",
        )
        path = engine._infer_file_path(issue)
        assert path == "tests/test_example.py"

    def test_infer_from_metadata(self, engine):
        issue = _make_issue(
            file_path="",
            metadata={"file_path": "skills/greeting.py"},
        )
        path = engine._infer_file_path(issue)
        assert path == "skills/greeting.py"

    def test_infer_from_module_name(self, engine, tmp_project):
        # skills/greeting.py exists in tmp_project, should be found first
        issue = _make_issue(
            file_path="",
            module_name="greeting",
            summary="Something broke in greeting module",
        )
        path = engine._infer_file_path(issue)
        assert path == "skills/greeting.py"

    def test_infer_returns_empty_when_unknown(self, engine):
        issue = _make_issue(
            file_path="",
            summary="Something vague happened",
        )
        path = engine._infer_file_path(issue)
        assert path == ""


# ---------------------------------------------------------------------------
# Category mapping tests
# ---------------------------------------------------------------------------


class TestCategoryMapping:
    """Tests for _map_category()."""

    def test_test_failure_maps_to_test_fix(self):
        assert RepairEngine._map_category("test_failure") == "test_fix"

    def test_import_error_maps_to_test_fix(self):
        assert RepairEngine._map_category("import_error") == "test_fix"

    def test_stale_index_maps_to_config_fix(self):
        assert RepairEngine._map_category("stale_index") == "config_fix"

    def test_ragas_regression_maps_to_skill_fix(self):
        assert RepairEngine._map_category("ragas_regression") == "skill_fix"

    def test_coverage_gap_maps_to_new_skill(self):
        assert RepairEngine._map_category("coverage_gap") == "new_skill"

    def test_unknown_maps_to_config_fix(self):
        assert RepairEngine._map_category("unknown") == "config_fix"


# ---------------------------------------------------------------------------
# Error context building tests
# ---------------------------------------------------------------------------


class TestBuildErrorContext:
    """Tests for _build_error_context()."""

    def test_includes_details(self, engine):
        issue = _make_issue(details="AssertionError: expected 5 got 3")
        ctx = engine._build_error_context(issue)
        assert "AssertionError" in ctx

    def test_includes_metadata_message(self, engine):
        issue = _make_issue(
            metadata={"message": "TypeError: bad argument"},
        )
        ctx = engine._build_error_context(issue)
        assert "TypeError" in ctx

    def test_includes_traceback(self, engine):
        issue = _make_issue(
            metadata={"longrepr": "Traceback (most recent call last):\n  File..."},
        )
        ctx = engine._build_error_context(issue)
        assert "Traceback" in ctx


# ---------------------------------------------------------------------------
# Constants tests
# ---------------------------------------------------------------------------


class TestConstants:
    """Tests for module-level constants."""

    def test_repairable_categories(self):
        assert "test_failure" in _REPAIRABLE_CATEGORIES
        assert "import_error" in _REPAIRABLE_CATEGORIES
        assert "stale_index" in _REPAIRABLE_CATEGORIES

    def test_human_approval_categories(self):
        assert "ragas_regression" in _HUMAN_APPROVAL_CATEGORIES
        assert "coverage_gap" in _HUMAN_APPROVAL_CATEGORIES

    def test_info_only_categories(self):
        assert "weak_score" in _INFO_ONLY_CATEGORIES
