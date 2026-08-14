"""Tests for scripts/audit_skill_aliases.py."""

from __future__ import annotations

import os
import textwrap

import pytest

from scripts.audit_skill_aliases import (
    AliasInfo,
    _extract_aliases_from_file,
    audit_skill_aliases,
    format_report,
    main,
)


@pytest.fixture()
def tmp_skills(tmp_path):
    """Create a temporary skills directory with controllable files."""
    skills = tmp_path / "skills"
    skills.mkdir()
    return skills


def _write(directory, filename, content):
    path = directory / filename
    path.write_text(textwrap.dedent(content), encoding="utf-8")
    return path


# ── test detects known duplicate alias ──────────────────────────


def test_detects_duplicate_alias(tmp_skills):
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
            {"name": "beta_skill", "fn": skill_b, "aliases": ["hello", "goodbye"]},
        ]
        """,
    )

    dupes = audit_skill_aliases(str(tmp_skills))
    assert "hello" in dupes
    files = {info.file for info in dupes["hello"]}
    assert files == {"alpha.py", "beta.py"}


# ── test clean files return exit 0 ──────────────────────────────


def test_clean_files_exit_zero(tmp_skills):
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

    assert main(str(tmp_skills)) == 0


# ── test report format correct ──────────────────────────────────


def test_report_format_correct(tmp_skills):
    _write(
        tmp_skills,
        "one.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "s1", "fn": s, "aliases": ["dup"]}]
        """,
    )
    _write(
        tmp_skills,
        "two.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "s2", "fn": s, "aliases": ["dup"]}]
        """,
    )

    dupes = audit_skill_aliases(str(tmp_skills))
    report = format_report(dupes)

    assert "ALIAS CONFLICT REPORT" in report
    assert '"dup"' in report
    assert "one.py:" in report
    assert "two.py:" in report
    assert "(skill: s1)" in report
    assert "(skill: s2)" in report


# ── test duplicate WITHIN same file is not flagged ──────────────


def test_same_file_duplicate_not_flagged(tmp_skills):
    _write(
        tmp_skills,
        "alpha.py",
        """\
        def s1(a, b): pass
        def s2(a, b): pass
        SKILLS = [
            {"name": "s1", "fn": s1, "aliases": ["hello"]},
            {"name": "s2", "fn": s2, "aliases": ["hello"]},
        ]
        """,
    )

    dupes = audit_skill_aliases(str(tmp_skills))
    assert len(dupes) == 0


# ── test exit code 1 on conflicts ───────────────────────────────


def test_exit_code_one_on_conflict(tmp_skills):
    _write(
        tmp_skills,
        "a.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sa", "fn": s, "aliases": ["overlap"]}]
        """,
    )
    _write(
        tmp_skills,
        "b.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sb", "fn": s, "aliases": ["overlap"]}]
        """,
    )

    assert main(str(tmp_skills)) == 1


# ── test case-insensitive matching ──────────────────────────────


def test_case_insensitive(tmp_skills):
    _write(
        tmp_skills,
        "a.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sa", "fn": s, "aliases": ["Hello"]}]
        """,
    )
    _write(
        tmp_skills,
        "b.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sb", "fn": s, "aliases": ["hello"]}]
        """,
    )

    dupes = audit_skill_aliases(str(tmp_skills))
    assert "hello" in dupes


# ── test skips underscore-prefixed files ────────────────────────


def test_skips_underscore_files(tmp_skills):
    _write(
        tmp_skills,
        "__init__.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sa", "fn": s, "aliases": ["overlap"]}]
        """,
    )
    _write(
        tmp_skills,
        "a.py",
        """\
        def s(a, b): pass
        SKILLS = [{"name": "sb", "fn": s, "aliases": ["overlap"]}]
        """,
    )

    dupes = audit_skill_aliases(str(tmp_skills))
    assert len(dupes) == 0


# ── test empty skills directory ─────────────────────────────────


def test_empty_directory(tmp_skills):
    dupes = audit_skill_aliases(str(tmp_skills))
    assert len(dupes) == 0


# ── test clean report message ───────────────────────────────────


def test_clean_report_message():
    report = format_report({})
    assert "No duplicate" in report
