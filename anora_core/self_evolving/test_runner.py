"""Test Runner — programmatic pytest wrapper for self-diagnosis.

Runs pytest programmatically, parses results, and returns structured
data about test outcomes.  Used by DiagnosisEngine to detect failures,
regressions, and coverage gaps.

Example::

    runner = TestRunner("/path/to/anora")
    result = runner.run_all()
    print(f"Passed: {result.passed}, Failed: {result.failed}")
    for failure in result.failures:
        print(f"  FAIL: {failure.nodeid} — {failure.message[:80]}")
"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class TestFailure:
    """A single test failure with context."""

    __test__ = False  # Prevent pytest collection

    nodeid: str  # e.g. "tests/test_skill_care.py::test_medication_add"
    file_path: str  # e.g. "tests/test_skill_care.py"
    test_name: str  # e.g. "test_medication_add"
    message: str  # Short failure message / assertion text
    longrepr: str  # Full traceback / representation
    duration: float = 0.0  # Seconds

    @property
    def module_name(self) -> str:
        """Infer the module being tested from the test file name."""
        stem = Path(self.file_path).stem
        if stem.startswith("test_"):
            return stem[5:]
        return stem

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodeid": self.nodeid,
            "file_path": self.file_path,
            "test_name": self.test_name,
            "message": self.message,
            "longrepr": self.longrepr[:2000],
            "duration": self.duration,
            "module_name": self.module_name,
        }


@dataclass
class TestError:
    """A test that errored (collection error, fixture error, etc.)."""

    __test__ = False  # Prevent pytest collection

    nodeid: str
    file_path: str
    message: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nodeid": self.nodeid,
            "file_path": self.file_path,
            "message": self.message[:2000],
        }


@dataclass
class TestRunResult:
    """Aggregated result of a pytest run."""

    __test__ = False  # Prevent pytest collection

    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    warnings: int = 0
    total: int = 0
    duration_seconds: float = 0.0
    exit_code: int = 0
    failures: List[TestFailure] = field(default_factory=list)
    error_list: List[TestError] = field(default_factory=list)
    raw_output: str = ""
    timestamp: str = ""

    @property
    def success(self) -> bool:
        """True if all tests passed (no failures or errors)."""
        return self.failed == 0 and self.errors == 0

    @property
    def failure_rate(self) -> float:
        """Fraction of tests that failed."""
        if self.total == 0:
            return 0.0
        return self.failed / self.total

    @property
    def failed_modules(self) -> List[str]:
        """Unique module names that had failures."""
        return sorted(set(f.module_name for f in self.failures))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "passed": self.passed,
            "failed": self.failed,
            "errors": self.errors,
            "skipped": self.skipped,
            "warnings": self.warnings,
            "total": self.total,
            "duration_seconds": round(self.duration_seconds, 2),
            "exit_code": self.exit_code,
            "success": self.success,
            "failure_rate": round(self.failure_rate, 4),
            "failed_modules": self.failed_modules,
            "failures": [f.to_dict() for f in self.failures],
            "error_list": [e.to_dict() for e in self.error_list],
            "timestamp": self.timestamp,
        }


# ---------------------------------------------------------------------------
# Pytest output parser
# ---------------------------------------------------------------------------

# Matches the summary line: "=== 42 passed, 3 failed, 1 error in 12.34s ==="
_SUMMARY_RE = re.compile(
    r"=+\s+"
    r"(?:(\d+)\s+passed)?"
    r"(?:,?\s*(\d+)\s+failed)?"
    r"(?:,?\s*(\d+)\s+error(?:s)?)?"
    r"(?:,?\s*(\d+)\s+skipped)?"
    r"(?:,?\s*(\d+)\s+warning(?:s)?)?"
    r"(?:,?\s*(\d+)\s+deselected)?"
    r"\s+in\s+([\d.]+)s"
    r"\s*=+",
)

# Matches "FAILED tests/test_foo.py::test_bar - AssertionError: ..."
_FAILED_LINE_RE = re.compile(
    r"FAILED\s+([\w/\\.:]+(?:::[\w\[\]]+)?)\s*(?:-\s*(.+))?"
)

# Matches "ERROR tests/test_foo.py - ImportError: ..." in the short summary section
# Must start with a path-like string (contains / or \ or .py)
_ERROR_LINE_RE = re.compile(
    r"ERROR\s+([\w/\\.]+\.py(?:::[\w\[\]]+)?)\s*(?:-\s*(.+))?"
)

# Matches "_____ test_name _____" section headers in verbose failure output
_FAILURE_HEADER_RE = re.compile(
    r"_{3,}\s+([\w/\\.:]+(?:::[\w\[\]]+)?)\s+_{3,}"
)


def _parse_nodeid(nodeid: str) -> tuple:
    """Split a pytest nodeid into (file_path, test_name)."""
    if "::" in nodeid:
        parts = nodeid.split("::", 1)
        file_path = parts[0].replace("\\", "/")
        test_name = parts[1]
    else:
        file_path = nodeid.replace("\\", "/")
        test_name = ""
    return file_path, test_name


def parse_pytest_output(output: str) -> TestRunResult:
    """Parse pytest text output into a structured TestRunResult.

    This handles the standard pytest output format with ``-v`` or
    ``--tb=short`` flags.
    """
    result = TestRunResult(raw_output=output)

    # Parse summary line
    for match in _SUMMARY_RE.finditer(output):
        result.passed = int(match.group(1) or 0)
        result.failed = int(match.group(2) or 0)
        result.errors = int(match.group(3) or 0)
        result.skipped = int(match.group(4) or 0)
        result.warnings = int(match.group(5) or 0)
        result.duration_seconds = float(match.group(7) or 0)
        result.total = result.passed + result.failed + result.errors + result.skipped

    # Parse FAILED lines
    for match in _FAILED_LINE_RE.finditer(output):
        nodeid = match.group(1)
        message = match.group(2) or ""
        file_path, test_name = _parse_nodeid(nodeid)
        result.failures.append(TestFailure(
            nodeid=nodeid,
            file_path=file_path,
            test_name=test_name,
            message=message.strip(),
            longrepr="",
        ))

    # Parse ERROR lines
    for match in _ERROR_LINE_RE.finditer(output):
        nodeid = match.group(1)
        message = match.group(2) or ""
        file_path, _ = _parse_nodeid(nodeid)
        result.error_list.append(TestError(
            nodeid=nodeid,
            file_path=file_path,
            message=message.strip(),
        ))

    # Try to extract long representations for failures
    _enrich_failure_details(output, result.failures)

    return result


def _enrich_failure_details(output: str, failures: List[TestFailure]) -> None:
    """Extract detailed traceback sections for each failure."""
    # Build a map of nodeid -> failure for quick lookup
    failure_map = {f.nodeid: f for f in failures}

    # Split output into sections by failure headers
    sections = _FAILURE_HEADER_RE.split(output)
    # sections alternates: [preamble, nodeid1, content1, nodeid2, content2, ...]
    for i in range(1, len(sections) - 1, 2):
        nodeid = sections[i].strip()
        content = sections[i + 1] if i + 1 < len(sections) else ""
        if nodeid in failure_map:
            failure_map[nodeid].longrepr = content.strip()[:2000]


# ---------------------------------------------------------------------------
# TestRunner
# ---------------------------------------------------------------------------


class TestRunner:
    """Wraps pytest for programmatic test execution and result parsing.

    Usage::

        runner = TestRunner("/path/to/anora")
        result = runner.run_all()
        result = runner.run_file("tests/test_skill_care.py")
        result = runner.run_tests(["tests/test_skill_care.py::test_add"])
    """

    __test__ = False  # Prevent pytest collection

    def __init__(
        self,
        project_root: str,
        timeout: int = 600,
        python_executable: Optional[str] = None,
    ):
        self._project_root = str(project_root)
        self._timeout = timeout
        self._python = python_executable or sys.executable

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_all(
        self,
        extra_args: Optional[List[str]] = None,
    ) -> TestRunResult:
        """Run the full test suite.

        Args:
            extra_args: Additional pytest arguments (e.g. ["-x", "--tb=short"]).

        Returns:
            TestRunResult with parsed outcomes.
        """
        args = ["tests/"]
        if extra_args:
            args.extend(extra_args)
        return self._run_pytest(args)

    def run_file(
        self,
        file_path: str,
        extra_args: Optional[List[str]] = None,
    ) -> TestRunResult:
        """Run all tests in a specific file.

        Args:
            file_path: Relative path like "tests/test_skill_care.py".
            extra_args: Additional pytest arguments.

        Returns:
            TestRunResult with parsed outcomes.
        """
        args = [file_path]
        if extra_args:
            args.extend(extra_args)
        return self._run_pytest(args)

    def run_tests(
        self,
        nodeids: List[str],
        extra_args: Optional[List[str]] = None,
    ) -> TestRunResult:
        """Run specific tests by nodeid.

        Args:
            nodeids: List of pytest nodeids, e.g.
                ["tests/test_foo.py::test_bar", "tests/test_baz.py::test_qux"]
            extra_args: Additional pytest arguments.

        Returns:
            TestRunResult with parsed outcomes.
        """
        args = list(nodeids)
        if extra_args:
            args.extend(extra_args)
        return self._run_pytest(args)

    def run_quick(self) -> TestRunResult:
        """Run a quick smoke test — fast tests only (skip slow markers).

        Uses ``-x`` (stop on first failure) and ``--tb=short`` for speed.
        """
        return self._run_pytest([
            "tests/",
            "-x",
            "--tb=short",
            "-q",
            "-m", "not slow",
        ])

    def run_module_tests(self, module_name: str) -> TestRunResult:
        """Run tests for a specific module by convention.

        Looks for ``tests/test_{module_name}.py``.

        Args:
            module_name: Module name like "skill_care" or "coordinator".

        Returns:
            TestRunResult, or empty result if test file not found.
        """
        test_file = f"tests/test_{module_name}.py"
        full_path = os.path.join(self._project_root, test_file)
        if not os.path.exists(full_path):
            _log.warning("Test file not found: %s", test_file)
            return TestRunResult()
        return self.run_file(test_file)

    def count_tests(self) -> int:
        """Count total tests without running them (--collect-only)."""
        result = self._run_pytest(["tests/", "--collect-only", "-q"])
        # Output ends with "N tests collected"
        match = re.search(r"(\d+)\s+test", result.raw_output)
        if match:
            return int(match.group(1))
        return 0

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _run_pytest(self, args: List[str]) -> TestRunResult:
        """Execute pytest as a subprocess and parse the output."""
        cmd = [self._python, "-m", "pytest"] + args
        # Always add --tb=short for parseable output unless already specified
        has_tb = any(a.startswith("--tb") for a in args)
        if not has_tb:
            cmd.append("--tb=short")

        _log.info("Running: %s", " ".join(cmd))
        t0 = time.perf_counter()

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._timeout,
                cwd=self._project_root,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
            elapsed = time.perf_counter() - t0
            output = proc.stdout + "\n" + proc.stderr
            exit_code = proc.returncode

        except subprocess.TimeoutExpired:
            elapsed = time.perf_counter() - t0
            _log.error("Pytest timed out after %ds", self._timeout)
            return TestRunResult(
                exit_code=-1,
                duration_seconds=elapsed,
                raw_output=f"TIMEOUT after {self._timeout}s",
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )
        except Exception as exc:
            elapsed = time.perf_counter() - t0
            _log.error("Failed to run pytest: %s", exc)
            return TestRunResult(
                exit_code=-2,
                duration_seconds=elapsed,
                raw_output=str(exc),
                timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
            )

        result = parse_pytest_output(output)
        result.exit_code = exit_code
        result.duration_seconds = elapsed
        result.timestamp = time.strftime("%Y-%m-%dT%H:%M:%S")

        _log.info(
            "Pytest finished: %d passed, %d failed, %d errors in %.1fs",
            result.passed, result.failed, result.errors, elapsed,
        )
        return result
