"""Pytest wrapper for the skill coverage audit (E5.4).

Tests:
    • test all skills reachable in EN
    • test all skills reachable in NL
    • test all skills reachable in FR
    • test no orphaned skills
"""

from __future__ import annotations

import os
import sys
import types
from unittest.mock import patch

import pytest

# ── Ensure project root on path ─────────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ── Fixtures ─────────────────────────────────────────────────────────────


class _FakeResult:
    """Minimal CommandResult stand-in."""

    def __init__(self, ok: bool = True, message: str = ""):
        self.ok = ok
        self.message = message


def _make_anora_stub():
    stub = types.ModuleType("anora")
    stub.CFG = {}  # type: ignore[attr-defined]
    stub.CommandResult = _FakeResult  # type: ignore[attr-defined]
    return stub


@pytest.fixture(autouse=True)
def _patch_anora():
    """Ensure a stubbed ``anora`` module is available for skill imports."""
    stub = _make_anora_stub()
    with patch.dict("sys.modules", {"anora": stub}):
        yield


@pytest.fixture()
def skills_dir() -> str:
    return os.path.normpath(os.path.join(_ROOT, "skills"))


@pytest.fixture()
def coverage_data(skills_dir):
    """Run the coverage audit once and cache the heavy results."""
    from scripts.test_skill_coverage import (
        load_all_skill_entries,
        run_coverage_audit,
        get_reachable_skills,
        get_orphaned_skills,
        get_load_error_skills,
        get_results_by_language,
    )

    results, reachable, orphaned, weak = run_coverage_audit(skills_dir)
    entries = load_all_skill_entries(skills_dir)
    return {
        "results": results,
        "reachable": reachable,
        "orphaned": orphaned,
        "weak": weak,
        "entries": entries,
        "get_reachable_skills": get_reachable_skills,
        "get_orphaned_skills": get_orphaned_skills,
        "get_load_error_skills": get_load_error_skills,
        "get_results_by_language": get_results_by_language,
    }


# ── Tests ────────────────────────────────────────────────────────────────


class TestSkillCoverageEN:
    """All skills that have EN aliases must be reachable in English."""

    def test_all_skills_reachable_in_en(self, coverage_data):
        from scripts.test_skill_coverage import get_results_by_language

        en_results = get_results_by_language(coverage_data["results"], "EN")
        # At least some EN results should exist.
        assert len(en_results) > 0, "No EN phrases tested at all"

        # Exclude load_error results — those are import failures, not routing gaps.
        failed = [
            r for r in en_results
            if r.status == "orphaned"
        ]
        if failed:
            msg_lines = ["Skills unreachable in EN:"]
            for r in failed:
                msg_lines.append(
                    f"  {r.skill_name} ({r.file}): \"{r.phrase}\" → no match"
                )
            pytest.fail("\n".join(msg_lines))


class TestSkillCoverageNL:
    """All skills that have NL aliases must be reachable in Dutch."""

    def test_all_skills_reachable_in_nl(self, coverage_data):
        from scripts.test_skill_coverage import get_results_by_language

        nl_results = get_results_by_language(coverage_data["results"], "NL")
        assert len(nl_results) > 0, "No NL phrases tested at all"

        failed = [r for r in nl_results if r.status == "orphaned"]
        if failed:
            msg_lines = ["Skills unreachable in NL:"]
            for r in failed:
                msg_lines.append(
                    f"  {r.skill_name} ({r.file}): \"{r.phrase}\" → no match"
                )
            pytest.fail("\n".join(msg_lines))


class TestSkillCoverageFR:
    """All skills that have FR aliases must be reachable in French."""

    def test_all_skills_reachable_in_fr(self, coverage_data):
        from scripts.test_skill_coverage import get_results_by_language

        fr_results = get_results_by_language(coverage_data["results"], "FR")
        assert len(fr_results) > 0, "No FR phrases tested at all"

        failed = [r for r in fr_results if r.status == "orphaned"]
        if failed:
            msg_lines = ["Skills unreachable in FR:"]
            for r in failed:
                msg_lines.append(
                    f"  {r.skill_name} ({r.file}): \"{r.phrase}\" → no match"
                )
            pytest.fail("\n".join(msg_lines))


class TestNoOrphanedSkills:
    """Every registered skill must be routable by at least one phrase."""

    def test_no_orphaned_skills(self, coverage_data):
        orphaned_names = coverage_data["get_orphaned_skills"](
            coverage_data["results"],
            coverage_data["entries"],
        )
        if orphaned_names:
            pytest.fail(
                f"Orphaned skills (registered but never matched): "
                f"{', '.join(orphaned_names)}"
            )

    def test_coverage_report_runs(self, coverage_data):
        """Smoke test — the audit produces results."""
        assert coverage_data["reachable"] > 0, "No skills were reachable at all"

    def test_total_skills_positive(self, coverage_data):
        """At least one skill entry should be discovered."""
        assert len(coverage_data["entries"]) > 0
