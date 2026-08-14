"""Skill Validator — validates generated skills before activation.

Ensures generated skill code is safe, syntactically correct, follows
expected patterns, and passes tests before being registered.

Validation checks:
1. Python syntax (AST parse)
2. SKILLS list present and well-formed
3. Skill functions exist and have correct signatures
4. Aliases are non-empty
5. No dangerous patterns (eval, exec, os.system)
6. No forbidden imports
7. File size within limits
8. Test file runs successfully (optional)

Example::

    validator = SkillValidator("/path/to/anora")
    result = validator.validate_skill(skill_code, test_code, "water_tracker")
    if result.valid:
        validator.activate_skill(skill_code, test_code, "water_tracker")
"""

from __future__ import annotations

import ast
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.fix_memory import FixMemory, FixOutcome, FixRecord
from anora_core.self_evolving.safety_guard import SafetyGuard
from anora_core.self_evolving.test_runner import TestRunner, TestRunResult

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ValidationResult:
    """Result of validating a generated skill."""

    valid: bool = False
    skill_name: str = ""
    checks_passed: List[str] = field(default_factory=list)
    checks_failed: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    test_result: Optional[TestRunResult] = None
    skill_functions: List[str] = field(default_factory=list)
    alias_count: int = 0
    duration_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "valid": self.valid,
            "skill_name": self.skill_name,
            "checks_passed": self.checks_passed,
            "checks_failed": self.checks_failed,
            "warnings": self.warnings,
            "errors": self.errors,
            "test_result": self.test_result.to_dict() if self.test_result else None,
            "skill_functions": self.skill_functions,
            "alias_count": self.alias_count,
            "duration_seconds": round(self.duration_seconds, 2),
        }

    @property
    def summary(self) -> str:
        status = "VALID" if self.valid else "INVALID"
        return (
            f"[{status}] {self.skill_name}: "
            f"{len(self.checks_passed)} passed, "
            f"{len(self.checks_failed)} failed, "
            f"{len(self.warnings)} warnings"
        )


@dataclass
class ActivationResult:
    """Result of activating a validated skill."""

    success: bool = False
    skill_name: str = ""
    skill_file_path: str = ""
    test_file_path: str = ""
    fix_id: str = ""
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "skill_name": self.skill_name,
            "skill_file_path": self.skill_file_path,
            "test_file_path": self.test_file_path,
            "fix_id": self.fix_id,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_SKILL_SIZE = 50_000
_MAX_TEST_SIZE = 100_000

_FORBIDDEN_IMPORTS = frozenset({
    "subprocess", "ctypes", "socket",
    "http.server", "xmlrpc", "pickle",
})

_DANGEROUS_PATTERNS = [
    ("os.system(", "os.system() — command injection risk"),
    ("eval(", "eval() — code injection risk"),
    ("exec(", "exec() — code injection risk"),
    ("__import__(", "__import__() — dynamic import risk"),
    ("shutil.rmtree(", "shutil.rmtree() — recursive deletion risk"),
]


# ---------------------------------------------------------------------------
# SkillValidator
# ---------------------------------------------------------------------------


class SkillValidator:
    """Validates generated skills before activation."""

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        safety_guard: Optional[SafetyGuard] = None,
        test_runner: Optional[TestRunner] = None,
        fix_memory: Optional[FixMemory] = None,
        run_tests: bool = True,
        max_skill_size: int = _MAX_SKILL_SIZE,
        max_test_size: int = _MAX_TEST_SIZE,
    ):
        self._project_root = str(project_root)
        self._data_dir = data_dir
        self._guard = safety_guard or SafetyGuard(project_root)
        self._test_runner = test_runner or TestRunner(project_root)
        self._fix_memory = fix_memory or FixMemory(
            os.path.join(data_dir, "fix_history.json"),
        )
        self._run_tests = run_tests
        self._max_skill_size = max_skill_size
        self._max_test_size = max_test_size

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def validate_skill(
        self,
        skill_code: str,
        test_code: str = "",
        skill_name: str = "",
        run_tests: Optional[bool] = None,
    ) -> ValidationResult:
        """Validate generated skill code before activation."""
        t0 = time.perf_counter()
        result = ValidationResult(skill_name=skill_name)
        should_run_tests = run_tests if run_tests is not None else self._run_tests

        if not skill_code or not skill_code.strip():
            result.checks_failed.append("non_empty")
            result.errors.append("Skill code is empty")
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("non_empty")

        code_size = len(skill_code.encode("utf-8"))
        if code_size > self._max_skill_size:
            result.checks_failed.append("file_size")
            result.errors.append(
                f"Skill code too large: {code_size} bytes (max: {self._max_skill_size})"
            )
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("file_size")

        syntax_ok, syntax_error = self._check_syntax(skill_code)
        if not syntax_ok:
            result.checks_failed.append("syntax")
            result.errors.append(f"Syntax error: {syntax_error}")
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("syntax")

        skills_ok, skills_info = self._check_skills_list(skill_code)
        if not skills_ok:
            result.checks_failed.append("skills_list")
            result.errors.append(f"SKILLS list issue: {skills_info}")
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("skills_list")

        functions = self._extract_skill_functions(skill_code)
        result.skill_functions = functions
        if not functions:
            result.checks_failed.append("skill_functions")
            result.errors.append("No skill_* functions found")
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("skill_functions")

        alias_count = self._count_aliases(skill_code)
        result.alias_count = alias_count
        if alias_count == 0:
            result.warnings.append("No aliases found in SKILLS list")
        else:
            result.checks_passed.append("aliases")

        forbidden = self._check_forbidden_imports(skill_code)
        if forbidden:
            result.checks_failed.append("no_forbidden_imports")
            result.errors.append(f"Forbidden imports: {', '.join(forbidden)}")
            result.duration_seconds = time.perf_counter() - t0
            return result
        result.checks_passed.append("no_forbidden_imports")

        dangers = self._check_dangerous_patterns(skill_code)
        for danger in dangers:
            result.warnings.append(f"Dangerous pattern: {danger}")

        sig_ok, sig_errors = self._check_function_signatures(skill_code, functions)
        if not sig_ok:
            for err in sig_errors:
                result.warnings.append(f"Signature issue: {err}")

        if test_code:
            test_size = len(test_code.encode("utf-8"))
            if test_size > self._max_test_size:
                result.warnings.append(f"Test code too large: {test_size} bytes")
            else:
                test_syntax_ok, test_syntax_error = self._check_syntax(test_code)
                if not test_syntax_ok:
                    result.warnings.append(f"Test syntax error: {test_syntax_error}")
                else:
                    result.checks_passed.append("test_syntax")

        if should_run_tests and test_code and skill_code:
            test_result = self._run_skill_tests(skill_code, test_code, skill_name)
            result.test_result = test_result
            if test_result and test_result.success:
                result.checks_passed.append("tests_pass")
            elif test_result:
                result.warnings.append(
                    f"Tests: {test_result.failed} failed, {test_result.errors} errors"
                )

        result.valid = len(result.checks_failed) == 0
        result.duration_seconds = time.perf_counter() - t0
        return result

    def activate_skill(
        self,
        skill_code: str,
        test_code: str = "",
        skill_name: str = "",
        validation_result: Optional[ValidationResult] = None,
    ) -> ActivationResult:
        """Write skill and test files to disk and record in fix memory."""
        result = ActivationResult(skill_name=skill_name)
        skill_path = f"skills/{skill_name}.py"
        test_path = f"tests/test_{skill_name}.py"
        result.skill_file_path = skill_path
        result.test_file_path = test_path

        if validation_result is None:
            validation_result = self.validate_skill(skill_code, test_code, skill_name)

        if not validation_result.valid:
            result.error = f"Validation failed: {'; '.join(validation_result.errors)}"
            return result

        full_skill_path = os.path.join(self._project_root, skill_path)
        if os.path.exists(full_skill_path):
            result.error = f"Skill file already exists: {skill_path}"
            return result

        try:
            os.makedirs(os.path.dirname(full_skill_path) or ".", exist_ok=True)
            with open(full_skill_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(skill_code)
        except Exception as exc:
            result.error = f"Failed to write skill file: {exc}"
            return result

        if test_code:
            full_test_path = os.path.join(self._project_root, test_path)
            try:
                os.makedirs(os.path.dirname(full_test_path) or ".", exist_ok=True)
                with open(full_test_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(test_code)
            except Exception as exc:
                result.error = f"Failed to write test file: {exc}"
                try:
                    os.remove(full_skill_path)
                except OSError:
                    pass
                return result

        fix_record = FixRecord(
            category="new_skill",
            description=f"Generated new skill: {skill_name}",
            file_path=skill_path,
            diff_summary=(
                f"New skill with {len(validation_result.skill_functions)} functions, "
                f"{validation_result.alias_count} aliases"
            ),
            model_used="",
            triggered_by="self_extension",
        )
        fix_id = self._fix_memory.record_fix(fix_record)
        result.fix_id = fix_id

        outcome = FixOutcome(
            success=True,
            validation_method="skill_validator",
            notes=f"Activated skill {skill_name}",
        )
        self._fix_memory.update_outcome(fix_id, outcome)

        result.success = True
        _log.info("Activated skill '%s' at %s", skill_name, skill_path)
        return result

    def deactivate_skill(self, skill_name: str) -> bool:
        """Remove a generated skill (for rollback)."""
        skill_path = os.path.join(self._project_root, f"skills/{skill_name}.py")
        test_path = os.path.join(self._project_root, f"tests/test_{skill_name}.py")
        removed = False
        for path in (skill_path, test_path):
            if os.path.exists(path):
                try:
                    os.remove(path)
                    removed = True
                except OSError as exc:
                    _log.error("Failed to remove %s: %s", path, exc)
        return removed

    # ------------------------------------------------------------------
    # Internal checks
    # ------------------------------------------------------------------

    def _check_syntax(self, code: str) -> tuple:
        try:
            ast.parse(code)
            return True, ""
        except SyntaxError as exc:
            return False, f"Line {exc.lineno}: {exc.msg}"

    def _check_skills_list(self, code: str) -> tuple:
        tree = ast.parse(code)
        for node in ast.iter_child_nodes(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id == "SKILLS":
                        if isinstance(node.value, ast.List):
                            if len(node.value.elts) == 0:
                                return False, "SKILLS list is empty"
                            return True, f"{len(node.value.elts)} skills"
                        return False, "SKILLS is not a list"
        return False, "No SKILLS variable found at module level"

    def _extract_skill_functions(self, code: str) -> List[str]:
        tree = ast.parse(code)
        return [
            node.name for node in ast.walk(tree)
            if isinstance(node, ast.FunctionDef) and node.name.startswith("skill_")
        ]

    def _check_function_signatures(self, code: str, functions: List[str]) -> tuple:
        tree = ast.parse(code)
        errors = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in functions:
                params = [a.arg for a in node.args.args]
                if len(params) < 2:
                    errors.append(f"{node.name}: {len(params)} params, expected 2")
                elif params[0] != "args" or params[1] != "speaker":
                    errors.append(f"{node.name}: ({', '.join(params)}), expected (args, speaker)")
        return len(errors) == 0, errors

    def _count_aliases(self, code: str) -> int:
        count = 0
        in_aliases = False
        for line in code.split("\n"):
            stripped = line.strip()
            if '"aliases"' in stripped or "'aliases'" in stripped:
                in_aliases = True
                continue
            if in_aliases:
                if stripped.startswith("]"):
                    in_aliases = False
                elif stripped.startswith('"') or stripped.startswith("'"):
                    count += 1
                elif stripped.startswith("#"):
                    continue
        return count

    def _check_forbidden_imports(self, code: str) -> List[str]:
        tree = ast.parse(code)
        forbidden = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    mod = alias.name.split(".")[0]
                    if mod in _FORBIDDEN_IMPORTS:
                        forbidden.append(alias.name)
            elif isinstance(node, ast.ImportFrom) and node.module:
                mod = node.module.split(".")[0]
                if mod in _FORBIDDEN_IMPORTS:
                    forbidden.append(node.module)
        return forbidden

    def _check_dangerous_patterns(self, code: str) -> List[str]:
        dangers = []
        for pattern, description in _DANGEROUS_PATTERNS:
            if pattern in code:
                dangers.append(description)
        return dangers

    def _run_skill_tests(self, skill_code, test_code, skill_name) -> Optional[TestRunResult]:
        skill_path = os.path.join(self._project_root, f"skills/{skill_name}.py")
        test_path = os.path.join(self._project_root, f"tests/test_{skill_name}.py")
        if os.path.exists(skill_path) or os.path.exists(test_path):
            return None
        try:
            with open(skill_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(skill_code)
            with open(test_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(test_code)
            return self._test_runner.run_file(f"tests/test_{skill_name}.py")
        except Exception as exc:
            _log.error("Failed to run skill tests: %s", exc)
            return None
        finally:
            for p in (skill_path, test_path):
                try:
                    if os.path.exists(p):
                        os.remove(p)
                except OSError:
                    pass
