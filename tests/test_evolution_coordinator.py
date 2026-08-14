"""Tests for anora_core.self_evolving.evolution_coordinator.

Validates that EvolutionCoordinator correctly:
- Orchestrates the full generate → validate → activate pipeline
- Handles duplicate detection and blocking
- Supports dry run mode
- Supports auto_activate=False
- Handles generation failures
- Handles validation failures
- Handles activation failures
- Records history and stats
- Supports rollback

All tests use mocked dependencies — no real LLM or file I/O.
"""

from unittest.mock import MagicMock, patch

import pytest

from anora_core.self_evolving.evolution_coordinator import (
    EvolutionCoordinator,
    EvolutionRequest,
    EvolutionResult,
    STAGE_INIT,
    STAGE_DUPLICATE_CHECK,
    STAGE_GENERATION,
    STAGE_VALIDATION,
    STAGE_ACTIVATION,
    STAGE_COMPLETE,
)
from anora_core.self_evolving.skill_generator import (
    SkillGenerationResult,
    SkillSpec,
)
from anora_core.self_evolving.skill_validator import (
    ActivationResult,
    ValidationResult,
)


# ---------------------------------------------------------------------------
# EvolutionRequest tests
# ---------------------------------------------------------------------------


class TestEvolutionRequest:
    """Tests for EvolutionRequest dataclass."""

    def test_defaults(self):
        r = EvolutionRequest()
        assert r.description == ""
        assert r.skill_name == ""
        assert r.requested_by == ""
        assert r.force_tier is None
        assert r.auto_activate is True
        assert r.dry_run is False

    def test_to_dict(self):
        r = EvolutionRequest(
            description="Track water",
            skill_name="water",
            requested_by="user1",
            dry_run=True,
        )
        d = r.to_dict()
        assert d["description"] == "Track water"
        assert d["skill_name"] == "water"
        assert d["dry_run"] is True

    def test_with_force_tier(self):
        r = EvolutionRequest(force_tier="api")
        assert r.force_tier == "api"


# ---------------------------------------------------------------------------
# EvolutionResult tests
# ---------------------------------------------------------------------------


class TestEvolutionResult:
    """Tests for EvolutionResult dataclass."""

    def test_defaults(self):
        r = EvolutionResult()
        assert r.success is False
        assert r.skill_name == ""
        assert r.stage == ""
        assert r.error == ""
        assert r.similar_skills == []
        assert r.duplicate_blocked is False

    def test_to_dict(self):
        r = EvolutionResult(
            success=True,
            skill_name="test",
            stage="complete",
            duration_seconds=1.5,
        )
        d = r.to_dict()
        assert d["success"] is True
        assert d["skill_name"] == "test"
        assert d["duration_seconds"] == 1.5

    def test_to_dict_with_generation(self):
        gen = SkillGenerationResult(success=True, skill_name="test")
        r = EvolutionResult(generation=gen)
        d = r.to_dict()
        assert d["generation"] is not None
        assert d["generation"]["success"] is True

    def test_to_dict_with_validation(self):
        val = ValidationResult(valid=True, skill_name="test")
        r = EvolutionResult(validation=val)
        d = r.to_dict()
        assert d["validation"] is not None

    def test_to_dict_with_activation(self):
        act = ActivationResult(success=True, skill_name="test")
        r = EvolutionResult(activation=act)
        d = r.to_dict()
        assert d["activation"] is not None

    def test_to_dict_without_optionals(self):
        r = EvolutionResult()
        d = r.to_dict()
        assert d["generation"] is None
        assert d["validation"] is None
        assert d["activation"] is None

    def test_summary_success(self):
        r = EvolutionResult(success=True, skill_name="water")
        assert "water" in r.summary
        assert "✅" in r.summary

    def test_summary_duplicate(self):
        r = EvolutionResult(
            duplicate_blocked=True,
            similar_skills=["note", "remember"],
        )
        assert "Similar" in r.summary or "similar" in r.summary

    def test_summary_failure(self):
        r = EvolutionResult(
            success=False,
            stage="generation",
            error="Model failed",
        )
        assert "generation" in r.summary
        assert "❌" in r.summary


# ---------------------------------------------------------------------------
# Helper to create coordinator with mocks
# ---------------------------------------------------------------------------


def _make_coordinator(
    gen_success=True,
    gen_code="def skill_test_add(args, speaker):\n    pass\nSKILLS = [{'name': 'test_add', 'fn': skill_test_add, 'aliases': ['test']}]",
    gen_test="def test_ok():\n    assert True\n",
    val_valid=True,
    act_success=True,
    similar_skills=None,
    block_duplicates=True,
):
    """Create an EvolutionCoordinator with mocked dependencies."""
    mock_generator = MagicMock()
    mock_validator = MagicMock()
    mock_memory = MagicMock()

    # Mock generator
    mock_generator.check_duplicate.return_value = similar_skills or []
    mock_generator.generate_skill.return_value = SkillGenerationResult(
        success=gen_success,
        skill_name="test_skill",
        skill_code=gen_code if gen_success else "",
        test_code=gen_test if gen_success else "",
        model_used="test-model",
        model_tier="code",
        error="" if gen_success else "Generation failed",
    )

    # Mock validator
    mock_validator.validate_skill.return_value = ValidationResult(
        valid=val_valid,
        skill_name="test_skill",
        checks_passed=["syntax", "skills_list"] if val_valid else [],
        checks_failed=[] if val_valid else ["syntax"],
        errors=[] if val_valid else ["Syntax error"],
        skill_functions=["skill_test_add"],
        alias_count=3,
    )
    mock_validator.activate_skill.return_value = ActivationResult(
        success=act_success,
        skill_name="test_skill",
        skill_file_path="skills/test_skill.py",
        test_file_path="tests/test_test_skill.py",
        fix_id="fix-001" if act_success else "",
        error="" if act_success else "Activation failed",
    )
    mock_validator.deactivate_skill.return_value = True

    # Mock memory
    mock_memory.get_recent.return_value = []
    mock_memory.get_all.return_value = []

    coord = EvolutionCoordinator(
        "/tmp/test",
        skill_generator=mock_generator,
        skill_validator=mock_validator,
        fix_memory=mock_memory,
        block_duplicates=block_duplicates,
    )
    return coord, mock_generator, mock_validator, mock_memory


# ---------------------------------------------------------------------------
# EvolutionCoordinator init tests
# ---------------------------------------------------------------------------


class TestEvolutionCoordinatorInit:
    """Tests for EvolutionCoordinator initialization."""

    def test_default_init(self):
        coord = EvolutionCoordinator("/tmp/test")
        assert coord._project_root == "/tmp/test"
        assert coord._block_duplicates is True

    def test_custom_settings(self):
        coord = EvolutionCoordinator(
            "/tmp/test",
            block_duplicates=False,
            max_similar=5,
        )
        assert coord._block_duplicates is False
        assert coord._max_similar == 5

    def test_injected_deps(self):
        mg = MagicMock()
        mv = MagicMock()
        mm = MagicMock()
        coord = EvolutionCoordinator(
            "/tmp/test",
            skill_generator=mg,
            skill_validator=mv,
            fix_memory=mm,
        )
        assert coord._generator is mg
        assert coord._validator is mv
        assert coord._fix_memory is mm


# ---------------------------------------------------------------------------
# create_skill: success path
# ---------------------------------------------------------------------------


class TestCreateSkillSuccess:
    """Tests for successful skill creation."""

    def test_full_pipeline_success(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water intake")
        assert result.success is True
        assert result.skill_name == "test_skill"
        assert result.stage == STAGE_COMPLETE
        assert result.generation is not None
        assert result.validation is not None
        assert result.activation is not None

    def test_calls_generator(self):
        coord, mg, mv, mm = _make_coordinator()
        coord.create_skill("Track water", skill_name="water")
        mg.generate_skill.assert_called_once()
        call_kwargs = mg.generate_skill.call_args
        assert "Track water" in str(call_kwargs)

    def test_calls_validator(self):
        coord, mg, mv, mm = _make_coordinator()
        coord.create_skill("Track water")
        mv.validate_skill.assert_called_once()

    def test_calls_activator(self):
        coord, mg, mv, mm = _make_coordinator()
        coord.create_skill("Track water")
        mv.activate_skill.assert_called_once()

    def test_duration_tracked(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water")
        assert result.duration_seconds >= 0

    def test_force_tier_passed(self):
        coord, mg, mv, mm = _make_coordinator()
        coord.create_skill("Track water", force_tier="api")
        call_kwargs = mg.generate_skill.call_args
        assert call_kwargs.kwargs.get("force_tier") == "api" or "api" in str(call_kwargs)


# ---------------------------------------------------------------------------
# create_skill: empty description
# ---------------------------------------------------------------------------


class TestCreateSkillEmpty:
    """Tests for empty description handling."""

    def test_empty_description_fails(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("")
        assert result.success is False
        assert "empty" in result.error.lower()

    def test_whitespace_description_fails(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("   ")
        assert result.success is False


# ---------------------------------------------------------------------------
# create_skill: duplicate detection
# ---------------------------------------------------------------------------


class TestDuplicateDetection:
    """Tests for duplicate skill detection."""

    def test_similar_skills_recorded(self):
        coord, mg, mv, mm = _make_coordinator(similar_skills=["note", "remember"])
        result = coord.create_skill("Take notes")
        assert "note" in result.similar_skills

    def test_too_many_similar_blocks(self):
        coord, mg, mv, mm = _make_coordinator(
            similar_skills=["s1", "s2", "s3"],
        )
        result = coord.create_skill("Something similar")
        assert result.success is False
        assert result.duplicate_blocked is True

    def test_few_similar_allowed(self):
        coord, mg, mv, mm = _make_coordinator(
            similar_skills=["s1", "s2"],
        )
        result = coord.create_skill("Something similar")
        assert result.duplicate_blocked is False

    def test_block_duplicates_disabled(self):
        coord, mg, mv, mm = _make_coordinator(
            similar_skills=["s1", "s2", "s3", "s4", "s5"],
            block_duplicates=False,
        )
        result = coord.create_skill("Something")
        assert result.duplicate_blocked is False

    def test_duplicate_check_called(self):
        coord, mg, mv, mm = _make_coordinator()
        coord.create_skill("Track water")
        mg.check_duplicate.assert_called_once()


# ---------------------------------------------------------------------------
# create_skill: generation failure
# ---------------------------------------------------------------------------


class TestGenerationFailure:
    """Tests for generation failure handling."""

    def test_generation_failure(self):
        coord, mg, mv, mm = _make_coordinator(gen_success=False)
        result = coord.create_skill("Track water")
        assert result.success is False
        assert result.stage == STAGE_GENERATION
        assert "Generation failed" in result.error or "failed" in result.error.lower()

    def test_no_validation_on_gen_failure(self):
        coord, mg, mv, mm = _make_coordinator(gen_success=False)
        coord.create_skill("Track water")
        mv.validate_skill.assert_not_called()

    def test_no_activation_on_gen_failure(self):
        coord, mg, mv, mm = _make_coordinator(gen_success=False)
        coord.create_skill("Track water")
        mv.activate_skill.assert_not_called()


# ---------------------------------------------------------------------------
# create_skill: validation failure
# ---------------------------------------------------------------------------


class TestValidationFailure:
    """Tests for validation failure handling."""

    def test_validation_failure(self):
        coord, mg, mv, mm = _make_coordinator(val_valid=False)
        result = coord.create_skill("Track water")
        assert result.success is False
        assert result.stage == STAGE_VALIDATION

    def test_no_activation_on_val_failure(self):
        coord, mg, mv, mm = _make_coordinator(val_valid=False)
        coord.create_skill("Track water")
        mv.activate_skill.assert_not_called()


# ---------------------------------------------------------------------------
# create_skill: activation failure
# ---------------------------------------------------------------------------


class TestActivationFailure:
    """Tests for activation failure handling."""

    def test_activation_failure(self):
        coord, mg, mv, mm = _make_coordinator(act_success=False)
        result = coord.create_skill("Track water")
        assert result.success is False
        assert result.stage == STAGE_ACTIVATION


# ---------------------------------------------------------------------------
# create_skill: dry run
# ---------------------------------------------------------------------------


class TestDryRun:
    """Tests for dry run mode."""

    def test_dry_run_no_activation(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", dry_run=True)
        assert result.success is True
        assert result.dry_run is True
        mv.activate_skill.assert_not_called()

    def test_dry_run_still_generates(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", dry_run=True)
        mg.generate_skill.assert_called_once()
        assert result.generation is not None

    def test_dry_run_still_validates(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", dry_run=True)
        mv.validate_skill.assert_called_once()
        assert result.validation is not None

    def test_dry_run_stage_complete(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", dry_run=True)
        assert result.stage == STAGE_COMPLETE


# ---------------------------------------------------------------------------
# create_skill: auto_activate=False
# ---------------------------------------------------------------------------


class TestAutoActivateDisabled:
    """Tests for auto_activate=False."""

    def test_no_activation_when_disabled(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", auto_activate=False)
        assert result.success is True
        mv.activate_skill.assert_not_called()

    def test_still_generates_and_validates(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.create_skill("Track water", auto_activate=False)
        mg.generate_skill.assert_called_once()
        mv.validate_skill.assert_called_once()


# ---------------------------------------------------------------------------
# preview_skill tests
# ---------------------------------------------------------------------------


class TestPreviewSkill:
    """Tests for preview_skill()."""

    def test_preview_is_dry_run(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.preview_skill("Track water")
        assert result.dry_run is True
        mv.activate_skill.assert_not_called()

    def test_preview_returns_result(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.preview_skill("Track water")
        assert result.success is True
        assert result.generation is not None


# ---------------------------------------------------------------------------
# rollback_skill tests
# ---------------------------------------------------------------------------


class TestRollbackSkill:
    """Tests for rollback_skill()."""

    def test_rollback_calls_deactivate(self):
        coord, mg, mv, mm = _make_coordinator()
        result = coord.rollback_skill("test_skill")
        mv.deactivate_skill.assert_called_once_with("test_skill")
        assert result is True

    def test_rollback_returns_false_on_failure(self):
        coord, mg, mv, mm = _make_coordinator()
        mv.deactivate_skill.return_value = False
        result = coord.rollback_skill("nonexistent")
        assert result is False


# ---------------------------------------------------------------------------
# get_creation_history tests
# ---------------------------------------------------------------------------


class TestGetCreationHistory:
    """Tests for get_creation_history()."""

    def test_empty_history(self):
        coord, mg, mv, mm = _make_coordinator()
        history = coord.get_creation_history()
        assert history == []

    def test_filters_new_skill_category(self):
        from anora_core.self_evolving.fix_memory import FixRecord, FixOutcome
        coord, mg, mv, mm = _make_coordinator()
        records = [
            FixRecord(category="new_skill", description="Skill A"),
            FixRecord(category="test_fix", description="Fix B"),
            FixRecord(category="new_skill", description="Skill C"),
        ]
        mm.get_recent.return_value = records
        history = coord.get_creation_history()
        assert len(history) == 2

    def test_respects_limit(self):
        from anora_core.self_evolving.fix_memory import FixRecord
        coord, mg, mv, mm = _make_coordinator()
        records = [
            FixRecord(category="new_skill", description=f"Skill {i}")
            for i in range(10)
        ]
        mm.get_recent.return_value = records
        history = coord.get_creation_history(limit=3)
        assert len(history) == 3


# ---------------------------------------------------------------------------
# get_stats tests
# ---------------------------------------------------------------------------


class TestGetStats:
    """Tests for get_stats()."""

    def test_empty_stats(self):
        coord, mg, mv, mm = _make_coordinator()
        stats = coord.get_stats()
        assert stats["total_skills_created"] == 0
        assert stats["successful"] == 0
        assert stats["failed"] == 0

    def test_with_records(self):
        from anora_core.self_evolving.fix_memory import FixRecord, FixOutcome
        coord, mg, mv, mm = _make_coordinator()
        records = [
            FixRecord(
                category="new_skill",
                description="A",
                outcome=FixOutcome(success=True),
            ),
            FixRecord(
                category="new_skill",
                description="B",
                outcome=FixOutcome(success=True),
            ),
            FixRecord(
                category="new_skill",
                description="C",
                outcome=FixOutcome(success=False),
            ),
            FixRecord(category="test_fix", description="D"),
        ]
        mm.get_all.return_value = records
        stats = coord.get_stats()
        assert stats["total_skills_created"] == 3
        assert stats["successful"] == 2
        assert stats["failed"] == 1

    def test_success_rate(self):
        from anora_core.self_evolving.fix_memory import FixRecord, FixOutcome
        coord, mg, mv, mm = _make_coordinator()
        records = [
            FixRecord(category="new_skill", outcome=FixOutcome(success=True)),
            FixRecord(category="new_skill", outcome=FixOutcome(success=False)),
        ]
        mm.get_all.return_value = records
        stats = coord.get_stats()
        assert stats["success_rate"] == 0.5


# ---------------------------------------------------------------------------
# process_request tests
# ---------------------------------------------------------------------------


class TestProcessRequest:
    """Tests for process_request()."""

    def test_process_request_equivalent(self):
        coord, mg, mv, mm = _make_coordinator()
        request = EvolutionRequest(description="Track water")
        result = coord.process_request(request)
        assert result.success is True

    def test_process_request_with_all_options(self):
        coord, mg, mv, mm = _make_coordinator()
        request = EvolutionRequest(
            description="Track water",
            skill_name="water",
            requested_by="user1",
            force_tier="api",
            dry_run=True,
        )
        result = coord.process_request(request)
        assert result.success is True
        assert result.dry_run is True
