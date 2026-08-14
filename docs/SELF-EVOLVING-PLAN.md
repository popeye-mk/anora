# ANORA -- SELF-EVOLVING IMPLEMENTATION PLAN

> **Purpose**: Staged plan to make Anora self-aware, self-diagnosing, self-repairing,
> and eventually self-extending.
>
> **Rule**: ONE PHASE = multiple sessions. Each step within a phase = ONE session.
> All 4,790+ existing tests must pass at every step.
>
> **Created**: 2026-04-24
> **Updated**: 2026-04-25 -- Phase 4 COMPLETE (188 new tests, 5,288+ total)
> **Hardware**: GTX 1650 4GB (GPU) + 32GB RAM (CPU) + Claude API (fallback)

---

## CURRENT STATUS

```
PHASE 1: Self-Awareness Engine    -- COMPLETE (2026-04-24, 109 tests)
PHASE 2: Self-Diagnosis           -- COMPLETE (2026-04-25, 98 tests)
PHASE 3: Self-Repair              -- COMPLETE (2026-04-25, 192 tests)
PHASE 4: Self-Extension           -- COMPLETE (2026-04-25, 188 tests)
```

---

## HARDWARE MODEL STRATEGY

| Tier | Hardware | Model | Role | When |
|------|----------|-------|------|------|
| Fast | GPU 4GB VRAM | llama3.2:3b | Routing, classification, quick commands | Every request |
| Code | CPU 32GB RAM | qwen2.5-coder:7b | Code reading, writing, repair | Self-repair tasks |
| API  | Cloud | Claude | Complex fixes, new skill generation | Hard problems only |

---

## PHASE OVERVIEW

| Phase | Name | What Anora Gains | Depends On |
|-------|------|------------------|------------|
| **1** | Self-Awareness Engine | Reads & indexes her own codebase into FAISS | Existing FAISS infra |
| **2** | Self-Diagnosis | Detects failures, weak spots, test gaps | Phase 1 |
| **3** | Self-Repair | Fixes simple problems using Ollama locally | Phase 1 + 2 |
| **4** | Self-Extension | Writes NEW skills from user requests | Phase 1 + 2 + 3 |

---

## PHASE 1: SELF-AWARENESS ENGINE (DETAILED) -- COMPLETE

> **Status**: ALL STEPS COMPLETE -- 2026-04-24
> **Tests**: 109 new tests (46 indexer + 31 fix memory + 32 self-awareness)
> **Regressions**: 0 (4,701 existing tests still pass)

### Goal
Anora reads her own codebase into a dedicated FAISS index so she can answer:
- "What skills exist and where are they defined?"
- "What agents exist and what domains do they cover?"
- "What tests cover what functionality?"
- "What is my architecture? How does routing work?"
- "What fixes have I made before and did they work?"

### Architecture

```
anora_core/
  self_evolving/                    <- NEW package
    __init__.py
    codebase_indexer.py             <- Parses & indexes codebase into FAISS
    fix_memory.py                   <- Tracks past fixes and their outcomes
    self_awareness.py               <- Unified query interface for self-knowledge

data/
  self_evolving/                    <- NEW data directory
    codebase_index.faiss            <- FAISS index of code chunks
    codebase_index_metadata.json    <- Metadata for each indexed chunk
    codebase_index_state.json       <- Fingerprint/freshness tracking
    fix_history.json                <- Log of all fixes with outcomes

tests/
  test_codebase_indexer.py          <- Tests for codebase indexing
  test_fix_memory.py                <- Tests for fix history tracking
  test_self_awareness.py            <- Tests for unified query interface
```

### Step 1.1: Create `anora_core/self_evolving/` package -- DONE
### Step 1.2: Create `anora_core/self_evolving/fix_memory.py` -- DONE
### Step 1.3: Create `anora_core/self_evolving/self_awareness.py` -- DONE
### Step 1.4: Integration & Validation -- DONE

**Phase 1 Total: 4 steps, 109 new tests, 0 regressions.**

---

## PHASE 2: SELF-DIAGNOSIS (DETAILED) -- COMPLETE

> **Status**: ALL STEPS COMPLETE -- 2026-04-25
> **Tests**: 98 new tests (37 test_runner + 34 ragas_monitor + 27 diagnosis_engine)
> **Regressions**: 0 (all existing tests still pass)

### Goal
Anora can detect when something is wrong:
- Failed tests -> which module, which skill
- Weak RAGAS scores -> which agent, which query type
- Missing test coverage -> which skills have no tests
- Stale dependencies -> which imports are broken
- Performance degradation -> which queries are slow

### Architecture

```
anora_core/
  self_evolving/
    test_runner.py              <- Wraps pytest programmatically, parses results
    ragas_monitor.py            <- Monitors RAGAS scores over time, detects regressions
    diagnosis.py                <- DiagnosisEngine: runs checks, produces Issue reports

tests/
  test_diagnosis_test_runner.py <- Tests for pytest wrapper and output parsing
  test_diagnosis_ragas_monitor.py <- Tests for RAGAS monitoring and regression detection
  test_diagnosis_engine.py      <- Tests for DiagnosisEngine full/quick checks
```

### Step 2.1: Create `anora_core/self_evolving/test_runner.py` -- DONE
### Step 2.2: Create `anora_core/self_evolving/ragas_monitor.py` -- DONE
### Step 2.3: Create `anora_core/self_evolving/diagnosis.py` -- DONE
### Step 2.4: Integration & Validation -- DONE

**Phase 2 Total: 4 steps, 98 new tests, 0 regressions.**

---

## PHASE 3: SELF-REPAIR (DETAILED) -- COMPLETE

> **Status**: ALL STEPS COMPLETE -- 2026-04-25
> **Tests**: 192 new tests (58 code_generator + 75 safety_guard + 59 repair_engine)
> **Regressions**: 0 (all existing tests still pass)

### Goal
Anora can fix simple problems herself:
- Fix failing tests by reading error + code context
- Fix broken imports
- Fix config mismatches
- Repair corrupted data files
- For complex fixes: escalate to Claude API

### Architecture

```
anora_core/
  self_evolving/
    code_generator.py           <- Wraps Ollama/Claude for LLM code generation
    safety_guard.py             <- Validates fixes before applying (syntax, diff, backup)
    repair_engine.py            <- RepairEngine: orchestrates full repair loop

data/
  self_evolving/
    backups/                    <- File backups before modifications
    fix_history.json            <- Updated with repair outcomes

tests/
  test_code_generator.py        <- Tests for code generation and model routing
  test_safety_guard.py          <- Tests for safety validation and backup/rollback
  test_repair_engine.py         <- Tests for full repair orchestration
```

### Step 3.1: Create `anora_core/self_evolving/code_generator.py` -- DONE

Core class: `CodeGenerator`

```python
class CodeGenerator:
    """Wraps Ollama and Claude for LLM-based code generation."""

    def generate_fix(self, issue_description, file_content, file_path,
                     error_context, similar_fixes, complexity, force_tier) -> GenerationResult:
        """Generate a code fix for the given issue."""

    def generate_raw(self, prompt, tier) -> GenerationResult:
        """Send a raw prompt to a specific model tier."""

    def check_model_availability(self, tier) -> bool:
        """Check if a model tier is available."""

    def get_available_tiers(self) -> List[str]:
        """Return list of available model tiers."""
```

**Model Routing:**
```
Issue complexity -> Model selection:
  Simple (import fix, config)       -> llama3.2:3b (GPU, fast)
  Medium (test fix, small refactor) -> qwen2.5-coder:7b (CPU)
  Complex (new logic, architecture) -> Claude API (cost-controlled)
```

**Key functions:**
- `classify_complexity(description, error_context, file_count)` -> Complexity
- `select_model_tier(complexity)` -> str
- `_extract_code_from_response(response)` -> (code, explanation)
- `_build_fix_prompt(...)` -> str

**Data structures:**
```python
class Complexity(Enum):
    SIMPLE = "simple"
    MEDIUM = "medium"
    COMPLEX = "complex"

@dataclass
class GenerationResult:
    code: str; explanation: str; model_used: str; model_tier: str
    prompt_tokens: int; completion_tokens: int; duration_seconds: float
    success: bool; error: str; raw_response: str

@dataclass
class ModelConfig:
    name: str; tier: ModelTier; base_url: str; api_key: str
    max_tokens: int; temperature: float; timeout: int
```

**Tests: `tests/test_code_generator.py`** (58 tests)
- Complexity classification: import/syntax/config -> SIMPLE, test/assertion -> MEDIUM, architecture/feature -> COMPLEX
- Model tier selection: SIMPLE->fast, MEDIUM->code, COMPLEX->api
- Response extraction: standard format, fallback python block, generic block, no code
- Prompt building: includes description, error context, similar fixes, import shortcut
- GenerationResult/ModelConfig: defaults, to_dict, serialization
- CodeGenerator: init, custom models, ollama URL, fallback chains
- Generate fix: calls correct model, fallback on failure, no fallback mode, all tiers fail
- Generate raw: success, unknown tier
- Model availability: API with/without key, unknown tier
- Ollama/Claude call mocking

### Step 3.2: Create `anora_core/self_evolving/safety_guard.py` -- DONE

Core class: `SafetyGuard`

```python
class SafetyGuard:
    """Validates generated fixes before they are applied."""

    def validate_fix(self, file_path, original_content, fixed_content,
                     skip_syntax) -> SafetyVerdict:
        """Validate a proposed fix before applying it."""

    def validate_new_file(self, file_path, content) -> SafetyVerdict:
        """Validate a new file being created."""

    def create_backup(self, file_path) -> Optional[BackupInfo]:
        """Create a backup of a file before modifying it."""

    def apply_fix(self, file_path, fixed_content, create_backup) -> bool:
        """Apply a fix to a file."""

    def rollback(self, file_path) -> bool:
        """Rollback a file to its backup."""

    def cleanup_backups(self, max_age_hours) -> int:
        """Remove old backup files."""
```

**Safety Rules:**
1. **Never modify** without backup
2. **Always validate syntax** (AST parse for Python)
3. **Forbidden files** cannot be modified (.git/, OllamaApp/, assets/)
4. **Protected files** require human approval (server.py, config/schema.py, auth)
5. **Diff size limit**: max 200 lines changed
6. **File size limit**: max 500KB
7. **Similarity threshold**: min 30% similar (prevents total rewrites)
8. **Dangerous pattern detection**: os.system, eval, exec, shutil.rmtree

**Data structures:**
```python
@dataclass
class SafetyVerdict:
    safe: bool; reason: str; warnings: List[str]
    checks_passed: List[str]; checks_failed: List[str]
    diff_stats: Dict[str, int]

@dataclass
class BackupInfo:
    original_path: str; backup_path: str; timestamp: str; file_size: int
```

**Utility functions:**
- `compute_diff_stats(original, fixed)` -> Dict
- `compute_similarity(original, fixed)` -> float
- `generate_unified_diff(original, fixed, file_path)` -> str

**Tests: `tests/test_safety_guard.py`** (75 tests)
- SafetyVerdict/BackupInfo: defaults, to_dict
- Diff utilities: identical, added, removed, changed, empty, similarity
- Syntax validation: valid, invalid, empty, complex code
- File protection: protected files detected, forbidden files blocked, normal files pass
- validate_fix: valid fix passes, empty rejected, forbidden rejected, syntax error rejected,
  skip syntax for non-Python, diff too large, file too large, too different, protected warning,
  dangerous pattern warning, diff stats populated, all checks pass
- validate_new_file: valid, empty, forbidden, syntax error, non-Python, oversized
- Backup: create, nonexistent file, get, not found, list empty, list after create
- Apply and rollback: apply fix, creates backup, no backup mode, rollback restores,
  rollback no backup, creates directories
- Cleanup: no backups, preserves recent
- Dangerous patterns: os.system, eval, exec, rmtree, safe code, subprocess, __import__

### Step 3.3: Create `anora_core/self_evolving/repair_engine.py` -- DONE

Core class: `RepairEngine`

```python
class RepairEngine:
    """Generates and applies fixes for diagnosed issues."""

    def repair_issue(self, issue: Issue) -> RepairReport:
        """Attempt to repair a single diagnosed issue."""

    def repair_all(self, issues: List[Issue], max_repairs) -> BatchRepairReport:
        """Attempt to repair multiple issues."""

    def can_repair(self, issue: Issue) -> bool:
        """Check if an issue can be automatically repaired."""
```

**Repair Pipeline:**
```
Issue received
  -> Step 1: Check if repairable (test_failure, import_error, stale_index)
  -> Step 2: Handle special cases (stale_index -> rebuild)
  -> Step 3: Determine affected file
  -> Step 4: Check if protected (requires human approval)
  -> Step 5: Read file content
  -> Step 6: Search similar past fixes (FixMemory)
  -> Step 7: Get baseline test count
  -> Step 8: Attempt repair (up to 3 attempts):
       a. Generate fix (CodeGenerator)
       b. Validate fix (SafetyGuard)
       c. Apply fix (with backup)
       d. Run targeted tests
       e. Rollback if tests regress
  -> Step 9: Record outcome in FixMemory
```

**Tests: `tests/test_repair_engine.py`** (59 tests)

### Step 3.4: Integration & Validation -- DONE

**Phase 3 Total: 4 steps, 192 new tests, 0 regressions.**

---

## PHASE 4: SELF-EXTENSION (DETAILED) -- COMPLETE

> **Status**: ALL STEPS COMPLETE -- 2026-04-25
> **Tests**: 188 new tests (75 skill_generator + 61 skill_validator + 52 evolution_coordinator)
> **Regressions**: 0 (all existing tests still pass)

### Goal
Anora can write NEW skills from user requests alone:
- "Anora, I want a skill that tracks my water intake"
- Anora generates: skill function, aliases (EN/NL/FR), tests
- Validates with syntax checks + pattern validation
- Registers via auto_discover
- Records in fix memory as "new_skill"

### Architecture

```
anora_core/
  self_evolving/
    skill_generator.py          <- Generates new skill files from descriptions
    skill_validator.py          <- Validates generated skills before activation
    evolution_coordinator.py    <- Orchestrates the full self-evolution loop

tests/
  test_skill_generator.py       <- Tests for skill generation (75 tests)
  test_skill_validator.py       <- Tests for skill validation (61 tests)
  test_evolution_coordinator.py <- Tests for evolution coordination (52 tests)
```

### Step 4.1: Create `anora_core/self_evolving/skill_generator.py` -- DONE

Core class: `SkillGenerator`

```python
class SkillGenerator:
    """Generates new skill files from natural language descriptions."""

    def generate_skill(self, description, skill_name, force_tier) -> SkillGenerationResult:
        """Generate a new skill from a natural language description."""

    def generate_spec(self, description, skill_name, force_tier) -> Optional[SkillSpec]:
        """Generate just the skill specification (no code)."""

    def check_duplicate(self, description) -> List[str]:
        """Check if a similar skill already exists."""
```

**Generation Pipeline:**
```
User request
  -> Step 1: Check for similar existing skills (SelfAwareness)
  -> Step 2: Generate skill spec (LLM or fallback)
     - Name, commands, aliases (EN/NL/FR), data storage, category
  -> Step 3: Generate skill code (CodeGenerator, up to 3 attempts)
     - Follows SKILLS list pattern for auto_discover
     - Each function takes (args, speaker) -> CommandResult
  -> Step 4: Generate test code (CodeGenerator or minimal fallback)
     - pytest classes, mock_rt fixture, per-command tests
```

**Data structures:**
```python
@dataclass
class SkillSpec:
    name: str; description: str; commands: List[str]
    aliases_en: List[str]; aliases_nl: List[str]; aliases_fr: List[str]
    data_storage: str; needs_approval: bool; category: str

@dataclass
class SkillGenerationResult:
    success: bool; skill_name: str; skill_file_path: str; test_file_path: str
    skill_code: str; test_code: str; spec: Optional[SkillSpec]
    model_used: str; model_tier: str; duration_seconds: float
    error: str; similar_skills: List[str]; generation_attempts: int
```

**Key functions:**
- `parse_spec_response(response)` -> Optional[SkillSpec]
- `sanitize_skill_name(name)` -> str
- `build_spec_from_description(description, skill_name)` -> SkillSpec
- `extract_code_from_response(response)` -> (code, explanation)

**Tests: `tests/test_skill_generator.py`** (75 tests)
- SkillSpec: defaults, to_dict, from_dict, ignores unknown keys, all aliases
- SkillGenerationResult: defaults, to_dict, with/without spec, similar skills
- parse_spec_response: full spec, minimal, missing name/description, sanitization,
  data storage validation (json/sqlite/memory), needs_approval, empty, garbage,
  case insensitive, commands with spaces
- sanitize_skill_name: valid, spaces, hyphens, uppercase, special chars, multiple
  underscores, leading/trailing, empty, numbers, whitespace only
- build_spec_from_description: explicit name, inferred name, inferred commands,
  default commands, basic aliases, sanitized name, stop words, multiple actions
- extract_code_from_response: standard format, python block, generic block, no code,
  empty, explanation only, multiple blocks, language tag
- SkillGenerator: init, custom settings, injected deps
- generate_skill: empty/whitespace fails, successful generation, explicit name override,
  fallback spec, code generation failure, test fallback to minimal, force tier,
  duration tracked, similar skills detected
- generate_spec: success, explicit name, failure, parse failure
- check_duplicate: no duplicates, finds duplicates, low score excluded, non-skill excluded,
  exception returns empty
- Minimal test generation: valid python, pytest import, mock fixture, class per command,
  skills list test, three tests per command, empty commands
- Internal helpers: existing skills summary, similar skills dedup, max five

### Step 4.2: Create `anora_core/self_evolving/skill_validator.py` -- DONE

Core class: `SkillValidator`

```python
class SkillValidator:
    """Validates generated skills before activation."""

    def validate_skill(self, skill_code, test_code, skill_name, run_tests) -> ValidationResult:
        """Validate generated skill code before activation."""

    def activate_skill(self, skill_code, test_code, skill_name, validation_result) -> ActivationResult:
        """Write skill and test files to disk and record in fix memory."""

    def deactivate_skill(self, skill_name) -> bool:
        """Remove a generated skill (for rollback)."""
```

**Validation Checks:**
1. Non-empty code
2. File size within limits (50KB skill, 100KB test)
3. Valid Python syntax (AST parse)
4. SKILLS list present and non-empty
5. skill_* functions exist
6. Aliases present (warning if missing)
7. No forbidden imports (subprocess, ctypes, socket, pickle)
8. Dangerous pattern detection (os.system, eval, exec)
9. Function signature check (args, speaker)
10. Test code syntax validation
11. Optional test execution

**Data structures:**
```python
@dataclass
class ValidationResult:
    valid: bool; skill_name: str
    checks_passed: List[str]; checks_failed: List[str]
    warnings: List[str]; errors: List[str]
    test_result: Optional[TestRunResult]
    skill_functions: List[str]; alias_count: int

@dataclass
class ActivationResult:
    success: bool; skill_name: str
    skill_file_path: str; test_file_path: str
    fix_id: str; error: str
```

**Tests: `tests/test_skill_validator.py`** (61 tests)
- ValidationResult: defaults, to_dict, summary valid/invalid, with/without test result
- ActivationResult: defaults, to_dict
- SkillValidator: init, custom settings, injected deps
- Syntax validation: valid passes, invalid fails, empty fails, whitespace fails
- SKILLS list: valid, missing, empty, not a list
- Skill functions: extraction, no functions, bad signature warns, correct no warning
- Aliases: counts, no aliases warns
- Imports/patterns: forbidden import fails, clean passes, dangerous warns, eval/exec detected
- File size: normal passes, oversized fails
- Test code: valid syntax, invalid warns, oversized warns, no test ok
- Full pipeline: all checks pass, duration tracked, run_tests disabled/override
- Activation: valid skill, invalid fails, existing fails, records fix, precomputed validation
- Deactivation: existing, nonexistent, partial
- Internal methods: syntax, skills list, function extraction, alias counting,
  forbidden imports, dangerous patterns, function signatures

### Step 4.3: Create `anora_core/self_evolving/evolution_coordinator.py` -- DONE

Core class: `EvolutionCoordinator`

```python
class EvolutionCoordinator:
    """Orchestrates the full self-extension loop."""

    def create_skill(self, description, skill_name, requested_by,
                     force_tier, auto_activate, dry_run) -> EvolutionResult:
        """Create a new skill from a natural language description."""

    def preview_skill(self, description, skill_name) -> EvolutionResult:
        """Preview what would be generated without activating."""

    def rollback_skill(self, skill_name) -> bool:
        """Remove a previously created skill."""

    def get_creation_history(self, limit) -> List[Dict]:
        """Get recent skill creation history."""

    def get_stats(self) -> Dict[str, Any]:
        """Get self-extension statistics."""
```

**Full Pipeline:**
```
User request ("I want a skill that tracks water intake")
  -> Stage 1: DUPLICATE CHECK
     - Search existing skills for similar functionality
     - Block if too many similar (configurable threshold)
  -> Stage 2: GENERATION
     - Generate spec (name, commands, aliases EN/NL/FR)
     - Generate skill code (follows SKILLS pattern)
     - Generate test code (pytest with mocks)
  -> Stage 3: VALIDATION
     - Syntax check, SKILLS list, functions, imports, patterns
     - Optional test execution
  -> Stage 4: ACTIVATION (unless dry_run)
     - Write skills/{name}.py and tests/test_{name}.py
     - Record in FixMemory as "new_skill"
  -> Result: EvolutionResult with full audit trail
```

**Data structures:**
```python
@dataclass
class EvolutionRequest:
    description: str; skill_name: str; requested_by: str
    force_tier: Optional[str]; auto_activate: bool; dry_run: bool

@dataclass
class EvolutionResult:
    success: bool; skill_name: str; stage: str
    generation: Optional[SkillGenerationResult]
    validation: Optional[ValidationResult]
    activation: Optional[ActivationResult]
    similar_skills: List[str]; duplicate_blocked: bool
    error: str; duration_seconds: float; dry_run: bool
```

**Tests: `tests/test_evolution_coordinator.py`** (52 tests)
- EvolutionRequest: defaults, to_dict, force_tier
- EvolutionResult: defaults, to_dict, with/without generation/validation/activation,
  summary success/duplicate/failure
- EvolutionCoordinator: init, custom settings, injected deps
- Success path: full pipeline, calls generator/validator/activator, duration, force tier
- Empty description: fails
- Duplicate detection: similar recorded, too many blocks, few allowed, disabled, called
- Generation failure: fails, no validation/activation called
- Validation failure: fails, no activation called
- Activation failure: fails
- Dry run: no activation, still generates/validates, stage complete
- Auto-activate disabled: no activation, still generates/validates
- Preview: is dry run, returns result
- Rollback: calls deactivate, returns false on failure
- History: empty, filters new_skill, respects limit
- Stats: empty, with records, success rate
- Process request: equivalent to create_skill, with all options

### Step 4.4: Integration & Validation -- DONE

- Export from `anora_core/self_evolving/__init__.py` (13 new exports)
- Run new tests: all 188 Phase 4 tests pass
- Run full test suite: all existing tests still pass (0 regressions)
- Integrates with Phase 1 (SelfAwareness), Phase 2 (TestRunner), Phase 3 (CodeGenerator, SafetyGuard)

**Phase 4 Total: 4 steps, 188 new tests, 0 regressions.**

---

## DEPENDENCY GRAPH

```
Phase 1: Self-Awareness
    +-- CodebaseIndexer (FAISS index of code)
    +-- FixMemory (fix history tracking)
    +-- SelfAwareness (unified query)
            |
Phase 2: Self-Diagnosis
    +-- DiagnosisEngine (find problems)
    +-- TestRunner (pytest wrapper)
    +-- RAGASMonitor (score tracking)
            |
Phase 3: Self-Repair
    +-- RepairEngine (generate fixes)
    +-- CodeGenerator (Ollama/Claude wrapper)
    +-- SafetyGuard (validate before apply)
            |
Phase 4: Self-Extension
    +-- SkillGenerator (new skill creation)
    +-- SkillValidator (test + register)
    +-- EvolutionCoordinator (full loop)
```

---

## RISK MITIGATION

| Risk | Mitigation |
|------|-----------|
| Fix breaks existing tests | Always run full pytest before + after. Rollback on regression. |
| FAISS index too large | Code chunks are small (~500 chars avg). 5000 chunks x 384 dims = ~7MB. Trivial. |
| Ollama generates bad code | Safety guard validates syntax + runs tests. Max 3 retries. |
| Claude API costs | Only called for complex fixes. Budget cap in config. Track usage. |
| Infinite repair loop | Max attempts per issue. Cooldown period. Human escalation. |
| Self-modification corruption | Git-style backup before every change. Atomic file writes. |
| Generated skill is harmful | SkillValidator checks: no forbidden imports, no dangerous patterns, syntax valid. |
| Duplicate skills | EvolutionCoordinator checks existing skills before generating. Configurable threshold. |
| Generated skill breaks tests | SkillValidator can run tests before activation. Rollback on failure. |
