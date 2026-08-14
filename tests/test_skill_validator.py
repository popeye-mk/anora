"""Tests for anora_core.self_evolving.skill_validator.

Validates that SkillValidator correctly:
- Checks Python syntax of generated skills
- Validates SKILLS list structure
- Extracts and validates skill functions
- Counts aliases
- Detects forbidden imports and dangerous patterns
- Validates function signatures
- Handles activation and deactivation
- Records in fix memory

All tests use synthetic skill code — no real LLM generation.
"""

import os
import tempfile
from unittest.mock import MagicMock, patch

import pytest

from anora_core.self_evolving.skill_validator import (
    SkillValidator,
    ValidationResult,
    ActivationResult,
    _FORBIDDEN_IMPORTS,
    _MAX_SKILL_SIZE,
)


# ---------------------------------------------------------------------------
# Sample skill code for testing
# ---------------------------------------------------------------------------

VALID_SKILL = '''"""A test skill."""
from __future__ import annotations
import json, logging, os

logger = logging.getLogger(__name__)
_DATA_PATH = "data/skills/test_skill.json"

def _rt():
    import anora
    return anora

def _load_data():
    if not os.path.exists(_DATA_PATH):
        return {}
    with open(_DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)

def skill_test_add(args, speaker):
    rt = _rt()
    if not args or not args.strip():
        return rt.CommandResult(False, "Provide something.")
    return rt.CommandResult(True, f"Added: {args.strip()}")

def skill_test_show(args, speaker):
    del args, speaker
    rt = _rt()
    return rt.CommandResult(True, "Items shown.")

SKILLS = [
    {
        "name": "test_add",
        "fn": skill_test_add,
        "aliases": [
            "add test item",
            "new test item",
            "test item toevoegen",
            "ajouter test",
        ],
    },
    {
        "name": "test_show",
        "fn": skill_test_show,
        "aliases": [
            "show test items",
            "toon test items",
        ],
    },
]
'''

INVALID_SYNTAX = 'def skill_broken(args, speaker:\n    return None\n'

NO_SKILLS_LIST = 'def skill_orphan(args, speaker):\n    return None\n'

EMPTY_SKILLS_LIST = 'def skill_empty(args, speaker):\n    return None\n\nSKILLS = []\n'

FORBIDDEN_IMPORT = (
    'import subprocess\n'
    'def skill_bad(args, speaker):\n'
    '    return None\n'
    'SKILLS = [{"name": "bad", "fn": skill_bad, "aliases": ["bad"]}]\n'
)

DANGEROUS_CODE = (
    'import os\n'
    'def skill_danger(args, speaker):\n'
    '    os.system("rm -rf /")\n'
    '    return None\n'
    'SKILLS = [{"name": "danger", "fn": skill_danger, "aliases": ["danger"]}]\n'
)

BAD_SIGNATURE = (
    'def skill_wrong(x):\n'
    '    return None\n'
    'SKILLS = [{"name": "wrong", "fn": skill_wrong, "aliases": ["wrong"]}]\n'
)

NO_SKILL_FUNCTIONS = (
    'def helper():\n'
    '    pass\n'
    'SKILLS = [{"name": "helper", "fn": helper, "aliases": ["help"]}]\n'
)

VALID_TEST = '"""Tests."""\nimport pytest\n\ndef test_ok():\n    assert True\n'

INVALID_TEST = '"""Tests."""\ndef test_broken(:\n    pass\n'


# ---------------------------------------------------------------------------
# ValidationResult tests
# ---------------------------------------------------------------------------


class TestValidationResult:
    """Tests for ValidationResult dataclass."""

    def test_defaults(self):
        r = ValidationResult()
        assert r.valid is False
        assert r.skill_name == ""
        assert r.checks_passed == []
        assert r.checks_failed == []
        assert r.warnings == []
        assert r.errors == []
        assert r.alias_count == 0

    def test_to_dict(self):
        r = ValidationResult(valid=True, skill_name="test", checks_passed=["a", "b"], alias_count=5)
        d = r.to_dict()
        assert d["valid"] is True
        assert d["skill_name"] == "test"
        assert len(d["checks_passed"]) == 2
        assert d["alias_count"] == 5

    def test_summary_valid(self):
        r = ValidationResult(valid=True, skill_name="test", checks_passed=["a"])
        assert "VALID" in r.summary
        assert "test" in r.summary

    def test_summary_invalid(self):
        r = ValidationResult(valid=False, skill_name="test", checks_failed=["x"])
        assert "INVALID" in r.summary

    def test_to_dict_with_test_result(self):
        from anora_core.self_evolving.test_runner import TestRunResult
        tr = TestRunResult(passed=5, failed=0)
        r = ValidationResult(test_result=tr)
        d = r.to_dict()
        assert d["test_result"]["passed"] == 5

    def test_to_dict_without_test_result(self):
        r = ValidationResult()
        assert r.to_dict()["test_result"] is None


# ---------------------------------------------------------------------------
# ActivationResult tests
# ---------------------------------------------------------------------------


class TestActivationResult:
    """Tests for ActivationResult dataclass."""

    def test_defaults(self):
        r = ActivationResult()
        assert r.success is False
        assert r.error == ""

    def test_to_dict(self):
        r = ActivationResult(success=True, skill_name="t", fix_id="abc")
        d = r.to_dict()
        assert d["success"] is True
        assert d["fix_id"] == "abc"


# ---------------------------------------------------------------------------
# SkillValidator init tests
# ---------------------------------------------------------------------------


class TestSkillValidatorInit:
    """Tests for SkillValidator initialization."""

    def test_default_init(self):
        v = SkillValidator("/tmp/test")
        assert v._project_root == "/tmp/test"
        assert v._run_tests is True

    def test_custom_settings(self):
        v = SkillValidator("/tmp/test", run_tests=False, max_skill_size=1000)
        assert v._run_tests is False
        assert v._max_skill_size == 1000

    def test_injected_deps(self):
        mg = MagicMock()
        mr = MagicMock()
        mm = MagicMock()
        v = SkillValidator("/tmp/t", safety_guard=mg, test_runner=mr, fix_memory=mm)
        assert v._guard is mg
        assert v._test_runner is mr
        assert v._fix_memory is mm


# ---------------------------------------------------------------------------
# Validation: syntax checks
# ---------------------------------------------------------------------------


class TestSyntaxValidation:
    """Tests for syntax validation."""

    def test_valid_syntax_passes(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert "syntax" in r.checks_passed

    def test_invalid_syntax_fails(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(INVALID_SYNTAX, skill_name="test")
        assert r.valid is False
        assert "syntax" in r.checks_failed

    def test_empty_code_fails(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill("", skill_name="test")
        assert r.valid is False
        assert "non_empty" in r.checks_failed

    def test_whitespace_only_fails(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill("   \n  ", skill_name="test")
        assert r.valid is False


# ---------------------------------------------------------------------------
# Validation: SKILLS list
# ---------------------------------------------------------------------------


class TestSkillsListValidation:
    """Tests for SKILLS list validation."""

    def test_valid_skills_list(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert "skills_list" in r.checks_passed

    def test_no_skills_list(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(NO_SKILLS_LIST, skill_name="test")
        assert r.valid is False
        assert "skills_list" in r.checks_failed

    def test_empty_skills_list(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(EMPTY_SKILLS_LIST, skill_name="test")
        assert r.valid is False
        assert "skills_list" in r.checks_failed

    def test_skills_not_a_list(self):
        code = 'def skill_x(args, speaker):\n    pass\nSKILLS = "not a list"\n'
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(code, skill_name="test")
        assert r.valid is False
        assert "skills_list" in r.checks_failed


# ---------------------------------------------------------------------------
# Validation: skill functions
# ---------------------------------------------------------------------------


class TestSkillFunctionValidation:
    """Tests for skill function extraction and validation."""

    def test_extracts_skill_functions(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert "skill_test_add" in r.skill_functions
        assert "skill_test_show" in r.skill_functions

    def test_no_skill_functions(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(NO_SKILL_FUNCTIONS, skill_name="test")
        assert r.valid is False
        assert "skill_functions" in r.checks_failed

    def test_bad_signature_warns(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(BAD_SIGNATURE, skill_name="test")
        assert any("Signature" in w for w in r.warnings)

    def test_correct_signature_no_warning(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert not any("Signature" in w for w in r.warnings)


# ---------------------------------------------------------------------------
# Validation: aliases
# ---------------------------------------------------------------------------


class TestAliasValidation:
    """Tests for alias counting."""

    def test_counts_aliases(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert r.alias_count > 0
        assert "aliases" in r.checks_passed

    def test_no_aliases_warns(self):
        code = (
            'def skill_bare(args, speaker):\n'
            '    return None\n'
            'SKILLS = [{"name": "bare", "fn": skill_bare, "aliases": []}]\n'
        )
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(code, skill_name="test")
        assert any("No aliases" in w for w in r.warnings)


# ---------------------------------------------------------------------------
# Validation: imports and patterns
# ---------------------------------------------------------------------------


class TestImportAndPatternValidation:
    """Tests for forbidden imports and dangerous patterns."""

    def test_forbidden_import_fails(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(FORBIDDEN_IMPORT, skill_name="test")
        assert r.valid is False
        assert "no_forbidden_imports" in r.checks_failed

    def test_clean_imports_pass(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert "no_forbidden_imports" in r.checks_passed

    def test_dangerous_pattern_warns(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(DANGEROUS_CODE, skill_name="test")
        assert any("Dangerous" in w for w in r.warnings)

    def test_eval_detected(self):
        code = (
            'def skill_ev(args, speaker):\n'
            '    return eval(args)\n'
            'SKILLS = [{"name": "ev", "fn": skill_ev, "aliases": ["ev"]}]\n'
        )
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(code, skill_name="test")
        assert any("eval" in w for w in r.warnings)

    def test_exec_detected(self):
        code = (
            'def skill_ex(args, speaker):\n'
            '    exec(args)\n'
            '    return None\n'
            'SKILLS = [{"name": "ex", "fn": skill_ex, "aliases": ["ex"]}]\n'
        )
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(code, skill_name="test")
        assert any("exec" in w for w in r.warnings)

    def test_from_import_forbidden(self):
        code = (
            'from subprocess import run\n'
            'def skill_sub(args, speaker):\n'
            '    return None\n'
            'SKILLS = [{"name": "sub", "fn": skill_sub, "aliases": ["sub"]}]\n'
        )
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(code, skill_name="test")
        assert r.valid is False


# ---------------------------------------------------------------------------
# Validation: file size
# ---------------------------------------------------------------------------


class TestFileSizeValidation:
    """Tests for file size limits."""

    def test_normal_size_passes(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert "file_size" in r.checks_passed

    def test_oversized_fails(self):
        v = SkillValidator("/tmp/t", run_tests=False, max_skill_size=10)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert r.valid is False
        assert "file_size" in r.checks_failed


# ---------------------------------------------------------------------------
# Validation: test code
# ---------------------------------------------------------------------------


class TestTestCodeValidation:
    """Tests for test code validation."""

    def test_valid_test_syntax(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, VALID_TEST, "test")
        assert "test_syntax" in r.checks_passed

    def test_invalid_test_syntax_warns(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, INVALID_TEST, "test")
        assert any("Test syntax" in w for w in r.warnings)

    def test_oversized_test_warns(self):
        v = SkillValidator("/tmp/t", run_tests=False, max_test_size=5)
        r = v.validate_skill(VALID_SKILL, VALID_TEST, "test")
        assert any("too large" in w for w in r.warnings)

    def test_no_test_code_ok(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, "", "test")
        assert r.valid is True


# ---------------------------------------------------------------------------
# Validation: full pipeline
# ---------------------------------------------------------------------------


class TestFullValidation:
    """Tests for the full validation pipeline."""

    def test_valid_skill_passes_all(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, VALID_TEST, "test")
        assert r.valid is True
        assert len(r.checks_failed) == 0
        assert len(r.checks_passed) >= 5

    def test_duration_tracked(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, skill_name="test")
        assert r.duration_seconds >= 0

    def test_run_tests_disabled(self):
        v = SkillValidator("/tmp/t", run_tests=False)
        r = v.validate_skill(VALID_SKILL, VALID_TEST, "test", run_tests=False)
        assert r.test_result is None

    def test_run_tests_override(self):
        v = SkillValidator("/tmp/t", run_tests=True)
        # Override to False
        r = v.validate_skill(VALID_SKILL, VALID_TEST, "test", run_tests=False)
        assert r.test_result is None


# ---------------------------------------------------------------------------
# Activation tests
# ---------------------------------------------------------------------------


class TestActivation:
    """Tests for skill activation."""

    def test_activate_valid_skill(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()

        mock_memory = MagicMock()
        mock_memory.record_fix.return_value = "fix-001"
        mock_memory.update_outcome.return_value = True

        v = SkillValidator(
            str(tmp_path), run_tests=False, fix_memory=mock_memory,
        )
        result = v.activate_skill(VALID_SKILL, VALID_TEST, "test_gen")
        assert result.success is True
        assert result.fix_id == "fix-001"
        assert os.path.exists(tmp_path / "skills" / "test_gen.py")
        assert os.path.exists(tmp_path / "tests" / "test_test_gen.py")

    def test_activate_invalid_skill_fails(self, tmp_path):
        v = SkillValidator(str(tmp_path), run_tests=False)
        result = v.activate_skill(INVALID_SYNTAX, "", "bad")
        assert result.success is False
        assert "Validation failed" in result.error

    def test_activate_existing_skill_fails(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "existing.py").write_text("# existing")

        v = SkillValidator(str(tmp_path), run_tests=False)
        result = v.activate_skill(VALID_SKILL, "", "existing")
        assert result.success is False
        assert "already exists" in result.error

    def test_activate_records_fix(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()

        mock_memory = MagicMock()
        mock_memory.record_fix.return_value = "fix-002"

        v = SkillValidator(
            str(tmp_path), run_tests=False, fix_memory=mock_memory,
        )
        v.activate_skill(VALID_SKILL, "", "new_skill")
        mock_memory.record_fix.assert_called_once()
        mock_memory.update_outcome.assert_called_once()

    def test_activate_with_precomputed_validation(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()

        mock_memory = MagicMock()
        mock_memory.record_fix.return_value = "fix-003"

        v = SkillValidator(
            str(tmp_path), run_tests=False, fix_memory=mock_memory,
        )
        vr = ValidationResult(valid=True, skill_functions=["skill_x"], alias_count=3)
        result = v.activate_skill(VALID_SKILL, "", "precomp", validation_result=vr)
        assert result.success is True


# ---------------------------------------------------------------------------
# Deactivation tests
# ---------------------------------------------------------------------------


class TestDeactivation:
    """Tests for skill deactivation."""

    def test_deactivate_existing(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "removeme.py").write_text("# skill")
        tests_dir = tmp_path / "tests"
        tests_dir.mkdir()
        (tests_dir / "test_removeme.py").write_text("# test")

        v = SkillValidator(str(tmp_path))
        assert v.deactivate_skill("removeme") is True
        assert not os.path.exists(skills_dir / "removeme.py")
        assert not os.path.exists(tests_dir / "test_removeme.py")

    def test_deactivate_nonexistent(self, tmp_path):
        v = SkillValidator(str(tmp_path))
        assert v.deactivate_skill("nonexistent") is False

    def test_deactivate_partial(self, tmp_path):
        skills_dir = tmp_path / "skills"
        skills_dir.mkdir()
        (skills_dir / "partial.py").write_text("# skill")

        v = SkillValidator(str(tmp_path))
        assert v.deactivate_skill("partial") is True


# ---------------------------------------------------------------------------
# Internal method tests
# ---------------------------------------------------------------------------


class TestInternalMethods:
    """Tests for internal validation methods."""

    def test_check_syntax_valid(self):
        v = SkillValidator("/tmp/t")
        ok, err = v._check_syntax("x = 1")
        assert ok is True
        assert err == ""

    def test_check_syntax_invalid(self):
        v = SkillValidator("/tmp/t")
        ok, err = v._check_syntax("def f(:\n  pass")
        assert ok is False
        assert "Line" in err

    def test_check_skills_list_present(self):
        v = SkillValidator("/tmp/t")
        ok, info = v._check_skills_list('SKILLS = [{"a": 1}]')
        assert ok is True

    def test_check_skills_list_missing(self):
        v = SkillValidator("/tmp/t")
        ok, info = v._check_skills_list("x = 1")
        assert ok is False

    def test_extract_skill_functions(self):
        v = SkillValidator("/tmp/t")
        fns = v._extract_skill_functions(
            "def skill_a(args, speaker): pass\ndef helper(): pass\ndef skill_b(args, speaker): pass"
        )
        assert fns == ["skill_a", "skill_b"]

    def test_count_aliases_multiple(self):
        v = SkillValidator("/tmp/t")
        count = v._count_aliases(VALID_SKILL)
        assert count >= 4

    def test_check_forbidden_imports_clean(self):
        v = SkillValidator("/tmp/t")
        result = v._check_forbidden_imports("import os\nimport json")
        assert result == []

    def test_check_forbidden_imports_found(self):
        v = SkillValidator("/tmp/t")
        result = v._check_forbidden_imports("import subprocess")
        assert "subprocess" in result

    def test_check_dangerous_patterns_clean(self):
        v = SkillValidator("/tmp/t")
        result = v._check_dangerous_patterns("x = 1\ny = 2")
        assert result == []

    def test_check_dangerous_patterns_found(self):
        v = SkillValidator("/tmp/t")
        result = v._check_dangerous_patterns('os.system("ls")')
        assert len(result) > 0

    def test_function_signatures_correct(self):
        v = SkillValidator("/tmp/t")
        code = "def skill_a(args, speaker): pass"
        ok, errors = v._check_function_signatures(code, ["skill_a"])
        assert ok is True

    def test_function_signatures_wrong(self):
        v = SkillValidator("/tmp/t")
        code = "def skill_a(x): pass"
        ok, errors = v._check_function_signatures(code, ["skill_a"])
        assert ok is False
        assert len(errors) > 0
