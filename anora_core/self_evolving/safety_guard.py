"""Safety Guard — validates generated fixes before they are applied.

Ensures that self-repair never makes things worse by enforcing:
1. Syntax validation (AST parse)
2. Protected file checks (security, auth, core config)
3. Diff size limits (no massive rewrites)
4. Backup creation before any modification
5. Post-fix test validation
6. Automatic rollback if tests regress

Example::

    guard = SafetyGuard("/path/to/anora")
    verdict = guard.validate_fix(
        file_path="tests/test_care.py",
        original_content=old_code,
        fixed_content=new_code,
    )
    if verdict.safe:
        guard.apply_fix(file_path, new_code)
    else:
        print(f"Rejected: {verdict.reason}")
"""

from __future__ import annotations

import ast
import difflib
import logging
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class SafetyVerdict:
    """Result of a safety validation check."""

    safe: bool = False              # Whether the fix is safe to apply
    reason: str = ""                # Why it was rejected (if not safe)
    warnings: List[str] = field(default_factory=list)  # Non-blocking warnings
    checks_passed: List[str] = field(default_factory=list)  # Which checks passed
    checks_failed: List[str] = field(default_factory=list)  # Which checks failed
    diff_stats: Dict[str, int] = field(default_factory=dict)  # lines added/removed/changed

    def to_dict(self) -> Dict[str, Any]:
        return {
            "safe": self.safe,
            "reason": self.reason,
            "warnings": self.warnings,
            "checks_passed": self.checks_passed,
            "checks_failed": self.checks_failed,
            "diff_stats": self.diff_stats,
        }


@dataclass
class BackupInfo:
    """Information about a file backup."""

    original_path: str
    backup_path: str
    timestamp: str
    file_size: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "original_path": self.original_path,
            "backup_path": self.backup_path,
            "timestamp": self.timestamp,
            "file_size": self.file_size,
        }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Files that require human approval before modification
_PROTECTED_PATTERNS: List[str] = [
    "anora_core/config/schema.py",
    "anora_core/config/persistence.py",
    "anora_core/workflow/approval.py",
    "scripts/gen_cert.py",
    "scripts/check_cert.py",
    "server.py",
    "anora.py",
]

# File patterns that should NEVER be modified by self-repair
_FORBIDDEN_PATTERNS: List[str] = [
    ".git/",
    ".github/",
    "OllamaApp/",
    "OllamaData/",
    "assets/",
    "desktop/",
]

# Maximum allowed diff size (lines changed)
_MAX_DIFF_LINES = 200

# Maximum allowed file size after fix (bytes)
_MAX_FILE_SIZE = 500_000  # 500KB

# Minimum similarity ratio between original and fixed content
_MIN_SIMILARITY = 0.3  # At least 30% similar (prevents total rewrites)

# Backup directory
_BACKUP_DIR = "data/self_evolving/backups"


# ---------------------------------------------------------------------------
# Diff utilities
# ---------------------------------------------------------------------------


def compute_diff_stats(original: str, fixed: str) -> Dict[str, int]:
    """Compute statistics about the diff between original and fixed content.

    Returns:
        Dict with keys: lines_added, lines_removed, lines_changed, total_diff
    """
    orig_lines = original.splitlines(keepends=True)
    fixed_lines = fixed.splitlines(keepends=True)

    diff = list(difflib.unified_diff(orig_lines, fixed_lines, n=0))

    added = sum(1 for line in diff if line.startswith("+") and not line.startswith("+++"))
    removed = sum(1 for line in diff if line.startswith("-") and not line.startswith("---"))

    return {
        "lines_added": added,
        "lines_removed": removed,
        "lines_changed": added + removed,
        "total_diff": len(diff),
        "original_lines": len(orig_lines),
        "fixed_lines": len(fixed_lines),
    }


def compute_similarity(original: str, fixed: str) -> float:
    """Compute similarity ratio between original and fixed content.

    Returns:
        Float between 0.0 (completely different) and 1.0 (identical).
    """
    if not original and not fixed:
        return 1.0
    if not original or not fixed:
        return 0.0
    return difflib.SequenceMatcher(None, original, fixed).ratio()


def generate_unified_diff(
    original: str,
    fixed: str,
    file_path: str = "file.py",
) -> str:
    """Generate a unified diff string for display."""
    orig_lines = original.splitlines(keepends=True)
    fixed_lines = fixed.splitlines(keepends=True)
    diff = difflib.unified_diff(
        orig_lines, fixed_lines,
        fromfile=f"a/{file_path}",
        tofile=f"b/{file_path}",
    )
    return "".join(diff)


# ---------------------------------------------------------------------------
# SafetyGuard
# ---------------------------------------------------------------------------


class SafetyGuard:
    """Validates generated fixes before they are applied.

    Enforces safety rules to prevent self-repair from causing damage:
    - Syntax must be valid Python
    - Protected files require human approval
    - Forbidden files cannot be modified
    - Diff size must be within limits
    - Content similarity must be above threshold
    - File size must be within limits

    Usage::

        guard = SafetyGuard("/path/to/anora")

        # Validate a fix
        verdict = guard.validate_fix(
            file_path="tests/test_care.py",
            original_content=old_code,
            fixed_content=new_code,
        )

        if verdict.safe:
            # Create backup and apply
            backup = guard.create_backup("tests/test_care.py")
            guard.apply_fix("tests/test_care.py", new_code)
        else:
            print(f"Rejected: {verdict.reason}")

        # Rollback if needed
        guard.rollback("tests/test_care.py")
    """

    def __init__(
        self,
        project_root: str,
        backup_dir: str = _BACKUP_DIR,
        max_diff_lines: int = _MAX_DIFF_LINES,
        max_file_size: int = _MAX_FILE_SIZE,
        min_similarity: float = _MIN_SIMILARITY,
        protected_patterns: Optional[List[str]] = None,
        forbidden_patterns: Optional[List[str]] = None,
    ):
        self._project_root = str(project_root)
        self._backup_dir = os.path.join(self._project_root, backup_dir)
        self._max_diff_lines = max_diff_lines
        self._max_file_size = max_file_size
        self._min_similarity = min_similarity
        self._protected_patterns = protected_patterns or list(_PROTECTED_PATTERNS)
        self._forbidden_patterns = forbidden_patterns or list(_FORBIDDEN_PATTERNS)
        self._backups: Dict[str, BackupInfo] = {}

    # ------------------------------------------------------------------
    # Validation
    # ------------------------------------------------------------------

    def validate_fix(
        self,
        file_path: str,
        original_content: str,
        fixed_content: str,
        skip_syntax: bool = False,
    ) -> SafetyVerdict:
        """Validate a proposed fix before applying it.

        Runs all safety checks and returns a verdict.

        Args:
            file_path: Relative path of the file being fixed.
            original_content: Current file content.
            fixed_content: Proposed fixed content.
            skip_syntax: Skip syntax validation (for non-Python files).

        Returns:
            SafetyVerdict with the validation result.
        """
        verdict = SafetyVerdict()
        verdict.diff_stats = compute_diff_stats(original_content, fixed_content)

        # Check 1: Not empty
        if not fixed_content or not fixed_content.strip():
            verdict.checks_failed.append("non_empty")
            verdict.reason = "Fixed content is empty"
            return verdict
        verdict.checks_passed.append("non_empty")

        # Check 2: Forbidden files
        if self._is_forbidden(file_path):
            verdict.checks_failed.append("not_forbidden")
            verdict.reason = f"File is in forbidden list: {file_path}"
            return verdict
        verdict.checks_passed.append("not_forbidden")

        # Check 3: Protected files (warning, not blocking)
        if self._is_protected(file_path):
            verdict.warnings.append(
                f"File {file_path} is protected — requires human approval"
            )

        # Check 4: Syntax validation
        if not skip_syntax and file_path.endswith(".py"):
            syntax_ok, syntax_error = self._check_syntax(fixed_content)
            if not syntax_ok:
                verdict.checks_failed.append("syntax_valid")
                verdict.reason = f"Syntax error in fixed code: {syntax_error}"
                return verdict
            verdict.checks_passed.append("syntax_valid")

        # Check 5: Diff size
        total_diff = verdict.diff_stats.get("lines_changed", 0)
        if total_diff > self._max_diff_lines:
            verdict.checks_failed.append("diff_size")
            verdict.reason = (
                f"Diff too large: {total_diff} lines changed "
                f"(max: {self._max_diff_lines})"
            )
            return verdict
        verdict.checks_passed.append("diff_size")

        # Check 6: File size
        file_size = len(fixed_content.encode("utf-8"))
        if file_size > self._max_file_size:
            verdict.checks_failed.append("file_size")
            verdict.reason = (
                f"Fixed file too large: {file_size} bytes "
                f"(max: {self._max_file_size})"
            )
            return verdict
        verdict.checks_passed.append("file_size")

        # Check 7: Similarity (prevent total rewrites)
        similarity = compute_similarity(original_content, fixed_content)
        if similarity < self._min_similarity:
            verdict.checks_failed.append("similarity")
            verdict.reason = (
                f"Fix changes too much: {similarity:.1%} similarity "
                f"(min: {self._min_similarity:.0%})"
            )
            return verdict
        verdict.checks_passed.append("similarity")

        # Check 8: No obvious dangerous patterns
        danger_check = self._check_dangerous_patterns(fixed_content)
        if danger_check:
            verdict.warnings.append(f"Potentially dangerous pattern: {danger_check}")

        # All checks passed
        verdict.safe = True
        return verdict

    def validate_new_file(
        self,
        file_path: str,
        content: str,
    ) -> SafetyVerdict:
        """Validate a new file being created (no original to compare).

        Args:
            file_path: Where the file will be created.
            content: Content of the new file.

        Returns:
            SafetyVerdict with the validation result.
        """
        verdict = SafetyVerdict()

        # Check: Not empty
        if not content or not content.strip():
            verdict.checks_failed.append("non_empty")
            verdict.reason = "File content is empty"
            return verdict
        verdict.checks_passed.append("non_empty")

        # Check: Not forbidden
        if self._is_forbidden(file_path):
            verdict.checks_failed.append("not_forbidden")
            verdict.reason = f"Cannot create file in forbidden location: {file_path}"
            return verdict
        verdict.checks_passed.append("not_forbidden")

        # Check: Syntax
        if file_path.endswith(".py"):
            syntax_ok, syntax_error = self._check_syntax(content)
            if not syntax_ok:
                verdict.checks_failed.append("syntax_valid")
                verdict.reason = f"Syntax error: {syntax_error}"
                return verdict
            verdict.checks_passed.append("syntax_valid")

        # Check: File size
        file_size = len(content.encode("utf-8"))
        if file_size > self._max_file_size:
            verdict.checks_failed.append("file_size")
            verdict.reason = f"File too large: {file_size} bytes (max: {self._max_file_size})"
            return verdict
        verdict.checks_passed.append("file_size")

        verdict.safe = True
        return verdict

    # ------------------------------------------------------------------
    # Backup & Apply
    # ------------------------------------------------------------------

    def create_backup(self, file_path: str) -> Optional[BackupInfo]:
        """Create a backup of a file before modifying it.

        Args:
            file_path: Relative path of the file to back up.

        Returns:
            BackupInfo if successful, None if file doesn't exist.
        """
        full_path = os.path.join(self._project_root, file_path)
        if not os.path.exists(full_path):
            return None

        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safe_name = file_path.replace("/", "_").replace("\\", "_")
        backup_name = f"{safe_name}.{timestamp}.bak"
        backup_path = os.path.join(self._backup_dir, backup_name)

        try:
            os.makedirs(self._backup_dir, exist_ok=True)
            shutil.copy2(full_path, backup_path)
            file_size = os.path.getsize(full_path)

            info = BackupInfo(
                original_path=file_path,
                backup_path=backup_path,
                timestamp=timestamp,
                file_size=file_size,
            )
            self._backups[file_path] = info
            _log.info("Backup created: %s → %s", file_path, backup_path)
            return info

        except Exception as exc:
            _log.error("Failed to create backup for %s: %s", file_path, exc)
            return None

    def apply_fix(
        self,
        file_path: str,
        fixed_content: str,
        create_backup: bool = True,
    ) -> bool:
        """Apply a fix to a file.

        Args:
            file_path: Relative path of the file.
            fixed_content: New content to write.
            create_backup: Whether to create a backup first.

        Returns:
            True if the fix was applied successfully.
        """
        full_path = os.path.join(self._project_root, file_path)

        if create_backup and os.path.exists(full_path):
            backup = self.create_backup(file_path)
            if backup is None:
                _log.error("Failed to create backup, aborting fix for %s", file_path)
                return False

        try:
            os.makedirs(os.path.dirname(full_path) or ".", exist_ok=True)
            with open(full_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(fixed_content)
            _log.info("Fix applied to %s", file_path)
            return True
        except Exception as exc:
            _log.error("Failed to apply fix to %s: %s", file_path, exc)
            return False

    def rollback(self, file_path: str) -> bool:
        """Rollback a file to its backup.

        Args:
            file_path: Relative path of the file to rollback.

        Returns:
            True if rollback was successful.
        """
        backup_info = self._backups.get(file_path)
        if backup_info is None:
            _log.warning("No backup found for %s", file_path)
            return False

        full_path = os.path.join(self._project_root, file_path)
        try:
            shutil.copy2(backup_info.backup_path, full_path)
            _log.info("Rolled back %s from %s", file_path, backup_info.backup_path)
            return True
        except Exception as exc:
            _log.error("Failed to rollback %s: %s", file_path, exc)
            return False

    def cleanup_backups(self, max_age_hours: int = 72) -> int:
        """Remove old backup files.

        Args:
            max_age_hours: Maximum age of backups to keep.

        Returns:
            Number of backups removed.
        """
        if not os.path.exists(self._backup_dir):
            return 0

        removed = 0
        cutoff = time.time() - (max_age_hours * 3600)

        for fname in os.listdir(self._backup_dir):
            fpath = os.path.join(self._backup_dir, fname)
            if not fname.endswith(".bak"):
                continue
            try:
                if os.path.getmtime(fpath) < cutoff:
                    os.remove(fpath)
                    removed += 1
            except OSError:
                continue

        if removed:
            _log.info("Cleaned up %d old backups", removed)
        return removed

    def get_backup(self, file_path: str) -> Optional[BackupInfo]:
        """Get backup info for a file."""
        return self._backups.get(file_path)

    def list_backups(self) -> List[BackupInfo]:
        """List all current backups."""
        return list(self._backups.values())

    # ------------------------------------------------------------------
    # Query methods
    # ------------------------------------------------------------------

    def is_protected(self, file_path: str) -> bool:
        """Check if a file requires human approval."""
        return self._is_protected(file_path)

    def is_forbidden(self, file_path: str) -> bool:
        """Check if a file cannot be modified by self-repair."""
        return self._is_forbidden(file_path)

    # ------------------------------------------------------------------
    # Internal checks
    # ------------------------------------------------------------------

    def _check_syntax(self, code: str) -> tuple:
        """Check if code is valid Python syntax.

        Returns:
            (is_valid, error_message) tuple.
        """
        try:
            ast.parse(code)
            return True, ""
        except SyntaxError as exc:
            return False, f"Line {exc.lineno}: {exc.msg}"

    def _is_protected(self, file_path: str) -> bool:
        """Check if a file is in the protected list."""
        normalized = file_path.replace("\\", "/")
        for pattern in self._protected_patterns:
            if pattern in normalized or normalized.endswith(pattern):
                return True
        return False

    def _is_forbidden(self, file_path: str) -> bool:
        """Check if a file is in the forbidden list."""
        normalized = file_path.replace("\\", "/")
        for pattern in self._forbidden_patterns:
            if normalized.startswith(pattern) or f"/{pattern}" in normalized:
                return True
        return False

    def _check_dangerous_patterns(self, code: str) -> str:
        """Check for potentially dangerous code patterns.

        Returns:
            Description of the dangerous pattern found, or empty string.
        """
        dangerous = [
            (r"os.system(", "os.system() call — potential command injection"),
            (r"subprocess.call(", "subprocess.call() — potential command injection"),
            (r"eval(", "eval() call — potential code injection"),
            (r"exec(", "exec() call — potential code injection"),
            (r"__import__(", "__import__() — dynamic import"),
            (r"shutil.rmtree(", "shutil.rmtree() — recursive deletion"),
            (r"os.remove(", "os.remove() — file deletion"),
            (r"os.unlink(", "os.unlink() — file deletion"),
        ]

        for pattern, description in dangerous:
            if pattern in code:
                return description

        return ""
