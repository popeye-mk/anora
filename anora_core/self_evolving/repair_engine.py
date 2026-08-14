"""Repair Engine -- generates and applies fixes for diagnosed issues.

Orchestrates the full self-repair loop:
1. Receive an Issue from DiagnosisEngine
2. Read the affected file + error context
3. Search for similar past fixes (FixMemory)
4. Generate a fix (CodeGenerator)
5. Validate the fix (SafetyGuard)
6. Apply the fix (with backup)
7. Run targeted tests to verify
8. Record the outcome (FixMemory)
9. Rollback if tests regress

Example::

    engine = RepairEngine("/path/to/anora")
    report = engine.repair_issue(issue)
    print(f"Success: {report.success}, Model: {report.model_used}")

    # Or repair all issues from a diagnosis
    results = engine.repair_all(diagnosis_report.issues)
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.code_generator import (
    CodeGenerator,
    Complexity,
    GenerationResult,
    ModelConfig,
    classify_complexity,
)
from anora_core.self_evolving.diagnosis import DiagnosisReport, Issue
from anora_core.self_evolving.fix_memory import FixMemory, FixOutcome, FixRecord
from anora_core.self_evolving.safety_guard import (
    BackupInfo,
    SafetyGuard,
    SafetyVerdict,
    generate_unified_diff,
)
from anora_core.self_evolving.self_awareness import SelfAwareness
from anora_core.self_evolving.test_runner import TestRunResult, TestRunner

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class RepairAttempt:
    """A single attempt to fix an issue."""

    attempt_number: int = 0
    model_used: str = ""
    model_tier: str = ""
    generation_result: Optional[GenerationResult] = None
    safety_verdict: Optional[SafetyVerdict] = None
    test_result: Optional[TestRunResult] = None
    applied: bool = False
    rolled_back: bool = False
    error: str = ""
    duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "attempt_number": self.attempt_number,
            "model_used": self.model_used,
            "model_tier": self.model_tier,
            "generation_success": (
                self.generation_result.success
                if self.generation_result else False
            ),
            "safety_safe": (
                self.safety_verdict.safe
                if self.safety_verdict else False
            ),
            "applied": self.applied,
            "rolled_back": self.rolled_back,
            "error": self.error,
            "duration_seconds": round(self.duration_seconds, 2),
        }


@dataclass
class RepairReport:
    """Complete report of a repair operation for one issue."""

    issue_id: str = ""
    issue_category: str = ""
    issue_summary: str = ""
    file_path: str = ""
    success: bool = False
    model_used: str = ""
    fix_id: str = ""                # ID in FixMemory
    attempts: List[RepairAttempt] = field(default_factory=list)
    total_duration_seconds: float = 0.0
    diff_summary: str = ""
    explanation: str = ""
    tests_before: int = 0
    tests_after: int = 0
    tests_broken: int = 0
    skipped: bool = False           # True if issue was skipped
    skip_reason: str = ""           # Why it was skipped
    needs_human: bool = False       # True if human approval needed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "issue_id": self.issue_id,
            "issue_category": self.issue_category,
            "issue_summary": self.issue_summary,
            "file_path": self.file_path,
            "success": self.success,
            "model_used": self.model_used,
            "fix_id": self.fix_id,
            "attempts": [a.to_dict() for a in self.attempts],
            "total_duration_seconds": round(self.total_duration_seconds, 2),
            "diff_summary": self.diff_summary[:500],
            "explanation": self.explanation[:500],
            "tests_before": self.tests_before,
            "tests_after": self.tests_after,
            "tests_broken": self.tests_broken,
            "skipped": self.skipped,
            "skip_reason": self.skip_reason,
            "needs_human": self.needs_human,
        }


@dataclass
class BatchRepairReport:
    """Report for a batch repair operation (multiple issues)."""

    total_issues: int = 0
    repaired: int = 0
    failed: int = 0
    skipped: int = 0
    needs_human: int = 0
    reports: List[RepairReport] = field(default_factory=list)
    total_duration_seconds: float = 0.0

    @property
    def success_rate(self) -> float:
        attempted = self.repaired + self.failed
        if attempted == 0:
            return 0.0
        return self.repaired / attempted

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_issues": self.total_issues,
            "repaired": self.repaired,
            "failed": self.failed,
            "skipped": self.skipped,
            "needs_human": self.needs_human,
            "success_rate": round(self.success_rate, 3),
            "total_duration_seconds": round(self.total_duration_seconds, 2),
            "reports": [r.to_dict() for r in self.reports],
        }

    def summary_text(self) -> str:
        lines = [
            f"Batch Repair Report -- {self.total_issues} issues",
            f"  Repaired: {self.repaired}",
            f"  Failed: {self.failed}",
            f"  Skipped: {self.skipped}",
            f"  Needs human: {self.needs_human}",
            f"  Success rate: {self.success_rate:.0%}",
            f"  Duration: {self.total_duration_seconds:.1f}s",
        ]
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Repairable issue categories
# ---------------------------------------------------------------------------

# Categories that the repair engine can attempt to fix
_REPAIRABLE_CATEGORIES = frozenset({
    "test_failure",
    "import_error",
    "stale_index",
})

# Categories that need human approval
_HUMAN_APPROVAL_CATEGORIES = frozenset({
    "ragas_regression",
    "coverage_gap",
})

# Categories that are informational only
_INFO_ONLY_CATEGORIES = frozenset({
    "weak_score",
    "performance_degradation",
})


# ---------------------------------------------------------------------------
# RepairEngine
# ---------------------------------------------------------------------------


class RepairEngine:
    """Generates and applies fixes for diagnosed issues.

    Orchestrates the full self-repair loop:
    1. Classify the issue and determine if it's repairable
    2. Read the affected file and gather context
    3. Search for similar past fixes
    4. Generate a fix using the appropriate model
    5. Validate the fix with SafetyGuard
    6. Apply the fix (with backup)
    7. Run targeted tests to verify
    8. Record the outcome in FixMemory
    9. Rollback if tests regress

    Usage::

        engine = RepairEngine("/path/to/anora")

        # Repair a single issue
        report = engine.repair_issue(issue)

        # Repair all issues from a diagnosis
        batch = engine.repair_all(diagnosis_report.issues)
        print(batch.summary_text())
    """

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        max_attempts: int = 3,
        run_tests: bool = True,
        auto_rollback: bool = True,
        code_generator: Optional[CodeGenerator] = None,
        safety_guard: Optional[SafetyGuard] = None,
        test_runner: Optional[TestRunner] = None,
        fix_memory: Optional[FixMemory] = None,
        self_awareness: Optional[SelfAwareness] = None,
    ):
        self._project_root = str(project_root)
        self._data_dir = data_dir
        self._max_attempts = max_attempts
        self._run_tests = run_tests
        self._auto_rollback = auto_rollback

        # Initialize components (allow injection for testing)
        self._generator = code_generator or CodeGenerator()
        self._guard = safety_guard or SafetyGuard(project_root)
        self._test_runner = test_runner or TestRunner(project_root)
        self._fix_memory = fix_memory or FixMemory(
            os.path.join(data_dir, "fix_history.json"),
        )
        self._self_awareness = self_awareness or SelfAwareness(
            project_root=project_root,
            data_dir=data_dir,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def repair_issue(self, issue: Issue) -> RepairReport:
        """Attempt to repair a single diagnosed issue.

        Args:
            issue: The Issue to repair (from DiagnosisEngine).

        Returns:
            RepairReport with the outcome.
        """
        t0 = time.perf_counter()
        report = RepairReport(
            issue_id=issue.issue_id,
            issue_category=issue.category,
            issue_summary=issue.summary,
            file_path=issue.file_path,
        )

        # Step 1: Check if issue is repairable
        if not self._is_repairable(issue):
            report.skipped = True
            if issue.category in _HUMAN_APPROVAL_CATEGORIES:
                report.skip_reason = "Requires human approval"
                report.needs_human = True
            elif issue.category in _INFO_ONLY_CATEGORIES:
                report.skip_reason = "Informational only -- no fix needed"
            else:
                report.skip_reason = f"Category '{issue.category}' not auto-repairable"
            report.total_duration_seconds = time.perf_counter() - t0
            return report

        # Step 2: Handle special cases
        if issue.category == "stale_index":
            return self._repair_stale_index(issue, report, t0)

        # Step 3: Determine the affected file
        file_path = issue.file_path
        if not file_path:
            file_path = self._infer_file_path(issue)
            report.file_path = file_path

        if not file_path:
            report.skipped = True
            report.skip_reason = "Could not determine affected file"
            report.total_duration_seconds = time.perf_counter() - t0
            return report

        # Step 4: Check if file is protected (before reading)
        if self._guard.is_protected(file_path):
            report.needs_human = True
            report.skipped = True
            report.skip_reason = f"File {file_path} requires human approval"
            report.total_duration_seconds = time.perf_counter() - t0
            return report

        # Step 5: Read the affected file
        original_content = self._read_file(file_path)
        if original_content is None:
            report.skipped = True
            report.skip_reason = f"Could not read file: {file_path}"
            report.total_duration_seconds = time.perf_counter() - t0
            return report

        # Step 6: Search for similar past fixes
        similar_fixes = self._find_similar_fixes(issue)

        # Step 7: Get baseline test count
        baseline_tests = 0
        if self._run_tests:
            baseline_result = self._run_targeted_tests(file_path)
            baseline_tests = baseline_result.passed if baseline_result else 0
            report.tests_before = baseline_tests

        # Step 8: Attempt repair (up to max_attempts)
        error_context = self._build_error_context(issue)

        for attempt_num in range(1, self._max_attempts + 1):
            attempt = self._try_repair(
                attempt_num=attempt_num,
                file_path=file_path,
                original_content=original_content,
                issue=issue,
                error_context=error_context,
                similar_fixes=similar_fixes,
                baseline_tests=baseline_tests,
            )
            report.attempts.append(attempt)

            if attempt.applied and not attempt.rolled_back:
                # Fix was applied and tests passed
                report.success = True
                report.model_used = attempt.model_used
                report.explanation = (
                    attempt.generation_result.explanation
                    if attempt.generation_result else ""
                )
                if attempt.test_result:
                    report.tests_after = attempt.test_result.passed
                    report.tests_broken = max(
                        0, baseline_tests - attempt.test_result.passed,
                    )

                # Generate diff summary
                if attempt.generation_result and attempt.generation_result.code:
                    report.diff_summary = self._make_diff_summary(
                        original_content,
                        attempt.generation_result.code,
                        file_path,
                    )
                break

            # Update error context with failure info for next attempt
            if attempt.error:
                error_context += f"\n\nPrevious attempt {attempt_num} failed: {attempt.error}"

        # Step 9: Record in FixMemory
        fix_record = FixRecord(
            category=self._map_category(issue.category),
            description=issue.summary,
            file_path=file_path,
            diff_summary=report.diff_summary[:500],
            model_used=report.model_used,
            triggered_by="auto_diagnosis",
        )
        fix_id = self._fix_memory.record_fix(fix_record)
        report.fix_id = fix_id

        # Record outcome
        outcome = FixOutcome(
            success=report.success,
            tests_before=report.tests_before,
            tests_after=report.tests_after,
            tests_broken=report.tests_broken,
            validation_method="pytest" if self._run_tests else "syntax_only",
            notes=report.explanation[:200],
        )
        self._fix_memory.update_outcome(fix_id, outcome)

        report.total_duration_seconds = time.perf_counter() - t0
        _log.info(
            "Repair %s for %s: %s (%.1fs, %d attempts)",
            "succeeded" if report.success else "failed",
            issue.issue_id,
            report.model_used or "no model",
            report.total_duration_seconds,
            len(report.attempts),
        )
        return report

    def repair_all(
        self,
        issues: List[Issue],
        max_repairs: int = 10,
    ) -> BatchRepairReport:
        """Attempt to repair multiple issues.

        Issues are processed in priority order (critical first).
        Stops after max_repairs successful fixes to avoid cascading changes.

        Args:
            issues: List of Issues to repair.
            max_repairs: Maximum number of repairs to attempt.

        Returns:
            BatchRepairReport with all outcomes.
        """
        t0 = time.perf_counter()
        batch = BatchRepairReport(total_issues=len(issues))

        # Sort: critical first, then warning, then info
        severity_order = {"critical": 0, "warning": 1, "info": 2}
        sorted_issues = sorted(
            issues,
            key=lambda i: severity_order.get(i.severity, 3),
        )

        repairs_done = 0
        for issue in sorted_issues:
            if repairs_done >= max_repairs:
                _log.info(
                    "Reached max repairs (%d), stopping batch", max_repairs,
                )
                break

            report = self.repair_issue(issue)
            batch.reports.append(report)

            if report.skipped:
                batch.skipped += 1
                if report.needs_human:
                    batch.needs_human += 1
            elif report.success:
                batch.repaired += 1
                repairs_done += 1
            else:
                batch.failed += 1

        batch.total_duration_seconds = time.perf_counter() - t0
        _log.info(
            "Batch repair complete: %d repaired, %d failed, %d skipped (%.1fs)",
            batch.repaired, batch.failed, batch.skipped,
            batch.total_duration_seconds,
        )
        return batch

    def can_repair(self, issue: Issue) -> bool:
        """Check if an issue can be automatically repaired.

        Args:
            issue: The Issue to check.

        Returns:
            True if the issue is auto-repairable.
        """
        return self._is_repairable(issue)

    # ------------------------------------------------------------------
    # Internal: single repair attempt
    # ------------------------------------------------------------------

    def _try_repair(
        self,
        attempt_num: int,
        file_path: str,
        original_content: str,
        issue: Issue,
        error_context: str,
        similar_fixes: List[Dict[str, str]],
        baseline_tests: int,
    ) -> RepairAttempt:
        """Execute a single repair attempt."""
        t0 = time.perf_counter()
        attempt = RepairAttempt(attempt_number=attempt_num)

        # Step A: Generate fix
        complexity = classify_complexity(
            issue.summary, error_context,
        )
        gen_result = self._generator.generate_fix(
            issue_description=issue.summary,
            file_content=original_content,
            file_path=file_path,
            error_context=error_context,
            similar_fixes=similar_fixes,
            complexity=complexity,
        )
        attempt.generation_result = gen_result
        attempt.model_used = gen_result.model_used
        attempt.model_tier = gen_result.model_tier

        if not gen_result.success or not gen_result.code:
            attempt.error = gen_result.error or "No code generated"
            attempt.duration_seconds = time.perf_counter() - t0
            return attempt

        # Step B: Validate fix
        verdict = self._guard.validate_fix(
            file_path=file_path,
            original_content=original_content,
            fixed_content=gen_result.code,
        )
        attempt.safety_verdict = verdict

        if not verdict.safe:
            attempt.error = f"Safety check failed: {verdict.reason}"
            attempt.duration_seconds = time.perf_counter() - t0
            return attempt

        # Step C: Apply fix (with backup)
        applied = self._guard.apply_fix(file_path, gen_result.code)
        if not applied:
            attempt.error = "Failed to write fixed file"
            attempt.duration_seconds = time.perf_counter() - t0
            return attempt
        attempt.applied = True

        # Step D: Run tests
        if self._run_tests:
            test_result = self._run_targeted_tests(file_path)
            attempt.test_result = test_result

            if test_result and test_result.failed > 0:
                # Tests failed -- rollback
                if self._auto_rollback:
                    self._guard.rollback(file_path)
                    attempt.rolled_back = True
                    attempt.error = (
                        f"Tests failed after fix: {test_result.failed} failures. "
                        f"Rolled back."
                    )
                else:
                    attempt.error = (
                        f"Tests failed after fix: {test_result.failed} failures"
                    )
            elif test_result and test_result.passed < baseline_tests:
                # Fewer tests passing -- rollback
                if self._auto_rollback:
                    self._guard.rollback(file_path)
                    attempt.rolled_back = True
                    attempt.error = (
                        f"Test regression: {test_result.passed} passing "
                        f"(was {baseline_tests}). Rolled back."
                    )
                else:
                    attempt.error = (
                        f"Test regression: {test_result.passed} passing "
                        f"(was {baseline_tests})"
                    )

        attempt.duration_seconds = time.perf_counter() - t0
        return attempt

    # ------------------------------------------------------------------
    # Internal: special repairs
    # ------------------------------------------------------------------

    def _repair_stale_index(
        self,
        issue: Issue,
        report: RepairReport,
        t0: float,
    ) -> RepairReport:
        """Handle stale index issues by rebuilding."""
        try:
            self._self_awareness.ensure_index()
            report.success = True
            report.explanation = "Rebuilt codebase index"
            report.model_used = "internal"
        except Exception as exc:
            report.success = False
            report.explanation = f"Failed to rebuild index: {exc}"

        report.total_duration_seconds = time.perf_counter() - t0
        return report

    # ------------------------------------------------------------------
    # Internal: helpers
    # ------------------------------------------------------------------

    def _is_repairable(self, issue: Issue) -> bool:
        """Check if an issue category is auto-repairable."""
        return issue.category in _REPAIRABLE_CATEGORIES

    def _read_file(self, file_path: str) -> Optional[str]:
        """Read a file from the project."""
        full_path = os.path.join(self._project_root, file_path)
        try:
            with open(full_path, "r", encoding="utf-8", errors="replace") as f:
                return f.read()
        except Exception:
            return None

    def _infer_file_path(self, issue: Issue) -> str:
        """Try to infer the affected file path from issue metadata."""
        # Check metadata
        meta = issue.metadata or {}
        if meta.get("file_path"):
            return meta["file_path"]

        # Check if the summary mentions a file
        summary = issue.summary
        if "::" in summary:
            # Looks like a pytest nodeid: tests/test_foo.py::test_bar
            parts = summary.split("::")
            candidate = parts[0].strip()
            if candidate.endswith(".py"):
                # Strip "Test failed: " prefix if present
                for prefix in ("Test failed: ", "Test error: "):
                    if candidate.startswith(prefix):
                        candidate = candidate[len(prefix):]
                return candidate

        # Check module_name
        if issue.module_name:
            # Try common patterns (skills first, then core, then tests)
            candidates = [
                f"skills/{issue.module_name}.py",
                f"anora_core/{issue.module_name}.py",
                f"tests/test_{issue.module_name}.py",
            ]
            for candidate in candidates:
                full = os.path.join(self._project_root, candidate)
                if os.path.exists(full):
                    return candidate

        return ""

    def _find_similar_fixes(self, issue: Issue) -> List[Dict[str, str]]:
        """Search FixMemory for similar past fixes."""
        try:
            records = self._fix_memory.search_similar_fixes(
                issue.summary, top_k=3,
            )
            return [
                {
                    "description": r.description,
                    "diff_summary": r.diff_summary,
                    "outcome": r.succeeded,
                    "model_used": r.model_used,
                }
                for r in records
            ]
        except Exception:
            return []

    def _build_error_context(self, issue: Issue) -> str:
        """Build error context string from issue details."""
        parts = [issue.details]

        meta = issue.metadata or {}
        if meta.get("message"):
            parts.append(f"Error message: {meta['message']}")
        if meta.get("longrepr"):
            parts.append(f"Traceback:\n{meta['longrepr']}")

        return "\n\n".join(p for p in parts if p)

    def _run_targeted_tests(self, file_path: str) -> Optional[TestRunResult]:
        """Run tests related to the modified file."""
        if not self._run_tests:
            return None

        # If it's a test file, run it directly
        if "tests/" in file_path or file_path.startswith("tests"):
            return self._test_runner.run_file(file_path)

        # Otherwise, find related test files
        try:
            test_files = self._self_awareness.what_tests_cover(file_path)
            if test_files:
                return self._test_runner.run_tests(test_files)
        except Exception:
            pass

        # Fallback: run the module's conventional test file
        from pathlib import Path
        stem = Path(file_path).stem
        test_file = f"tests/test_{stem}.py"
        full_test = os.path.join(self._project_root, test_file)
        if os.path.exists(full_test):
            return self._test_runner.run_file(test_file)

        return None

    def _make_diff_summary(
        self,
        original: str,
        fixed: str,
        file_path: str,
    ) -> str:
        """Generate a brief diff summary."""
        diff = generate_unified_diff(original, fixed, file_path)
        if len(diff) > 500:
            return diff[:497] + "..."
        return diff

    @staticmethod
    def _map_category(issue_category: str) -> str:
        """Map issue category to fix record category."""
        mapping = {
            "test_failure": "test_fix",
            "import_error": "test_fix",
            "stale_index": "config_fix",
            "ragas_regression": "skill_fix",
            "weak_score": "skill_fix",
            "coverage_gap": "new_skill",
        }
        return mapping.get(issue_category, "config_fix")
