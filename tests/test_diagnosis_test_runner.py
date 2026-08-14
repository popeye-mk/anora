"""Tests for anora_core.self_evolving.test_runner.

Validates that TestRunner correctly:
- Parses pytest output into structured TestRunResult
- Extracts failure details (nodeid, file, message)
- Extracts error details
- Handles summary line parsing (passed/failed/errors/skipped)
- Handles edge cases (empty output, timeout, no tests)
"""

import pytest

from anora_core.self_evolving.test_runner import (
    TestError,
    TestFailure,
    TestRunResult,
    TestRunner,
    parse_pytest_output,
    _parse_nodeid,
)


# ---------------------------------------------------------------------------
# Fixtures: sample pytest outputs
# ---------------------------------------------------------------------------

SAMPLE_ALL_PASS = """\
============================= test session starts ==============================
platform win32 -- Python 3.11.9, pytest-8.3.4
collected 42 items

tests/test_foo.py ..........................................               [100%]

============================== 42 passed in 3.21s ==============================
"""

SAMPLE_WITH_FAILURES = """\
============================= test session starts ==============================
platform win32 -- Python 3.11.9, pytest-8.3.4
collected 50 items

tests/test_foo.py ....F....                                                [ 20%]
tests/test_bar.py .....F...                                                [ 40%]
tests/test_baz.py ..........                                               [ 60%]
tests/test_qux.py ..........                                               [100%]

=================================== FAILURES ===================================
___________________________ test_foo.py::test_add ______________________________

    def test_add():
>       assert 1 + 1 == 3
E       assert 2 == 3

tests/test_foo.py:5: AssertionError
___________________________ test_bar.py::test_sub ______________________________

    def test_sub():
>       assert 5 - 3 == 1
E       assert 2 == 1

tests/test_bar.py:8: AssertionError
=========================== short test summary info ============================
FAILED tests/test_foo.py::test_add - assert 2 == 3
FAILED tests/test_bar.py::test_sub - assert 2 == 1
========================= 48 passed, 2 failed in 5.67s ========================
"""

SAMPLE_WITH_ERRORS = """\
============================= test session starts ==============================
platform win32 -- Python 3.11.9, pytest-8.3.4
collected 30 items / 2 errors

=================================== ERRORS ====================================
_________________ ERROR collecting tests/test_broken.py ________________________
ImportError while importing test module 'tests/test_broken.py'.
ModuleNotFoundError: No module named 'nonexistent_module'
_________________ ERROR collecting tests/test_syntax.py ________________________
SyntaxError: invalid syntax
=========================== short test summary info ============================
ERROR tests/test_broken.py - ModuleNotFoundError: No module named 'nonexistent_module'
ERROR tests/test_syntax.py - SyntaxError: invalid syntax
========================= 28 passed, 2 errors in 2.10s ========================
"""

SAMPLE_MIXED = """\
============================= test session starts ==============================
platform win32 -- Python 3.11.9, pytest-8.3.4
collected 100 items

tests/test_a.py ....F.....                                                [ 10%]
tests/test_b.py ..........                                                 [ 20%]
tests/test_c.py .........s                                                 [ 30%]
tests/test_d.py ..........                                                 [100%]

=================================== FAILURES ===================================
_________________________ test_a.py::test_something ____________________________

    def test_something():
>       assert False
E       AssertionError

tests/test_a.py:3: AssertionError
=========================== short test summary info ============================
FAILED tests/test_a.py::test_something - AssertionError
=============== 98 passed, 1 failed, 1 skipped in 8.45s =======================
"""

SAMPLE_WARNINGS = """\
============================= test session starts ==============================
collected 20 items

tests/test_w.py ....................                                        [100%]

=============================== warnings summary ===============================
tests/test_w.py::test_old: DeprecationWarning: old API
  -- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
==================== 20 passed, 1 warning in 1.50s ============================
"""

SAMPLE_EMPTY = """\
============================= test session starts ==============================
collected 0 items

========================= no tests ran in 0.01s ===============================
"""


# ---------------------------------------------------------------------------
# parse_pytest_output tests
# ---------------------------------------------------------------------------

class TestParsePytestOutput:
    """Tests for the pytest output parser."""

    def test_parse_all_pass(self):
        result = parse_pytest_output(SAMPLE_ALL_PASS)
        assert result.passed == 42
        assert result.failed == 0
        assert result.errors == 0
        assert result.total == 42
        assert result.success is True
        assert result.failure_rate == 0.0
        assert result.failures == []
        assert result.duration_seconds == pytest.approx(3.21, abs=0.01)

    def test_parse_with_failures(self):
        result = parse_pytest_output(SAMPLE_WITH_FAILURES)
        assert result.passed == 48
        assert result.failed == 2
        assert result.total == 50
        assert result.success is False
        assert len(result.failures) == 2

    def test_failure_details_extracted(self):
        result = parse_pytest_output(SAMPLE_WITH_FAILURES)
        # Check first failure
        f1 = result.failures[0]
        assert f1.nodeid == "tests/test_foo.py::test_add"
        assert f1.file_path == "tests/test_foo.py"
        assert f1.test_name == "test_add"
        assert "assert 2 == 3" in f1.message

    def test_failure_module_name(self):
        result = parse_pytest_output(SAMPLE_WITH_FAILURES)
        f1 = result.failures[0]
        assert f1.module_name == "foo"
        f2 = result.failures[1]
        assert f2.module_name == "bar"

    def test_parse_with_errors(self):
        result = parse_pytest_output(SAMPLE_WITH_ERRORS)
        assert result.passed == 28
        assert result.errors == 2
        assert result.success is False
        assert len(result.error_list) == 2

    def test_error_details_extracted(self):
        result = parse_pytest_output(SAMPLE_WITH_ERRORS)
        e1 = result.error_list[0]
        assert "test_broken.py" in e1.nodeid
        assert "nonexistent_module" in e1.message

    def test_parse_mixed(self):
        result = parse_pytest_output(SAMPLE_MIXED)
        assert result.passed == 98
        assert result.failed == 1
        assert result.skipped == 1
        assert result.total == 100
        assert result.success is False

    def test_parse_with_warnings(self):
        result = parse_pytest_output(SAMPLE_WARNINGS)
        assert result.passed == 20
        assert result.warnings == 1
        assert result.success is True

    def test_parse_empty(self):
        result = parse_pytest_output(SAMPLE_EMPTY)
        assert result.total == 0
        assert result.success is True

    def test_parse_garbage_input(self):
        result = parse_pytest_output("this is not pytest output at all")
        assert result.total == 0
        assert result.failures == []

    def test_failed_modules_unique(self):
        result = parse_pytest_output(SAMPLE_WITH_FAILURES)
        modules = result.failed_modules
        assert "foo" in modules
        assert "bar" in modules
        assert len(modules) == 2

    def test_failure_rate_calculation(self):
        result = parse_pytest_output(SAMPLE_WITH_FAILURES)
        assert result.failure_rate == pytest.approx(2 / 50, abs=0.001)


# ---------------------------------------------------------------------------
# _parse_nodeid tests
# ---------------------------------------------------------------------------

class TestParseNodeid:
    """Tests for nodeid parsing."""

    def test_standard_nodeid(self):
        fp, tn = _parse_nodeid("tests/test_foo.py::test_bar")
        assert fp == "tests/test_foo.py"
        assert tn == "test_bar"

    def test_nodeid_with_class(self):
        fp, tn = _parse_nodeid("tests/test_foo.py::TestClass::test_method")
        assert fp == "tests/test_foo.py"
        assert tn == "TestClass::test_method"

    def test_nodeid_without_test(self):
        fp, tn = _parse_nodeid("tests/test_foo.py")
        assert fp == "tests/test_foo.py"
        assert tn == ""

    def test_nodeid_with_backslash(self):
        fp, tn = _parse_nodeid("tests\\test_foo.py::test_bar")
        assert fp == "tests/test_foo.py"
        assert tn == "test_bar"

    def test_nodeid_with_parametrize(self):
        fp, tn = _parse_nodeid("tests/test_foo.py::test_bar[param1]")
        assert fp == "tests/test_foo.py"
        assert tn == "test_bar[param1]"


# ---------------------------------------------------------------------------
# TestRunResult tests
# ---------------------------------------------------------------------------

class TestTestRunResult:
    """Tests for TestRunResult data structure."""

    def test_success_when_no_failures(self):
        result = TestRunResult(passed=10, failed=0, errors=0, total=10)
        assert result.success is True

    def test_not_success_when_failures(self):
        result = TestRunResult(passed=8, failed=2, errors=0, total=10)
        assert result.success is False

    def test_not_success_when_errors(self):
        result = TestRunResult(passed=9, failed=0, errors=1, total=10)
        assert result.success is False

    def test_failure_rate_zero(self):
        result = TestRunResult(passed=10, failed=0, total=10)
        assert result.failure_rate == 0.0

    def test_failure_rate_nonzero(self):
        result = TestRunResult(passed=8, failed=2, total=10)
        assert result.failure_rate == pytest.approx(0.2)

    def test_failure_rate_empty(self):
        result = TestRunResult()
        assert result.failure_rate == 0.0

    def test_to_dict_complete(self):
        result = TestRunResult(
            passed=10, failed=1, errors=0, skipped=2, total=13,
            duration_seconds=5.5, exit_code=1,
        )
        d = result.to_dict()
        assert d["passed"] == 10
        assert d["failed"] == 1
        assert d["success"] is False
        assert d["duration_seconds"] == 5.5

    def test_failed_modules_from_failures(self):
        result = TestRunResult(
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
                TestFailure(
                    nodeid="tests/test_foo.py::test_c",
                    file_path="tests/test_foo.py",
                    test_name="test_c",
                    message="fail",
                    longrepr="",
                ),
            ]
        )
        modules = result.failed_modules
        assert modules == ["bar", "foo"]  # sorted, unique


# ---------------------------------------------------------------------------
# TestFailure tests
# ---------------------------------------------------------------------------

class TestTestFailure:
    """Tests for TestFailure data structure."""

    def test_module_name_from_test_file(self):
        f = TestFailure(
            nodeid="tests/test_skill_care.py::test_add",
            file_path="tests/test_skill_care.py",
            test_name="test_add",
            message="",
            longrepr="",
        )
        assert f.module_name == "skill_care"

    def test_module_name_no_prefix(self):
        f = TestFailure(
            nodeid="tests/conftest.py::test_x",
            file_path="tests/conftest.py",
            test_name="test_x",
            message="",
            longrepr="",
        )
        assert f.module_name == "conftest"

    def test_to_dict(self):
        f = TestFailure(
            nodeid="tests/test_foo.py::test_bar",
            file_path="tests/test_foo.py",
            test_name="test_bar",
            message="assert 1 == 2",
            longrepr="full traceback here",
            duration=0.5,
        )
        d = f.to_dict()
        assert d["nodeid"] == "tests/test_foo.py::test_bar"
        assert d["module_name"] == "foo"
        assert d["duration"] == 0.5


# ---------------------------------------------------------------------------
# TestRunner integration tests (no actual pytest execution)
# ---------------------------------------------------------------------------

class TestTestRunnerInit:
    """Tests for TestRunner initialization."""

    def test_init_with_defaults(self, tmp_path):
        runner = TestRunner(str(tmp_path))
        assert runner._project_root == str(tmp_path)
        assert runner._timeout == 600

    def test_init_with_custom_timeout(self, tmp_path):
        runner = TestRunner(str(tmp_path), timeout=120)
        assert runner._timeout == 120

    def test_count_tests_no_tests_dir(self, tmp_path):
        runner = TestRunner(str(tmp_path))
        # No tests/ directory — should return 0 or handle gracefully
        count = runner.count_tests()
        assert isinstance(count, int)

    def test_run_module_tests_missing_file(self, tmp_path):
        runner = TestRunner(str(tmp_path))
        result = runner.run_module_tests("nonexistent_module")
        assert isinstance(result, TestRunResult)
        assert result.total == 0


# ---------------------------------------------------------------------------
# Edge case parsing tests
# ---------------------------------------------------------------------------

class TestEdgeCaseParsing:
    """Tests for edge cases in pytest output parsing."""

    def test_multiple_summary_lines_uses_last(self):
        """If output has multiple summary lines, parse the last one."""
        output = """\
============================== 10 passed in 1.00s ==============================
Some extra output
============================== 20 passed in 2.00s ==============================
"""
        result = parse_pytest_output(output)
        # Should pick up the last summary
        assert result.passed == 20

    def test_deselected_in_summary(self):
        output = """\
============================= test session starts ==============================
collected 50 items / 10 deselected / 40 selected

tests/test_foo.py ........................................               [100%]

==================== 40 passed, 10 deselected in 3.00s =====================
"""
        result = parse_pytest_output(output)
        assert result.passed == 40

    def test_only_skipped(self):
        output = """\
============================= test session starts ==============================
collected 5 items

tests/test_skip.py sssss                                                  [100%]

============================== 5 skipped in 0.50s ==============================
"""
        result = parse_pytest_output(output)
        assert result.skipped == 5
        assert result.passed == 0
        assert result.success is True

    def test_longrepr_truncated(self):
        """Long traceback should be truncated to 2000 chars."""
        f = TestFailure(
            nodeid="test",
            file_path="test.py",
            test_name="test",
            message="fail",
            longrepr="x" * 3000,
        )
        d = f.to_dict()
        assert len(d["longrepr"]) <= 2000
