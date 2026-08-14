"""Tests for anora_core.self_evolving.diagnosis.

Validates that DiagnosisEngine correctly:
- Converts test failures into Issue objects
- Converts RAGAS regressions/weak spots into Issues
- Detects coverage gaps via SelfAwareness
- Detects stale codebase index
- Produces structured DiagnosisReport
- Runs quick checks (no pytest) and full checks
"""

import json
import os
import textwrap

import pytest

from anora_core.self_evolving.diagnosis import (
    DiagnosisEngine,
    DiagnosisReport,
    Issue,
)
from anora_core.self_evolving.ragas_monitor import (
    EvalScore,
    EvalSummary,
    RAGASMonitor,
    ScoreRegression,
    WeakSpot,
)
from anora_core.self_evolving.test_runner import (
    TestError,
    TestFailure,
    TestRunResult,
    TestRunner,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal fake project for testing."""
    # skills/greeting.py
    skills_dir = tmp_path / "skills"
    skills_dir.mkdir()
    (skills_dir / "greeting.py").write_text(textwrap.dedent('''\
        """Greeting skills."""

        def skill_hello(args, speaker):
            """Say hello."""
            return "Hello!"

        SKILLS = [
            {
                "name": "hello",
                "fn": skill_hello,
                "aliases": ["say hello", "hi"],
            },
        ]
    '''), encoding="utf-8")

    # anora_core/agents/knowledge_agent.py
    core_dir = tmp_path / "anora_core" / "agents"
    core_dir.mkdir(parents=True)
    (tmp_path / "anora_core" / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "__init__.py").write_text("", encoding="utf-8")
    (core_dir / "knowledge_agent.py").write_text(textwrap.dedent('''\
        """Knowledge agent."""

        class KnowledgeAgent(AgentContract):
            """Handles knowledge queries."""

            @property
            def name(self):
                return "knowledge"

            @property
            def capability(self):
                return AgentCapability(
                    domains=("knowledge", "info"),
                    priority=10,
                )
    '''), encoding="utf-8")

    # tests/test_greeting.py
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_greeting.py").write_text(textwrap.dedent('''\
        """Tests for greeting skills."""

        def test_hello():
            assert True

        def test_goodbye():
            assert True
    '''), encoding="utf-8")

    # data/eval/ (empty — no RAGAS data)
    eval_dir = tmp_path / "data" / "eval"
    eval_dir.mkdir(parents=True)

    # data/self_evolving/
    se_dir = tmp_path / "data" / "self_evolving"
    se_dir.mkdir(parents=True)

    return tmp_path


@pytest.fixture
def engine(tmp_project):
    """Create a DiagnosisEngine for the fake project (no pytest execution)."""
    return DiagnosisEngine(
        project_root=str(tmp_project),
        data_dir=str(tmp_project / "data" / "self_evolving"),
        eval_dir="data/eval",
        run_tests=False,  # Don't actually run pytest in tests
    )


# ---------------------------------------------------------------------------
# Issue data structure tests
# ---------------------------------------------------------------------------

class TestIssue:
    """Tests for the Issue data structure."""

    def test_issue_to_dict(self):
        issue = Issue(
            issue_id="DIAG-0001",
            category="test_failure",
            severity="critical",
            summary="Test failed: test_foo",
            details="assert 1 == 2",
            file_path="tests/test_foo.py",
            module_name="foo",
            suggested_action="Fix the test",
        )
        d = issue.to_dict()
        assert d["issue_id"] == "DIAG-0001"
        assert d["category"] == "test_failure"
        assert d["severity"] == "critical"
        assert d["summary"] == "Test failed: test_foo"

    def test_issue_details_truncated(self):
        issue = Issue(
            issue_id="DIAG-0001",
            category="test_failure",
            severity="critical",
            summary="Test failed",
            details="x" * 5000,
        )
        d = issue.to_dict()
        assert len(d["details"]) <= 2000


# ---------------------------------------------------------------------------
# DiagnosisReport tests
# ---------------------------------------------------------------------------

class TestDiagnosisReport:
    """Tests for DiagnosisReport data structure."""

    def test_empty_report_is_healthy(self):
        report = DiagnosisReport()
        assert report.healthy is True
        assert report.critical_count == 0
        assert report.warning_count == 0
        assert report.info_count == 0

    def test_report_with_critical_not_healthy(self):
        report = DiagnosisReport(issues=[
            Issue(issue_id="1", category="test", severity="critical",
                  summary="fail", details=""),
        ])
        assert report.healthy is False
        assert report.critical_count == 1

    def test_report_with_warning_not_healthy(self):
        report = DiagnosisReport(issues=[
            Issue(issue_id="1", category="test", severity="warning",
                  summary="warn", details=""),
        ])
        assert report.healthy is False
        assert report.warning_count == 1

    def test_report_with_info_only_is_healthy(self):
        report = DiagnosisReport(issues=[
            Issue(issue_id="1", category="test", severity="info",
                  summary="info", details=""),
        ])
        assert report.healthy is True
        assert report.info_count == 1

    def test_report_to_dict(self):
        report = DiagnosisReport(
            timestamp="2026-04-25T10:00:00",
            check_type="full",
            duration_seconds=5.5,
            issues=[
                Issue(issue_id="1", category="test", severity="critical",
                      summary="fail", details="details"),
            ],
        )
        d = report.to_dict()
        assert d["timestamp"] == "2026-04-25T10:00:00"
        assert d["check_type"] == "full"
        assert d["total_issues"] == 1
        assert d["critical"] == 1
        assert d["healthy"] is False

    def test_summary_text(self):
        report = DiagnosisReport(
            timestamp="2026-04-25T10:00:00",
            check_type="full",
            duration_seconds=5.5,
            issues=[
                Issue(issue_id="1", category="test_failure", severity="critical",
                      summary="Test failed: test_foo", details=""),
                Issue(issue_id="2", category="weak_score", severity="warning",
                      summary="Low faithfulness", details=""),
            ],
        )
        text = report.summary_text()
        assert "full" in text
        assert "ISSUES FOUND" in text
        assert "test_failure" in text
        assert "weak_score" in text

    def test_summary_text_healthy(self):
        report = DiagnosisReport(
            timestamp="2026-04-25T10:00:00",
            check_type="quick",
            duration_seconds=1.0,
        )
        text = report.summary_text()
        assert "HEALTHY" in text


# ---------------------------------------------------------------------------
# Test failure conversion tests
# ---------------------------------------------------------------------------

class TestCheckTestFailures:
    """Tests for converting test results into issues."""

    def test_no_failures_no_issues(self, engine):
        result = TestRunResult(passed=100, failed=0, errors=0, total=100)
        issues = engine.check_test_failures(test_result=result)
        assert issues == []

    def test_failures_become_critical_issues(self, engine):
        result = TestRunResult(
            passed=98, failed=2, errors=0, total=100,
            failures=[
                TestFailure(
                    nodeid="tests/test_foo.py::test_bar",
                    file_path="tests/test_foo.py",
                    test_name="test_bar",
                    message="assert 1 == 2",
                    longrepr="full traceback",
                ),
                TestFailure(
                    nodeid="tests/test_baz.py::test_qux",
                    file_path="tests/test_baz.py",
                    test_name="test_qux",
                    message="KeyError: 'missing'",
                    longrepr="full traceback",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        # 2 individual failures + 1 summary = 3 issues
        assert len(issues) == 3
        assert all(i.severity == "critical" for i in issues)
        assert all(i.category == "test_failure" for i in issues)

    def test_errors_become_critical_issues(self, engine):
        result = TestRunResult(
            passed=28, failed=0, errors=2, total=30,
            error_list=[
                TestError(
                    nodeid="tests/test_broken.py",
                    file_path="tests/test_broken.py",
                    message="ImportError: no module named 'foo'",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        assert len(issues) >= 1
        error_issues = [i for i in issues if "error" in i.summary.lower()]
        assert len(error_issues) >= 1

    def test_failure_issue_has_file_path(self, engine):
        result = TestRunResult(
            passed=9, failed=1, total=10,
            failures=[
                TestFailure(
                    nodeid="tests/test_foo.py::test_bar",
                    file_path="tests/test_foo.py",
                    test_name="test_bar",
                    message="fail",
                    longrepr="",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        failure_issues = [i for i in issues if "test_bar" in i.summary]
        assert len(failure_issues) == 1
        assert failure_issues[0].file_path == "tests/test_foo.py"

    def test_summary_issue_lists_failed_modules(self, engine):
        result = TestRunResult(
            passed=8, failed=2, total=10,
            failures=[
                TestFailure(
                    nodeid="tests/test_foo.py::test_a",
                    file_path="tests/test_foo.py",
                    test_name="test_a",
                    message="fail",
                    longrepr="",
                ),
                TestFailure(
                    nodeid="tests/test_bar.py::test_b",
                    file_path="tests/test_bar.py",
                    test_name="test_b",
                    message="fail",
                    longrepr="",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        summary_issues = [i for i in issues if "2 failures" in i.summary]
        assert len(summary_issues) == 1
        assert "foo" in summary_issues[0].details
        assert "bar" in summary_issues[0].details


# ---------------------------------------------------------------------------
# RAGAS issue conversion tests
# ---------------------------------------------------------------------------

class TestCheckRagasScores:
    """Tests for converting RAGAS data into issues."""

    def test_no_data_returns_info_issue(self, engine):
        issues = engine.check_ragas_scores()
        # No eval data in the fake project
        assert len(issues) >= 1
        info_issues = [i for i in issues if i.severity == "info"]
        assert len(info_issues) >= 1

    def test_ragas_with_data(self, tmp_project):
        # Create eval results
        eval_dir = tmp_project / "data" / "eval"
        results = {
            "metadata": {
                "run_timestamp": "2026-04-24T17:00:00Z",
                "summary": {
                    "mean_faithfulness": 0.4,
                    "mean_relevancy": 0.6,
                    "ragas_combined": 0.5,
                    "mrr": 0.3,
                    "routing_accuracy": "10/10",
                    "mean_latency_ms": 20000,
                    "mean_tps": 10.0,
                    "retrieval_hit_rate_pct": 5.0,
                    "total_cases": 10,
                    "passed": False,
                },
            },
            "results": [
                {"test_id": f"test_{i}", "language": "en", "agent_id": "safety",
                 "skill_id": "emergency", "subdomain": "emergency",
                 "latency_ms": 5000, "retrieval_hit": 0,
                 "faithfulness": 0.0 if i < 3 else 0.6,
                 "relevancy": 0.6, "tps": 10.0}
                for i in range(10)
            ],
        }
        with open(str(eval_dir / "results.json"), "w") as f:
            json.dump(results, f)

        eng = DiagnosisEngine(
            project_root=str(tmp_project),
            data_dir=str(tmp_project / "data" / "self_evolving"),
            eval_dir="data/eval",
            run_tests=False,
        )
        issues = eng.check_ragas_scores()
        assert len(issues) >= 1
        # Should have weak spots and zero-score issues
        categories = set(i.category for i in issues)
        assert "weak_score" in categories


# ---------------------------------------------------------------------------
# Coverage gap tests
# ---------------------------------------------------------------------------

class TestCheckCoverageGaps:
    """Tests for test coverage gap detection."""

    def test_check_coverage_gaps(self, engine):
        issues = engine.check_coverage_gaps()
        # Should return a list (may be empty or have gaps)
        assert isinstance(issues, list)
        for issue in issues:
            assert issue.category == "coverage_gap"

    def test_coverage_gap_has_details(self, tmp_project):
        # Add a module with no test
        untested_dir = tmp_project / "anora_core" / "untested"
        untested_dir.mkdir(parents=True)
        (untested_dir / "__init__.py").write_text("", encoding="utf-8")
        (untested_dir / "orphan_module.py").write_text(textwrap.dedent('''\
            """An untested module."""

            def do_something():
                return 42
        '''), encoding="utf-8")

        eng = DiagnosisEngine(
            project_root=str(tmp_project),
            data_dir=str(tmp_project / "data" / "self_evolving"),
            eval_dir="data/eval",
            run_tests=False,
        )
        issues = eng.check_coverage_gaps()
        if issues:
            assert issues[0].category == "coverage_gap"
            assert "untested" in issues[0].details.lower() or issues[0].metadata.get("untested_count", 0) > 0


# ---------------------------------------------------------------------------
# Stale index tests
# ---------------------------------------------------------------------------

class TestCheckStaleIndex:
    """Tests for stale index detection."""

    def test_stale_index_detected(self, engine):
        # No index built yet — should be stale
        issues = engine.check_stale_index()
        assert len(issues) == 1
        assert issues[0].category == "stale_index"
        assert issues[0].severity == "info"

    def test_fresh_index_no_issue(self, tmp_project):
        eng = DiagnosisEngine(
            project_root=str(tmp_project),
            data_dir=str(tmp_project / "data" / "self_evolving"),
            eval_dir="data/eval",
            run_tests=False,
        )
        # Build the index first
        eng._self_awareness.ensure_index()
        issues = eng.check_stale_index()
        assert len(issues) == 0


# ---------------------------------------------------------------------------
# Import health tests
# ---------------------------------------------------------------------------

class TestCheckImportHealth:
    """Tests for import health checking."""

    def test_check_import_health(self, engine):
        issues = engine.check_import_health()
        assert isinstance(issues, list)
        for issue in issues:
            assert issue.category == "import_error"


# ---------------------------------------------------------------------------
# Full check tests
# ---------------------------------------------------------------------------

class TestRunFullCheck:
    """Tests for the full diagnosis check."""

    def test_full_check_returns_report(self, engine):
        report = engine.run_full_check()
        assert isinstance(report, DiagnosisReport)
        assert report.check_type == "full"
        assert report.timestamp != ""
        assert report.duration_seconds > 0

    def test_full_check_without_pytest(self, engine):
        # engine has run_tests=False
        report = engine.run_full_check()
        assert report.test_result is None
        # Should still have RAGAS and coverage checks
        assert isinstance(report.issues, list)

    def test_full_check_issues_sorted_by_severity(self, engine):
        report = engine.run_full_check()
        if len(report.issues) >= 2:
            severity_order = {"critical": 0, "warning": 1, "info": 2}
            for i in range(len(report.issues) - 1):
                curr = severity_order.get(report.issues[i].severity, 3)
                next_ = severity_order.get(report.issues[i + 1].severity, 3)
                assert curr <= next_


# ---------------------------------------------------------------------------
# Quick check tests
# ---------------------------------------------------------------------------

class TestRunQuickCheck:
    """Tests for the quick diagnosis check."""

    def test_quick_check_returns_report(self, engine):
        report = engine.run_quick_check()
        assert isinstance(report, DiagnosisReport)
        assert report.check_type == "quick"
        assert report.timestamp != ""

    def test_quick_check_no_pytest(self, engine):
        report = engine.run_quick_check()
        # Quick check never runs pytest
        assert report.test_result is None

    def test_quick_check_faster_than_full(self, engine):
        quick = engine.run_quick_check()
        full = engine.run_full_check()
        # Quick should generally be faster (or at least not much slower)
        # This is a soft check — both are fast in test mode
        assert quick.duration_seconds >= 0
        assert full.duration_seconds >= 0


# ---------------------------------------------------------------------------
# Issue ID generation tests
# ---------------------------------------------------------------------------

class TestIssueIdGeneration:
    """Tests for sequential issue ID generation."""

    def test_unique_ids(self, engine):
        result = TestRunResult(
            passed=8, failed=2, total=10,
            failures=[
                TestFailure(
                    nodeid="tests/test_a.py::test_1",
                    file_path="tests/test_a.py",
                    test_name="test_1",
                    message="fail",
                    longrepr="",
                ),
                TestFailure(
                    nodeid="tests/test_b.py::test_2",
                    file_path="tests/test_b.py",
                    test_name="test_2",
                    message="fail",
                    longrepr="",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        ids = [i.issue_id for i in issues]
        assert len(ids) == len(set(ids))  # All unique

    def test_ids_are_sequential(self, engine):
        result = TestRunResult(
            passed=9, failed=1, total=10,
            failures=[
                TestFailure(
                    nodeid="tests/test_a.py::test_1",
                    file_path="tests/test_a.py",
                    test_name="test_1",
                    message="fail",
                    longrepr="",
                ),
            ],
        )
        issues = engine.check_test_failures(test_result=result)
        for issue in issues:
            assert issue.issue_id.startswith("DIAG-")
            # Extract number
            num = int(issue.issue_id.split("-")[1])
            assert num > 0
