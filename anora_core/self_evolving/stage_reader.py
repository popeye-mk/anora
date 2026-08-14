"""Stage Reader — reads implementation steps from the brainstorm plan.

Parses BRAINSTORM-STAGED-PLAN-v2.txt (or any stage plan file) and
structures the steps for EvolutionCoordinator to implement.

Example::

    reader = StageReader("docs/BRAINSTORM-STAGED-PLAN-v2.txt")
    step = reader.get_step("F.1")
    if step:
        print(f"Step {step.step_id}: {step.title}")
        print(f"Files to create: {step.files_to_create}")

    pending = reader.list_pending_steps("K")
    for s in pending:
        print(f"  {s.step_id}: {s.title} {'✅' if s.done else '❌'}")
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class StageStep:
    """A single implementation step from the brainstorm plan."""

    step_id: str = ""              # e.g. "F.1", "K.3"
    title: str = ""                # e.g. "Create camera.py"
    description: str = ""          # Full text of the step
    files_to_create: List[str] = field(default_factory=list)
    files_to_modify: List[str] = field(default_factory=list)
    tests_to_write: List[str] = field(default_factory=list)
    skill_aliases: Dict[str, List[str]] = field(default_factory=dict)
    config_keys: Dict[str, Any] = field(default_factory=dict)
    done: bool = False             # ✅ DONE marker present?

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "title": self.title,
            "description": self.description,
            "files_to_create": self.files_to_create,
            "files_to_modify": self.files_to_modify,
            "tests_to_write": self.tests_to_write,
            "skill_aliases": self.skill_aliases,
            "config_keys": self.config_keys,
            "done": self.done,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "StageStep":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


# ---------------------------------------------------------------------------
# StageReader
# ---------------------------------------------------------------------------


class StageReader:
    """Reads implementation steps from BRAINSTORM-STAGED-PLAN-v2.txt
    and structures them for EvolutionCoordinator.

    Args:
        plan_path: Path to the brainstorm plan file.
    """

    def __init__(self, plan_path: str = "docs/BRAINSTORM-STAGED-PLAN-v2.txt"):
        self._plan_path = plan_path
        self._content: Optional[str] = None
        self._steps_cache: Optional[Dict[str, StageStep]] = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_step(self, step_id: str) -> Optional[StageStep]:
        """Parse a specific step from the plan.

        Supports standard IDs (``F.1``, ``K1.1``), extended prefixes
        (``E+0.1``, ``E++6.1``), and suffixed IDs (``E+0.8a``,
        ``E+8.4c-alt``).

        Args:
            step_id: Step identifier like "F.1", "K1.1", "E++6.1".

        Returns:
            StageStep if found, None otherwise.
        """
        steps = self._parse_all_steps()
        # Normalize step_id: accept "F1", "F.1", "f.1", "f1"
        normalized = self._normalize_step_id(step_id)
        return steps.get(normalized)

    def list_pending_steps(self, stage: str = "") -> List[StageStep]:
        """Return all steps that are NOT marked DONE.

        Args:
            stage: Optional stage prefix to filter (e.g. "F", "K",
                   "E+", "E++").  If empty, returns all pending steps.

        Returns:
            List of pending StageStep objects.
        """
        steps = self._parse_all_steps()
        pending = []
        for step_id, step in sorted(steps.items()):
            if step.done:
                continue
            if stage and not step_id.upper().startswith(stage.upper()):
                continue
            pending.append(step)
        return pending

    def list_all_steps(self, stage: str = "") -> List[StageStep]:
        """Return all steps, optionally filtered by stage.

        Args:
            stage: Optional stage letter to filter.

        Returns:
            List of all StageStep objects.
        """
        steps = self._parse_all_steps()
        result = []
        for step_id, step in sorted(steps.items()):
            if stage and not step_id.upper().startswith(stage.upper()):
                continue
            result.append(step)
        return result

    def mark_done(self, step_id: str) -> bool:
        """Add ✅ DONE marker to the plan file for this step.

        Args:
            step_id: Step identifier to mark as done.

        Returns:
            True if the step was found and marked.
        """
        normalized = self._normalize_step_id(step_id)
        content = self._load_content()
        if not content:
            return False

        # Find the step header line and add ✅ DONE
        # Pattern: "  F.1  " or "  K1.1  " at start of line
        patterns = [
            # Match "  K1.1  Title" or "  F.1  Title"
            rf"^(\s*{re.escape(normalized)}[\s.]+)(.*)$",
            # Also try without dots: "K11" for "K1.1"
            rf"^(\s*{re.escape(step_id)}[\s.]+)(.*)$",
        ]

        modified = False
        lines = content.split("\n")
        for i, line in enumerate(lines):
            for pattern in patterns:
                match = re.match(pattern, line, re.IGNORECASE)
                if match and "✅" not in line and "DONE" not in line.upper():
                    lines[i] = line.rstrip() + "  ✅ DONE"
                    modified = True
                    break
            if modified:
                break

        if modified:
            try:
                with open(self._plan_path, "w", encoding="utf-8") as f:
                    f.write("\n".join(lines))
                # Clear cache
                self._content = None
                self._steps_cache = None
                _log.info("Marked step %s as DONE", step_id)
                return True
            except Exception as exc:
                _log.error("Failed to mark step %s as done: %s", step_id, exc)
                return False

        _log.warning("Step %s not found in plan file", step_id)
        return False

    # ------------------------------------------------------------------
    # Parsing
    # ------------------------------------------------------------------

    def _load_content(self) -> str:
        """Load plan file content (cached)."""
        if self._content is not None:
            return self._content

        try:
            if not os.path.isfile(self._plan_path):
                _log.warning("Plan file not found: %s", self._plan_path)
                return ""
            with open(self._plan_path, "r", encoding="utf-8") as f:
                self._content = f.read()
            return self._content
        except Exception as exc:
            _log.error("Failed to read plan file: %s", exc)
            return ""

    def _parse_all_steps(self) -> Dict[str, StageStep]:
        """Parse all steps from the plan file."""
        if self._steps_cache is not None:
            return self._steps_cache

        content = self._load_content()
        if not content:
            self._steps_cache = {}
            return self._steps_cache

        steps: Dict[str, StageStep] = {}

        # Split into sections by step headers
        # Pattern matches lines like:
        #   "  K1.1  Create EvolutionScheduler"
        #   "  F.1  Create camera.py"
        #   "K5.1  Create ConfidenceGuard"
        #   "  E+0.1 Fix eval script"
        #   "  E++6.1 Add eval cases"
        #   "  E+0.8a Index knowledge_base.db"
        #   "  E+8.4c-alt If NOT met..."
        step_pattern = re.compile(
            r"^\s*([A-Z]\+{0,2}\d*\.?\d+[a-z]?(?:-[a-z]+)?)\s+(.+?)(?:\s*✅\s*DONE)?\s*$",
            re.MULTILINE,
        )

        matches = list(step_pattern.finditer(content))

        for idx, match in enumerate(matches):
            step_id = self._normalize_step_id(match.group(1))
            title = match.group(2).strip()
            done = "✅" in match.group(0) or "DONE" in match.group(0).upper()

            # Extract description: text between this match and the next
            start = match.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(content)
            description = content[start:end].strip()

            # Parse structured info from description
            step = StageStep(
                step_id=step_id,
                title=title,
                description=description,
                done=done,
            )

            # Extract files to create
            step.files_to_create = self._extract_file_paths(
                description, patterns=["Create", "create", "Add file"]
            )

            # Extract files to modify
            step.files_to_modify = self._extract_file_paths(
                description, patterns=["Modify", "modify", "Update", "update", "Wire", "wire", "Extend", "extend"]
            )

            # Extract test files
            step.tests_to_write = self._extract_test_files(description)

            # Extract config keys
            step.config_keys = self._extract_config_keys(description)

            steps[step_id] = step

        self._steps_cache = steps
        return steps

    # ------------------------------------------------------------------
    # Extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_step_id(step_id: str) -> str:
        """Normalize step ID to consistent format.

        Handles standard IDs (``K1.1``, ``F.1``) as well as extended
        prefixes (``E+0.1``, ``E++6.1``, ``E+0.8a``, ``E+8.4c-alt``).
        """
        # Remove whitespace
        sid = step_id.strip().upper()

        # Match extended prefixes: E+X.Y[a-z][-suffix] or E++X.Y[a-z][-suffix]
        ext_match = re.match(
            r"^([A-Z]\+{1,2})(\d+)\.(\d+)([A-Z])?(-[A-Z]+)?$", sid
        )
        if ext_match:
            prefix = ext_match.group(1)       # e.g. "E+" or "E++"
            num1 = ext_match.group(2)          # e.g. "0", "7", "8"
            num2 = ext_match.group(3)          # e.g. "1", "8"
            suffix = (ext_match.group(4) or "").lower()
            dash = (ext_match.group(5) or "").lower()
            return f"{prefix}{num1}.{num2}{suffix}{dash}"

        # Extended prefix without dot: E+01 -> E+0.1, E++61 -> E++6.1
        ext_nodot = re.match(
            r"^([A-Z]\+{1,2})(\d)(\d+)([A-Z])?(-[A-Z]+)?$", sid
        )
        if ext_nodot:
            prefix = ext_nodot.group(1)
            num1 = ext_nodot.group(2)
            num2 = ext_nodot.group(3)
            suffix = (ext_nodot.group(4) or "").lower()
            dash = (ext_nodot.group(5) or "").lower()
            return f"{prefix}{num1}.{num2}{suffix}{dash}"

        # Extended prefix single digit: E+1 -> E+.1
        ext_single = re.match(
            r"^([A-Z]\+{1,2})(\d)([A-Z])?(-[A-Z]+)?$", sid
        )
        if ext_single:
            prefix = ext_single.group(1)
            num1 = ext_single.group(2)
            suffix = (ext_single.group(3) or "").lower()
            dash = (ext_single.group(4) or "").lower()
            return f"{prefix}.{num1}{suffix}{dash}"

        # Standard format: letter + digits (e.g. K11 -> K1.1, F1 -> F.1)
        match = re.match(r"^([A-Z])(\d+)\.?(\d+)?([A-Z])?(-[A-Z]+)?$", sid)
        if match:
            letter = match.group(1)
            num1 = match.group(2)
            num2 = match.group(3)
            suffix = (match.group(4) or "").lower()
            dash = (match.group(5) or "").lower()
            if num2:
                return f"{letter}{num1}.{num2}{suffix}{dash}"
            return f"{letter}.{num1}{suffix}{dash}"
        return sid

    @staticmethod
    def _extract_file_paths(text: str, patterns: Optional[List[str]] = None) -> List[str]:
        """Extract file paths mentioned in the text."""
        paths = []
        # Match common Python/config file paths
        path_pattern = re.compile(
            r"(?:^|\s|['\"`])"
            r"((?:anora_core|skills|tests|data|docs|scripts|runtime)"
            r"/[a-zA-Z0-9_/]+\.[a-zA-Z]+)"
            r"(?:\s|['\"`]|$)",
        )
        for match in path_pattern.finditer(text):
            path = match.group(1)
            if path not in paths:
                paths.append(path)
        return paths

    @staticmethod
    def _extract_test_files(text: str) -> List[str]:
        """Extract test file paths from the text."""
        tests = []
        test_pattern = re.compile(r"tests/test_[a-zA-Z0-9_]+\.py")
        for match in test_pattern.finditer(text):
            path = match.group(0)
            if path not in tests:
                tests.append(path)
        return tests

    @staticmethod
    def _extract_config_keys(text: str) -> Dict[str, Any]:
        """Extract config keys from JSON blocks in the text."""
        config = {}
        # Find JSON-like blocks
        json_pattern = re.compile(r"\{[^{}]+\}", re.DOTALL)
        for match in json_pattern.finditer(text):
            try:
                block = match.group(0)
                # Try to parse as JSON
                parsed = __import__("json").loads(block)
                if isinstance(parsed, dict):
                    config.update(parsed)
            except (ValueError, TypeError):
                continue
        return config

    def reload(self) -> None:
        """Force reload of the plan file."""
        self._content = None
        self._steps_cache = None
