"""Pre-stage gate check script.

Combines three checks in one command:
  1. Alias dedup audit  — fail on duplicates
  2. Skill coverage audit — fail on orphans
  3. Full test suite     — fail on any failure

Exit code 0 = all clear.
Exit code 1 = issues found.
"""

from __future__ import annotations

import os
import subprocess
import sys
from typing import NamedTuple

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class CheckResult(NamedTuple):
    name: str
    passed: bool
    detail: str


def run_alias_audit(skills_dir: str | None = None) -> CheckResult:
    """Run alias dedup audit (E5.6). Returns CheckResult."""
    # Import inline to avoid circular issues at module level.
    sys.path.insert(0, _ROOT) if _ROOT not in sys.path else None
    from scripts.audit_skill_aliases import audit_skill_aliases, format_report

    if skills_dir is None:
        skills_dir = os.path.join(_ROOT, "skills")

    duplicates = audit_skill_aliases(skills_dir)
    if duplicates:
        report = format_report(duplicates)
        return CheckResult(name="alias_dedup", passed=False, detail=report)
    return CheckResult(name="alias_dedup", passed=True, detail="No duplicate aliases.")


def run_skill_coverage(skills_dir: str | None = None) -> CheckResult:
    """Run skill coverage audit (E5.4). Returns CheckResult."""
    sys.path.insert(0, _ROOT) if _ROOT not in sys.path else None
    from scripts.test_skill_coverage import run_coverage_audit, format_report

    if skills_dir is None:
        skills_dir = os.path.join(_ROOT, "skills")

    results, reachable, orphaned, weak = run_coverage_audit(skills_dir)
    report = format_report(results, reachable, orphaned, weak)
    if orphaned > 0:
        return CheckResult(name="skill_coverage", passed=False, detail=report)
    return CheckResult(name="skill_coverage", passed=True, detail=report)


def run_test_suite(project_root: str | None = None) -> CheckResult:
    """Run the full pytest suite. Returns CheckResult."""
    if project_root is None:
        project_root = _ROOT

    try:
        proc = subprocess.run(
            [sys.executable, "-m", "pytest", "--tb=short", "-q"],
            cwd=project_root,
            capture_output=True,
            text=True,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        return CheckResult(
            name="test_suite", passed=False, detail="Test suite timed out (600s)."
        )
    except Exception as exc:
        return CheckResult(
            name="test_suite", passed=False, detail=f"Failed to run pytest: {exc}"
        )

    output = (proc.stdout or "") + "\n" + (proc.stderr or "")
    if proc.returncode != 0:
        return CheckResult(name="test_suite", passed=False, detail=output.strip())
    return CheckResult(name="test_suite", passed=True, detail=output.strip())


def run_all_checks(
    skills_dir: str | None = None,
    project_root: str | None = None,
) -> list[CheckResult]:
    """Run all three gate checks and return results."""
    return [
        run_alias_audit(skills_dir),
        run_skill_coverage(skills_dir),
        run_test_suite(project_root),
    ]


def format_summary(results: list[CheckResult]) -> str:
    """Format a PASS / FAIL summary from check results."""
    lines: list[str] = []
    all_passed = all(r.passed for r in results)
    overall = "PASS" if all_passed else "FAIL"

    lines.append("=" * 60)
    lines.append(f"  PRE-STAGE GATE CHECK — {overall}")
    lines.append("=" * 60)

    for r in results:
        icon = "PASS" if r.passed else "FAIL"
        lines.append(f"  [{icon}] {r.name}")
        if not r.passed:
            # Indent detail lines for readability.
            for dline in r.detail.splitlines()[:20]:
                lines.append(f"         {dline}")
            if len(r.detail.splitlines()) > 20:
                lines.append(f"         ... ({len(r.detail.splitlines()) - 20} more lines)")

    lines.append("=" * 60)
    return "\n".join(lines)


def main(
    skills_dir: str | None = None,
    project_root: str | None = None,
) -> int:
    """Run all checks, print summary, return exit code."""
    results = run_all_checks(skills_dir, project_root)
    summary = format_summary(results)

    try:
        print(summary)
    except UnicodeEncodeError:
        sys.stdout.buffer.write(summary.encode("utf-8", errors="replace"))
        sys.stdout.buffer.write(b"\n")

    return 0 if all(r.passed for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
