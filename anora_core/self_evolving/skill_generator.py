"""Skill Generator — generates new skill files from natural language descriptions.

Takes a user request like "I want a skill that tracks my water intake" and
produces:
1. A complete skill Python file with SKILLS list for auto_discover
2. Multilingual aliases (EN / NL / FR)
3. A matching test file

Uses CodeGenerator (Phase 3) for LLM-based code generation and
SelfAwareness (Phase 1) to avoid duplicating existing skills.

Example::

    gen = SkillGenerator("/path/to/anora")
    result = gen.generate_skill(
        description="Track daily water intake with add/show/reset commands",
        skill_name="water_tracker",
    )
    if result.success:
        print(result.skill_code)
        print(result.test_code)
"""

from __future__ import annotations

import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.code_generator import (
    CodeGenerator,
    Complexity,
    GenerationResult,
)
from anora_core.self_evolving.self_awareness import SelfAwareness

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class SkillSpec:
    """Parsed specification for a new skill."""

    name: str = ""                  # Skill name (e.g. "water_tracker")
    description: str = ""           # What the skill does
    commands: List[str] = field(default_factory=list)  # Sub-commands (add, show, reset)
    aliases_en: List[str] = field(default_factory=list)  # English aliases
    aliases_nl: List[str] = field(default_factory=list)  # Dutch aliases
    aliases_fr: List[str] = field(default_factory=list)  # French aliases
    data_storage: str = "json"      # "json", "sqlite", "memory"
    needs_approval: bool = False    # Whether actions need user approval
    category: str = "general"       # Skill category for organization

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "commands": self.commands,
            "aliases_en": self.aliases_en,
            "aliases_nl": self.aliases_nl,
            "aliases_fr": self.aliases_fr,
            "data_storage": self.data_storage,
            "needs_approval": self.needs_approval,
            "category": self.category,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "SkillSpec":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class SkillGenerationResult:
    """Result of a skill generation attempt."""

    success: bool = False
    skill_name: str = ""            # e.g. "water_tracker"
    skill_file_path: str = ""       # e.g. "skills/water_tracker.py"
    test_file_path: str = ""        # e.g. "tests/test_water_tracker.py"
    skill_code: str = ""            # Generated skill source code
    test_code: str = ""             # Generated test source code
    spec: Optional[SkillSpec] = None  # Parsed specification
    model_used: str = ""            # Which model generated the code
    model_tier: str = ""            # fast / code / api
    duration_seconds: float = 0.0   # Total generation time
    error: str = ""                 # Error message if failed
    similar_skills: List[str] = field(default_factory=list)  # Existing similar skills
    generation_attempts: int = 0    # How many attempts were made

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "skill_name": self.skill_name,
            "skill_file_path": self.skill_file_path,
            "test_file_path": self.test_file_path,
            "skill_code_length": len(self.skill_code),
            "test_code_length": len(self.test_code),
            "spec": self.spec.to_dict() if self.spec else None,
            "model_used": self.model_used,
            "model_tier": self.model_tier,
            "duration_seconds": round(self.duration_seconds, 2),
            "error": self.error,
            "similar_skills": self.similar_skills,
            "generation_attempts": self.generation_attempts,
        }


# ---------------------------------------------------------------------------
# Prompt templates
# ---------------------------------------------------------------------------

_SPEC_PROMPT = """\
You are a skill specification assistant for Anora, a voice-controlled AI assistant.

The user wants a new skill. Parse their request into a structured specification.

## User Request
{description}

## Existing Skills (do NOT duplicate these)
{existing_skills}

## Instructions
1. Choose a clear, snake_case skill name (e.g. "water_tracker", "habit_log").
2. Identify the sub-commands (e.g. add, show, reset, delete).
3. Generate aliases in English, Dutch, and French for each sub-command.
4. Determine if data storage is needed (json for simple, sqlite for complex).
5. Determine if user approval is needed for destructive actions.

## Response Format
Return EXACTLY this format (no extra text):

SKILL_NAME: <snake_case_name>
DESCRIPTION: <one-line description>
COMMANDS: <comma-separated list of sub-commands>
ALIASES_EN: <comma-separated English aliases>
ALIASES_NL: <comma-separated Dutch aliases>
ALIASES_FR: <comma-separated French aliases>
DATA_STORAGE: <json|sqlite|memory>
NEEDS_APPROVAL: <true|false>
CATEGORY: <general|health|productivity|entertainment|home|network>
"""

_SKILL_CODE_PROMPT = """\
You are a Python code generator for Anora, a voice-controlled AI assistant.

Generate a complete skill module file based on this specification.

## Skill Specification
- Name: {name}
- Description: {description}
- Commands: {commands}
- English aliases: {aliases_en}
- Dutch aliases: {aliases_nl}
- French aliases: {aliases_fr}
- Data storage: {data_storage}
- Needs approval: {needs_approval}

## Existing Skill Example (follow this pattern EXACTLY)
```python
\"\"\"Example skill module.\"\"\"

from __future__ import annotations

import json
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_DATA_PATH = "data/skills/example.json"


def _rt():
    \"\"\"Lazy import to avoid circular dependency at import time.\"\"\"
    import anora
    return anora


def _load_data():
    if not os.path.exists(_DATA_PATH):
        return {{}}
    with open(_DATA_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _save_data(data):
    os.makedirs(os.path.dirname(_DATA_PATH), exist_ok=True)
    with open(_DATA_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def skill_example_add(args, speaker):
    rt = _rt()
    if not args or not args.strip():
        return rt.CommandResult(False, "Please provide something to add.")
    # ... logic ...
    return rt.CommandResult(True, "Added successfully.")


def skill_example_show(args, speaker):
    del args, speaker
    rt = _rt()
    # ... logic ...
    return rt.CommandResult(True, "Here are your items.")


SKILLS = [
    {{
        "name": "example_add",
        "fn": skill_example_add,
        "aliases": [
            # English
            "add example", "new example",
            # Dutch
            "voeg voorbeeld toe",
            # French
            "ajouter exemple",
        ],
    }},
    {{
        "name": "example_show",
        "fn": skill_example_show,
        "aliases": [
            # English
            "show examples", "list examples",
            # Dutch
            "toon voorbeelden",
            # French
            "montrer exemples",
        ],
    }},
]
```

## Rules
1. Follow the EXACT pattern above: docstring, imports, _rt(), data helpers, skill functions, SKILLS list.
2. Each skill function takes (args, speaker) and returns rt.CommandResult(success, message).
3. Use _rt() for lazy anora import. Use _DATA_PATH for JSON storage.
4. Include aliases in English, Dutch, and French (with comments marking each language).
5. Use snake_case for function names: skill_{{name}}_{{command}}.
6. Handle edge cases: empty args, missing data, etc.
7. Do NOT import anything that doesn't exist. Only use standard library + anora.
8. The SKILLS list must be at module level for auto_discover_skills() to find it.

## Response Format
EXPLANATION:
<brief explanation of the skill>

CODE:
```python
<complete skill module code>
```
"""

_TEST_CODE_PROMPT = """\
You are a Python test generator for Anora, a voice-controlled AI assistant.

Generate a complete test file for the following skill module.

## Skill Code
```python
{skill_code}
```

## Skill Name: {name}
## Skill File: skills/{name}.py

## Test Pattern (follow this EXACTLY)
```python
\"\"\"Tests for skills/{name}.py.\"\"\"

from unittest.mock import MagicMock, patch
import pytest


@pytest.fixture
def mock_rt():
    \"\"\"Mock the anora runtime.\"\"\"
    rt = MagicMock()
    rt.CommandResult = lambda ok, msg: {{"ok": ok, "message": msg}}
    rt.localized_text = lambda key, **kw: f"{{key}}"
    return rt


class TestSkillName:
    \"\"\"Tests for skill_name function.\"\"\"

    def test_basic_usage(self, mock_rt):
        with patch("skills.{name}._rt", return_value=mock_rt):
            from skills.{name} import skill_name
            result = skill_name("test args", "user1")
            assert result["ok"] is True

    def test_empty_args(self, mock_rt):
        with patch("skills.{name}._rt", return_value=mock_rt):
            from skills.{name} import skill_name
            result = skill_name("", "user1")
            assert result["ok"] is False
```

## Rules
1. Test EVERY skill function in the module.
2. Test success cases, empty args, edge cases.
3. Mock _rt() and any file I/O.
4. Use pytest fixtures and classes.
5. Each test class should have at least 3 tests.
6. Do NOT import anything that doesn't exist.
7. Mock file operations (os.path.exists, open, json.load, json.dump).

## Response Format
EXPLANATION:
<brief explanation of what is tested>

CODE:
```python
<complete test file code>
```
"""


# ---------------------------------------------------------------------------
# Spec parsing
# ---------------------------------------------------------------------------


def parse_spec_response(response: str) -> Optional[SkillSpec]:
    """Parse a structured spec response into a SkillSpec.

    Args:
        response: Raw model response containing SKILL_NAME, DESCRIPTION, etc.

    Returns:
        SkillSpec if parsing succeeded, None otherwise.
    """
    spec = SkillSpec()

    # Extract fields using regex
    patterns = {
        "name": r"SKILL_NAME:\s*(.+)",
        "description": r"DESCRIPTION:\s*(.+)",
        "commands": r"COMMANDS:\s*(.+)",
        "aliases_en": r"ALIASES_EN:\s*(.+)",
        "aliases_nl": r"ALIASES_NL:\s*(.+)",
        "aliases_fr": r"ALIASES_FR:\s*(.+)",
        "data_storage": r"DATA_STORAGE:\s*(.+)",
        "needs_approval": r"NEEDS_APPROVAL:\s*(.+)",
        "category": r"CATEGORY:\s*(.+)",
    }

    for field_name, pattern in patterns.items():
        match = re.search(pattern, response, re.IGNORECASE)
        if match:
            value = match.group(1).strip()
            if field_name == "name":
                # Sanitize: only allow snake_case alphanumeric
                spec.name = re.sub(r"[^a-z0-9_]", "", value.lower().replace(" ", "_").replace("-", "_"))
            elif field_name == "description":
                spec.description = value
            elif field_name == "commands":
                spec.commands = [c.strip() for c in value.split(",") if c.strip()]
            elif field_name == "aliases_en":
                spec.aliases_en = [a.strip() for a in value.split(",") if a.strip()]
            elif field_name == "aliases_nl":
                spec.aliases_nl = [a.strip() for a in value.split(",") if a.strip()]
            elif field_name == "aliases_fr":
                spec.aliases_fr = [a.strip() for a in value.split(",") if a.strip()]
            elif field_name == "data_storage":
                val = value.lower().strip()
                spec.data_storage = val if val in ("json", "sqlite", "memory") else "json"
            elif field_name == "needs_approval":
                spec.needs_approval = value.lower().strip() in ("true", "yes", "1")
            elif field_name == "category":
                spec.category = value.lower().strip()

    # Validate minimum fields
    if not spec.name:
        return None
    if not spec.description:
        return None

    return spec


def sanitize_skill_name(name: str) -> str:
    """Sanitize a skill name to valid snake_case.

    Args:
        name: Raw skill name input.

    Returns:
        Sanitized snake_case name.
    """
    # Replace spaces and hyphens with underscores
    cleaned = name.lower().strip().replace(" ", "_").replace("-", "_")
    # Remove non-alphanumeric (except underscore)
    cleaned = re.sub(r"[^a-z0-9_]", "", cleaned)
    # Collapse multiple underscores
    cleaned = re.sub(r"_+", "_", cleaned).strip("_")
    return cleaned or "custom_skill"


def build_spec_from_description(
    description: str,
    skill_name: str = "",
) -> SkillSpec:
    """Build a basic SkillSpec from a description without LLM.

    This is a fallback when the LLM spec generation fails.
    Extracts basic info from the description text.

    Args:
        description: Natural language description of the skill.
        skill_name: Optional explicit skill name.

    Returns:
        A basic SkillSpec with inferred fields.
    """
    spec = SkillSpec()
    spec.description = description

    # Infer name
    if skill_name:
        spec.name = sanitize_skill_name(skill_name)
    else:
        # Try to extract a name from the description
        words = description.lower().split()
        # Take first 2-3 meaningful words
        stop_words = {"a", "an", "the", "i", "want", "that", "to", "my",
                      "me", "can", "you", "skill", "make", "create", "new",
                      "tracks", "track", "with"}
        meaningful = [w for w in words if w not in stop_words and len(w) > 2]
        spec.name = sanitize_skill_name("_".join(meaningful[:3])) or "custom_skill"

    # Infer commands from common action words
    action_words = {"add", "show", "list", "delete", "remove", "reset",
                    "clear", "update", "set", "get", "log", "track",
                    "start", "stop", "check", "view", "export"}
    desc_lower = description.lower()
    found_commands = [w for w in action_words if w in desc_lower]
    spec.commands = found_commands or ["add", "show"]

    # Generate basic aliases
    name_words = spec.name.replace("_", " ")
    for cmd in spec.commands:
        spec.aliases_en.append(f"{cmd} {name_words}")
    spec.aliases_en.append(name_words)

    return spec


# ---------------------------------------------------------------------------
# Code extraction helpers
# ---------------------------------------------------------------------------


def extract_code_from_response(response: str) -> tuple:
    """Extract code and explanation from model response.

    Returns:
        (code, explanation) tuple.
    """
    code = ""
    explanation = ""

    # Try to extract EXPLANATION section
    expl_match = re.search(
        r"EXPLANATION:\s*\n(.*?)(?=\nCODE:|\n```|\Z)",
        response,
        re.DOTALL,
    )
    if expl_match:
        explanation = expl_match.group(1).strip()

    # Try to extract code from CODE: section with ```python blocks
    code_match = re.search(
        r"CODE:\s*\n```(?:python)?\s*\n(.*?)```",
        response,
        re.DOTALL,
    )
    if code_match:
        code = code_match.group(1).strip()
    else:
        # Fallback: try any ```python block
        code_match = re.search(
            r"```python\s*\n(.*?)```",
            response,
            re.DOTALL,
        )
        if code_match:
            code = code_match.group(1).strip()
        else:
            # Last resort: try any ``` block
            code_match = re.search(
                r"```\s*\n(.*?)```",
                response,
                re.DOTALL,
            )
            if code_match:
                code = code_match.group(1).strip()

    return code, explanation


# ---------------------------------------------------------------------------
# SkillGenerator
# ---------------------------------------------------------------------------


class SkillGenerator:
    """Generates new skill files from natural language descriptions.

    Uses LLM code generation to produce:
    1. A skill specification (name, commands, aliases)
    2. A complete skill Python file
    3. A matching test file

    Checks existing skills to avoid duplicates.

    Usage::

        gen = SkillGenerator("/path/to/anora")
        result = gen.generate_skill(
            description="Track daily water intake with add/show/reset",
            skill_name="water_tracker",
        )
        if result.success:
            print(result.skill_code)
            print(result.test_code)
    """

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        code_generator: Optional[CodeGenerator] = None,
        self_awareness: Optional[SelfAwareness] = None,
        max_attempts: int = 3,
        force_tier: Optional[str] = None,
    ):
        self._project_root = str(project_root)
        self._data_dir = data_dir
        self._generator = code_generator or CodeGenerator()
        self._self_awareness = self_awareness or SelfAwareness(
            project_root=project_root,
            data_dir=data_dir,
        )
        self._max_attempts = max_attempts
        self._force_tier = force_tier

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def generate_skill(
        self,
        description: str,
        skill_name: str = "",
        force_tier: Optional[str] = None,
    ) -> SkillGenerationResult:
        """Generate a new skill from a natural language description.

        Args:
            description: What the skill should do, e.g.
                "Track daily water intake with add, show, and reset commands"
            skill_name: Optional explicit skill name. If empty, inferred.
            force_tier: Force a specific model tier ("fast", "code", "api").

        Returns:
            SkillGenerationResult with generated code and metadata.
        """
        t0 = time.perf_counter()
        result = SkillGenerationResult()
        tier = force_tier or self._force_tier or "code"

        if not description or not description.strip():
            result.error = "Description is empty"
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Step 1: Check for similar existing skills
        similar = self._find_similar_skills(description)
        result.similar_skills = similar
        if similar:
            _log.info("Found similar existing skills: %s", similar)

        # Step 2: Generate or build spec
        spec = self._generate_spec(description, skill_name, tier)
        if spec is None:
            # Fallback to rule-based spec
            spec = build_spec_from_description(description, skill_name)
        result.spec = spec
        result.skill_name = spec.name
        result.skill_file_path = f"skills/{spec.name}.py"
        result.test_file_path = f"tests/test_{spec.name}.py"

        # Step 3: Generate skill code (with retries)
        skill_code = ""
        for attempt in range(1, self._max_attempts + 1):
            result.generation_attempts = attempt
            gen_result = self._generate_skill_code(spec, tier)
            if gen_result.success and gen_result.code:
                skill_code = gen_result.code
                result.model_used = gen_result.model_used
                result.model_tier = gen_result.model_tier
                break
            _log.warning(
                "Skill code generation attempt %d failed: %s",
                attempt, gen_result.error,
            )

        if not skill_code:
            result.error = "Failed to generate skill code after all attempts"
            result.duration_seconds = time.perf_counter() - t0
            return result

        result.skill_code = skill_code

        # Step 4: Generate test code
        gen_result = self._generate_test_code(spec, skill_code, tier)
        if gen_result.success and gen_result.code:
            test_code = gen_result.code
        else:
            # Generate a minimal test as fallback
            test_code = self._generate_minimal_test(spec)

        result.test_code = test_code

        result.success = True
        result.duration_seconds = time.perf_counter() - t0
        _log.info(
            "Generated skill '%s' in %.1fs (model: %s, attempts: %d)",
            spec.name, result.duration_seconds,
            result.model_used, result.generation_attempts,
        )
        return result

    def generate_spec(
        self,
        description: str,
        skill_name: str = "",
        force_tier: Optional[str] = None,
    ) -> Optional[SkillSpec]:
        """Generate just the skill specification (no code).

        Useful for previewing what will be generated before committing.

        Args:
            description: What the skill should do.
            skill_name: Optional explicit name.
            force_tier: Force a specific model tier.

        Returns:
            SkillSpec if successful, None otherwise.
        """
        tier = force_tier or self._force_tier or "code"
        return self._generate_spec(description, skill_name, tier)

    def check_duplicate(self, description: str) -> List[str]:
        """Check if a similar skill already exists.

        Args:
            description: Description of the proposed skill.

        Returns:
            List of similar existing skill names (empty if no duplicates).
        """
        return self._find_similar_skills(description)

    # ------------------------------------------------------------------
    # Internal: spec generation
    # ------------------------------------------------------------------

    def _generate_spec(
        self,
        description: str,
        skill_name: str,
        tier: str,
    ) -> Optional[SkillSpec]:
        """Generate a skill spec using LLM."""
        # Get existing skills for context
        existing_skills = self._get_existing_skills_summary()

        prompt = _SPEC_PROMPT.format(
            description=description,
            existing_skills=existing_skills,
        )

        gen_result = self._generator.generate_raw(prompt, tier=tier)
        if not gen_result.success:
            _log.warning("Spec generation failed: %s", gen_result.error)
            return None

        spec = parse_spec_response(gen_result.code)
        if spec is None:
            _log.warning("Failed to parse spec from response")
            return None

        # Override name if explicitly provided
        if skill_name:
            spec.name = sanitize_skill_name(skill_name)

        return spec

    # ------------------------------------------------------------------
    # Internal: code generation
    # ------------------------------------------------------------------

    def _generate_skill_code(
        self,
        spec: SkillSpec,
        tier: str,
    ) -> GenerationResult:
        """Generate skill code from a spec."""
        prompt = _SKILL_CODE_PROMPT.format(
            name=spec.name,
            description=spec.description,
            commands=", ".join(spec.commands),
            aliases_en=", ".join(spec.aliases_en),
            aliases_nl=", ".join(spec.aliases_nl),
            aliases_fr=", ".join(spec.aliases_fr),
            data_storage=spec.data_storage,
            needs_approval=spec.needs_approval,
        )

        gen_result = self._generator.generate_raw(prompt, tier=tier)
        if not gen_result.success:
            return gen_result

        # Extract code from response
        code, explanation = extract_code_from_response(gen_result.code)
        if not code:
            # The raw response might be the code itself
            code = gen_result.code

        return GenerationResult(
            code=code,
            explanation=explanation,
            model_used=gen_result.model_used,
            model_tier=gen_result.model_tier,
            prompt_tokens=gen_result.prompt_tokens,
            completion_tokens=gen_result.completion_tokens,
            duration_seconds=gen_result.duration_seconds,
            success=bool(code),
            error="" if code else "No code extracted from response",
            raw_response=gen_result.raw_response or gen_result.code,
        )

    def _generate_test_code(
        self,
        spec: SkillSpec,
        skill_code: str,
        tier: str,
    ) -> GenerationResult:
        """Generate test code for a skill."""
        prompt = _TEST_CODE_PROMPT.format(
            skill_code=skill_code,
            name=spec.name,
        )

        gen_result = self._generator.generate_raw(prompt, tier=tier)
        if not gen_result.success:
            return gen_result

        # Extract code from response
        code, explanation = extract_code_from_response(gen_result.code)
        if not code:
            code = gen_result.code

        return GenerationResult(
            code=code,
            explanation=explanation,
            model_used=gen_result.model_used,
            model_tier=gen_result.model_tier,
            prompt_tokens=gen_result.prompt_tokens,
            completion_tokens=gen_result.completion_tokens,
            duration_seconds=gen_result.duration_seconds,
            success=bool(code),
            error="" if code else "No test code extracted from response",
            raw_response=gen_result.raw_response or gen_result.code,
        )

    def _generate_minimal_test(self, spec: SkillSpec) -> str:
        """Generate a minimal test file without LLM (fallback).

        Args:
            spec: The skill specification.

        Returns:
            Minimal test code string.
        """
        lines = [
            f'"""Tests for skills/{spec.name}.py."""',
            "",
            "from unittest.mock import MagicMock, patch",
            "",
            "import pytest",
            "",
            "",
            "@pytest.fixture",
            "def mock_rt():",
            '    """Mock the anora runtime."""',
            "    rt = MagicMock()",
            '    rt.CommandResult = lambda ok, msg: {"ok": ok, "message": msg}',
            '    rt.localized_text = lambda key, **kw: f"{key}"',
            "    return rt",
            "",
            "",
        ]

        for cmd in spec.commands:
            fn_name = f"skill_{spec.name}_{cmd}"
            class_name = (
                "Test"
                + "".join(w.capitalize() for w in spec.name.split("_"))
                + "".join(w.capitalize() for w in cmd.split("_"))
            )
            lines.extend([
                f"class {class_name}:",
                f'    """Tests for {fn_name}."""',
                "",
                f"    def test_basic_usage(self, mock_rt):",
                f'        with patch("skills.{spec.name}._rt", return_value=mock_rt):',
                f"            from skills.{spec.name} import {fn_name}",
                f'            result = {fn_name}("test", "user1")',
                f'            assert result["ok"] is True',
                "",
                f"    def test_empty_args(self, mock_rt):",
                f'        with patch("skills.{spec.name}._rt", return_value=mock_rt):',
                f"            from skills.{spec.name} import {fn_name}",
                f'            result = {fn_name}("", "user1")',
                "            assert isinstance(result, dict)",
                "",
                f"    def test_returns_command_result(self, mock_rt):",
                f'        with patch("skills.{spec.name}._rt", return_value=mock_rt):',
                f"            from skills.{spec.name} import {fn_name}",
                f'            result = {fn_name}("test data", "user1")',
                '            assert "ok" in result',
                '            assert "message" in result',
                "",
                "",
            ])

        # Add SKILLS list test
        lines.extend([
            "class TestSkillsList:",
            '    """Tests for SKILLS list registration."""',
            "",
            "    def test_skills_list_exists(self):",
            f"        from skills.{spec.name} import SKILLS",
            "        assert isinstance(SKILLS, list)",
            "        assert len(SKILLS) > 0",
            "",
            "    def test_skills_have_required_keys(self):",
            f"        from skills.{spec.name} import SKILLS",
            "        for skill in SKILLS:",
            '            assert "name" in skill',
            '            assert "fn" in skill',
            '            assert "aliases" in skill',
            "",
            "    def test_skills_have_callable_fn(self):",
            f"        from skills.{spec.name} import SKILLS",
            "        for skill in SKILLS:",
            '            assert callable(skill["fn"])',
            "",
        ])

        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Internal: duplicate detection
    # ------------------------------------------------------------------

    def _find_similar_skills(self, description: str) -> List[str]:
        """Search existing skills for similar functionality."""
        try:
            results = self._self_awareness.find_code(
                description, top_k=5, chunk_types=["function"],
            )
            similar = []
            for r in results:
                if "skills/" in r.chunk.file_path and r.score > 0.5:
                    skill_name = r.chunk.name
                    if skill_name not in similar:
                        similar.append(skill_name)
            return similar[:5]
        except Exception:
            return []

    def _get_existing_skills_summary(self) -> str:
        """Get a compact summary of existing skills for the spec prompt."""
        try:
            skills = self._self_awareness.what_skills_exist()
            if not skills:
                return "No existing skills found."
            lines = []
            for name, info in sorted(skills.items()):
                lines.append(f"- {name} ({info.file_path})")
            return "\n".join(lines[:30])
        except Exception:
            return "Could not load existing skills."
