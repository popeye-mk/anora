"""Tests for anora_core.self_evolving.skill_generator.

Validates that SkillGenerator correctly:
- Parses skill specifications from LLM responses
- Sanitizes skill names to valid snake_case
- Builds specs from descriptions (fallback, no LLM)
- Extracts code from model responses
- Generates minimal test files
- Detects duplicate/similar skills
- Handles empty/invalid inputs gracefully
- Orchestrates the full generation pipeline

All tests use mocked LLM responses — no real Ollama/Claude calls.
"""

from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from anora_core.self_evolving.skill_generator import (
    SkillGenerator,
    SkillSpec,
    SkillGenerationResult,
    parse_spec_response,
    sanitize_skill_name,
    build_spec_from_description,
    extract_code_from_response,
)
from anora_core.self_evolving.code_generator import GenerationResult


# ---------------------------------------------------------------------------
# SkillSpec tests
# ---------------------------------------------------------------------------


class TestSkillSpec:
    """Tests for SkillSpec dataclass."""

    def test_defaults(self):
        spec = SkillSpec()
        assert spec.name == ""
        assert spec.description == ""
        assert spec.commands == []
        assert spec.aliases_en == []
        assert spec.aliases_nl == []
        assert spec.aliases_fr == []
        assert spec.data_storage == "json"
        assert spec.needs_approval is False
        assert spec.category == "general"

    def test_to_dict(self):
        spec = SkillSpec(
            name="water_tracker",
            description="Track water intake",
            commands=["add", "show"],
            aliases_en=["add water", "show water"],
        )
        d = spec.to_dict()
        assert d["name"] == "water_tracker"
        assert d["description"] == "Track water intake"
        assert d["commands"] == ["add", "show"]
        assert d["aliases_en"] == ["add water", "show water"]
        assert d["data_storage"] == "json"

    def test_from_dict(self):
        d = {
            "name": "habit_log",
            "description": "Log daily habits",
            "commands": ["log", "show"],
            "data_storage": "sqlite",
            "needs_approval": True,
            "category": "health",
        }
        spec = SkillSpec.from_dict(d)
        assert spec.name == "habit_log"
        assert spec.description == "Log daily habits"
        assert spec.data_storage == "sqlite"
        assert spec.needs_approval is True
        assert spec.category == "health"

    def test_from_dict_ignores_unknown_keys(self):
        d = {"name": "test", "description": "test", "unknown_key": "value"}
        spec = SkillSpec.from_dict(d)
        assert spec.name == "test"

    def test_with_all_aliases(self):
        spec = SkillSpec(
            name="test",
            description="test",
            aliases_en=["en1", "en2"],
            aliases_nl=["nl1"],
            aliases_fr=["fr1", "fr2", "fr3"],
        )
        d = spec.to_dict()
        assert len(d["aliases_en"]) == 2
        assert len(d["aliases_nl"]) == 1
        assert len(d["aliases_fr"]) == 3


# ---------------------------------------------------------------------------
# SkillGenerationResult tests
# ---------------------------------------------------------------------------


class TestSkillGenerationResult:
    """Tests for SkillGenerationResult dataclass."""

    def test_defaults(self):
        result = SkillGenerationResult()
        assert result.success is False
        assert result.skill_name == ""
        assert result.skill_code == ""
        assert result.test_code == ""
        assert result.error == ""
        assert result.similar_skills == []
        assert result.generation_attempts == 0

    def test_to_dict(self):
        result = SkillGenerationResult(
            success=True,
            skill_name="water_tracker",
            skill_file_path="skills/water_tracker.py",
            test_file_path="tests/test_water_tracker.py",
            skill_code="# code here",
            test_code="# test here",
            model_used="qwen2.5-coder:7b",
            model_tier="code",
            duration_seconds=5.123,
            generation_attempts=2,
        )
        d = result.to_dict()
        assert d["success"] is True
        assert d["skill_name"] == "water_tracker"
        assert d["skill_code_length"] == 11
        assert d["test_code_length"] == 11
        assert d["model_used"] == "qwen2.5-coder:7b"
        assert d["duration_seconds"] == 5.12
        assert d["generation_attempts"] == 2

    def test_to_dict_with_spec(self):
        spec = SkillSpec(name="test", description="test skill")
        result = SkillGenerationResult(spec=spec)
        d = result.to_dict()
        assert d["spec"]["name"] == "test"

    def test_to_dict_without_spec(self):
        result = SkillGenerationResult()
        d = result.to_dict()
        assert d["spec"] is None

    def test_similar_skills_list(self):
        result = SkillGenerationResult(
            similar_skills=["skill_note", "skill_remember"],
        )
        assert len(result.similar_skills) == 2


# ---------------------------------------------------------------------------
# parse_spec_response tests
# ---------------------------------------------------------------------------


class TestParseSpecResponse:
    """Tests for parse_spec_response()."""

    def test_full_spec(self):
        response = """SKILL_NAME: water_tracker
DESCRIPTION: Track daily water intake
COMMANDS: add, show, reset
ALIASES_EN: add water, show water, reset water
ALIASES_NL: water toevoegen, water tonen, water resetten
ALIASES_FR: ajouter eau, montrer eau, réinitialiser eau
DATA_STORAGE: json
NEEDS_APPROVAL: false
CATEGORY: health"""
        spec = parse_spec_response(response)
        assert spec is not None
        assert spec.name == "water_tracker"
        assert spec.description == "Track daily water intake"
        assert spec.commands == ["add", "show", "reset"]
        assert "add water" in spec.aliases_en
        assert "water toevoegen" in spec.aliases_nl
        assert "ajouter eau" in spec.aliases_fr
        assert spec.data_storage == "json"
        assert spec.needs_approval is False
        assert spec.category == "health"

    def test_minimal_spec(self):
        response = """SKILL_NAME: my_skill
DESCRIPTION: A simple skill"""
        spec = parse_spec_response(response)
        assert spec is not None
        assert spec.name == "my_skill"
        assert spec.description == "A simple skill"
        assert spec.commands == []

    def test_missing_name_returns_none(self):
        response = """DESCRIPTION: A skill without a name
COMMANDS: add, show"""
        spec = parse_spec_response(response)
        assert spec is None

    def test_missing_description_returns_none(self):
        response = """SKILL_NAME: orphan_skill"""
        spec = parse_spec_response(response)
        assert spec is None

    def test_name_sanitization(self):
        response = """SKILL_NAME: My-Cool Skill!
DESCRIPTION: A cool skill"""
        spec = parse_spec_response(response)
        assert spec is not None
        assert spec.name == "my_cool_skill"

    def test_data_storage_validation(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
DATA_STORAGE: invalid_value"""
        spec = parse_spec_response(response)
        assert spec is not None
        assert spec.data_storage == "json"  # defaults to json

    def test_data_storage_sqlite(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
DATA_STORAGE: sqlite"""
        spec = parse_spec_response(response)
        assert spec.data_storage == "sqlite"

    def test_data_storage_memory(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
DATA_STORAGE: memory"""
        spec = parse_spec_response(response)
        assert spec.data_storage == "memory"

    def test_needs_approval_true(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
NEEDS_APPROVAL: true"""
        spec = parse_spec_response(response)
        assert spec.needs_approval is True

    def test_needs_approval_yes(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
NEEDS_APPROVAL: yes"""
        spec = parse_spec_response(response)
        assert spec.needs_approval is True

    def test_needs_approval_false(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
NEEDS_APPROVAL: false"""
        spec = parse_spec_response(response)
        assert spec.needs_approval is False

    def test_empty_response(self):
        spec = parse_spec_response("")
        assert spec is None

    def test_garbage_response(self):
        spec = parse_spec_response("This is not a valid spec at all.")
        assert spec is None

    def test_case_insensitive_keys(self):
        response = """skill_name: test_skill
description: A test skill"""
        spec = parse_spec_response(response)
        assert spec is not None
        assert spec.name == "test_skill"

    def test_commands_with_spaces(self):
        response = """SKILL_NAME: test
DESCRIPTION: test
COMMANDS: add item, show items, delete item"""
        spec = parse_spec_response(response)
        assert spec.commands == ["add item", "show items", "delete item"]


# ---------------------------------------------------------------------------
# sanitize_skill_name tests
# ---------------------------------------------------------------------------


class TestSanitizeSkillName:
    """Tests for sanitize_skill_name()."""

    def test_already_valid(self):
        assert sanitize_skill_name("water_tracker") == "water_tracker"

    def test_spaces_to_underscores(self):
        assert sanitize_skill_name("water tracker") == "water_tracker"

    def test_hyphens_to_underscores(self):
        assert sanitize_skill_name("water-tracker") == "water_tracker"

    def test_uppercase_to_lowercase(self):
        assert sanitize_skill_name("Water_Tracker") == "water_tracker"

    def test_special_chars_removed(self):
        assert sanitize_skill_name("water@tracker!") == "watertracker"

    def test_multiple_underscores_collapsed(self):
        assert sanitize_skill_name("water___tracker") == "water_tracker"

    def test_leading_trailing_underscores_stripped(self):
        assert sanitize_skill_name("_water_tracker_") == "water_tracker"

    def test_empty_returns_default(self):
        assert sanitize_skill_name("") == "custom_skill"

    def test_only_special_chars_returns_default(self):
        assert sanitize_skill_name("@#$%") == "custom_skill"

    def test_mixed_separators(self):
        assert sanitize_skill_name("my cool-skill name") == "my_cool_skill_name"

    def test_numbers_preserved(self):
        assert sanitize_skill_name("tracker2") == "tracker2"

    def test_whitespace_only_returns_default(self):
        assert sanitize_skill_name("   ") == "custom_skill"


# ---------------------------------------------------------------------------
# build_spec_from_description tests
# ---------------------------------------------------------------------------


class TestBuildSpecFromDescription:
    """Tests for build_spec_from_description()."""

    def test_with_explicit_name(self):
        spec = build_spec_from_description(
            "Track water intake",
            skill_name="water_tracker",
        )
        assert spec.name == "water_tracker"
        assert spec.description == "Track water intake"

    def test_infers_name_from_description(self):
        spec = build_spec_from_description(
            "I want a skill that logs daily exercise",
        )
        assert spec.name != ""
        assert spec.name != "custom_skill"
        # Should contain meaningful words
        assert "exercise" in spec.name or "logs" in spec.name or "daily" in spec.name

    def test_infers_commands_from_description(self):
        spec = build_spec_from_description(
            "Track water intake with add and show commands",
        )
        assert "add" in spec.commands
        assert "show" in spec.commands

    def test_default_commands_when_none_found(self):
        spec = build_spec_from_description(
            "A simple greeting skill",
        )
        assert spec.commands == ["add", "show"]

    def test_generates_basic_aliases(self):
        spec = build_spec_from_description(
            "Track water",
            skill_name="water_tracker",
        )
        assert len(spec.aliases_en) > 0
        # Should have aliases like "add water tracker", "show water tracker"
        assert any("water" in a for a in spec.aliases_en)

    def test_name_sanitized(self):
        spec = build_spec_from_description(
            "test",
            skill_name="My Cool Skill!",
        )
        assert spec.name == "my_cool_skill"

    def test_stop_words_filtered(self):
        spec = build_spec_from_description(
            "I want a skill that tracks my daily water intake",
        )
        # "I", "want", "a", "skill", "that", "my" should be filtered
        assert "want" not in spec.name
        assert "skill" not in spec.name

    def test_multiple_action_words(self):
        spec = build_spec_from_description(
            "add, show, delete, and reset items",
        )
        assert "add" in spec.commands
        assert "show" in spec.commands
        assert "delete" in spec.commands
        assert "reset" in spec.commands


# ---------------------------------------------------------------------------
# extract_code_from_response tests
# ---------------------------------------------------------------------------


class TestExtractCodeFromResponse:
    """Tests for extract_code_from_response()."""

    def test_standard_format(self):
        response = """EXPLANATION:
This skill tracks water intake.

CODE:
```python
def skill_water_add(args, speaker):
    pass
```"""
        code, explanation = extract_code_from_response(response)
        assert "skill_water_add" in code
        assert "water intake" in explanation

    def test_python_block_without_code_label(self):
        response = """Here is the code:

```python
def skill_test(args, speaker):
    return True
```"""
        code, explanation = extract_code_from_response(response)
        assert "skill_test" in code

    def test_generic_code_block(self):
        response = """```
def skill_generic(args, speaker):
    pass
```"""
        code, explanation = extract_code_from_response(response)
        assert "skill_generic" in code

    def test_no_code_block(self):
        response = "This response has no code blocks at all."
        code, explanation = extract_code_from_response(response)
        assert code == ""

    def test_empty_response(self):
        code, explanation = extract_code_from_response("")
        assert code == ""
        assert explanation == ""

    def test_explanation_only(self):
        response = """EXPLANATION:
This is just an explanation with no code."""
        code, explanation = extract_code_from_response(response)
        assert code == ""
        assert "explanation" in explanation.lower()

    def test_multiple_code_blocks_takes_first_after_code_label(self):
        response = """EXPLANATION:
Fixed the issue.

CODE:
```python
def correct_function():
    pass
```

Also here's another block:
```python
def wrong_function():
    pass
```"""
        code, explanation = extract_code_from_response(response)
        assert "correct_function" in code

    def test_code_block_with_language_tag(self):
        response = """CODE:
```python
x = 1
```"""
        code, _ = extract_code_from_response(response)
        assert "x = 1" in code


# ---------------------------------------------------------------------------
# SkillGenerator init tests
# ---------------------------------------------------------------------------


class TestSkillGeneratorInit:
    """Tests for SkillGenerator initialization."""

    def test_default_init(self):
        gen = SkillGenerator("/tmp/test")
        assert gen._project_root == "/tmp/test"
        assert gen._max_attempts == 3
        assert gen._force_tier is None

    def test_custom_max_attempts(self):
        gen = SkillGenerator("/tmp/test", max_attempts=5)
        assert gen._max_attempts == 5

    def test_custom_force_tier(self):
        gen = SkillGenerator("/tmp/test", force_tier="api")
        assert gen._force_tier == "api"

    def test_injected_code_generator(self):
        mock_gen = MagicMock()
        gen = SkillGenerator("/tmp/test", code_generator=mock_gen)
        assert gen._generator is mock_gen

    def test_injected_self_awareness(self):
        mock_sa = MagicMock()
        gen = SkillGenerator("/tmp/test", self_awareness=mock_sa)
        assert gen._self_awareness is mock_sa


# ---------------------------------------------------------------------------
# SkillGenerator.generate_skill tests
# ---------------------------------------------------------------------------


class TestGenerateSkill:
    """Tests for SkillGenerator.generate_skill()."""

    def _make_generator(self, spec_response="", skill_response="", test_response=""):
        """Create a SkillGenerator with mocked dependencies."""
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()

        # Mock self_awareness to return no similar skills
        mock_sa.find_code.return_value = []
        mock_sa.what_skills_exist.return_value = {}

        # Set up generate_raw to return different responses based on call count
        call_count = {"n": 0}
        responses = [spec_response, skill_response, test_response]

        def mock_generate_raw(prompt, tier="code"):
            idx = min(call_count["n"], len(responses) - 1)
            resp = responses[idx]
            call_count["n"] += 1
            return GenerationResult(
                code=resp,
                success=bool(resp),
                model_used="test-model",
                model_tier=tier,
            )

        mock_code_gen.generate_raw.side_effect = mock_generate_raw

        return SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )

    def test_empty_description_fails(self):
        gen = self._make_generator()
        result = gen.generate_skill("")
        assert result.success is False
        assert "empty" in result.error.lower()

    def test_whitespace_description_fails(self):
        gen = self._make_generator()
        result = gen.generate_skill("   ")
        assert result.success is False

    def test_successful_generation(self):
        spec_resp = """SKILL_NAME: water_tracker
DESCRIPTION: Track daily water intake
COMMANDS: add, show
ALIASES_EN: add water, show water
ALIASES_NL: water toevoegen, water tonen
ALIASES_FR: ajouter eau, montrer eau
DATA_STORAGE: json
NEEDS_APPROVAL: false
CATEGORY: health"""

        skill_resp = """EXPLANATION:
Water tracking skill.

CODE:
```python
def skill_water_tracker_add(args, speaker):
    pass

SKILLS = [{"name": "water_tracker_add", "fn": skill_water_tracker_add, "aliases": ["add water"]}]
```"""

        test_resp = """EXPLANATION:
Tests for water tracker.

CODE:
```python
def test_add():
    pass
```"""

        gen = self._make_generator(spec_resp, skill_resp, test_resp)
        result = gen.generate_skill("Track daily water intake")
        assert result.success is True
        assert result.skill_name == "water_tracker"
        assert result.skill_file_path == "skills/water_tracker.py"
        assert result.test_file_path == "tests/test_water_tracker.py"
        assert "skill_water_tracker_add" in result.skill_code
        assert result.test_code != ""

    def test_explicit_skill_name_overrides_spec(self):
        spec_resp = """SKILL_NAME: auto_name
DESCRIPTION: Test skill"""

        skill_resp = """CODE:
```python
def skill_custom_add(args, speaker):
    pass
SKILLS = []
```"""

        gen = self._make_generator(spec_resp, skill_resp)
        result = gen.generate_skill("Test skill", skill_name="custom_name")
        assert result.skill_name == "custom_name"
        assert result.skill_file_path == "skills/custom_name.py"

    def test_fallback_spec_when_llm_fails(self):
        """When LLM spec generation fails, uses rule-based fallback."""
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.find_code.return_value = []
        mock_sa.what_skills_exist.return_value = {}

        call_count = {"n": 0}

        def mock_generate_raw(prompt, tier="code"):
            call_count["n"] += 1
            if call_count["n"] == 1:
                # Spec generation fails
                return GenerationResult(success=False, error="Model unavailable")
            # Skill code generation succeeds
            return GenerationResult(
                code='def skill_test_add(args, speaker):\n    pass\nSKILLS = []',
                success=True,
                model_used="test",
                model_tier="code",
            )

        mock_code_gen.generate_raw.side_effect = mock_generate_raw

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        result = gen.generate_skill("Track water intake", skill_name="water_tracker")
        assert result.spec is not None
        assert result.spec.name == "water_tracker"

    def test_skill_code_generation_failure(self):
        """When all code generation attempts fail."""
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.find_code.return_value = []
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            success=False, error="All models failed",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
            max_attempts=2,
        )
        result = gen.generate_skill("Test skill", skill_name="test")
        assert result.success is False
        assert "failed" in result.error.lower()

    def test_test_code_fallback_to_minimal(self):
        """When test generation fails, uses minimal test template."""
        spec_resp = """SKILL_NAME: test_skill
DESCRIPTION: A test skill
COMMANDS: add, show"""

        skill_resp = """CODE:
```python
def skill_test_skill_add(args, speaker):
    pass
SKILLS = []
```"""

        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.find_code.return_value = []
        mock_sa.what_skills_exist.return_value = {}

        call_count = {"n": 0}

        def mock_generate_raw(prompt, tier="code"):
            call_count["n"] += 1
            if call_count["n"] == 1:
                return GenerationResult(code=spec_resp, success=True, model_used="t", model_tier="code")
            if call_count["n"] == 2:
                return GenerationResult(code=skill_resp, success=True, model_used="t", model_tier="code")
            # Test generation fails
            return GenerationResult(success=False, error="Failed")

        mock_code_gen.generate_raw.side_effect = mock_generate_raw

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        result = gen.generate_skill("A test skill")
        assert result.success is True
        assert result.test_code != ""
        # Minimal test should have pytest import
        assert "pytest" in result.test_code

    def test_force_tier_parameter(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.find_code.return_value = []
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            success=False, error="fail",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
            max_attempts=1,
        )
        gen.generate_skill("test", force_tier="api")
        # Check that generate_raw was called with tier="api"
        calls = mock_code_gen.generate_raw.call_args_list
        for call in calls:
            assert call.kwargs.get("tier") == "api" or call[1].get("tier") == "api"

    def test_duration_tracked(self):
        gen = self._make_generator()
        result = gen.generate_skill("")
        assert result.duration_seconds >= 0

    def test_similar_skills_detected(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()

        # Mock finding similar skills
        mock_chunk = MagicMock()
        mock_chunk.file_path = "skills/notes.py"
        mock_chunk.name = "skill_note"
        mock_result = MagicMock()
        mock_result.chunk = mock_chunk
        mock_result.score = 0.8
        mock_sa.find_code.return_value = [mock_result]
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            success=False, error="fail",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
            max_attempts=1,
        )
        result = gen.generate_skill("Take notes", skill_name="notes")
        assert "skill_note" in result.similar_skills


# ---------------------------------------------------------------------------
# SkillGenerator.generate_spec tests
# ---------------------------------------------------------------------------


class TestGenerateSpec:
    """Tests for SkillGenerator.generate_spec()."""

    def test_successful_spec(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            code="SKILL_NAME: test\nDESCRIPTION: A test skill",
            success=True,
            model_used="test",
            model_tier="code",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        spec = gen.generate_spec("A test skill")
        assert spec is not None
        assert spec.name == "test"

    def test_spec_with_explicit_name(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            code="SKILL_NAME: auto_name\nDESCRIPTION: test",
            success=True,
            model_used="test",
            model_tier="code",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        spec = gen.generate_spec("test", skill_name="my_name")
        assert spec is not None
        assert spec.name == "my_name"

    def test_spec_generation_failure(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            success=False, error="Model unavailable",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        spec = gen.generate_spec("test")
        assert spec is None

    def test_spec_parse_failure(self):
        mock_code_gen = MagicMock()
        mock_sa = MagicMock()
        mock_sa.what_skills_exist.return_value = {}

        mock_code_gen.generate_raw.return_value = GenerationResult(
            code="This is not a valid spec response",
            success=True,
            model_used="test",
            model_tier="code",
        )

        gen = SkillGenerator(
            "/tmp/test",
            code_generator=mock_code_gen,
            self_awareness=mock_sa,
        )
        spec = gen.generate_spec("test")
        assert spec is None


# ---------------------------------------------------------------------------
# SkillGenerator.check_duplicate tests
# ---------------------------------------------------------------------------


class TestCheckDuplicate:
    """Tests for SkillGenerator.check_duplicate()."""

    def test_no_duplicates(self):
        mock_sa = MagicMock()
        mock_sa.find_code.return_value = []

        gen = SkillGenerator(
            "/tmp/test",
            self_awareness=mock_sa,
        )
        result = gen.check_duplicate("A completely unique skill")
        assert result == []

    def test_finds_duplicates(self):
        mock_sa = MagicMock()
        mock_chunk = MagicMock()
        mock_chunk.file_path = "skills/notes.py"
        mock_chunk.name = "skill_note"
        mock_result = MagicMock()
        mock_result.chunk = mock_chunk
        mock_result.score = 0.7
        mock_sa.find_code.return_value = [mock_result]

        gen = SkillGenerator(
            "/tmp/test",
            self_awareness=mock_sa,
        )
        result = gen.check_duplicate("Take notes")
        assert "skill_note" in result

    def test_low_score_not_duplicate(self):
        mock_sa = MagicMock()
        mock_chunk = MagicMock()
        mock_chunk.file_path = "skills/notes.py"
        mock_chunk.name = "skill_note"
        mock_result = MagicMock()