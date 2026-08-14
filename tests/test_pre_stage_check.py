"""Tests for scripts/pre_stage_check.py."""

from __future__ import annotations

import textwrap
from unittest.mock import patch, MagicMock

import pytest

from scripts.pre_stage_check import (
    CheckResult,
    run_alias_audit,
    run_skill_coverage,
    run_test_suite,
    run_all_checks,
    format_summary,
    main,
)


# ── Helpers ──────────────────────────────────────────────────────


@pytest.fixture()
def tmp_skills(tmp_path):
    skills = tmp_path / "skills"
    skills.mkdir()
    return skills


def _write(directory, filename, content):
    path = directory / filename
    path.write_text(textwrap.dedent(content), encoding="utf-8")
    return path


def _write_clean_skills(tmp_skills):
    """Create two skill files with no alias conflicts."""
    _write(
        tmp_skills,
        "alpha.py",
        """\
        def skill_a(args, speaker):
            pass

        SKILLS = [
            {"name": "alpha_skill", "fn": skill_a, "aliases": ["hello"]},
        ]
        """,
    )
    _write(
        tmp_skills,
        "beta.py",
        """\
        def skill_b(args, speaker):
            pass

        SKILLS = [
            {"name": "beta_skill", "fn": skill_b, "aliases": ["goodbye"]},
        ]
        """,
    )


def _write_duplicate_skills(tmp_skills):
    """Create two skill files with a duplicate alias."""
    _write(
        tmp_skills,
        "alpha.py",
        """\
        def skill_a(args, speaker):
            pass

        SKILLS = [
            {"name": "alpha_skill", "fn": skill_a, "aliases": ["hello", "greet"]},
        ]
        """,
    )
    _write(
        tmp_skills,
        "beta.py",
        """\
        def skill_b(args, speaker):
            pass

        SKILLS = [
            {"name": "beta_skill", "fn": skill_b, "aliases": ["hello", "bye"]},
        ]
        """,
    )


# ── test_runs_all_three_checks ──────────────────────────────────


def test_runs_all_three_checks(tmp_skills, tmp_path):
    """run_all_checks returns exactly three CheckResult entries."""
    _write_clean_skills(tmp_skills)

    with patch("scripts.pre_stage_check.run_test_suite") as mock_ts:
        mock_ts.return_value = CheckResult("test_suite", True, "all passed")
        results = run_all_checks(
            skills_dir=str(tmp_skills),
            project_root=str(tmp_path),
        )

    assert len(results) == 3
    names = [r.name for r in results]
    assert "alias_dedup" in names
    assert "skill_coverage" in names
    assert "test_suite" in names


# ── test_fails_if_any_sub_check_fails ───────────────────────────


def test_fails_if_alias_audit_fails(tmp_skills, tmp_path):
    """main returns 1 when alias audit finds duplicates."""
    _write_duplicate_skills(tmp_skills)

    with patch("scripts.pre_stage_check.run_test_suite") as mock_ts, \
         patch("scripts.pre_stage_check.run_skill_coverage") as mock_cov:
        mock_ts.return_value = CheckResult("test_suite", True, "all passed")
        mock_cov.return_value = CheckResult("skill_coverage", True, "all covered")
        exit_code = main(
            skills_dir=str(tmp_skills),
            project_root=str(tmp_path),
        )

    assert exit_code == 1


def test_fails_if_coverage_audit_fails(tmp_skills, tmp_path):
    """main returns 1 when skill coverage finds orphans."""
    _write_clean_skills(tmp_skills)

    with patch("scripts.pre_stage_check.run_skill_coverage") as mock_cov, \
         patch("scripts.pre_stage_check.run_test_suite") as mock_ts:
        mock_cov.return_value = CheckResult("skill_coverage", False, "1 orphan found")
        mock_ts.return_value = CheckResult("test_suite", True, "all passed")
        exit_code = main(
            skills_dir=str(tmp_skills),
            project_root=str(tmp_path),
        )

    assert exit_code == 1


def test_fails_if_test_suite_fails(tmp_skills, tmp_path):
    """main returns 1 when the test suite has failures."""
    _write_clean_skills(tmp_skills)

    with patch("scripts.pre_stage_check.run_test_suite") as mock_ts, \
         patch("scripts.pre_stage_check.run_skill_coverage") as mock_cov:
        mock_ts.return_value = CheckResult("test_suite", False, "2 failed, 98 passed")
        mock_cov.return_value = CheckResult("skill_coverage", True, "all covered")
        exit_code = main(
            skills_dir=str(tmp_skills),
            project_root=str(tmp_path),
        )

    assert exit_code == 1


# ── test_passes_when_all_clean ──────────────────────────────────


def test_passes_when_all_clean(tmp_skills, tmp_path):
    """main returns 0 when all checks pass."""
    _write_clean_skills(tmp_skills)

    with patch("scripts.pre_stage_check.run_skill_coverage") as mock_cov, \
         patch("scripts.pre_stage_check.run_test_suite") as mock_ts:
        mock_cov.return_value = CheckResult("skill_coverage", True, "all covered")
        mock_ts.return_value = CheckResult("test_suite", True, "100 passed")
        exit_code = main(
            skills_dir=str(tmp_skills),
            project_root=str(tmp_path),
        )

    assert exit_code == 0


# ── format_summary tests ────────────────────────────────────────


def test_format_summary_pass():
    results = [
        CheckResult("alias_dedup", True, "No duplicates."),
        CheckResult("skill_coverage", True, "All reachable."),
        CheckResult("test_suite", True, "200 passed."),
    ]
    summary = format_summary(results)
    assert "PASS" in summary
    assert "FAIL" not in summary or summary.count("FAIL") == 0


def test_format_summary_fail_shows_detail():
    results = [
        CheckResult("alias_dedup", True, "No duplicates."),
        CheckResult("skill_coverage", False, "3 orphaned skills found."),
        CheckResult("test_suite", True, "200 passed."),
    ]
    summary = format_summary(results)
    assert "FAIL" in summary
    assert "skill_coverage" in summary
    assert "orphaned" in summary


# ── run_test_suite subprocess handling ───────────────────────────


def test_run_test_suite_handles_timeout(tmp_path):
    """run_test_suite returns failure on timeout."""
    import subprocess as sp

    with patch("scripts.pre_stage_check.subprocess.run",
               side_effect=sp.TimeoutExpired(cmd="pytest", timeout=600)):
        result = run_test_suite(str(tmp_path))

    assert not result.passed
    assert "timed out" in result.detail.lower()


def test_run_test_suite_handles_exception(tmp_path):
    with patch("scripts.pre_stage_check.subprocess.run",
               side_effect=OSError("no such file")):
        result = run_test_suite(str(tmp_path))

    assert not result.passed
    assert "no such file" in result.detail


# ── run_alias_audit unit test ────────────────────────────────────


def test_run_alias_audit_clean(tmp_skills):
    _write_clean_skills(tmp_skills)
    result = run_alias_audit(str(tmp_skills))
    assert result.passed
    assert result.name == "alias_dedup"


def test_run_alias_audit_conflict(tmp_skills):
    _write_duplicate_skills(tmp_skills)
    result = run_alias_audit(str(tmp_skills))
    assert not result.passed
    assert "hello" in result.detail.lower()
