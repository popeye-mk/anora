"""Diagnosis Engine — detects failures, weak spots, and coverage gaps.

Combines TestRunner, RAGASMonitor, and SelfAwareness (Phase 1) to
produce a comprehensive diagnosis of Anora's health.  This is the
central component of Phase 2: Self-Diagnosis.

Example::

    engine = DiagnosisEngine("/path/to/anora")
    issues = engine.run_full_check()
    for issue in issues:
        print(f"[{issue.severity}] {issue.category}: {issue.summary}")

    quick = engine.run_quick_check()
    print(f"Critical issues: {len([i for i in quick if i.severity == 'critical'])}")
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.ragas_monitor import (
    RAGASMonitor,
    ScoreRegression,
    WeakSpot,
)
from anora_core.self_evolving.self_awareness import SelfAwareness
from anora_core.self_evolving.test_runner import (
    TestFailure,
    TestRunResult,
    TestRunner,
)

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class Issue:
    """A diagnosed problem in Anora's codebase or performance."""

    issue_id: str  # Unique identifier for this issue
    category: str  # "test_failure", "ragas_regression", "coverage_gap",
    #                "weak_score", "stale_index", "import_error",
    #                "performance_degradation"
    severity: str  # "critical", "warning", "info"
    summary: str  # One-line description
    details: str  # Detailed explanation
    file_path: str = ""  # Affected file (if applicable)
    module_name: str = ""  # Affected module (if applicable)
    suggested_action: str = ""  # What to do about it
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "category": self.category,
            "severity": self.severity,
            "summary": self.summary,
            "details": self.details[:2000],
            "file_path": self.file_path,
            "module_name": self.module_name,
            "suggested_action": self.suggested_action,
            "metadata": self.metadata,
        }


@dataclass
class DiagnosisReport:
    """Complete diagnosis report from a full or quick check."""

    timestamp: str = ""
    check_type: str = ""  # "full" or "quick"
    duration_seconds: float = 0.0
    issues: List[Issue] = field(default_factory=list)
    test_result: Optional[TestRunResult] = None
    ragas_report: Optional[Dict[str, Any]] = None

    @property
    def critical_count(self) -> int:
        return len([i for i in self.issues if i.severity == "critical"])

    @property
    def warning_count(self) -> int:
        return len([i for i in self.issues if i.severity == "warning"])

    @property
    def info_count(self) -> int:
        return len([i for i in self.issues if i.severity == "info"])

    @property
    def healthy(self) -> bool:
        """True if no critical or warning issues found."""
        return self.critical_count == 0 and self.warning_count == 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "check_type": self.check_type,
            "duration_seconds": round(self.duration_seconds, 2),
            "total_issues": len(self.issues),
            "critical": self.critical_count,
            "warnings": self.warning_count,
            "info": self.info_count,
            "healthy": self.healthy,
            "issues": [i.to_dict() for i in self.issues],
            "test_summary": self.test_result.to_dict() if self.test_result else None,
            "ragas_report": self.ragas_report,
        }

    def summary_text(self) -> str:
        """Human-readable summary of the diagnosis."""
        lines = [
            f"Diagnosis Report ({self.check_type}) — {self.timestamp}",
            f"Duration: {self.duration_seconds:.1f}s",
            f"Issues: {len(self.issues)} total "
            f"({self.critical_count} critical, {self.warning_count} warning, {self.info_count} info)",
        ]
        if self.healthy:
            lines.append("Status: ✅ HEALTHY")
        else:
            lines.append("Status: ⚠️ ISSUES FOUND")

        if self.test_result:
            lines.append(
                f"Tests: {self.test_result.passed} passed, "
                f"{self.test_result.failed} failed, "
                f"{self.test_result.errors} errors"
            )

        if self.issues:
            lines.append("")
            lines.append("Issues:")
            for issue in self.issues:
                icon = "🔴" if issue.severity == "critical" else "🟡" if issue.severity == "warning" else "🔵"
                lines.append(f"  {icon} [{issue.category}] {issue.summary}")

        return "\n".join(lines)


# ---------------------------------------------------------------------------
# DiagnosisEngine
# ---------------------------------------------------------------------------


class DiagnosisEngine:
    """Runs diagnostic checks and produces structured issue reports.

    Combines:
    - TestRunner: pytest execution and failure detection
    - RAGASMonitor: eval score tracking and regression detection
    - SelfAwareness: codebase index, coverage gaps, architecture

    Usage::

        engine = DiagnosisEngine("/path/to/anora")

        # Full check: runs pytest + RAGAS analysis + coverage gaps
        report = engine.run_full_check()

        # Quick check: critical issues only (no pytest execution)
        report = engine.run_quick_check()

        # Targeted checks
        issues = engine.check_test_failures()
        issues = engine.check_ragas_scores()
        issues = engine.check_coverage_gaps()
        issues = engine.check_stale_index()
    """

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        eval_dir: str = "data/eval",
        run_tests: bool = True,
    ):
        self._project_root = str(project_root)
        self._data_dir = data_dir
        self._eval_dir = eval_dir
        self._run_tests = run_tests

        self._test_runner = TestRunner(project_root)
        self._ragas_monitor = RAGASMonitor(project_root, eval_dir=eval_dir)
        self._self_awareness = SelfAwareness(
            project_root=project_root,
            data_dir=data_dir,
        )

        self._issue_counter = 0

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def run_full_check(self) -> DiagnosisReport:
        """Run a comprehensive diagnosis.

        Includes:
        1. Pytest execution (if enabled) — detect test failures
        2. RAGAS score analysis — detect regressions and weak spots
        3. Coverage gap analysis — find untested modules
        4. Index freshness check — detect stale codebase index
        5. Import health check — detect broken imports

        Returns a DiagnosisReport with all found issues.
        """
        t0 = time.perf_counter()
        report = DiagnosisReport(
            check_type="full",
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )

        _log.info("Starting full diagnosis check...")

        # 1. Test failures
        if self._run_tests:
            _log.info("Step 1/5: Running pytest...")
            test_result = self._test_runner.run_all()
            report.test_result = test_result
            report.issues.extend(self._issues_from_test_result(test_result))
        else:
            _log.info("Step 1/5: Skipping pytest (disabled)")

        # 2. RAGAS scores
        _log.info("Step 2/5: Analyzing RAGAS scores...")
        ragas_report = self._ragas_monitor.get_report()
        report.ragas_report = ragas_report
        report.issues.extend(self._issues_from_ragas(ragas_report))

        # 3. Coverage gaps
        _log.info("Step 3/5: Checking test coverage gaps...")
        report.issues.extend(self.check_coverage_gaps())

        # 4. Index freshness
        _log.info("Step 4/5: Checking index freshness...")
        report.issues.extend(self.check_stale_index())

        # 5. Import health (via codebase scan)
        _log.info("Step 5/5: Checking import health...")
        report.issues.extend(self.check_import_health())

        elapsed = time.perf_counter() - t0
        report.duration_seconds = elapsed

        # Sort issues: critical first, then warning, then info
        severity_order = {"critical": 0, "warning": 1, "info": 2}
        report.issues.sort(key=lambda i: severity_order.get(i.severity, 3))

        _log.info(
            "Full diagnosis complete: %d issues (%d critical, %d warning) in %.1fs",
            len(report.issues), report.critical_count, report.warning_count, elapsed,
        )
        return report

    def run_quick_check(self) -> DiagnosisReport:
        """Run a quick diagnosis — critical issues only, no pytest.

        Checks:
        1. RAGAS regressions (critical only)
        2. Index freshness
        3. Zero-score eval cases

        Returns a DiagnosisReport with critical issues only.
        """
        t0 = time.perf_counter()
        report = DiagnosisReport(
            check_type="quick",
            timestamp=time.strftime("%Y-%m-%dT%H:%M:%S"),
        )

        _log.info("Starting quick diagnosis check...")

        # 1. RAGAS critical regressions
        regressions = self._ragas_monitor.detect_regressions()
        for reg in regressions:
            if reg.severity == "critical":
                report.issues.append(self._issue_from_regression(reg))

        # 2. Zero-score cases
        zero_cases = self._ragas_monitor.find_zero_score_cases()
        if len(zero_cases) > 10:
            report.issues.append(Issue(
                issue_id=self._next_id(),
                category="weak_score",
                severity="critical",
                summary=f"{len(zero_cases)} eval cases have zero faithfulness",
                details=(
                    f"Found {len(zero_cases)} eval cases with faithfulness=0.0. "
                    f"First 5: {', '.join(s.test_id for s in zero_cases[:5])}"
                ),
                suggested_action="Review zero-score cases and fix skill responses",
            ))

        # 3. Index freshness
        report.issues.extend(self.check_stale_index())

        elapsed = time.perf_counter() - t0
        report.duration_seconds = elapsed

        _log.info(
            "Quick diagnosis complete: %d issues in %.1fs",
            len(report.issues), elapsed,
        )
        return report

    # ------------------------------------------------------------------
    # Individual checks
    # ------------------------------------------------------------------

    def check_test_failures(
        self,
        test_result: Optional[TestRunResult] = None,
    ) -> List[Issue]:
        """Check for test failures and convert to issues.

        Args:
            test_result: Pre-computed test result. If None, runs pytest.

        Returns:
            List of Issue objects for each failure.
        """
        if test_result is None:
            test_result = self._test_runner.run_all()
        return self._issues_from_test_result(test_result)

    def check_ragas_scores(self) -> List[Issue]:
        """Check RAGAS scores for regressions and weak spots.

        Returns:
            List of Issue objects for regressions and weak areas.
        """
        ragas_report = self._ragas_monitor.get_report()
        return self._issues_from_ragas(ragas_report)

    def check_coverage_gaps(self) -> List[Issue]:
        """Find modules without test coverage.

        Uses the Phase 1 SelfAwareness codebase index to find
        source modules that have no corresponding test files.

        Returns:
            List of Issue objects for untested modules.
        """
        issues: List[Issue] = []

        try:
            self._self_awareness.ensure_index()
            untested = self._self_awareness.get_untested_modules()
        except Exception as exc:
            _log.warning("Could not check coverage gaps: %s", exc)
            return issues

        if not untested:
            return issues

        # Group by directory for cleaner reporting
        by_dir: Dict[str, List[str]] = {}
        for mod in untested:
            dir_name = os.path.dirname(mod) or "root"
            by_dir.setdefault(dir_name, []).append(mod)

        # Report as a single info issue with details
        if len(untested) > 0:
            detail_lines = []
            for dir_name, modules in sorted(by_dir.items()):
                detail_lines.append(f"  {dir_name}/:")
                for mod in modules[:10]:
                    detail_lines.append(f"    - {mod}")
                if len(modules) > 10:
                    detail_lines.append(f"    ... and {len(modules) - 10} more")

            severity = "warning" if len(untested) > 20 else "info"
            issues.append(Issue(
                issue_id=self._next_id(),
                category="coverage_gap",
                severity=severity,
                summary=f"{len(untested)} modules have no test coverage",
                details="\n".join(detail_lines),
                suggested_action="Add test files for untested modules, prioritizing core/ and skills/",
                metadata={"untested_count": len(untested), "untested_modules": untested[:50]},
            ))

        return issues

    def check_stale_index(self) -> List[Issue]:
        """Check if the codebase index is stale.

        Returns:
            List with one Issue if index is stale, empty otherwise.
        """
        issues: List[Issue] = []

        try:
            is_fresh = self._self_awareness._indexer.is_fresh()
        except Exception:
            is_fresh = False

        if not is_fresh:
            issues.append(Issue(
                issue_id=self._next_id(),
                category="stale_index",
                severity="info",
                summary="Codebase index is stale or missing",
                details=(
                    "The FAISS codebase index does not match the current "
                    "codebase state. Self-awareness queries may return "
                    "outdated results."
                ),
                suggested_action="Run SelfAwareness.ensure_index() to rebuild",
            ))

        return issues

    def check_import_health(self) -> List[Issue]:
        """Check for broken imports by scanning the codebase index.

        Looks for modules that import from paths that don't exist
        in the indexed codebase.

        Returns:
            List of Issue objects for import problems.
        """
        issues: List[Issue] = []

        try:
            self._self_awareness.ensure_index()
            chunks = self._self_awareness._indexer._chunks or []
        except Exception:
            return issues

        # Collect all known module paths
        known_modules = set()
        for chunk in chunks:
            fp = chunk.file_path
            # Convert file path to module path: anora_core/agents/foo.py -> anora_core.agents.foo
            mod_path = fp.replace("/", ".").replace("\\", ".").replace(".py", "")
            known_modules.add(mod_path)
            # Also add parent packages
            parts = mod_path.split(".")
            for i in range(1, len(parts)):
                known_modules.add(".".join(parts[:i]))

        # Check import chunks for references to unknown modules
        broken_imports: List[Dict[str, str]] = []
        for chunk in chunks:
            if chunk.chunk_type != "imports":
                continue
            # Extract import targets
            import_lines = chunk.content.split("\n")
            for line in import_lines:
                line = line.strip()
                if line.startswith("from ") and " import " in line:
                    # from anora_core.foo import bar
                    parts = line.split()
                    if len(parts) >= 2:
                        module = parts[1]
                        # Only check internal imports (anora_core, skills, etc.)
                        if module.startswith(("anora_core.", "anora_services.", "skills.")):
                            base_module = module.split(".import")[0] if ".import" in module else module
                            if base_module not in known_modules:
                                broken_imports.append({
                                    "file": chunk.file_path,
                                    "import": module,
                                })

        if broken_imports:
            details = "\n".join(
                f"  {bi['file']}: imports {bi['import']}"
                for bi in broken_imports[:20]
            )
            issues.append(Issue(
                issue_id=self._next_id(),
                category="import_error",
                severity="warning",
                summary=f"{len(broken_imports)} potentially broken imports detected",
                details=details,
                suggested_action="Verify these imports exist and fix any broken references",
                metadata={"broken_imports": broken_imports[:50]},
            ))

        return issues

    # ------------------------------------------------------------------
    # Issue conversion helpers
    # ------------------------------------------------------------------

    def _issues_from_test_result(self, result: TestRunResult) -> List[Issue]:
        """Convert test failures/errors into Issue objects."""
        issues: List[Issue] = []

        # Each test failure becomes an issue
        for failure in result.failures:
            issues.append(Issue(
                issue_id=self._next_id(),
                category="test_failure",
                severity="critical",
                summary=f"Test failed: {failure.nodeid}",
                details=failure.longrepr or failure.message,
                file_path=failure.file_path,
                module_name=failure.module_name,
                suggested_action=f"Fix the failing test in {failure.file_path}",
                metadata={
                    "test_name": failure.test_name,
                    "message": failure.message,
                },
            ))

        # Each test error becomes an issue
        for error in result.error_list:
            issues.append(Issue(
                issue_id=self._next_id(),
                category="test_failure",
                severity="critical",
                summary=f"Test error: {error.nodeid}",
                details=error.message,
                file_path=error.file_path,
                suggested_action=f"Fix collection/import error in {error.file_path}",
            ))

        # Overall test health summary
        if result.failed > 0 or result.errors > 0:
            issues.append(Issue(
                issue_id=self._next_id(),
                category="test_failure",
                severity="critical",
                summary=(
                    f"Test suite: {result.failed} failures, {result.errors} errors "
                    f"out of {result.total} tests"
                ),
                details=(
                    f"Passed: {result.passed}, Failed: {result.failed}, "
                    f"Errors: {result.errors}, Skipped: {result.skipped}\n"
                    f"Failed modules: {', '.join(result.failed_modules)}"
                ),
                suggested_action="Fix all failing tests before proceeding",
                metadata={
                    "passed": result.passed,
                    "failed": result.failed,
                    "errors": result.errors,
                    "failed_modules": result.failed_modules,
                },
            ))

        return issues

    def _issues_from_ragas(self, ragas_report: Dict[str, Any]) -> List[Issue]:
        """Convert RAGAS report into Issue objects."""
        issues: List[Issue] = []

        if not ragas_report.get("has_data"):
            issues.append(Issue(
                issue_id=self._next_id(),
                category="weak_score",
                severity="info",
                summary="No RAGAS evaluation data available",
                details="Run the eval batch to generate RAGAS scores for monitoring.",
                suggested_action="Run: python scripts/run_eval_batch.py",
            ))
            return issues

        # Regressions
        for reg_dict in ragas_report.get("regressions", []):
            issues.append(Issue(
                issue_id=self._next_id(),
                category="ragas_regression",
                severity=reg_dict.get("severity", "warning"),
                summary=f"RAGAS regression: {reg_dict['metric']} dropped {abs(reg_dict['delta_pct']):.1f}%",
                details=reg_dict.get("context", ""),
                suggested_action="Investigate what changed between eval runs",
                metadata=reg_dict,
            ))

        # Weak spots
        for ws_dict in ragas_report.get("weak_spots", []):
            issues.append(Issue(
                issue_id=self._next_id(),
                category="weak_score",
                severity=ws_dict.get("severity", "warning"),
                summary=(
                    f"Weak {ws_dict['metric']} for {ws_dict['category']}={ws_dict['name']}: "
                    f"{ws_dict['value']:.3f} (threshold: {ws_dict['threshold']})"
                ),
                details=(
                    f"The {ws_dict['metric']} score for {ws_dict['category']} "
                    f"'{ws_dict['name']}' is {ws_dict['value']:.4f}, below the "
                    f"threshold of {ws_dict['threshold']}. "
                    f"Based on {ws_dict['case_count']} eval cases."
                ),
                module_name=ws_dict.get("name", ""),
                suggested_action=f"Improve {ws_dict['metric']} for {ws_dict['name']}",
                metadata=ws_dict,
            ))

        # Zero-score cases
        zero_count = ragas_report.get("zero_score_cases", 0)
        if zero_count > 0:
            test_ids = ragas_report.get("zero_score_test_ids", [])
            issues.append(Issue(
                issue_id=self._next_id(),
                category="weak_score",
                severity="warning" if zero_count < 10 else "critical",
                summary=f"{zero_count} eval cases have zero faithfulness",
                details=(
                    f"These eval cases returned completely wrong answers:\n"
                    + "\n".join(f"  - {tid}" for tid in test_ids[:15])
                ),
                suggested_action="Review skill responses for these eval cases",
                metadata={"zero_count": zero_count, "test_ids": test_ids},
            ))

        return issues

    def _issue_from_regression(self, reg: ScoreRegression) -> Issue:
        """Convert a single ScoreRegression into an Issue."""
        return Issue(
            issue_id=self._next_id(),
            category="ragas_regression",
            severity=reg.severity,
            summary=f"RAGAS regression: {reg.metric} dropped {abs(reg.delta_pct):.1f}%",
            details=reg.context,
            suggested_action="Investigate what changed between eval runs",
            metadata=reg.to_dict(),
        )

    def _next_id(self) -> str:
        """Generate a sequential issue ID."""
        self._issue_counter += 1
        return f"DIAG-{self._issue_counter:04d}"
