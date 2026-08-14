"""Evolution Coordinator — orchestrates the full self-extension loop.

Ties together SkillGenerator, SkillValidator, and FixMemory to handle
the complete lifecycle of creating a new skill from a user request:

1. Parse the user request
2. Check for duplicate skills
3. Generate skill code + tests (SkillGenerator)
4. Validate the generated code (SkillValidator)
5. Activate the skill (write files, register)
6. Record the outcome in FixMemory
7. Rollback if anything fails

Stage K additions:
- _ask_claude(): Escalate failed repairs to Claude API
- implement_step(): Implement a stage step from the brainstorm plan
- repair_from_description(): Fix a user-described problem

Example::

    coord = EvolutionCoordinator("/path/to/anora")
    result = coord.create_skill("Track my daily water intake")
    if result.success:
        print(f"New skill '{result.skill_name}' activated!")
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.self_evolving.code_generator import CodeGenerator
from anora_core.self_evolving.fix_memory import FixMemory, FixOutcome, FixRecord
from anora_core.self_evolving.self_awareness import SelfAwareness
from anora_core.self_evolving.skill_generator import (
    SkillGenerator,
    SkillGenerationResult,
    SkillSpec,
)
from anora_core.self_evolving.skill_validator import (
    ActivationResult,
    SkillValidator,
    ValidationResult,
)

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# K2.1: Claude escalation data structures
# ---------------------------------------------------------------------------


@dataclass
class ClaudeFixResponse:
    """Structured response from Claude API for a repair escalation."""

    diagnosis: str = ""
    fix_file: str = ""          # relative path
    fix_code: str = ""          # complete fixed code
    test_code: str = ""         # pytest test to verify
    fix_memory_note: str = ""   # lesson learned
    category: str = ""          # import_fix | logic_fix | etc.
    parsed_ok: bool = False     # False if Claude response was unparseable

    def to_dict(self) -> Dict[str, Any]:
        return {
            "diagnosis": self.diagnosis,
            "fix_file": self.fix_file,
            "fix_code": self.fix_code[:500] if self.fix_code else "",
            "test_code": self.test_code[:500] if self.test_code else "",
            "fix_memory_note": self.fix_memory_note,
            "category": self.category,
            "parsed_ok": self.parsed_ok,
        }


# ---------------------------------------------------------------------------
# K7.2: Stage implementation data structures
# ---------------------------------------------------------------------------


@dataclass
class EscalationContext:
    """Context for Roo → Claude handoff when Anora is stuck."""

    step_id: str = ""
    step_description: str = ""
    files_attempted: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    test_output: str = ""
    relevant_code: List[str] = field(default_factory=list)
    message_for_claude: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "step_description": self.step_description,
            "files_attempted": self.files_attempted,
            "errors": self.errors,
            "test_output": self.test_output[:2000],
            "relevant_code": [c[:500] for c in self.relevant_code],
            "message_for_claude": self.message_for_claude,
        }

    def format_escalation_message(self) -> str:
        """Format the escalation message for Roo → Claude handoff."""
        lines = [
            "═══════════════════════════════════════════════════════",
            f"ANORA ESCALATION — Step {self.step_id}",
            "═══════════════════════════════════════════════════════",
            "",
            f"Anora tried to implement Step {self.step_id} and failed after 3 attempts.",
            "",
            "STEP DESCRIPTION:",
            self.step_description,
            "",
            "WHAT ANORA TRIED:",
            "\n".join(f"  - {f}" for f in self.files_attempted) if self.files_attempted else "  (no files attempted)",
            "",
            "ERRORS:",
            "\n".join(self.errors[:10]) if self.errors else "  (no errors captured)",
            "",
            "RELEVANT EXISTING CODE:",
            "\n".join(self.relevant_code[:5]) if self.relevant_code else "  (no relevant code found)",
            "",
            "WHAT ANORA NEEDS:",
            "A complete, working implementation of the step above,",
            "following Anora's codebase conventions (see system prompt).",
            "Include: all files, all tests, all config keys, all aliases.",
            "Use the DIAGNOSIS / FIX / TEST / FIX_MEMORY_NOTE format.",
            "═══════════════════════════════════════════════════════",
        ]
        return "\n".join(lines)


@dataclass
class StepResult:
    """Result of implementing a stage step."""

    step_id: str = ""
    success: bool = False
    needs_escalation: bool = False
    files_created: List[str] = field(default_factory=list)
    tests_added: int = 0
    test_count_before: int = 0
    test_count_after: int = 0
    escalation_context: Optional[EscalationContext] = None
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step_id": self.step_id,
            "success": self.success,
            "needs_escalation": self.needs_escalation,
            "files_created": self.files_created,
            "tests_added": self.tests_added,
            "test_count_before": self.test_count_before,
            "test_count_after": self.test_count_after,
            "error": self.error,
        }


# ---------------------------------------------------------------------------
# Original data structures
# ---------------------------------------------------------------------------


@dataclass
class EvolutionRequest:
    """A request to create a new skill."""

    description: str = ""           # What the skill should do
    skill_name: str = ""            # Optional explicit name
    requested_by: str = ""          # Who requested it (speaker/user)
    force_tier: Optional[str] = None  # Force model tier
    auto_activate: bool = True      # Activate immediately if valid
    dry_run: bool = False           # Generate but don't write files

    def to_dict(self) -> Dict[str, Any]:
        return {
            "description": self.description,
            "skill_name": self.skill_name,
            "requested_by": self.requested_by,
            "force_tier": self.force_tier,
            "auto_activate": self.auto_activate,
            "dry_run": self.dry_run,
        }


@dataclass
class EvolutionResult:
    """Complete result of a skill creation attempt."""

    success: bool = False
    skill_name: str = ""
    stage: str = ""                 # Which stage completed/failed
    generation: Optional[SkillGenerationResult] = None
    validation: Optional[ValidationResult] = None
    activation: Optional[ActivationResult] = None
    similar_skills: List[str] = field(default_factory=list)
    duplicate_blocked: bool = False
    error: str = ""
    duration_seconds: float = 0.0
    dry_run: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "skill_name": self.skill_name,
            "stage": self.stage,
            "generation": self.generation.to_dict() if self.generation else None,
            "validation": self.validation.to_dict() if self.validation else None,
            "activation": self.activation.to_dict() if self.activation else None,
            "similar_skills": self.similar_skills,
            "duplicate_blocked": self.duplicate_blocked,
            "error": self.error,
            "duration_seconds": round(self.duration_seconds, 2),
            "dry_run": self.dry_run,
        }

    @property
    def summary(self) -> str:
        if self.success:
            return f"✅ Skill '{self.skill_name}' created successfully"
        if self.duplicate_blocked:
            return f"⚠️ Similar skills exist: {', '.join(self.similar_skills)}"
        return f"❌ Failed at {self.stage}: {self.error}"


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Maximum number of similar skills before blocking
_MAX_SIMILAR_BEFORE_BLOCK = 3

# Stages
STAGE_INIT = "init"
STAGE_DUPLICATE_CHECK = "duplicate_check"
STAGE_GENERATION = "generation"
STAGE_VALIDATION = "validation"
STAGE_ACTIVATION = "activation"
STAGE_COMPLETE = "complete"


# ---------------------------------------------------------------------------
# EvolutionCoordinator
# ---------------------------------------------------------------------------


class EvolutionCoordinator:
    """Orchestrates the full self-extension loop.

    Coordinates SkillGenerator, SkillValidator, and FixMemory to
    handle the complete lifecycle of creating a new skill.

    Usage::

        coord = EvolutionCoordinator("/path/to/anora")

        # Simple creation
        result = coord.create_skill("Track daily water intake")

        # With options
        result = coord.create_skill(
            "Track daily water intake",
            skill_name="water_tracker",
            force_tier="api",
        )

        # Dry run (generate but don't activate)
        result = coord.create_skill("Track water", dry_run=True)
        if result.success:
            print(result.generation.skill_code)
    """

    def __init__(
        self,
        project_root: str,
        data_dir: str = "data/self_evolving",
        skill_generator: Optional[SkillGenerator] = None,
        skill_validator: Optional[SkillValidator] = None,
        fix_memory: Optional[FixMemory] = None,
        self_awareness: Optional[SelfAwareness] = None,
        code_generator: Optional[CodeGenerator] = None,
        block_duplicates: bool = True,
        max_similar: int = _MAX_SIMILAR_BEFORE_BLOCK,
    ):
        self._project_root = str(project_root)
        self._data_dir = data_dir
        self._block_duplicates = block_duplicates
        self._max_similar = max_similar

        # Initialize shared components
        self._code_generator = code_generator or CodeGenerator()
        self._self_awareness = self_awareness or SelfAwareness(
            project_root=project_root, data_dir=data_dir,
        )
        self._fix_memory = fix_memory or FixMemory(
            f"{data_dir}/fix_history.json",
        )

        # Initialize Phase 4 components
        self._generator = skill_generator or SkillGenerator(
            project_root=project_root,
            data_dir=data_dir,
            code_generator=self._code_generator,
            self_awareness=self._self_awareness,
        )
        self._validator = skill_validator or SkillValidator(
            project_root=project_root,
            data_dir=data_dir,
            fix_memory=self._fix_memory,
        )

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def create_skill(
        self,
        description: str,
        skill_name: str = "",
        requested_by: str = "",
        force_tier: Optional[str] = None,
        auto_activate: bool = True,
        dry_run: bool = False,
    ) -> EvolutionResult:
        """Create a new skill from a natural language description.

        This is the main entry point for self-extension. It orchestrates
        the full pipeline: generate → validate → activate.

        Args:
            description: What the skill should do.
            skill_name: Optional explicit skill name.
            requested_by: Who requested the skill.
            force_tier: Force a specific model tier.
            auto_activate: Activate immediately if valid.
            dry_run: Generate but don't write files.

        Returns:
            EvolutionResult with the complete outcome.
        """
        request = EvolutionRequest(
            description=description,
            skill_name=skill_name,
            requested_by=requested_by,
            force_tier=force_tier,
            auto_activate=auto_activate,
            dry_run=dry_run,
        )
        return self.process_request(request)

    def process_request(self, request: EvolutionRequest) -> EvolutionResult:
        """Process a skill creation request through the full pipeline.

        Args:
            request: The EvolutionRequest to process.

        Returns:
            EvolutionResult with the complete outcome.
        """
        t0 = time.perf_counter()
        result = EvolutionResult(dry_run=request.dry_run)
        result.stage = STAGE_INIT

        # Validate request
        if not request.description or not request.description.strip():
            result.error = "Description is empty"
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Stage 1: Duplicate check
        result.stage = STAGE_DUPLICATE_CHECK
        similar = self._generator.check_duplicate(request.description)
        result.similar_skills = similar

        if self._block_duplicates and len(similar) >= self._max_similar:
            result.duplicate_blocked = True
            result.error = (
                f"Too many similar skills ({len(similar)}): "
                f"{', '.join(similar[:5])}"
            )
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Stage 2: Generation
        result.stage = STAGE_GENERATION
        gen_result = self._generator.generate_skill(
            description=request.description,
            skill_name=request.skill_name,
            force_tier=request.force_tier,
        )
        result.generation = gen_result
        result.skill_name = gen_result.skill_name

        if not gen_result.success:
            result.error = gen_result.error or "Generation failed"
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Stage 3: Validation
        result.stage = STAGE_VALIDATION
        val_result = self._validator.validate_skill(
            skill_code=gen_result.skill_code,
            test_code=gen_result.test_code,
            skill_name=gen_result.skill_name,
            run_tests=False,  # Don't run tests during validation (activation will)
        )
        result.validation = val_result

        if not val_result.valid:
            result.error = (
                f"Validation failed: {'; '.join(val_result.errors)}"
            )
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Stage 4: Activation (unless dry run)
        result.stage = STAGE_ACTIVATION
        if request.dry_run:
            result.success = True
            result.stage = STAGE_COMPLETE
            result.duration_seconds = time.perf_counter() - t0
            _log.info(
                "Dry run: skill '%s' generated and validated (not activated)",
                gen_result.skill_name,
            )
            return result

        if not request.auto_activate:
            result.success = True
            result.stage = STAGE_COMPLETE
            result.duration_seconds = time.perf_counter() - t0
            return result

        act_result = self._validator.activate_skill(
            skill_code=gen_result.skill_code,
            test_code=gen_result.test_code,
            skill_name=gen_result.skill_name,
            validation_result=val_result,
        )
        result.activation = act_result

        if not act_result.success:
            result.error = act_result.error or "Activation failed"
            result.duration_seconds = time.perf_counter() - t0
            return result

        # Success!
        result.success = True
        result.stage = STAGE_COMPLETE
        result.duration_seconds = time.perf_counter() - t0

        _log.info(
            "Skill '%s' created and activated in %.1fs (model: %s)",
            gen_result.skill_name,
            result.duration_seconds,
            gen_result.model_used,
        )
        return result

    def preview_skill(
        self,
        description: str,
        skill_name: str = "",
    ) -> EvolutionResult:
        """Preview what would be generated without activating.

        Equivalent to create_skill(..., dry_run=True).
        """
        return self.create_skill(
            description=description,
            skill_name=skill_name,
            dry_run=True,
        )

    def rollback_skill(self, skill_name: str) -> bool:
        """Remove a previously created skill.

        Args:
            skill_name: Name of the skill to remove.

        Returns:
            True if the skill was removed.
        """
        removed = self._validator.deactivate_skill(skill_name)
        if removed:
            _log.info("Rolled back skill: %s", skill_name)
        return removed

    def get_creation_history(self, limit: int = 20) -> List[Dict[str, Any]]:
        """Get recent skill creation history from fix memory.

        Returns:
            List of fix records for new_skill category.
        """
        records = self._fix_memory.get_recent(limit=limit * 2)
        skill_records = [
            r.to_dict() for r in records
            if r.category == "new_skill"
        ]
        return skill_records[:limit]

    def get_stats(self) -> Dict[str, Any]:
        """Get self-extension statistics."""
        all_records = self._fix_memory.get_all()
        skill_records = [r for r in all_records if r.category == "new_skill"]
        successful = [r for r in skill_records if r.succeeded]
        failed = [r for r in skill_records if r.outcome and not r.outcome.success]

        return {
            "total_skills_created": len(skill_records),
            "successful": len(successful),
            "failed": len(failed),
            "success_rate": (
                len(successful) / max(1, len(successful) + len(failed))
            ),
        }

    # ------------------------------------------------------------------
    # K2.1: Claude escalation
    # ------------------------------------------------------------------

    def _load_config(self) -> Dict[str, Any]:
        """Load anora_config.json for evolution settings."""
        config_path = os.path.join("data", "anora_config.json")
        try:
            if os.path.isfile(config_path):
                with open(config_path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _ask_claude(
        self,
        issue,
        attempts: Optional[List] = None,
    ) -> ClaudeFixResponse:
        """Escalate a failed repair to Claude API.

        Sends: problem description + error + code context + what was tried.
        Receives: structured fix (DIAGNOSIS / FIX / TEST / FIX_MEMORY_NOTE).

        Args:
            issue: The Issue that could not be fixed locally.
            attempts: List of previous RepairAttempt objects.

        Returns:
            ClaudeFixResponse with parsed fix or parsed_ok=False.
        """
        cfg = self._load_config()
        if not cfg.get("evolution_claude_api_enabled", True):
            _log.info("Claude API disabled by config — skipping escalation")
            return ClaudeFixResponse(
                diagnosis="Claude API disabled by config",
                parsed_ok=False,
            )

        # Check budget
        budget = cfg.get("evolution_claude_budget_per_night", 5)
        claude_calls = getattr(self, "_claude_calls_tonight", 0)
        if claude_calls >= budget:
            _log.info("Claude budget exhausted (%d/%d)", claude_calls, budget)
            return ClaudeFixResponse(
                diagnosis=f"Claude budget exhausted ({claude_calls}/{budget})",
                parsed_ok=False,
            )

        try:
            import anthropic
        except ImportError:
            _log.warning("anthropic package not installed — cannot escalate to Claude")
            return ClaudeFixResponse(
                diagnosis="anthropic package not installed",
                parsed_ok=False,
            )

        api_key = os.environ.get("ANTHROPIC_API_KEY", "")
        if not api_key:
            _log.warning("ANTHROPIC_API_KEY not set — cannot escalate to Claude")
            return ClaudeFixResponse(
                diagnosis="ANTHROPIC_API_KEY not set",
                parsed_ok=False,
            )

        # Build context from SelfAwareness
        issue_summary = getattr(issue, "summary", str(issue))
        issue_details = getattr(issue, "details", "")
        module_name = getattr(issue, "module_name", "")

        relevant_code = []
        try:
            self._self_awareness.ensure_index()
            results = self._self_awareness.search_code(issue_summary, top_k=5)
            relevant_code = [r.content[:500] for r in results]
        except Exception:
            pass

        # Build attempt history
        attempt_history = ""
        if attempts:
            for i, att in enumerate(attempts):
                model = getattr(att, "model_used", "unknown")
                error = getattr(att, "error", "unknown")
                attempt_history += f"\nAttempt {i+1} ({model}): {error}"

        model = cfg.get("evolution_claude_model", "claude-sonnet-4-20250514")
        max_tokens = cfg.get("evolution_claude_max_tokens", 4000)

        system_prompt = (
            "You are Anora's self-repair system. Anora is a Python voice assistant.\n"
            "You receive a problem that Anora's local models could not fix.\n"
            "Respond with EXACTLY this format:\n\n"
            "DIAGNOSIS:\n<your diagnosis of the root cause>\n\n"
            "FIX:\n```python\n<complete fixed code for the file>\n```\n\n"
            "FILE: <relative path to the file to fix>\n\n"
            "TEST:\n```python\n<pytest test to verify the fix>\n```\n\n"
            "FIX_MEMORY_NOTE:\n<lesson learned for future reference>\n\n"
            "CATEGORY: <import_fix|logic_fix|config_fix|test_fix|skill_fix>"
        )

        user_message = (
            f"PROBLEM: {issue_summary}\n\n"
            f"DETAILS: {issue_details}\n\n"
            f"MODULE: {module_name}\n\n"
            f"PREVIOUS ATTEMPTS:{attempt_history or ' none'}\n\n"
            f"RELEVANT CODE:\n{''.join(relevant_code) or 'none'}"
        )

        try:
            client = anthropic.Anthropic(api_key=api_key)
            response = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            )
            self._claude_calls_tonight = claude_calls + 1

            text = response.content[0].text if response.content else ""
            return self._parse_claude_response(text)

        except Exception as exc:
            _log.error("Claude API call failed: %s", exc)
            return ClaudeFixResponse(
                diagnosis=f"Claude API error: {exc}",
                parsed_ok=False,
            )

    def _parse_claude_response(self, text: str) -> ClaudeFixResponse:
        """Parse Claude's structured response into ClaudeFixResponse."""
        result = ClaudeFixResponse()

        if not text:
            return result

        # Parse DIAGNOSIS
        diag_match = re.search(r"DIAGNOSIS:\s*\n(.*?)(?=\n(?:FIX:|FILE:|TEST:|FIX_MEMORY_NOTE:|CATEGORY:)|$)", text, re.DOTALL)
        if diag_match:
            result.diagnosis = diag_match.group(1).strip()

        # Parse FIX code
        fix_match = re.search(r"FIX:\s*\n```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
        if fix_match:
            result.fix_code = fix_match.group(1).strip()

        # Parse FILE
        file_match = re.search(r"FILE:\s*(.+?)(?:\n|$)", text)
        if file_match:
            result.fix_file = file_match.group(1).strip()

        # Parse TEST code
        test_match = re.search(r"TEST:\s*\n```(?:python)?\s*\n(.*?)```", text, re.DOTALL)
        if test_match:
            result.test_code = test_match.group(1).strip()

        # Parse FIX_MEMORY_NOTE
        note_match = re.search(r"FIX_MEMORY_NOTE:\s*\n(.*?)(?=\n(?:CATEGORY:)|$)", text, re.DOTALL)
        if note_match:
            result.fix_memory_note = note_match.group(1).strip()

        # Parse CATEGORY
        cat_match = re.search(r"CATEGORY:\s*(\S+)", text)
        if cat_match:
            result.category = cat_match.group(1).strip()

        # Consider parsed OK if we got at least diagnosis and fix_code
        result.parsed_ok = bool(result.diagnosis and result.fix_code)

        return result

    def apply_claude_fix(self, fix: ClaudeFixResponse) -> bool:
        """Apply a ClaudeFixResponse via SafetyGuard.

        K2.2: Write fix_code to fix_file, write test_code, run pytest,
        commit or rollback, record in FixMemory.

        Returns:
            True if the fix was applied successfully.
        """
        if not fix.parsed_ok or not fix.fix_code or not fix.fix_file:
            _log.warning("Cannot apply unparseable Claude fix")
            return False

        try:
            from anora_core.self_evolving.safety_guard import SafetyGuard
            from anora_core.self_evolving.test_runner import TestRunner

            guard = SafetyGuard(self._project_root)
            runner = TestRunner(self._project_root)

            fix_path = os.path.join(self._project_root, fix.fix_file)

            # Backup original
            backup = guard.backup_file(fix_path) if os.path.isfile(fix_path) else None

            # Write fix
            os.makedirs(os.path.dirname(fix_path), exist_ok=True)
            with open(fix_path, "w", encoding="utf-8") as f:
                f.write(fix.fix_code)

            # Write test if provided
            test_path = None
            if fix.test_code:
                test_name = f"test_auto_fix_{fix.category or 'claude'}.py"
                test_path = os.path.join(self._project_root, "tests", test_name)
                with open(test_path, "w", encoding="utf-8") as f:
                    f.write(fix.test_code)

            # Run tests
            test_result = runner.run_tests(
                test_path=test_path or fix_path,
                timeout=60,
            )

            if test_result.passed:
                # Record success
                self._fix_memory.record(FixRecord(
                    description=f"Claude fix: {fix.diagnosis[:100]}",
                    category=fix.category or "claude_fix",
                    model_used="claude",
                    outcome=FixOutcome(success=True, details=fix.fix_memory_note),
                ))
                _log.info("Claude fix applied successfully: %s", fix.fix_file)
                return True
            else:
                # Rollback
                if backup:
                    guard.restore_file(backup)
                if test_path and os.path.isfile(test_path):
                    os.remove(test_path)
                self._fix_memory.record(FixRecord(
                    description=f"Claude fix FAILED: {fix.diagnosis[:100]}",
                    category=fix.category or "claude_fix",
                    model_used="claude",
                    outcome=FixOutcome(
                        success=False,
                        details=f"Tests failed after applying fix: {test_result.summary}",
                    ),
                ))
                _log.warning("Claude fix rolled back: tests failed")
                return False

        except Exception as exc:
            _log.error("Failed to apply Claude fix: %s", exc)
            return False

    # ------------------------------------------------------------------
    # K7.2: Stage step implementation
    # ------------------------------------------------------------------

    def implement_step(self, step) -> StepResult:
        """Try to implement a stage step using local models.

        If stuck after 3 attempts, packages an EscalationContext for Claude.

        Args:
            step: A StageStep from StageReader.

        Returns:
            StepResult with success status or escalation context.
        """
        result = StepResult(step_id=getattr(step, "step_id", ""))

        try:
            from anora_core.self_evolving.test_runner import TestRunner

            runner = TestRunner(self._project_root)

            # Count tests before
            try:
                result.test_count_before = runner.count_tests()
            except Exception:
                result.test_count_before = 0

            errors = []
            files_attempted = []

            # Try up to 3 times with local models
            for attempt in range(3):
                try:
                    # Generate code for each file to create
                    files_to_create = getattr(step, "files_to_create", [])
                    for file_path in files_to_create:
                        gen_result = self._code_generator.generate(
                            prompt=(
                                f"Create file {file_path} for step {step.step_id}: "
                                f"{step.title}\n\n{step.description[:2000]}"
                            ),
                            max_tokens=4000,
                        )
                        if gen_result.success:
                            full_path = os.path.join(self._project_root, file_path)
                            os.makedirs(os.path.dirname(full_path), exist_ok=True)
                            with open(full_path, "w", encoding="utf-8") as f:
                                f.write(gen_result.code)
                            files_attempted.append(file_path)
                            result.files_created.append(file_path)

                    # Generate tests
                    tests_to_write = getattr(step, "tests_to_write", [])
                    for test_path in tests_to_write:
                        gen_result = self._code_generator.generate(
                            prompt=(
                                f"Write pytest tests for step {step.step_id}: "
                                f"{step.title}\n\n{step.description[:2000]}"
                            ),
                            max_tokens=4000,
                        )
                        if gen_result.success:
                            full_path = os.path.join(self._project_root, test_path)
                            os.makedirs(os.path.dirname(full_path), exist_ok=True)
                            with open(full_path, "w", encoding="utf-8") as f:
                                f.write(gen_result.code)
                            result.tests_added += 1

                    # Run tests
                    test_result = runner.run_tests(timeout=120)
                    if test_result.passed:
                        result.success = True
                        # Mark step as done
                        try:
                            from anora_core.self_evolving.stage_reader import StageReader
                            reader = StageReader()
                            reader.mark_done(step.step_id)
                        except Exception:
                            pass
                        break
                    else:
                        errors.append(f"Attempt {attempt+1}: {test_result.summary}")

                except Exception as exc:
                    errors.append(f"Attempt {attempt+1}: {exc}")

            # If not successful after 3 attempts, escalate
            if not result.success:
                relevant_code = []
                try:
                    self._self_awareness.ensure_index()
                    search_results = self._self_awareness.search_code(
                        step.title, top_k=5,
                    )
                    relevant_code = [r.content[:500] for r in search_results]
                except Exception:
                    pass

                escalation = EscalationContext(
                    step_id=step.step_id,
                    step_description=step.description[:3000],
                    files_attempted=files_attempted,
                    errors=errors,
                    test_output=errors[-1] if errors else "",
                    relevant_code=relevant_code,
                )
                escalation.message_for_claude = escalation.format_escalation_message()
                result.needs_escalation = True
                result.escalation_context = escalation
                result.error = f"Failed after 3 attempts: {errors[-1] if errors else 'unknown'}"

            # Count tests after
            try:
                result.test_count_after = runner.count_tests()
            except Exception:
                result.test_count_after = result.test_count_before

        except Exception as exc:
            _log.error("implement_step failed: %s", exc)
            result.error = str(exc)

        return result

    def repair_from_description(self, description: str) -> StepResult:
        """Fix a user-described problem.

        Args:
            description: Natural language description of the problem.

        Returns:
            StepResult with repair outcome.
        """
        result = StepResult(step_id="user_reported")

        try:
            from anora_core.self_evolving.diagnosis import Issue
            from anora_core.self_evolving.repair_engine import RepairEngine

            issue = Issue(
                issue_id="user_reported",
                category="user_report",
                severity="warning",
                summary=description[:200],
                details=f"User reported: {description}",
                suggested_action="Investigate and fix the described problem.",
            )

            repair = RepairEngine(self._project_root, run_tests=False)
            repair_result = repair.repair_issue(issue)

            if hasattr(repair_result, "success") and repair_result.success:
                result.success = True
                result.files_created = [getattr(repair_result, "file_path", "")]
            else:
                result.error = getattr(repair_result, "error", "repair failed")

        except Exception as exc:
            _log.error("repair_from_description failed: %s", exc)
            result.error = str(exc)

        return result
