"""Tests for anora_core.self_evolving.safety_guard.

Validates that SafetyGuard correctly:
- Validates Python syntax
- Detects forbidden and protected files
- Enforces diff size limits
- Enforces file size limits
- Enforces similarity thresholds
- Creates and manages backups
- Applies fixes and rolls back
- Detects dangerous code patterns
- Computes diff statistics
"""

import os
import textwrap

import pytest

from anora_core.self_evolving.safety_guard import (
    BackupInfo,
    SafetyGuard,
    SafetyVerdict,
    compute_diff_stats,
    compute_similarity,
    generate_unified_diff,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_project(tmp_path):
    """Create a minimal project directory for testing."""
    # Create a sample Python file
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_example.py").write_text(
        textwrap.dedent("""\
            import os

            def test_hello():
                assert True
        """),
        encoding="utf-8",
    )

    # Create a protected file
    config_dir = tmp_path / "anora_core" / "config"
    config_dir.mkdir(parents=True)
    (config_dir / "schema.py").write_text(
        "# Config schema\nCONFIG = {}\n",
        encoding="utf-8",
    )

    return tmp_path


@pytest.fixture
def guard(tmp_project):
    """Create a SafetyGuard for the tmp project."""
    return SafetyGuard(str(tmp_project))


# ---------------------------------------------------------------------------
# SafetyVerdict tests
# ---------------------------------------------------------------------------


class TestSafetyVerdict:
    """Tests for SafetyVerdict dataclass."""

    def test_default_is_unsafe(self):
        v = SafetyVerdict()
        assert v.safe is False
        assert v.reason == ""

    def test_to_dict(self):
        v = SafetyVerdict(
            safe=True,
            checks_passed=["syntax_valid", "diff_size"],
            warnings=["protected file"],
        )
        d = v.to_dict()
        assert d["safe"] is True
        assert "syntax_valid" in d["checks_passed"]
        assert "protected file" in d["warnings"]

    def test_to_dict_with_diff_stats(self):
        v = SafetyVerdict(diff_stats={"lines_added": 5, "lines_removed": 2})
        d = v.to_dict()
        assert d["diff_stats"]["lines_added"] == 5


# ---------------------------------------------------------------------------
# BackupInfo tests
# ---------------------------------------------------------------------------


class TestBackupInfo:
    """Tests for BackupInfo dataclass."""

    def test_to_dict(self):
        info = BackupInfo(
            original_path="tests/test_foo.py",
            backup_path="/tmp/backup.bak",
            timestamp="20260425_120000",
            file_size=1234,
        )
        d = info.to_dict()
        assert d["original_path"] == "tests/test_foo.py"
        assert d["file_size"] == 1234


# ---------------------------------------------------------------------------
# Diff utility tests
# ---------------------------------------------------------------------------


class TestComputeDiffStats:
    """Tests for compute_diff_stats()."""

    def test_identical_content(self):
        stats = compute_diff_stats("hello\nworld\n", "hello\nworld\n")
        assert stats["lines_added"] == 0
        assert stats["lines_removed"] == 0
        assert stats["lines_changed"] == 0

    def test_one_line_added(self):
        stats = compute_diff_stats("line1\n", "line1\nline2\n")
        assert stats["lines_added"] == 1
        assert stats["lines_removed"] == 0

    def test_one_line_removed(self):
        stats = compute_diff_stats("line1\nline2\n", "line1\n")
        assert stats["lines_removed"] == 1
        assert stats["lines_added"] == 0

    def test_line_changed(self):
        stats = compute_diff_stats("old line\n", "new line\n")
        assert stats["lines_added"] >= 1
        assert stats["lines_removed"] >= 1

    def test_empty_to_content(self):
        stats = compute_diff_stats("", "new content\n")
        assert stats["lines_added"] >= 1

    def test_content_to_empty(self):
        stats = compute_diff_stats("old content\n", "")
        assert stats["lines_removed"] >= 1

    def test_original_lines_count(self):
        stats = compute_diff_stats("a\nb\nc\n", "a\nb\nc\nd\n")
        assert stats["original_lines"] == 3
        assert stats["fixed_lines"] == 4


class TestComputeSimilarity:
    """Tests for compute_similarity()."""

    def test_identical_is_one(self):
        assert compute_similarity("hello", "hello") == 1.0

    def test_completely_different(self):
        sim = compute_similarity("aaaa", "zzzz")
        assert sim < 0.5

    def test_empty_both_is_one(self):
        assert compute_similarity("", "") == 1.0

    def test_empty_one_is_zero(self):
        assert compute_similarity("", "hello") == 0.0
        assert compute_similarity("hello", "") == 0.0

    def test_similar_content(self):
        original = "import os\nimport sys\n\ndef main():\n    pass\n"
        fixed = "import os\nimport sys\nimport json\n\ndef main():\n    pass\n"
        sim = compute_similarity(original, fixed)
        assert sim > 0.7


class TestGenerateUnifiedDiff:
    """Tests for generate_unified_diff()."""

    def test_produces_diff_output(self):
        diff = generate_unified_diff("old\n", "new\n", "test.py")
        assert "a/test.py" in diff
        assert "b/test.py" in diff

    def test_no_diff_for_identical(self):
        diff = generate_unified_diff("same\n", "same\n", "test.py")
        assert diff == ""

    def test_shows_added_lines(self):
        diff = generate_unified_diff("line1\n", "line1\nline2\n", "test.py")
        assert "+line2" in diff


# ---------------------------------------------------------------------------
# Syntax validation tests
# ---------------------------------------------------------------------------


class TestSyntaxValidation:
    """Tests for syntax checking in SafetyGuard."""

    def test_valid_python(self, guard):
        ok, err = guard._check_syntax("x = 1\nprint(x)\n")
        assert ok is True
        assert err == ""

    def test_invalid_python(self, guard):
        ok, err = guard._check_syntax("def foo(\n")
        assert ok is False
        assert "Line" in err

    def test_empty_is_valid(self, guard):
        ok, err = guard._check_syntax("")
        assert ok is True

    def test_complex_valid_code(self, guard):
        code = textwrap.dedent("""\
            import os
            from pathlib import Path

            class MyClass:
                def __init__(self):
                    self.x = 42

                def method(self):
                    return self.x
        """)
        ok, err = guard._check_syntax(code)
        assert ok is True


# ---------------------------------------------------------------------------
# Protected / Forbidden file tests
# ---------------------------------------------------------------------------


class TestFileProtection:
    """Tests for protected and forbidden file detection."""

    def test_protected_file_detected(self, guard):
        assert guard.is_protected("anora_core/config/schema.py") is True

    def test_protected_server(self, guard):
        assert guard.is_protected("server.py") is True

    def test_protected_approval(self, guard):
        assert guard.is_protected("anora_core/workflow/approval.py") is True

    def test_normal_file_not_protected(self, guard):
        assert guard.is_protected("tests/test_example.py") is False

    def test_skill_file_not_protected(self, guard):
        assert guard.is_protected("skills/greeting.py") is False

    def test_forbidden_git(self, guard):
        assert guard.is_forbidden(".git/config") is True

    def test_forbidden_ollama_app(self, guard):
        assert guard.is_forbidden("OllamaApp/ollama.exe") is True

    def test_forbidden_assets(self, guard):
        assert guard.is_forbidden("assets/logo.png") is True

    def test_normal_file_not_forbidden(self, guard):
        assert guard.is_forbidden("tests/test_example.py") is False

    def test_forbidden_with_backslash(self, guard):
        assert guard.is_forbidden(".git\\config") is True


# ---------------------------------------------------------------------------
# validate_fix tests
# ---------------------------------------------------------------------------


class TestValidateFix:
    """Tests for SafetyGuard.validate_fix()."""

    def test_valid_fix_passes(self, guard):
        original = "x = 1\n"
        fixed = "x = 2\n"
        verdict = guard.validate_fix("test.py", original, fixed)
        assert verdict.safe is True
        assert "non_empty" in verdict.checks_passed
        assert "syntax_valid" in verdict.checks_passed

    def test_empty_fix_rejected(self, guard):
        verdict = guard.validate_fix("test.py", "x = 1\n", "")
        assert verdict.safe is False
        assert "non_empty" in verdict.checks_failed

    def test_whitespace_only_rejected(self, guard):
        verdict = guard.validate_fix("test.py", "x = 1\n", "   \n  \n")
        assert verdict.safe is False
        assert "non_empty" in verdict.checks_failed

    def test_forbidden_file_rejected(self, guard):
        verdict = guard.validate_fix(".git/config", "old", "new")
        assert verdict.safe is False
        assert "not_forbidden" in verdict.checks_failed

    def test_syntax_error_rejected(self, guard):
        verdict = guard.validate_fix(
            "test.py",
            "x = 1\n",
            "def foo(\n",
        )
        assert verdict.safe is False
        assert "syntax_valid" in verdict.checks_failed
        assert "Syntax error" in verdict.reason

    def test_skip_syntax_for_non_python(self, guard):
        verdict = guard.validate_fix(
            "config.json",
            '{"old": 1}',
            '{"new": 2}',
            skip_syntax=True,
        )
        assert verdict.safe is True

    def test_diff_too_large_rejected(self):
        guard = SafetyGuard("/tmp", max_diff_lines=5)
        original = "line\n" * 3
        fixed = "changed\n" * 50
        verdict = guard.validate_fix("test.py", original, fixed)
        assert verdict.safe is False
        assert "diff_size" in verdict.checks_failed

    def test_file_too_large_rejected(self):
        guard = SafetyGuard("/tmp", max_file_size=100)
        original = "x = 1\n"
        fixed = "x = 1\n" * 50  # > 100 bytes
        verdict = guard.validate_fix("test.py", original, fixed)
        assert verdict.safe is False
        assert "file_size" in verdict.checks_failed

    def test_too_different_rejected(self):
        guard = SafetyGuard("/tmp", min_similarity=0.95)
        original = (
            "import os\nimport sys\nimport json\n\n"
            "def main():\n    x = 1\n    y = 2\n    return x + y\n"
        )
        fixed = (
            "class Foo:\n    def bar(self):\n        return 42\n\n"
            "def baz():\n    pass\n\nresult = Foo().bar()\n"
        )
        verdict = guard.validate_fix("test.py", original, fixed)
        assert verdict.safe is False
        assert "similarity" in verdict.checks_failed

    def test_protected_file_warning(self, guard):
        original = "CONFIG = {}\n"
        fixed = "CONFIG = {'key': 'value'}\n"
        verdict = guard.validate_fix(
            "anora_core/config/schema.py",
            original,
            fixed,
        )
        # Protected files get a warning but are not blocked
        assert len(verdict.warnings) > 0
        assert "protected" in verdict.warnings[0].lower()

    def test_dangerous_pattern_warning(self, guard):
        original = "x = 1\nimport os\nprint(x)\n"
        fixed = "x = 1\nimport os\nos.system('echo hello')\nprint(x)\n"
        verdict = guard.validate_fix("test.py", original, fixed)
        # Should pass safety but have a warning about os.system
        assert verdict.safe is True
        assert any("dangerous" in w.lower() or "os.system" in w for w in verdict.warnings)

    def test_diff_stats_populated(self, guard):
        original = "line1\nline2\n"
        fixed = "line1\nline3\nline4\n"
        verdict = guard.validate_fix("test.py", original, fixed)
        assert "lines_added" in verdict.diff_stats
        assert "lines_removed" in verdict.diff_stats

    def test_all_checks_pass_for_good_fix(self, guard):
        original = textwrap.dedent("""\
            import os

            def test_hello():
                assert True
        """)
        fixed = textwrap.dedent("""\
            import os
            import sys

            def test_hello():
                assert True

            def test_world():
                assert True
        """)
        verdict = guard.validate_fix("tests/test_example.py", original, fixed)
        assert verdict.safe is True
        assert len(verdict.checks_passed) >= 5  # All main checks


# ---------------------------------------------------------------------------
# validate_new_file tests
# ---------------------------------------------------------------------------


class TestValidateNewFile:
    """Tests for SafetyGuard.validate_new_file()."""

    def test_valid_new_file(self, guard):
        content = "def hello():\n    return 'world'\n"
        verdict = guard.validate_new_file("skills/new_skill.py", content)
        assert verdict.safe is True

    def test_empty_new_file_rejected(self, guard):
        verdict = guard.validate_new_file("test.py", "")
        assert verdict.safe is False

    def test_forbidden_location_rejected(self, guard):
        verdict = guard.validate_new_file(".git/hook", "content")
        assert verdict.safe is False

    def test_syntax_error_in_new_file(self, guard):
        verdict = guard.validate_new_file("test.py", "def foo(\n")
        assert verdict.safe is False

    def test_non_python_skips_syntax(self, guard):
        verdict = guard.validate_new_file("data.json", '{"key": "value"}')
        assert verdict.safe is True

    def test_oversized_new_file_rejected(self):
        guard = SafetyGuard("/tmp", max_file_size=50)
        verdict = guard.validate_new_file("test.py", "x = 1\n" * 100)
        assert verdict.safe is False


# ---------------------------------------------------------------------------
# Backup tests
# ---------------------------------------------------------------------------


class TestBackup:
    """Tests for backup creation and management."""

    def test_create_backup(self, guard, tmp_project):
        info = guard.create_backup("tests/test_example.py")
        assert info is not None
        assert info.original_path == "tests/test_example.py"
        assert os.path.exists(info.backup_path)
        assert info.file_size > 0

    def test_create_backup_nonexistent_file(self, guard):
        info = guard.create_backup("nonexistent.py")
        assert info is None

    def test_get_backup(self, guard, tmp_project):
        guard.create_backup("tests/test_example.py")
        info = guard.get_backup("tests/test_example.py")
        assert info is not None
        assert info.original_path == "tests/test_example.py"

    def test_get_backup_not_found(self, guard):
        info = guard.get_backup("nonexistent.py")
        assert info is None

    def test_list_backups_empty(self, guard):
        assert guard.list_backups() == []

    def test_list_backups_after_create(self, guard, tmp_project):
        guard.create_backup("tests/test_example.py")
        backups = guard.list_backups()
        assert len(backups) == 1


# ---------------------------------------------------------------------------
# Apply and rollback tests
# ---------------------------------------------------------------------------


class TestApplyAndRollback:
    """Tests for apply_fix() and rollback()."""

    def test_apply_fix(self, guard, tmp_project):
        new_content = "# Fixed\nx = 42\n"
        result = guard.apply_fix("tests/test_example.py", new_content)
        assert result is True

        # Verify content was written
        full_path = os.path.join(str(tmp_project), "tests/test_example.py")
        with open(full_path, "r", encoding="utf-8") as f:
            assert f.read() == new_content

    def test_apply_fix_creates_backup(self, guard, tmp_project):
        guard.apply_fix("tests/test_example.py", "new content\n")
        backup = guard.get_backup("tests/test_example.py")
        assert backup is not None

    def test_apply_fix_no_backup(self, guard, tmp_project):
        result = guard.apply_fix(
            "tests/test_example.py",
            "new content\n",
            create_backup=False,
        )
        assert result is True
        backup = guard.get_backup("tests/test_example.py")
        assert backup is None

    def test_rollback_restores_content(self, guard, tmp_project):
        full_path = os.path.join(str(tmp_project), "tests/test_example.py")

        # Read original
        with open(full_path, "r", encoding="utf-8") as f:
            original = f.read()

        # Apply fix
        guard.apply_fix("tests/test_example.py", "CHANGED\n")

        # Rollback
        result = guard.rollback("tests/test_example.py")
        assert result is True

        # Verify original restored
        with open(full_path, "r", encoding="utf-8") as f:
            restored = f.read()
        assert restored == original

    def test_rollback_no_backup(self, guard):
        result = guard.rollback("nonexistent.py")
        assert result is False

    def test_apply_creates_directories(self, guard, tmp_project):
        result = guard.apply_fix(
            "new_dir/new_file.py",
            "x = 1\n",
            create_backup=False,
        )
        assert result is True
        full_path = os.path.join(str(tmp_project), "new_dir/new_file.py")
        assert os.path.exists(full_path)


# ---------------------------------------------------------------------------
# Cleanup tests
# ---------------------------------------------------------------------------


class TestCleanup:
    """Tests for backup cleanup."""

    def test_cleanup_no_backups(self, guard):
        removed = guard.cleanup_backups()
        assert removed == 0

    def test_cleanup_preserves_recent(self, guard, tmp_project):
        guard.create_backup("tests/test_example.py")
        removed = guard.cleanup_backups(max_age_hours=1)
        assert removed == 0  # Just created, should be preserved


# ---------------------------------------------------------------------------
# Dangerous pattern detection tests
# ---------------------------------------------------------------------------


class TestDangerousPatterns:
    """Tests for _check_dangerous_patterns()."""

    def test_os_system_detected(self, guard):
        result = guard._check_dangerous_patterns("os.system('ls')")
        assert "os.system" in result

    def test_eval_detected(self, guard):
        result = guard._check_dangerous_patterns("eval(user_input)")
        assert "eval" in result

    def test_exec_detected(self, guard):
        result = guard._check_dangerous_patterns("exec(code)")
        assert "exec" in result

    def test_rmtree_detected(self, guard):
        result = guard._check_dangerous_patterns("shutil.rmtree(path)")
        assert "rmtree" in result

    def test_safe_code_no_warning(self, guard):
        result = guard._check_dangerous_patterns(
            "import os\nx = os.path.join('a', 'b')\n"
        )
        assert result == ""

    def test_subprocess_detected(self, guard):
        result = guard._check_dangerous_patterns("subprocess.call(['ls'])")
        assert "subprocess" in result

    def test_import_detected(self, guard):
        result = guard._check_dangerous_patterns("__import__('os')")
        assert "__import__" in result
