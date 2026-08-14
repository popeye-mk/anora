# Anora Project Health & Refactoring Plan (Completed)

## ✓ COMPLETION STATUS

### Refactor Progress (March 2026)
- **Phase 1 (Core Utilities)**: ✅ **COMPLETE** — `anora_core/utils.py` extracted, wrappers in `anora.py`, all imports working.
- **Phase 2 (Learning & Pending Facts)**: ✅ **COMPLETE** — `anora_core/learning.py` extracted (570 lines), direct imports in `anora.py`, redundant bridge import removed, all tests passing.
- **Phase 3 (Memory Operations)**: ✅ **COMPLETE** — `anora_core/memory.py` extracted, all 12 functions imported directly in `anora.py`, stale test day-of-week assertions made dynamic, security-test cooldown state reset, all 44 tests passing.
- **Phase 4 (Task & Reminder Management)**: ✅ **COMPLETE** — `anora_core/task_management.py` imported directly in `anora.py`; end-of-phase merge artifacts cleaned (`anora.py` syntax/import restored).
- **Phase 5 (Notes Management)**: ✅ **COMPLETE** — `anora_core/notes.py` extracted (65 lines), `notes_all`, `add_note`, `note_delete`, `note_search`, `summarize_text_basic` imported directly.
- **Phase 6 (Approval & Conversation History)**: ✅ **COMPLETE** — `anora_core/approval.py` extracted; `approval_risk`, `require_approval`, `conversation_add`, `conversation_get` imported directly in `anora.py`.
- **Phase 7 (Security & Audit)**: ✅ **COMPLETE** — `anora_core/security.py` extracted; `audit`, `security_alert_config_status`, `send_security_alert`, `trim_audit_log` imported directly in `anora.py`.
- **Phase 8 (Web & Wiki Operations)**: ✅ **COMPLETE** — `anora_core/web_operations.py` extracted; `wiki_summary`, `wiki_summary_for_language`, `CommandResult` imported directly in `anora.py`.
- **Phase 9 (Query & Search)**: ✅ **COMPLETE** — `anora_core/query_processing.py` extracted (240 lines); `best_belgium_topic_match`, `normalize_query_text`, `extract_subject_from_prompt`, `translate_text`, 5 helper functions + 2 constants imported directly in `anora.py`.
- **Phase 10 (Voice & Speaker)**: ✅ **COMPLETE** — `anora_core/voice_operations.py` extracted; `Speaker`, `listen_voice_once`, `accepted_wake_words`, `strip_wake_word_prefix`, `get_tts_diagnostics` imported directly in `anora.py`.
- **Overall Refactor Program**: ✅ **COMPLETE** — planned extraction phases are implemented and validated by test suite runs.

### Enhancement Progress (April 2026)
- **Phase 2H (Pressure Relief)**: ✅ **COMPLETE** — 13 new focused modules, ollama_service/store/learning/query/extensions split.
- **Phase 3A (Query Understanding)**: ✅ **COMPLETE** — question sub-classification (8 categories), query reformulation, disambiguation detection.
- **Phase 3B (Answer Quality)**: ✅ **COMPLETE** — answer verification, multi-source fusion, answer caching, honesty scoring.
- **Phase 3C (Learning From Interaction)**: ✅ **COMPLETE** — correction learning, answer feedback loop, "teach me" mode.
- **Phase 4A (Local Document Intelligence)**: ✅ **COMPLETE** — file search skill, document summarization, document Q&A.
- **Phase 4B (Better Web Intelligence)**: ✅ **COMPLETE** — multi-page web research, news awareness, source credibility scoring.
- **Phase 5A (Knowledge Graph Foundation)**: ✅ **COMPLETE** — entity nodes, relationship edges, graph queries.
- **Phase 5B (Reasoning Improvements)**: ✅ **COMPLETE** — chain-of-thought, one-hop inference, "why?" explanation.
- **Phase 6A (System Tray & Activation)**: ✅ **COMPLETE** — system tray, global hotkey, clipboard integration.
- **Phase 6B (Notifications)**: ✅ **COMPLETE** — desktop toast notifications for reminders/deadlines/daily brief.
- **Phase 7A (Multi-User Support)**: ✅ **COMPLETE** — per-user isolation, user management, RBAC (50/50 tests).
- **Phase 7.5 (Stabilization & Brainstorm Prep)**: ✅ **COMPLETE** — 1936 tests passed, server audit, dependency pre-install, doc sync.

### Health Check Results
- **All Modules**: HEALTHY - No syntax errors
- **Imports**: All working correctly
- **Python Version**: 3.13.12
- **Total Lines of Code**: ~8,700 (across 14 user Python files)

### File Size Analysis
```
anora.py              ~3,145 lines  [CURRENT - remaining orchestrator surface]
skills_module.py       1,205 lines  [MEDIUM]
anora_extensions.py      846 lines  [MEDIUM]
belgium_kb.py            685 lines  [OK]
server.py                337 lines  [OK]
anora_core/learning.py   570 lines  [NEW — Phase 2 ✅]
anora_core/utils.py      246 lines  [NEW — Phase 1 ✅]
test_anora_fixes.py      119 lines  [OK]
```

---

## 📊 IMPLEMENTED MODULARIZATION

### PHASE 1: Extract Core Utilities ✅ COMPLETE
**New file**: `anora_core/utils.py` (350 lines)
- `load_json()`, `save_json()`
- `now_ts()`, `data_path()`
- `validate_config()`
- `request_with_retry()`
- `ensure_safe_folder()`, `migrate_legacy_data_files()`

### PHASE 2: Extract Learning & Memory ✅ COMPLETE
**New file**: `anora_core/learning.py` (450 lines)
- `add_pending_fact()`
- `propose_facts_from_text()`
- `clean_pending_facts()`, `_pending_cleanup_reason()`
- `approve_pending()`, `reject_pending()`
- `list_pending()`
- `FACT_PATTERNS`, `SENSITIVE_HINTS`, `_LEARN_NOISE_PHRASES`
- Helper: `_normalize_learning_value()`, `_is_learning_value_noisy()`

### PHASE 3: Extract Memory Operations ✅ COMPLETE
**New file**: `anora_core/memory.py` (350 lines)
- `memory_all()`, `memory_get()`, `memory_forget()`
- `ensure_default_memory_facts()`
- `refresh_semantic_memory_index()`
- `initialize_semantic_memory_index()`
- `memory_semantic_search()`
- `is_location_access_enabled()`, `set_location_access_enabled()`
- `get_location_for_personalization()`
- `export_memory_text()`
- `load_language_preference()`

### PHASE 4: Extract Task & Reminder Management ✅ COMPLETE
**New file**: `anora_core/task_management.py` (250 lines)
- `task_add()`, `task_done()`, `task_delete()`, `task_clear_done()`, `task_list()`
- `tasks_load()`, `tasks_save()`
- `reminder_add()`, `reminder_add_once()`, `reminder_list()`, `reminder_delete()`
- `reminder_poll_loop()`
- `parse_time_hhmm()`, `parse_natural_reminder()`
- `reminders_load()`, `reminders_save()`

### PHASE 5: Extract Notes Management ✅ COMPLETE
**New file**: `anora_core/notes.py` (80 lines)
- `notes_all()`, `add_note()`, `note_delete()`, `note_search()`
- `summarize_text_basic()`

### PHASE 6: Extract Approval & Security (MEDIUM PRIORITY) ✅ COMPLETE
**New file**: `anora_core/approval.py` (implemented)
- `require_approval()`, `approval_risk()`
- Conversation history: `conversation_add()`, `conversation_get()`
- `_conversation_history` ring buffer

### PHASE 7: Extract Security & Audit (MEDIUM PRIORITY) ✅ COMPLETE
**New file**: `anora_core/security.py` (150 lines, implemented)
- `audit()` — event logging with sensitive data redaction
- `security_alert_config_status()` — verification of SMTP/email configuration
- `send_security_alert()` — email alert delivery for security events
- `trim_audit_log()` — automatic audit log rotation
- `_audit_call_counter` — throttled trimming helper

### PHASE 8: Extract Web & Wiki Operations (MEDIUM PRIORITY) ✅ COMPLETE
**New file**: `anora_core/web_operations.py` (110 lines, implemented)
- `wiki_summary()` — Fetch Wikipedia summary in current language
- `wiki_summary_for_language()` — Wikipedia summary with language selection and fallback
- `CommandResult` dataclass — Standard return type for skill functions

### PHASE 9: Extract Query/Search (LOW PRIORITY) ✅ COMPLETE
**New file**: `anora_core/query_processing.py` (240 lines, implemented)
- `best_belgium_topic_match()` — Belgium topic matching with scoring
- `looks_like_question()`, `normalize_query_text()`, `normalize_intent_text()`, `tokenize_query_text()` — Query normalization helpers
- `_belgium_scoring_tokens()`, `_belgium_topic_score()` — Belgium KB scoring helpers
- `extract_subject_from_prompt()` — Extract subject from user query
- `translate_text()`, `should_machine_translate_message()` — Machine translation via MyMemory API
- Constants: `QUESTION_PREFIXES`, `TECH_TERM_EXPANSIONS`, `TRANSLATION_LANGUAGE_CODES`

### PHASE 10: Extract Voice & Speaker (HIGH PRIORITY) ✅ COMPLETE
**New file**: `anora_core/voice_operations.py` (implemented)
- `Speaker` class (complete)
- `listen_voice_once()` function
- Voice-related utilities: `accepted_wake_words()`, `strip_wake_word_prefix()`
- `get_tts_diagnostics()`

### PHASE 11: Keep in Main (anora.py) ✅ COMPLETE
Confirmed in main file (orchestrator scope):
- Configuration initialization (`CFG`, `DEFAULT_MEMORY_FACTS`, etc.)
- Main orchestration functions
- Language functions (mostly wrapper imports)
- Command dispatch routing
- Startup/shutdown logic
- External service initialization

---

## 📁 CURRENT PROJECT STRUCTURE (Validated 2026-03-31)

```
v:\jarvis\
├── anora.py                             (main entry point; orchestrator surface)
├── server.py                            (HTTP/HTTPS API entry point)
├── anora_services/                      (provider/service adapters)
├── languages/                           (language parsing and localization)
├── anora_core/                          (domain packages + integration modules)
│   ├── __init__.py
│   ├── config/                  (schema, persistence, runtime overlays)
│   ├── runtime/                 (dispatch, request context, startup/session, sync)
│   ├── knowledge/               (KB, cache, query, web, confidence, LLM)
│   ├── memory/                  (semantic/episodic/procedural + learning/ingest)
│   ├── workflow/                (tasks, reminders, notes, approvals)
│   ├── security/                (audit + auth/rate limiting/origin checks)
│   ├── voice/                   (voice operations + wake listener)
│   ├── anora_extensions.py      (integration/compatibility layer)
│   ├── prompts.py               (shared prompt templates)
│   ├── reporting.py             (error report logging)
│   ├── resilience.py            (circuit breakers + service errors)
│   ├── skill_registry.py        (plugin discovery/registration)
│   ├── skills_module.py         (legacy/core skill helpers)
│   └── utils.py                 (shared utility helpers)
├── skills/                              (auto-discovered skill plugins)
├── scripts/                             (operational scripts)
├── tests/                               (automated tests)
└── data/                                (runtime state, memory, certs, caches)
```

---

## 🎯 REFACTORING ORDER (ARCHIVE)

### Immediate (Completed)
1. ✅ **Create `anora_core/` package** with `__init__.py`
2. ✅ Extract `memory.py` (foundation for everything else)
3. ✅ Extract `learning.py` (depends on memory)
4. ✅ Extract `approval.py` (basic workflow)

### Short-term (Completed)
5. ✅ Extract `task_management.py` (independent)
6. ✅ Extract `security.py` (independent, needed for audit)
7. ✅ Extract `voice_operations.py` (high complexity, benefits from isolation)

### Medium-term (Completed)
8. ✅ Extract `web_operations.py`
9. ✅ Extract `query_processing.py`
10. ✅ Extract `utils.py` (last - keep as catch-all)

### Long-term (Completed)
11. ✅ Extract `notes.py` (trivial, can do anytime)
12. ✅ Add comprehensive tests in `tests/` directory
13. ✅ Document each module in module docstrings

---

## 🔧 IMPLEMENTATION STRATEGY (ARCHIVE)

### Step 1: No Breaking Changes
- Each extracted module imports what it needs from existing code
- Main `anora.py` imports from `anora_core/` modules
- Existing external APIs remain unchanged

### Step 2: Gradual Migration (Completed)
- Start with already self-contained functions
- Test each extraction independently
- Run existing test suite after each module

### Step 3: Test Coverage (Completed)
```python
# Each module needs basic import test
tests/test_anora_core_memory.py
tests/test_anora_core_learning.py
tests/test_anora_core_tasks.py
```

### Step 4: Documentation (Completed)
- Add module docstrings with purpose & dependencies
- Document public API of each `anora_core/` module
- Update README with new structure

---

## 📈 BENEFITS

| Aspect | Before | After |
|--------|--------|-------|
| Main file size | 3,678 lines | ~800 lines |
| Testability | Hard (monolithic) | Easy (modular) |
| Maintainability | Low | High |
| Debugging | Difficult (search huge file) | Easy (targeted modules) |
| Reusability | Low (tied to main) | High (import modules) |
| Onboarding | Hard (3.6K lines to learn) | Easy (study one module) |
| Refactoring | Risky (touching main) | Safe (isolated modules) |

---

## 🧭 STRUCTURE READINESS ASSESSMENT (March 2026)

### Structural verdict
- **Core domain split is mostly correct**: `config/`, `runtime/`, `knowledge/`, `memory/`, `workflow/`, `security/`, and `voice/` are the right long-term backbone.
- **Do not do another large top-level reorganization now**. The main problem is not missing top-level domains; it is that a few files still carry too many responsibilities.
- **Yes, a multi-agent model is a good next-evolution target** - but only as a thin coordination layer on top of stable domains, not as a first move.
- **Two focused subdomains should be added before Milestones A-F**:
  - `anora_core/conversation/` for session history, topic tracking, follow-up resolution, and session summaries.
  - `anora_core/profile/` for user profile, expertise/tone preferences, language usage tracking, and adaptation rules.
- **One optional subdomain can wait**:
  - `anora_core/integration/` only if `IntegrationService` keeps growing; do not add it yet unless extra integrations are added soon.
  - `anora_core/agents/` only after `conversation/` and `profile/` exist and the current boundaries are stable.

### What still needs structural adjustment
- `anora.py` is still too large for the next evolution. It acts as orchestrator, compatibility layer, and partial service facade.
- `anora_core/anora_extensions.py` is the main structural bottleneck. It currently mixes response templates, session memory, user profile, intent support, Belgium helpers, and integration glue.
- `server.py` still combines HTTP transport, auth checks, sync assembly, and API routing in one place.
- `anora_core/__init__.py` still reflects the old flat module layout instead of the current subdomain-based structure.

### Recommended target before new feature evolution

```text
anora_core/
  config/
  conversation/           # NEW - conversational state and follow-up handling
    __init__.py
    history.py            # ConversationTurn, history helpers
    session_store.py      # SessionMemory, SessionMemoryStore
    references.py         # pronoun and follow-up resolution
    topics.py             # active topic tracking per session
    summaries.py          # session summary generation/persistence
  knowledge/
  memory/
  profile/                # NEW - persistent user model and adaptation
    __init__.py
    models.py             # UserProfile dataclasses/models
    store.py              # UserProfileStore
    adaptation.py         # tone/expertise/language adaptation rules
  runtime/
  security/
  voice/
  workflow/
```

### Boundary decisions
- **Conversation features (Milestone A)** should not go into `anora.py` or `anora_extensions.py`; they belong in `anora_core/conversation/`.
- **User adaptation features (Milestone D)** should not extend `anora_extensions.py`; they belong in `anora_core/profile/`.
- **Belgium KB helpers** stay in `anora_core/knowledge/`.
- **Task/reminder/daily brief logic** stays in `anora_core/workflow/` and calls into `conversation/` or `profile/` only through explicit interfaces.
- **Transport/auth concerns** should move out of `server.py` gradually into `runtime/` and `security/`, but this can happen in small steps.

### Multi-agent recommendation
- **Do it, but do it later and narrowly**. Anora is a good candidate for a multi-agent architecture because the major domains already exist.
- **Do not turn every module into a free-running autonomous agent**. That would add latency, prompt complexity, debugging difficulty, and circular decision-making.
- **Preferred model**: one coordinator plus domain agents with explicit contracts.
  - `knowledge_agent`: answering, retrieval, KB/web/LLM grounding.
  - `memory_agent`: semantic, episodic, procedural lookup and storage decisions.
  - `workflow_agent`: tasks, reminders, approvals, daily brief actions.
  - `conversation_agent`: follow-up resolution, topic tracking, session summaries.
  - `profile_agent`: tone, expertise, language preference, adaptation rules.
- **Coordinator responsibility** should stay in runtime/orchestration: classify the request, ask one or more domain agents for results, then synthesize the final reply.
- **First version should be internal Python agents/services**, not separate processes or networked microservices.

---

## 🚀 PRE-IMPLEMENTATION PHASES (do these before Milestones A-F)

> Goal: reduce structural drift first, then build new features on stable boundaries.
> Each step should be small, testable, and safe to land independently.

### PHASE 0A — Freeze The Architecture Boundaries

**0A.1 Update package map documentation**
- Align `PROJECT-STRUCTURE.txt` and this plan with the real implemented layout.
- Record which modules are authoritative for `runtime`, `knowledge`, `memory`, `workflow`, `security`, and `voice`.

#### 0A.1 Authoritative Domain Module Map (Validated 2026-03-29)

| Domain | Authoritative package/module entry points | Implementation modules currently owning behavior |
|--------|-------------------------------------------|--------------------------------------------------|
| `runtime` | `anora_core/runtime/dispatcher.py` (dispatch), `anora_core/runtime/startup.py` (bootstrap lifecycle), `anora_core/runtime/session.py` (session persistence), `anora_core/runtime/request_context.py` (thread-local request context), `anora_core/runtime/routing_patterns.py` (regex routing) | Same modules; `anora_core/runtime/__init__.py` is currently empty and not yet a stable facade |
| `knowledge` | `anora_core/knowledge/__init__.py` facade | `belgium_kb.py`, `cache.py`, `query.py`, `resolver.py`, `web.py`, `reasoning.py`, `confidence.py`, `llm.py` |
| `memory` | `anora_core/memory/__init__.py` facade | `store.py`, `learning.py`, `ingest.py` |
| `workflow` | `anora_core/workflow/approval.py`, `anora_core/workflow/task_management.py`, `anora_core/workflow/notes.py` | Same modules; `anora_core/workflow/__init__.py` is currently empty and not yet a stable facade |
| `security` | `anora_core/security/__init__.py` facade | `audit.py`, `auth.py` |
| `voice` | `anora_core/voice/__init__.py` facade | `operations.py`, `wake_listener.py` |

0A.1 documentation baseline decision:
- Use package facades where they are already defined (`knowledge`, `memory`, `security`, `voice`).
- Use direct module imports where facades are not yet defined (`runtime`, `workflow`) until 0A.2 and 0A.3 are completed.

**0A.2 Fix stale package exports** ✅ **COMPLETE**
- Updated `anora_core/__init__.py` so it no longer advertises the old flat modules.
- Re-exported only stable public helpers that are intentionally supported.

**0A.3 Standardize import policy** ✅ **COMPLETE**
- Adopted one import rule:
  - Use package facades for stable public APIs (`anora_core.knowledge`, `anora_core.memory`, `anora_core.security`, `anora_core.voice`).
  - Use direct module imports only for private/internal symbols or where no stable facade exists (`anora_core.runtime.*`, `anora_core.workflow.*`).
- Applied the rule in `anora.py`, `server.py`, and tests (including public-API test imports).

**0A.4 Add import smoke tests** ✅ **COMPLETE**
- Added `tests/test_import_smoke.py` to import each top-level subdomain package.
- Smoke test now catches broken package exports before deeper refactors begin.

### PHASE 0B — Split The Current Structural Bottleneck

**0B.1 Create `anora_core/conversation/`** ✅ **COMPLETE**
- Add empty package with `__init__.py` and placeholder modules: `history.py`, `session_store.py`, `references.py`, `topics.py`, `summaries.py`.

**0B.2 Move conversation primitives first** ✅ **COMPLETE**
- Moved `ConversationTurn` → `conversation/history.py`, `SessionMemory` + `SessionMemoryStore` → `conversation/session_store.py`.
- Compatibility re-imports kept in `anora_extensions.py` so existing code keeps running.
- `conversation/__init__.py` exports all three classes as public API.

**0B.3 Create `anora_core/profile/`** ✅ **COMPLETE**
- Added `__init__.py`, `models.py`, `store.py`, and `adaptation.py` (placeholder).
- Moved `UserProfile` → `profile/models.py`, `UserProfileStore` → `profile/store.py`.
- Compatibility re-imports kept in `anora_extensions.py` so existing code keeps running.
- `profile/__init__.py` exports both classes as public API.

**0B.4 Re-home thin helpers** ✅ **COMPLETE**
- Reviewed `BelgiumKBService`, `IntentRouter`, and `SimpleNLU`.
- Moved `BelgiumKBService` and `SimpleNLU` → `anora_core/knowledge/kb_service.py` (clearly knowledge domain).
- `IntentRouter` left in `anora_extensions.py` — it's cross-domain glue (KB + profiles + response templates) with no single clear home; will stay until its real replacement exists.
- Compatibility re-imports kept in `anora_extensions.py`; `knowledge/__init__.py` exports both moved classes.

**0B.5 Reduce `anora_extensions.py` to a compatibility layer** ✅ COMPLETE
- After moves, keep only genuinely cross-cutting integration glue there.
- Target: no storage models, no conversation state, no user profile persistence in that file.
- Result: Module docstring updated to document its new role. Remaining defined classes (ResponseTemplate, IntegrationService, ErrorRecovery, IntentRouter, JarvisCoreEnhanced) and BELGIUM_KB data are genuinely cross-cutting integration glue. Compatibility re-exports kept for ConversationTurn, SessionMemory, SessionMemoryStore, UserProfile, UserProfileStore, SimpleNLU, BelgiumKBService.

### PHASE 0C — Shrink The Entry Points

**0C.1 Extract orchestration helpers from `anora.py`** ✅ COMPLETE
- Move compatibility wrappers and app-level facades into a dedicated module such as `anora_core/runtime/app_facade.py` or `anora_core/orchestration.py`.
- Keep `anora.py` as bootstrap, wiring, globals/config initialization, and compatibility entry point.
- Result: Orchestration facades extracted to `anora_core/runtime/app_facade.py`. `anora.py` re-exports all public names so external API is unchanged.

**0C.2 Clarify LLM ownership** ✅ **COMPLETE**
- `anora_services/ollama_service.py` is the canonical inference owner (prompt construction, intent routing, memory scoring, circuit breaker, multi-model fallback, streaming).
- `anora_core/knowledge/llm.py` reduced to a thin facade that delegates to `ollama_service.py`; ~100 lines of duplicate inline HTTP + prompt construction removed.
- Public API (`try_local_llm`) signature unchanged; all callers unaffected.

**0C.3 Start trimming `server.py`** ✅ **COMPLETE**
- Extracted auth/token/origin helpers to `anora_core/security/auth.py` as `AuthGuard` class.
- `AuthGuard` encapsulates origin validation, IP blocking, brute-force tracking, and auth failure registration.
- `server.py` instantiates `AuthGuard` and calls its methods instead of using inline closures.
- `anora_core/security/__init__.py` re-exports `AuthGuard`.
- Extracted `sanitize_client_location()` to `anora_core/runtime/request_context.py`; `server.py` imports it instead of defining inline.
- Created `anora_core/runtime/sync.py` with `assemble_sync_data()` for sync payload assembly.

**0C.4 Add a clear API boundary for sync data** ✅ **COMPLETE**
- `anora_core/runtime/sync.py` provides `assemble_sync_data(get_config_cb)` — assembles notes/tasks/reminders/memory in one call.
- `server.py` calls `assemble_sync_data()` instead of importing `notes_all`, `task_list`, `reminder_list`, `memory_all` inline.

### PHASE 0D — Safety Net Before Feature Evolution

**0D.1 Add architecture regression tests** ✅ **COMPLETE**
- `tests/test_architecture_regression.py` — 21 tests + 18 subtests.
- `TestAnoraImportNoCycles`: verifies all 18 runtime/startup imports used by `anora.py` load without circular-import errors (individual + combined order test).
- `TestServerSyncAPIBoundary`: verifies `assemble_sync_data()` returns expected keys, accepts config callback, `server.py` imports only the public sync boundary (not private domain modules), and uses the correct import path.

**0D.2 Add compatibility tests for moved modules** ✅ **COMPLETE**
- `tests/test_module_compatibility.py` — 26 tests across 3 test classes.
- `TestConversationCompatibility`: verifies `ConversationTurn`, `SessionMemory`, `SessionMemoryStore` importable from new path (`conversation/`), facade (`conversation/__init__`), and old path (`anora_extensions`); identity checks confirm same class object.
- `TestProfileCompatibility`: verifies `UserProfile`, `UserProfileStore` importable from new path (`profile/`), facade (`profile/__init__`), and old path (`anora_extensions`); identity checks confirm same class object.
- `TestKnowledgeCompatibility`: verifies `BelgiumKBService`, `SimpleNLU` importable from new path (`knowledge/kb_service`) and old path (`anora_extensions`); identity checks confirm same class object.

**0D.3 Update docs after each move** ✅ **COMPLETE**
- Keep `PROJECT-STRUCTURE.txt` and this roadmap current after every structural phase.
- Do not wait until the end; structural drift is what caused the current confusion.

**0D.4 Define the go/no-go condition** ✅ **COMPLETE**
- Only start Milestone A implementation when:
  - `anora_extensions.py` no longer owns session memory or user profile persistence. ✅ Classes are re-imports only; definitions live in `conversation/` and `profile/`.
  - `anora_core/__init__.py` matches reality. ✅ Exports align with actual subpackage structure.
  - import smoke tests pass. ✅ 9/9 subdomain imports pass (added `conversation` and `profile` coverage).
  - there is a clear home for conversation and profile features. ✅ `anora_core/conversation/` and `anora_core/profile/` exist with proper facades.

### PHASE 0E — Multi-Agent Readiness Contract

**0E.1 Define an internal agent contract** ✅ **COMPLETE**
- Created `anora_core/agents/` package with `base.py` (contract) and `types.py` (data models).
- `AgentContract` ABC: `can_handle(ctx)`, `plan(ctx)`, `execute(ctx, plan)`, `explain(result)`, plus `run()` lifecycle orchestrator.
- `AgentContext` request envelope: user_text, normalized_query, language, session context, profile snapshot, memory snippets, tool permissions, trace.
- `AgentResult` structured response: status (SUCCESS/DECLINED/PARTIAL/ERROR), body, confidence, sources, data.
- `AgentTrace` observability: per-turn timing records for every lifecycle phase.
- `AgentCapability` metadata: domains tuple + priority for coordinator pre-filtering.
- 17 tests in `tests/test_agent_contract.py` — all passing.

**0E.2 Define the shared request envelope** ✅ **COMPLETE**
- `AgentContext` standardized with `request_id` (auto-generated UUID prefix), `timestamp` (ISO-8601 UTC), and `validate()` method.
- `build_agent_context()` factory in `anora_core/agents/context_builder.py` bridges runtime objects (`SessionMemory`, `UserProfile`, memory search) to the agent envelope.
- Builder auto-populates `normalized_query` fallback, extracts `session_turns` from `SessionMemory`, snapshots `UserProfile` via `dataclasses.asdict`, and accepts a `memory_search_fn` callback.
- `build_agent_context` exported from `anora_core/agents/__init__.py`.
- 26 tests in `tests/test_agent_envelope.py` — all passing.

**0E.3 Decide coordination strategy** ✅ **COMPLETE**
- Start with **coordinator-driven routing**, not agent-to-agent free negotiation.
- The coordinator decides which domain agents run and in what order.
- Created `anora_core/agents/registry.py` — `AgentRegistry` for agent discovery and lookup (register, unregister, by_domain, candidates sorted by priority).
- Created `anora_core/agents/coordinator.py` — `Coordinator` with three routing strategies:
  - `route(ctx)` — single-agent dispatch: selects highest-priority willing agent, skips declining/erroring agents, falls back gracefully.
  - `route_sequential(ctx, agent_names)` — ordered chain: runs named agents in sequence, passes `prior_results` via `ctx.extra` so each agent can see earlier output.
  - `route_multi(ctx)` — fan-out: runs all willing agents, returns results sorted by confidence.
- Fallback support: coordinator accepts an optional `fallback_fn` for requests no agent handles.
- All routing decisions recorded in `AgentTrace` for observability.
- `AgentRegistry` and `Coordinator` exported from `anora_core/agents/__init__.py`.
- 30 tests in `tests/test_coordinator.py` — all passing.

**0E.4 Define observability rules** ✅ **COMPLETE**
- Created `anora_core/agents/observability.py` — structured trace logging for multi-agent routing.
- `emit_trace(ctx, result)` writes one JSON log line per coordinator turn to rotating `anora_agents.log`.
- Log record contains: `request_id`, `turn_id`, `strategy`, `agents_invoked`, `status`, `confidence`, `sources`, `total_ms`, per-phase `phases` breakdown, `language`, `session_id`.
- `format_trace_summary(ctx)` returns a compact human-readable trace string for debug consoles.
- Added `AgentTrace.total_elapsed_ms` and `AgentTrace.agents_invoked` convenience properties.
- Coordinator now calls `emit_trace()` automatically after every routing decision (`route`, `route_sequential`, `route_multi`, fallback, and no-candidates paths).
- `emit_trace` and `format_trace_summary` exported from `anora_core/agents/__init__.py`.
- 21 tests in `tests/test_observability.py` — all passing.

**0E.5 Set the adoption rule** ✅ **COMPLETE**
- A domain only becomes an agent when its boundaries and API are already stable.
- If the domain is still moving structurally, keep it as a normal module first.
- Created `anora_core/agents/adoption.py` — formal adoption policy with five concrete checklist criteria:
  1. **Stable public API** — facade exports unchanged for two completed phases.
  2. **No pending structural moves** — no scheduled moves into/out of the package.
  3. **Facade-only imports** — all external consumers use the package facade.
  4. **Passing compatibility tests** — identity-checked old/new import paths.
  5. **No cross-domain ownership disputes** — single authoritative package.
- Domain readiness assessment included: `knowledge`, `memory`, `security`, `voice` are eligible now; `conversation`, `profile`, `workflow` are not yet; `runtime` is infrastructure, not a candidate.
- `ADOPTION_CRITERIA` tuple exported for tooling reference.

---

## 🚀 NEXT STEPS — ANORA BRAIN ROADMAP

> Each step is small and self-contained. Complete one, test it, then move to the next.
> Steps are grouped into milestones. Each milestone builds on the previous one.

---

### MILESTONE A — Conversation Context (Make Anora remember the conversation)

**A1. Wire session context into LLM prompts** ✅ **COMPLETE**
- `generate_local_reply()` in `ollama_service.py` already converts `conversation_get()` turns into user/assistant chat messages with token-budget-aware trimming.
- `_resolve_followup_query()` expands vague follow-ups ("and tomorrow?", "what about Ghent?", "tell me more") using `_ConversationContext` topic/entity extraction.
- Verified: "weather in Brussels?" → "and tomorrow?" resolves to `and tomorrow? (context: the weather in Brussels)` and the LLM sees the full prior exchange.

**A2. Add pronoun/reference resolution** ✅ **COMPLETE**
- `anora_core/conversation/references.py` implements `resolve_references()` — regex-based detection of pronouns ("it", "that", "there", "him" + NL/FR equivalents) and short follow-ups ("and tomorrow?", "what about Ghent?").
- Pronoun replacement: swaps pronoun with best referent extracted from recent conversation (entities, "X is..." patterns, topic extraction).
- Conjunctive follow-ups: "and tomorrow?" rewrites to previous query with modifier substituted (time-for-time, location-for-location).
- "What about X?" pattern: reuses previous query structure with new subject swapped in.
- Wired into `handle_command()` in `dispatcher.py` — runs *before* skill routing or LLM generation so all downstream consumers see the resolved query.
- Exported from `anora_core/conversation/__init__.py`.
- 23 tests in `tests/test_reference_resolution.py` — all passing.

**A3. Add topic tracking per session** ✅ **COMPLETE**
- `anora_core/conversation/session_store.py` — added `TOPIC_KEYWORDS` dict mapping 11 canonical topics (taxes, weather, transport, healthcare, municipality, holidays, ebox, housing, employment, immigration, cybersecurity) to multilingual keyword lists.
- `detect_topic(text)` uses word-boundary regex matching; integrated into `SessionMemory.add_turn()` — if keywords match, `current_topic` updates; otherwise the previous topic is inherited.
- Exported `detect_topic` and `TOPIC_KEYWORDS` from `anora_core/conversation/__init__.py`.
- 5 new tests in `tests/test_integration.py` + 26 compatibility tests — all passing.

**A4. Add session summary on exit** ✅ **COMPLETE**
- `anora_core/conversation/summaries.py` — `generate_session_summary()` calls Ollama (circuit-breaker-aware) for a 1-sentence summary; `_fallback_summary()` extracts topics when LLM is unavailable.
- `maybe_summarize_session()` — threshold-gated (10+ turns) or `force=True`; stores in episodic memory via `episodic_add("session", ...)` with `session_summary` + topic tags; duplicate prevention via `_last_summarized_turn_count`.
- `summarize_session_async()` — non-blocking daemon-thread wrapper.
- Prompt templates `SESSION_SUMMARY_SYSTEM` and `SESSION_SUMMARY_USER_TEMPLATE` added to `anora_core/prompts.py`.
- Wired into `anora_core/runtime/session.py`: `record_session_turn()` checks threshold after every turn; `end_session_summary()` forces a summary on exit/goodbye.
- `anora_core/runtime/startup.py` calls `end_session_summary()` on shutdown.
- `init_session_store()` in `anora.py` passes `cfg` and `audit_cb`.
- Exported from `anora_core/conversation/__init__.py`.
- 18 tests in `tests/test_session_summary.py` — all passing.

---

### MILESTONE B — Smarter Answers (Cross-source reasoning)

**B1. Merge memory into LLM context** ✅ **COMPLETE**
- Both `generate_local_reply()` and `generate_local_reply_stream()` in `ollama_service.py` already run keyword-based (`_extract_relevant_memory_snippets`) and FAISS semantic (`_get_semantic_memory_snippets`) memory search before answering.
- Follow-up queries use `_resolve_followup_query()` first, so the *resolved* prompt is used for memory search — verified working for pronouns ("what about it?"), conjunctive follow-ups ("and tomorrow?"), and short continuations ("tell me more").
- Memory snippets are injected into the system prompt as "Things I know about you: ..." (updated label from generic "Relevant memory snippets").
- When web context is also present, label reads "Supplementary things I know about you (use only if web results do not contain the answer):".
- Grounding rule instructs the LLM to prefer memory snippets over training data.
- Chitchat queries skip memory search for performance.
- 5 tests in `tests/test_memory_in_llm_context.py` — all passing.

**B2. Merge Belgium KB into LLM context** ✅ **COMPLETE**
- When `best_belgium_topic_match()` scores ≥10, the KB answer is injected into the LLM prompt as background context (not returned as the final answer).
- `BELGIUM_KB_CONTEXT_INSTRUCTION` added to `anora_core/prompts.py` — tells the LLM to treat KB text as verified reference facts.
- `belgium_kb_context` parameter threaded through: `dispatcher.py` → `app_facade.py` → `llm.py` → `ollama_service.py` (both `generate_local_reply()` and `generate_local_reply_stream()`).
- KB text injected into system prompt between memory snippets and web context, labelled "Verified Belgian reference information".
- Fallback: if no LLM is available, the raw KB answer is returned directly (preserves previous behaviour).
- Confidence-retry path also passes `belgium_kb_context` through.
- 295 tests passing, 0 regressions.

**B3. Add source attribution** ✅ **COMPLETE**
- When answering, tag where info came from: `[memory]`, `[belgium-kb]`, `[web]`, `[llm]`.
- Show this in the response: "Based on what I know about you [memory] and Belgian tax rules [belgium-kb], ..."
- `SOURCE_ATTRIBUTION_INSTRUCTION` and `build_source_attribution_block()` added to `anora_core/prompts.py`.
- `generate_local_reply()` and `generate_local_reply_stream()` in `ollama_service.py` inject attribution instruction into system prompt based on which sources are active.
- Non-LLM fallback paths in `dispatcher.py` append `[belgium-kb]` or `[web]` tags to raw answers.
- Configurable via `source_attribution_enabled` (default: `true`).
- 13 tests in `tests/test_source_attribution.py` — all passing.

**B4. Add confidence-based clarification** ✅ **COMPLETE**
- If `answer_confidence_scoring_enabled` is true and confidence < `answer_confidence_low_threshold`:
  - Instead of answering, ask a clarifying question: "Did you mean X or Y?"
- If confidence is medium (0.6–0.8): answer but add "I'm not fully sure about this."
- `generate_clarification_question()` added to `anora_core/knowledge/confidence.py` — uses LLM to propose alternative interpretations; falls back to localized "Could you rephrase?" when LLM unavailable.
- `CONFIDENCE_CLARIFICATION_SYSTEM` and `CONFIDENCE_CLARIFICATION_USER_TEMPLATE` added to `anora_core/prompts.py`.
- Medium-confidence hedging uses localized `confidence_not_fully_sure` message from `response_translations.py`.
- Dispatcher (`_handle_question_intent`) updated: low-confidence retry path now generates clarification question instead of prepending "I'm not sure"; medium-confidence path appends hedge.
- Configurable via `answer_confidence_scoring_enabled` (existing), `answer_confidence_low_threshold` (existing, default 0.5), `answer_confidence_medium_threshold` (new, default 0.8).
- 18 tests in `tests/test_confidence_clarification.py` — all passing.

**B5. Store successful reasoning chains** ✅ **COMPLETE**
- After multi-step reasoning produces a good answer (user doesn't correct it), save the decomposition in procedural memory.
- Next time a similar query comes in, check procedural memory first before decomposing again.
- `_stash_pending_chain()`, `confirm_pending_reasoning_chain()`, `discard_pending_reasoning_chain()`, `lookup_cached_chain()` added to `anora_core/knowledge/reasoning.py`.
- Dispatcher calls `confirm_pending_reasoning_chain()` or `discard_pending_reasoning_chain()` on next user turn based on correction detection.
- Fuzzy keyword matching (Jaccard ≥ 0.5) for cached chain lookup before decomposing.
- Configurable via `reasoning_chain_learning_enabled` (default `True`).
- 14 tests in `tests/test_reasoning_chain_learning.py` — all passing.

---

### MILESTONE C — Proactive Intelligence (Anora initiates)

**C1. Add a daily brief system** ✅ **COMPLETE**
- On first interaction of the day, Anora says: "Good morning! You have [X] tasks due today, [Y] reminders pending."
- Pull from: `task_list()` (filter by today's date), `reminder_list()`, episodic memory (last session summary).

**C2. Add deadline awareness** ✅ **COMPLETE**
- Scan tasks for dates. If a task is due within 24 hours, mention it proactively.
- Add a background check in `reminder_poll_loop()` that also scans tasks.

**C3. Add seasonal Belgium reminders** ✅ **COMPLETE**
- Hard-coded key Belgian dates: public holidays (incl. Easter-dependent), tax-on-web deadline (June 30), school holiday boundaries.
- `BELGIAN_KEY_DATES` + `_easter_sunday()` / `_easter_dates()` compute all dates dynamically.
- `get_upcoming_belgian_dates(days_ahead=7)` returns labels for dates within the lookahead window.
- Wired into `build_brief_text()` — mentions upcoming dates in the daily brief.
- 11 tests in `tests/test_daily_brief_c3_c4.py` — all passing.

**C4. Add usage pattern detection** ✅ **COMPLETE**
- `get_top_topics(min_interactions=20, top_n=3)` scans episodic memory conversation events.
- Uses `detect_topic()` for keyword-based topic detection; falls back to intent name.
- Filters out noise intents (chitchat, greeting, farewell, unknown).
- Wired into `build_brief_text()` — shows "Your most frequent topics lately: ..." in the daily brief.
- 9 tests in `tests/test_daily_brief_c3_c4.py` — all passing.

---

### MILESTONE D — User Model (Anora adapts to you)

**D1. Create a user profile store** ✅ **COMPLETE**
- Extended `UserProfile` in `anora_core/profile/models.py` with new fields.
- Fields: `expertise_level` (beginner/intermediate/expert), `tone_preference` (formal/casual), `top_topics[]`, `language_usage_counts{}`.
- `UserProfileStore` already round-trips the new fields via `dataclasses.asdict` / filtered `__init__`.
- 26 compatibility tests passing, 0 regressions.`.

**D2. Track language usage** ✅ **COMPLETE**
- Every query, `record_language_usage()` in `anora_core/profile/adaptation.py` increments a counter for the detected language in the user profile.
- After 50+ queries, if a single language accounts for ≥60% of usage, it auto-switches the config default (`typed_language` or `speech_language`) and audits the event.
- Wired into `handle_command()` in `dispatcher.py` — runs after language detection, wrapped in try/except so tracking never blocks the response.
- `get_dominant_language()` read-only helper for external callers.
- `record_language_usage` and `get_dominant_language` exported from `anora_core/profile/__init__.py`.
- 15 tests in `tests/test_language_tracking.py` — all passing.

**D3. Adjust answer depth by expertise** ✅ **COMPLETE**
- If user profile says "expert" on a topic, give concise technical answers.
- If "beginner", give step-by-step explanations with links.
- Default: intermediate. Let the user override with "explain simply" or "give me details".
- `detect_expertise_override()` in `anora_core/profile/adaptation.py` — regex-based detection of per-query overrides (EN/NL/FR): simplify phrases → beginner, detail phrases → expert.
- `build_expertise_instruction()` in `anora_core/prompts.py` — `EXPERTISE_DEPTH_INSTRUCTIONS` dict with beginner/intermediate/expert LLM prompt blocks.
- `ollama_service.py` — both `svc_generate_local_reply()` and `svc_generate_local_reply_stream()` accept `expertise_level` and inject the matching instruction into the system prompt.
- `dispatcher.py` — computes `_effective_expertise` early in `handle_command()`: per-query override wins, then profile `expertise_level`, default `"intermediate"`. Passed to all 5 LLM call sites (command fallback, question, retry, chitchat shortcut, chitchat routing).
- 38 tests in `tests/test_expertise_adaptation.py` — all passing.

**D4. Add tone adaptation** ✅ **COMPLETE**
- Detect if user messages are formal or casual (regex: greetings, slang, punctuation).
- Mirror the tone in responses. Store preference in user profile.
- `detect_tone()` in `anora_core/profile/adaptation.py` — regex-based detection of formal/casual signals (EN/NL/FR): polite phrases, abbreviations, slang, punctuation patterns.
- `detect_tone_override()` — explicit tone-change requests ("be formal", "speak casually", NL/FR equivalents).
- `record_tone_signal()` — rolling window of last 10 tone signals; auto-updates `UserProfile.tone_preference` when ≥70% of signals lean one way (min 5 messages).
- `TONE_INSTRUCTIONS` dict + `build_tone_instruction()` in `anora_core/prompts.py` — formal/casual LLM prompt blocks.
- `ollama_service.py` — both `svc_generate_local_reply()` and `svc_generate_local_reply_stream()` accept `tone_level` and inject the matching instruction into the system prompt.
- `dispatcher.py` — computes `_effective_tone` early in `handle_command()`: per-query override wins, then detected signal (also recorded), then profile `tone_preference`. Passed to all LLM call sites.
- 65 tests in `tests/test_tone_adaptation.py` — all passing.

---

### MILESTONE H — Multi-Agent Runtime (Coordinator + Domain Agents)

> Start this only after Phase 0 and after Milestones A-D establish stable `conversation/` and `profile/` domains.

**H1. Add the agent runtime package** ✅ **COMPLETE**
- Created `anora_core/agents/` with `base.py`, `types.py`, `coordinator.py`, `registry.py` (Phase 0E).
- Also includes `context_builder.py`, `observability.py`, `adoption.py`.
- 70+ tests across `test_agent_contract.py`, `test_agent_envelope.py`, `test_coordinator.py`, `test_observability.py`.

**H2. Wrap knowledge as an agent** ✅ **COMPLETE**
- `anora_core/agents/knowledge_agent.py` — `KnowledgeAgent` wrapping the `knowledge/` domain.
- `can_handle()`: accepts questions/knowledge queries, rejects command prefixes.
- `plan()`: checks Belgium KB match, multi-step need, web availability.
- `execute()`: orchestrates KB lookup → LLM answer → confidence scoring → web retry → fallback.
- Multi-step reasoning via `execute_multistep()` for complex queries.
- `KnowledgeAgent` exported from `anora_core/agents/__init__.py`.
- 26 tests in `tests/test_knowledge_agent.py` — all passing.

**H3. Wrap memory as an agent** ✅ **COMPLETE**
- `anora_core/agents/memory_agent.py` — `MemoryAgent` wrapping the `memory/` domain.
- `can_handle()`: accepts memory-related queries (recall, remember, history, how-to, pending), rejects other-domain prefixes.
- `plan()`: selects which stores to query — semantic (always), episodic (history language), procedural (how-to language), pending (approval language).
- `execute()`: queries selected stores, merges results with confidence scoring and source attribution.
- `MemoryAgent` exported from `anora_core/agents/__init__.py`.
- 35 tests in `tests/test_memory_agent.py` — all passing.

**H4. Wrap conversation as an agent** ✅ **COMPLETE**
- `anora_core/agents/conversation_agent.py` — `ConversationAgent` wrapping the `conversation/` domain.
- `can_handle()`: accepts general queries, rejects command prefixes belonging to other domains.
- `plan()`: checks for follow-up resolution (pronoun/conjunctive), topic detection/inheritance, session summary threshold, and multi-action detection.
- `execute()`: orchestrates follow-up resolution, topic tracking, session summary triggering (fire-and-forget), and multi-action splitting; returns enriched context in `data` dict (`resolved_query`, `topic`, `summary_triggered`, `actions`).
- `ConversationAgent` exported from `anora_core/agents/__init__.py`.
- 47 tests in `tests/test_conversation_agent.py` — all passing.

**H5. Wrap workflow as an agent** ✅ **COMPLETE**
- `anora_core/agents/workflow_agent.py` — `WorkflowAgent` wrapping the `workflow/` domain.
- `can_handle()`: accepts task/reminder/note/approval/brief/deadline queries (EN/NL/FR keywords), rejects other-domain prefixes.
- `plan()`: classifies intent into specific operations (task_list, task_add, task_done, task_delete, task_clear_done, reminder_list, reminder_add, reminder_delete, note_list, note_add, note_delete, note_search, approval, daily_brief, deadline_check); defaults to task_list when no specific match.
- `execute()`: orchestrates read operations (list, search, brief, deadline) unconditionally; write operations (add, done, delete, clear) respect `tool_permissions["write_workflow"]`; returns structured data + human-readable body with source attribution.
- `explain()`: reports handled operation sources.
- Helper methods: `_extract_payload()` (strip command prefix to get payload text), `_extract_id()` (find numeric ID via `id:NNN`, `#NNN`, or fallback to last number).
- `WorkflowAgent` exported from `anora_core/agents/__init__.py`.
- 76 tests in `tests/test_workflow_agent.py` — all passing.

**H6. Wrap profile as an agent** ✅ **COMPLETE**
- `anora_core/agents/profile_agent.py` — `ProfileAgent` wrapping the `profile/` domain.
- `can_handle()`: accepts profile/preferences/tone/expertise/language queries (EN/NL/FR keywords), explicit overrides, tone detection, profile update patterns, and stored profile enrichment; rejects other-domain prefixes.
- `plan()`: detects tone override/signal, expertise override, language tracking, profile read requests, and explicit profile updates (set expertise/tone/language via regex).
- `execute()`: orchestrates tone adaptation (override → detect → stored fallback), expertise adaptation (override → stored → default intermediate), language usage tracking with auto-switch, profile reads (snapshot via `asdict`), and profile updates (set + save + audit); returns structured `data` dict with `effective_tone`, `effective_expertise`, `language_switched`, `profile_snapshot`, `profile_updated`.
- `run()` override: always provides `effective_expertise` metadata even on declined results so downstream agents can adapt.
- `explain()`: reports tone, expertise, language switch, updated fields, or profile read.
- `ProfileAgent` exported from `anora_core/agents/__init__.py`.
- 74 tests in `tests/test_profile_agent.py` — all passing.

**H7. Add coordinator-first orchestration** ✅ **COMPLETE**
- Replace direct cross-domain branching in the hot path with coordinator decisions.
- Start with simple patterns:
  - single-agent route ✅
  - sequential two-agent route ✅
  - final response synthesis ✅
- `anora_core/runtime/coordinator_orchestration.py` wired into dispatcher hot path.
- `try_coordinator_route()` runs before LLM classifier; short-circuits on success.
- 22 tests in `tests/test_coordinator_orchestration.py` — all passing.

**H8. Add bounded collaboration patterns** ✅ **COMPLETE**
- `anora_core/agents/collaboration.py` — `CollaborationPolicy` whitelist + `collaborate()` coordinator-side helper.
- `ALLOWED_FLOWS` frozenset with exactly four sanctioned flows:
  - `conversation_agent -> knowledge_agent`
  - `profile_agent -> knowledge_agent`
  - `memory_agent -> knowledge_agent`
  - `workflow_agent -> memory_agent`
- `MAX_COLLABORATION_DEPTH = 2` — hard ceiling on chained collaboration hops.
- `CollaborationPolicy.validate()` enforces whitelist, depth limit, and recursive-chain detection.
- `collaborate()` — coordinator-side execution: validates policy, resolves target agent, builds sub-context with depth/chain tracking, runs target, records trace.
- `inject_collaborate_fn()` — injects a pre-bound `_collaborate_fn` callback into `ctx.extra` so agents can request collaboration without knowing the coordinator internals.
- `Coordinator` updated: accepts optional `collaboration_policy`, injects callback before every `agent.run()` in `route()`, `route_sequential()`, and `route_multi()`.
- `coordinator_orchestration.py` updated: passes `CollaborationPolicy` to coordinator singleton; injects callback in both single-agent and sequential routes.
- No arbitrary recursive agent calling — whitelist + depth + chain checks prevent it.
- `CollaborationPolicy`, `ALLOWED_FLOWS`, `COLLABORATE_FN_KEY`, `inject_collaborate_fn` exported from `anora_core/agents/__init__.py`.
- 46 tests in `tests/test_collaboration.py` — all passing.

**H9. Add trace output and fallback rules** ✅ **COMPLETE**
- `_run_agent_safe()` in `coordinator_orchestration.py` — wraps every `agent.run()` call with exception handling and `concurrent.futures` timeout protection.
- Configurable timeout via `agent_timeout_seconds` config key (default 10s).
- On agent exception or timeout: returns `AgentResult.error(...)`, emits trace via `emit_trace()`, audits `coordinator_fallback` event, and returns `None` (falls back to direct dispatcher path).
- On agent `ERROR` status: same fallback — audited and traced.
- Trace is now emitted via `emit_trace()` on **every** routing outcome (success, decline, error) — not just successful routes.
- Sequential route (conversation→knowledge) also protected: if either agent errors, the whole flow falls back.
- Slow-agent warning logged when response exceeds 3000ms threshold.
- 7 tests in `TestH9FallbackRules` + 3 tests in `TestRunAgentSafe` — all passing.

**H10. Convert only proven paths** ✅ **COMPLETE**
- `_is_proven_sequential_flow()` in `coordinator_orchestration.py` — checks whether user text matches a proven high-value follow-up pattern before using the sequential conversation→knowledge route.
- Proven signals (EN/NL/FR): "tell me more", "what about", "elaborate", "and tomorrow", "you mentioned", "go on", + Dutch/French equivalents.
- Generic questions ("what is Brussels", "who is the king") fall through to the direct LLM classifier path — no coordinator overhead.
- Single-agent domain routes (workflow, memory, profile) are unchanged — they use narrow `can_handle()` keyword heuristics and only accept domain-specific commands.
- 6 tests in `TestH10ProvenPathFilter` — all passing.
- 38 total tests in `tests/test_coordinator_orchestration.py` — all passing, 0 regressions.

---

### MILESTONE E — Knowledge Connections (Build a graph)

**E1. Add entity tagging to memory** ✅ **COMPLETE**
- `anora_core/memory/entity_tags.py` — `extract_tags(key, value)` uses key-family regex rules (person, place, organization, work, education, interest, pet, date, contact, language, possession, belgium, family, nationality) plus value-based heuristics (capitalized name detection, Belgian city/region detection).
- `tag_memory_fact(key, value)` extracts and persists tags to `data/memory/memory_tags.json`.
- Wired into `memory_set()`, `memory_set_many()` (auto-tag on write) and `memory_forget()` (remove tags on delete) in `store.py`.
- Query API: `get_tags(key)`, `find_by_tag(tag)`, `all_tags()`, `remove_tags(key)`.
- All functions exported from `anora_core/memory/__init__.py`.
- 45 tests in `tests/test_entity_tagging.py` — all passing.

**E2. Add related-memory lookup** ✅ **COMPLETE**
- `memory_related(key)` in `anora_core/memory/entity_tags.py` — finds all other memory keys sharing at least one tag with the given key, returns `{key: value}` dict.
- Excludes the queried key itself; skips tagged keys that no longer exist in memory; case-insensitive tag matching.
- Exported from `anora_core/memory/__init__.py`.
- 10 tests in `tests/test_memory_related.py` — all passing.

**E3. Add "what do I know about X?" query** ✅ **COMPLETE**
- Skill: `skill_know_about` in `skills/memory_skills.py` — "what do you know about Brussels?" → search memory by entity tag + keyword scan + semantic search + Belgium KB match → return all matching facts with source attribution.
- Three-tier search: (1) tag index + key/value substring scan `[memory]`, (2) semantic memory search for novel hits `[memory]`, (3) Belgium KB match (score ≥ 7) `[belgium-kb]`.
- Deduplicated: facts found by tag/keyword scan are not repeated in semantic results.
- Long KB content truncated to 300 chars for readability.
- Localized text entries (EN/NL/FR) for header, sections, usage, and nothing-found messages.
- Aliases: "what do you know about", "what do i know about", "knowledge about" + NL/FR equivalents.
- 20 tests in `tests/test_know_about.py` — all passing.

**E4. Link episodic to semantic memory** ✅ **COMPLETE**
- When episodic events mention a known entity (from semantic memory), cross-reference them.
- Example: episodic entry "discussed weather in Brussels" links to semantic fact "user lives in Brussels".
- `link_episode_to_semantic(summary, episode_tags)` in `anora_core/memory/entity_tags.py` — scans episodic summary against all semantic memory keys/values using four matching rules: value substring (≥3 chars), value token overlap (≥3-char words), key name match (underscore-normalised), and shared episode/fact tags.
- `save_episodic_links(episode_id, linked_keys)` — persists reverse index (semantic key → episode IDs) to `data/memory/episodic_links.json`.
- `get_episodic_links(episode_id)` — returns semantic keys linked to a given episode.
- `episodic_linked_to(memory_key)` — returns episode IDs that reference a given semantic key.
- Wired into `episodic_add()` in `store.py` — auto-links on every episodic write; stores `linked_entities` in episode `details`; fire-and-forget (linking errors never block storage).
- All functions exported from `anora_core/memory/__init__.py`.
- 30 tests in `tests/test_episodic_semantic_links.py` — all passing.

---

### MILESTONE F — Skill Chaining (Multi-action requests)

**F1. Detect multi-action queries** ✅ **COMPLETE**
- `anora_core/conversation/chaining.py` — `detect_multi_action(text)` splits user queries on chaining conjunctions.
- Regex patterns: "... and then ...", "... and save/remind/send/open/search/... ...", "... after that ...", "... also remind/save/... ...", "... then ...".
- Dutch: "... en dan ...", "... daarna ...", "... en sla/bewaar/herinner/... ...".
- French: "... et puis/ensuite ...", "... après ça ...", "... et sauvegarde/rappelle/note/... ...".
- Guard patterns prevent splitting inside quotes or conditional clauses ("if ... and then ...").
- Split into action list: `["search Belgian electricity prices", "save a note about cheapest"]`.
- Exported from `anora_core/conversation/__init__.py`.
- 36 tests in `tests/test_multi_action_detection.py` — all passing.

**F2. Execute skills sequentially with context passing** ✅ **COMPLETE**
- `execute_skill_chain(actions, dispatch_fn)` in `anora_core/conversation/chaining.py` runs actions sequentially; each step's result is passed as `_chain_prior_result` context to the next dispatch call.
- `ChainResult` dataclass: aggregated `ok` (all-must-succeed), combined `message` (newline-joined), per-step `steps` list.
- Wired into `handle_command()` in `dispatcher.py`: when `detect_multi_action()` returns >1 action, the chain executor runs instead of single-action dispatch.
- Exception-safe: if a dispatch call raises, the step is recorded as failed and execution continues.
- `ChainResult`, `execute_skill_chain`, `CHAIN_CONTEXT_KEY` exported from `anora_core/conversation/__init__.py`.
- 20 tests in `tests/test_skill_chain_execution.py` — all passing.

**F3. Add a "macro" skill** ✅ **DONE**
- Let users define named sequences: "morning routine = time + weather + tasks".
- Store in procedural memory. Trigger by name.
- `skills/macros.py`: `skill_macro_create`, `skill_macro_list`, `skill_macro_delete`, `skill_macro_run`.
- `resolve_macro()` fallback added to `SkillRegistry.resolve()` for triggering by name.
- 32 tests in `tests/test_macro_skill.py` — all passing.

---

### MILESTONE G — Housekeeping

**G1. Fix TTS Dutch voice bug** ✅ **DONE**
- In `anora_services/tts_service.py`, add `elif lang == "dutch"` guard in `_resolve_piper_config()`.
- Prevents Dutch model loading when English is configured.

**G2. Replace `exec()` in skills_module.py** ✅ **DONE**
- Replaced dynamic `exec()` with factory functions (`make_skill_help`, `make_skill_calc`, `make_skill_convert`).
- `try_answer_math_text` is now a normal import. More secure and debuggable.

**G3. Extract prompt templates** ✅ DONE
- Created `anora_core/prompts.py` with all major LLM prompt constants.
- `ollama_service.py`: removed 7 inline constant blocks; imports from `prompts.py`.
  Deduplicated `_WEB_CONTEXT_INSTRUCTION` (was defined twice).
- `reasoning.py`: `_DECOMPOSE_SYSTEM` and `_SYNTHESIS_INSTRUCTION` now imported.
- `confidence.py`: `CONFIDENCE_SYSTEM` now imported.

**G4. Extract event dispatch loop from anora.py** ✅ **COMPLETE**
- Moved the main command dispatch logic into `anora_core/dispatcher.py`.
- Reduces `anora.py` from ~3,145 lines toward ~1,500.

**G5. Reduce dispatcher pressure (827 lines → ~500)**
> `handle_command()` is 383 lines with 19 responsibilities. Extract 5 focused modules.
> Each sub-step is independent. Test after each one before moving to the next.

**G5.1 Extract fast-path routing to `anora_core/runtime/fast_paths.py`** ✅ **COMPLETE**
- Moved all deterministic regex checks from `handle_command()`: YouTube, Photos, date, time, name, birthday, internet, location, fast chitchat, lightweight chitchat shortcut.
- New function: `try_fast_path(text, normalized_text, REG, CFG, speaker, response_language, ...) -> Optional[CommandResult]`.
- Dispatcher calls `try_fast_path()` and returns early if it gets a result.
- ~100 lines removed from dispatcher; `random` import no longer needed there.
- 248 tests passing, 0 failures.

**G5.2 Extract confidence scoring + web retry to `anora_core/knowledge/answer_scoring.py`** ✅ **COMPLETE**
- Move the confidence thresholding, auto-web-retry, clarification question generation, and uncertainty hedging block from `_handle_question_intent()`.
- New function: `score_and_refine_answer(text, llm_answer, CFG, response_language, had_web_context, gather_web_fn, llm_fn, audit_fn, belgium_kb_ctx, expertise, tone) -> CommandResult`.
- `_handle_question_intent()` calls `score_and_refine_answer()` after getting the initial LLM response.
- ~110 lines removed from dispatcher.

**G5.3 Extract profile adaptation setup to `anora_core/profile/query_adaptation.py`** ✅ **COMPLETE**
- Move per-query tone detection, expertise override, language tracking, and reasoning chain confirm/discard logic from the top of `handle_command()`.
- New function: `adapt_for_query(text, CFG, profile_store, audit_fn) -> QueryAdaptation` (dataclass with `effective_tone`, `effective_expertise`, `response_language`).
- Dispatcher calls `adapt_for_query()` once at the top.
- ~30 lines removed from dispatcher.

**G5.4 Extract result finalization to `anora_core/runtime/post_dispatch.py`** ✅ **COMPLETE**
- Move response localization, conversation recording, bot-reply deduplication, episodic logging, and session turn recording from the bottom of `handle_command()`.
- New function: `finalize_response(result, text, intent, response_language, last_bot_reply, resolve_language_name_fn) -> CommandResult`.
- Consolidates the localize + dedup + conversation_add + session turn + episodic logging pattern.
- ~35 lines removed from dispatcher.

**G5.5 Extract parallel classification to `anora_core/runtime/parallel.py`** ✅ **COMPLETE**
- Moved the `ThreadPoolExecutor` block that runs LLM intent classification and web prefetch concurrently.
- New function: `classify_and_prefetch(text, CFG, classify_fn, web_fn, response_language, is_likely_question) -> Tuple[dict, Optional[Tuple]]`.
- Dispatcher calls `classify_and_prefetch()` instead of inline executor logic.
- ~30 lines removed from dispatcher; `concurrent.futures` import no longer needed there.

---

### EXECUTION ORDER (recommended)

```
Start here
   │
   ▼
  0A → 0B → 0C → 0D → 0E     (structure and agent readiness)
  │
  ▼
   A1 → A2 → A3 → A4          (conversation context — biggest impact)
   │
   ▼
   G1                           (quick bug fix, do anytime)
   │
   ▼
   B1 → B2 → B3 → B4 → B5     (smarter answers)
   │
   ▼
   C1 → C2 → C3 → C4          (proactive features)
   │
   ▼
   D1 → D2 → D3 → D4          (personalization)
   │
   ▼
  H1 → H2 → H3 → H4 → H5 → H6 → H7 → H8 → H9 → H10
                      (coordinator + domain agents)
  │
  ▼
   F1 → F2 → F3               (skill chaining)
   │
   ▼
   E1 → E2 → E3 → E4          (knowledge graph)
   │
   ▼
   G2 → G3 → G4               (cleanup, do anytime between milestones)
```

**Recommended order now: Phase 0 first, then Milestones A-G.**
Each step is intentionally small. Test after every step and keep module ownership clear while moving forward.

---

## 🔍 HONEST ASSESSMENT — WHERE ANORA STANDS (April 2026)

> This section was written after a deep audit of the entire codebase.
> The goal: make Anora excellent at what she already does before adding new features.

### What Anora Does Well

1. **Architecture is clean.** The domain split (`config/`, `runtime/`, `knowledge/`, `memory/`, `workflow/`, `security/`, `voice/`, `conversation/`, `profile/`, `agents/`) is correct and well-bounded. No major reorganization needed.
2. **Agent framework is solid.** `AgentContract`, `Coordinator`, `AgentRegistry`, `AgentTrace` — all well-designed with 70+ tests.
3. **Resilience patterns exist.** Circuit breakers for Ollama and web services, error classification in dispatcher, TTS timeout/interrupt support.
4. **Conversation context works.** Follow-up resolution, pronoun handling, topic tracking, session summaries — all implemented and tested.
5. **Knowledge pipeline is layered.** Belgium KB → memory → LLM → web → confidence scoring → source attribution — a real multi-source answer engine.
6. **`anora.py` is now lean** — 394 lines, mostly wiring. The 3,678→394 line reduction is a successful refactor.

### What Anora Does Poorly (Honest Problems)

#### PROBLEM 1: ~85% of functional code has ZERO tests

| Layer | Files | Tests |
|-------|-------|-------|
| `skills/` (16 files) | belgium.py, time_date.py, memory_skills.py, web_navigation.py, etc. | **None** |
| `anora_services/` (5 files) | ollama_service.py, tts_service.py, stt_service.py, voice_io_manager.py, memory_semantic.py | **None** |
| `server.py` | All HTTP endpoints, auth flows | **None** (only import boundary checks) |
| `languages/` (6 files) | parser.py, profiles.py, response_translations.py, session_flow.py, texts.py | **None** |
| `anora_core/memory/store.py` | All memory CRUD, episodic/procedural stores | **None** |
| `anora_core/knowledge/web.py` | Web search, wiki | **None** |
| `anora_core/knowledge/resolver.py` | Knowledge resolution pipeline | **None** |
| `anora_core/runtime/dispatcher.py` | Main command dispatch (the brain) | **None** |
| `anora_core/utils.py` | save_json, load_json (critical I/O) | **None** |
| `anora_core/config/persistence.py` | Config load/save | **None** |

The 23 existing test files (340 tests) cover the agent framework, architecture boundaries, confidence scoring, and learning. The actual user-facing functionality — skills, voice, memory, server, dispatch — is untested.

#### PROBLEM 2: Data can be lost on crash

`save_json()` in `utils.py` opens files with `"w"` mode and writes directly. If the process crashes mid-write (power loss, OOM, exception during JSON serialization), the file is truncated. This affects:
- `memory.json` (all learned facts)
- `tasks.json`, `reminders.json`, `notes.json`
- `anora_config.json`
- Session memory files

There is no write-to-temp-then-rename pattern. No periodic backups. No recovery mechanism for anything except `memory.json` (which has a `.corrupt` rename fallback on next load).

#### PROBLEM 3: Two security holes exist right now

1. **`data/anora_config.json` has `"remote_gui_test_no_auth": true`** — this bypasses ALL authentication when the `X-GUI-Client: 1` header is sent. Anyone on the local network can access every API endpoint without a PIN.
2. **Auth tokens use `random.getrandbits(64)`** — the `random` module is NOT cryptographically secure. Tokens are predictable if the PRNG state is known. Should use `secrets.token_hex()`.

#### PROBLEM 4: Config validation has a gap

`anora_core/config/schema.py` defines a rich validation schema with types, min/max bounds, categories, and protected flags. But `validate_config()` at startup only checks 16 required keys — it never calls the schema validator. `load_persisted_config()` merges values from the JSON file without validation. Invalid config values are silently accepted.

#### ~~PROBLEM 5: No input sanitization before LLM prompts~~ ✅ FIXED (1A.3)

User text is now wrapped with `--- BEGIN/END USER MESSAGE ---` boundary markers and a system instruction tells the LLM to ignore directives inside that section. Memory snippets are sanitized (control chars stripped, instruction-like prefixes removed) before injection.

#### PROBLEM 6: STT failure is silent

`listen_voice_once()` returns `""` for ALL failure modes — timeout, no microphone, recognition failure, network error. The caller cannot distinguish "user said nothing" from "microphone is unplugged." No audit event is logged when hardware is missing.

---

## 🛡 PHASE 1 — HARDENING (Before any new features)

> Goal: Make Anora reliable and secure in everything she already does.
> Do NOT add new features until this phase is complete.
> Every step is small, testable, and independent.

### PHASE 1A — Fix Security Issues (Do First)

**1A.1 Fix the auth bypass in production config** ✅ **COMPLETE**
- Set `"remote_gui_test_no_auth": false` in `data/anora_config.json`.
- Added a loud startup warning banner in `anora_core/runtime/startup.py` with audit event when this flag is `true`.
- Added `ANORA_ENV=development` env var guard in `anora_core/config/runtime.py` — the `ANORA_GUI_TEST_NO_AUTH` env var is only honoured when `ANORA_ENV=development`.

**1A.2 Fix token generation to use cryptographic randomness** ✅ **COMPLETE**
- In `anora_core/security/auth.py`, replaced `import random` with `import secrets`.
- Replaced `random.getrandbits(64)` with `secrets.token_hex(16)` in `TokenManager.issue()`.
- One-line fix. No behavioral change. Tokens are now cryptographically unpredictable.

**1A.3 Add LLM prompt boundary markers** ✅ **COMPLETE**
- In `anora_core/prompts.py`, added `USER_MESSAGE_BOUNDARY_START`/`USER_MESSAGE_BOUNDARY_END` delimiters, `PROMPT_BOUNDARY_INSTRUCTION` system instruction, `sanitize_memory_snippet()` (strips control chars + instruction-like prefixes), and `wrap_user_message()` helper.
- In `anora_services/ollama_service.py`, both `generate_local_reply()` and `generate_local_reply_stream()` now: inject `PROMPT_BOUNDARY_INSTRUCTION` into the system prompt, sanitize memory snippets before injection, and wrap user messages with boundary delimiters.

### PHASE 1B — Protect Data Persistence

**1B.1 Implement atomic writes in `save_json()`** ✅ **COMPLETE**
- In `anora_core/utils.py`, changed `save_json()` and `flush_deferred_writes()` to: write to a `.tmp` file first, `fsync`, then `os.replace()` to the target path.
- `os.replace()` is atomic on all major OS file systems.
- Protects all JSON persistence site-wide.

**1B.2 Write the `backup_critical_files()` function** ✅ **COMPLETE**
- New function in `anora_core/utils.py`: copies `memory.json`, `tasks.json`, `reminders.json`, `notes.json` to `data/backups/` with timestamp suffix.
- Keeps last 3 backups per file. Auto-deletes older ones.
- Does NOT wire it into startup yet (that is 1B.3).

**1B.3 Wire backup into startup + scheduled timer** ✅ **COMPLETE**
- In `anora_core/runtime/startup.py`, startup now calls `backup_critical_files()` once at boot.
- Added a 6-hour repeating daemon timer thread that runs `backup_critical_files()` again.
- Added graceful-shutdown backup via `atexit` registration.
- Backup runs are audit-logged (`critical_backup` / `critical_backup_error`) with reason tags (`startup`, `timer_6h`, `atexit`).

**1B.4 Add corrupt-file recovery for tasks** ✅ **COMPLETE**
- In `anora_core/workflow/task_management.py`, wrapped `tasks_load()` with try/except.
- On corrupt JSON: renames to `.corrupt` via `os.replace()`, resets to empty `{"tasks": []}`, audit-logs the incident.
- Print warning to console for visibility.

**1B.5 Add corrupt-file recovery for notes and reminders** ✅ **COMPLETE**
- Same `.corrupt` rename + reinitialize pattern in `anora_core/workflow/notes.py` and reminder loading.
- ~10 lines per file.

### PHASE 1C — Close the Config Validation Gap

**1C.1 Use the schema validator at startup** ✅ **COMPLETE**
- In `anora_core/config/persistence.py`, `load_persisted_config()` now calls `validate_key(key, value)` for every value loaded from `anora_config.json`.
- Invalid values are logged as warnings and replaced with schema defaults.
- Invalid keys are recorded in the audit event.

**1C.2 Add config health check on save** ✅ **COMPLETE**
- In `anora_core/config/persistence.py`, `save_config_to_file()` now validates every update via `validate_key()` before persisting.
- Invalid values are rejected (not written), logged as warnings, and reported in the audit event.
- Valid updates proceed normally; if all values fail validation the save is aborted with an error message.

### PHASE 1D — Improve Voice Diagnostics

**1D.1 Create a `VoiceResult` dataclass for STT** ✅ **COMPLETE**
- Added `VoiceResult` dataclass in `anora_services/stt_service.py`: fields `.text` (str, default `""`) and `.status` (str: `"ok"`, `"timeout"`, `"no_microphone"`, `"recognition_failed"`, `"error"`).
- Updated `listen_voice_once()` in `stt_service.py` to return `VoiceResult` instead of bare `str`.
- Frozen, slotted dataclass for immutability and performance.

**1D.2 Update callers of `listen_voice_once()` to use `VoiceResult`** ✅ **COMPLETE**
- Updated `anora_core/voice/operations.py`: return type changed from `str` to `VoiceResult`; inline fallback path now returns `VoiceResult` with proper status codes (`timeout`, `no_microphone`, `error`, `recognition_failed`).
- Updated `anora_core/voice/__init__.py`: re-exports `VoiceResult`.
- Updated `anora_services/voice_io_manager.py`: `listen()` handles `VoiceResult` from callback, extracts `.text`, audits notable `.status` values.
- Updated `anora_core/voice/wake_listener.py`: direct `listen_voice_once_fn()` calls now unwrap `VoiceResult`, audit non-ok/timeout statuses.
- Updated `anora.py`: imports `VoiceResult` from `anora_core.voice`.
- 340 tests passing, 0 regressions.

**1D.3 Add microphone health check at startup** ✅ **COMPLETE**
- In `anora_core/runtime/startup.py`, probe for a microphone at boot and log the result.
- If no microphone, log a clear warning (not an error — voice is optional).
- ~10 lines.

---

## 🧪 PHASE 2 — TEST COVERAGE (The Real Confidence Builder)

> Goal: Get test coverage from ~15% to 80%+ before building new features.
> Every module should have at least basic "does it work?" tests.
> Each step is one test file, one session.

### PHASE 2A — Test the Data Layer

**2A.1 Test `anora_core/utils.py`** ✅ **COMPLETE**
- `load_json()`: valid file, missing file, corrupt file, permission error, empty file.
- `save_json()`: write + read-back, atomic write (verify `.tmp` pattern), creates parent dirs, overwrite.
- `data_path()`: relative resolution, nested dirs, empty input, absolute passthrough.
- `request_with_retry()`: success, timeout, connection error, non-200 retry, exponential backoff, custom headers.
- New file: `tests/test_utils.py` — 20 tests.

**2A.2 Test semantic memory (memory_set/get/all/forget)** ✅ **COMPLETE**
- `memory_set()` + `memory_get()` round-trip, overwrite, default on missing key.
- `memory_all()` returns full dict, empty store.
- `memory_forget()` removes key, no-op on missing key, audits event.
- `ensure_default_memory_facts()` populates defaults, skips existing, no-op when all present.
- `memory_set_many()` batch update with previous values.
- `clear_memory_store()` resets to empty.
- New file: `tests/test_memory_semantic.py` — 13 tests.

**2A.3 Test episodic memory (add/search/recent)** ✅ **COMPLETE**
- `episodic_add()` stores timestamped event with details/tags, newest-first ordering, audit emission.
- `episodic_all()` returns empty list on empty store.
- `episodic_search()` matches summary keywords and tags, respects limit, returns empty on no match.
- `episodic_recent()` returns latest N entries, handles fewer-than-limit.
- New file: `tests/test_memory_episodic.py` — 12 tests.

**2A.4 Test procedural memory + validation/recovery** ✅ **COMPLETE**
- `procedural_get()` / `procedural_set()` / `procedural_search()` round-trip.
- `procedural_delete()` removes entry.
- `validate_critical_memory_files()`: corrupt file → `.corrupt` rename + reinit.
- New file: `tests/test_memory_procedural.py` — 16 tests.

**2A.5 Test `anora_core/config/persistence.py`** ✅ **COMPLETE**
- Load valid config, load corrupt config, load with unknown keys.
- Save + reload round-trip.
- Schema validation integration (after 1C.1).
- New file: `tests/test_config_persistence.py` — 15 tests.

### PHASE 2B — Test the Skills Layer

**2B.1 Test `skills/time_date.py`** ✅ **COMPLETE**
- `skill_time()`, `skill_date()`: return valid strings.
- `skill_timer()`: range validation (1-3600), reject invalid input.
- `skill_stopwatch()`: start/stop/lap cycle.
- New file: `tests/test_skill_time_date.py` — 20 tests.

**2B.2 Test `skills/memory_skills.py` — remember + forget** ✅ **COMPLETE**
- `skill_remember()`: valid key=value, missing `=`, empty value.
- `skill_forget()`: existing key, missing key.
- New file: `tests/test_skill_memory.py` — 18 tests (shared with 2B.3).

**2B.3 Test `skills/memory_skills.py` — learn + recall** ✅ **COMPLETE**
- `skill_learn()`: key normalization, empty key/value, workflow learning.
- `skill_recall()`: exact match, no match, semantic search fallback, key normalization.
- Added to `tests/test_skill_memory.py`.

**2B.4 Test `skills/belgium.py`** ✅ **COMPLETE**
- Topic lookup: valid topic, unknown topic, multilingual.
- Official link lookup: valid key, missing key.
- New file: `tests/test_skill_belgium.py` — 10 tests.

**2B.5 Test `skills/tasks.py`** ✅ **COMPLETE**
- Add task, complete task, delete task, list tasks, clear done.
- New file: `tests/test_skill_tasks.py` — 12 tests.

**2B.6 Test `skills/notes.py`** ✅ **COMPLETE**
- Add note, delete note, search notes, list all.
- New file: `tests/test_skill_notes.py` — 10 tests.

**2B.7 Test `skills/web_navigation.py`** ✅ **COMPLETE**
- Web search (mock HTTP), wiki summary (mock), error handling.
- New file: `tests/test_skill_web.py` — 16 tests.

**2B.8 Test `skills/conversation.py`, `entertainment.py`, `info.py`** ✅ **COMPLETE**
- Basic smoke tests: function runs, returns a `CommandResult`, doesn't crash.
- New file: `tests/test_skill_misc_a.py` — 18 tests.

**2B.9 Test `skills/location_weather.py`, `system_diag.py`, `system_network.py`** ✅ **COMPLETE**
- Basic smoke tests: function runs, returns a `CommandResult`, doesn't crash.
- New file: `tests/test_skill_misc_b.py` — 13 tests.

**2B.10 Test `skills/voice_sound.py`, `ingest.py`, `approval.py`** ✅ **COMPLETE**
- Basic smoke tests: function runs, returns a `CommandResult`, doesn't crash.
- New file: `tests/test_skill_misc_c.py` — 19 tests.

### PHASE 2C — Test the Dispatch Layer

**2C.1 Test dispatcher: intent → skill routing** ✅ **COMPLETE**
- Added focused dispatcher unit coverage with mock runtime + mock skills for deterministic routing and command intent handling.
- Verified routes for time queries, weather skill resolution, personal-name recall, location approval, LLM-suggested skill selection, and polite command fallback resolution.
- Verified `_run_skill_safe()` returns normal skill results and catches exceptions with error-result fallback plus audit/report hooks.
- New file: `tests/test_dispatcher_routing.py` — 8 tests, all passing.

**2C.2 Test dispatcher: KB gating + LLM fallback** ✅ DONE
- Belgium KB: high-score match triggers KB path, low-score falls through.
- Unknown query → LLM path (mock Ollama).
- Confidence retry logic.
- Added to `tests/test_dispatcher_routing.py` — 7 tests (15 total in file), all passing.
- Tests cover: Belgium KB context injection, low-match fallthrough, unknown→LLM, low-confidence web retry (better answer wins), low-confidence retry (first answer kept when retry is worse), retry skipped when fallback disabled, non-Belgium query skips KB lookup.

### PHASE 2D — Test the Server Layer

**2D.1 Test `server.py` auth flow** ✅ **COMPLETE**
- Correct PIN → token issued.
- Wrong PIN → rejected.
- Brute-force → lockout (429 with Retry-After).
- CORS and security headers present.
- Token-protected endpoints (command, sync) reject missing/invalid tokens.
- Token deletion (single + revoke-all) with PIN verification.
- New file: `tests/test_server_auth.py` — 19 tests.

**2D.2 Test `server.py` API endpoints** ✅ **COMPLETE**
- `/api/ask` (POST): valid query returns answer, missing auth returns 401.
- `/api/sync` (GET): returns expected keys (notes, tasks, reminders, memory).
- `/api/config` (POST): valid update, invalid key, protected key rejection.
- New file: `tests/test_server_endpoints.py` — 13 tests.

### PHASE 2E — Test the Service Layer

**2E.1 Test `ollama_service.py` — basic reply flow** ✅ **COMPLETE**
- `generate_local_reply()`: mock Ollama HTTP, valid response, timeout, circuit breaker trip.
- New file: `tests/test_ollama_service.py` — 9 tests.

**2E.2 Test `ollama_service.py` — follow-up + memory snippets** ✅ **COMPLETE**
- `_resolve_followup_query()`: follow-up expansion with context.
- `_extract_relevant_memory_snippets()`: keyword matching, empty memory.
- Added to `tests/test_ollama_service.py` — 14 tests (7 follow-up + 7 memory).

**2E.3 Test `anora_services/tts_service.py`** ✅ **COMPLETE**
- Timeout calculation, voice config resolution, interrupt behavior (mock subprocess).
- New file: `tests/test_tts_service.py` — 8 tests.

**2E.4 Test `anora_services/stt_service.py`** ✅ **COMPLETE**
- Recognition success, timeout, provider fallback (mock speech_recognition).
- `VoiceResult` status codes (after 1D.1).
- New file: `tests/test_stt_service.py` — 8 tests.

### PHASE 2F — Test the Language Layer

**2F.1 Test `languages/parser.py`** ✅ **COMPLETE**
- Intent detection for each supported language (EN, FR, NL).
- New file: `tests/test_language_parser.py` — 27 tests.

**2F.2 Test `languages/response_translations.py` and `texts.py`** ✅ **COMPLETE**
- Key lookup for each language, missing key fallback, no crashes on unknown keys.
- New file: `tests/test_language_translations.py` — 56 tests.

### PHASE 2G — Regression Safety Net

**2G.1 Add end-to-end smoke test** ✅ **COMPLETE**
- One test that boots the full app (minus voice hardware), sends a query through the dispatcher, and verifies a response comes back.
- Proves the full wiring works after any refactor.
- New file: `tests/test_e2e_smoke.py` — 7 tests (3 regex fast-path, 3 LLM fallback, 1 skill resolution).
- Fixed `test_skill_belgium.py` module-level `sys.modules` poisoning — converted to `_FAKE_SYS_MODULES`/`_SKILL_REBINDS` conftest pattern (was causing 62 cascade failures).

**Final result: 883 passed, 0 failed, 3 warnings, 45 subtests passed in 118.71s**
**Total: ~883 tests across ~30 test files.**

---

## 🧭 WHERE TO GO NEXT — PROJECT DIRECTION ADVICE

> Honest recommendations based on what Anora is and what she could become.

### Option A: Local-First Personal AI Assistant (RECOMMENDED)

**What it means**: Anora stays local (no cloud dependencies), stays private, and becomes the best personal assistant for one user on one machine.

**Why this is the right direction**:
- The Belgian knowledge base, local memory, voice I/O, and Ollama integration already form a unique product. No cloud assistant does this.
- Privacy is a real differentiator. No data leaves the machine.
- The domain packages are already aligned for this: memory, workflow, profile, conversation, knowledge.
- The multi-agent framework can orchestrate complex personal queries without external APIs.

**Next features for this direction (after Phases 1-2)**:
1. Milestones C and D first — daily brief + user adaptation make her feel personal.
2. Milestone F (skill chaining) — "check my tasks and email me a summary" type workflows.
3. File system awareness — let Anora read/write notes, search local documents, summarize PDFs.
4. Desktop integration — system tray, keyboard shortcut activation, clipboard interaction.
5. Calendar/email integration (local only — Thunderbird, Outlook via COM, `.ics` files).

### Option B: Multi-User Home/Office Assistant

**What it means**: Anora serves a small group (family, small team) on the local network.

**Why it could work**:
- `server.py` already provides HTTP API with auth.
- `UserProfile` + `UserProfileStore` already support multiple user IDs.
- The console GUI (`data/console.html`) already works remotely.

**What would need to change**:
- Per-user memory isolation (currently one global `memory.json`).
- Per-user session separation in `SessionMemoryStore`.
- Role-based access (admin vs. regular user).
- User management UI.
- This is a significant scope expansion and should only happen after Option A is solid.

### Option C: Specialized Belgian Knowledge Agent

**What it means**: Lean into the Belgium KB as the primary value. Anora becomes the best multilingual Belgian information assistant.

**Why it could work**:
- The Belgium KB (SQLite-backed, multilingual, with official links) is already a strong feature.
- Confidence scoring, source attribution, and LLM-enhanced answers are already built.
- Three-language support (EN/FR/NL) is already wired.

**What would need to change**:
- Much larger KB (more topics, more depth, keep it updated).
- KB versioning and update pipeline.
- Possibly fine-tune a local LLM on Belgian administrative/legal content.
- This is a niche direction — good as a specialty, not enough alone.

### What NOT to Do

1. **Don't add cloud AI providers** (OpenAI, Anthropic APIs). It would destroy the privacy advantage and add cost/dependency.
2. **Don't build a plugin marketplace**. Anora's skill system works because it's simple. A plugin ecosystem adds complexity without clear benefit for a personal assistant.
3. **Don't try to compete with general-purpose chatbots.** Anora's value is in being local, private, persistent (she remembers), and specialized (Belgium, personal workflow). Lean into those.
4. **Don't add Milestone H (multi-agent runtime) before Phase 2 (tests)**. The agent framework is architecturally ready but wiring it into the real live system without test coverage is dangerous — you won't be able to tell if something breaks.

### Recommended Order Going Forward

```
You are here
     │
     ▼
  1A.1  Fix auth bypass in config
  1A.2  Fix token generation (crypto)
  1A.3  Add LLM prompt boundary markers
     │
     ▼
  1B.1  Atomic writes in save_json()
  1B.2  Write backup_critical_files() function
  1B.3  Wire backup into startup + timer
  1B.4  Corrupt-file recovery for tasks
  1B.5  Corrupt-file recovery for notes + reminders
     │
     ▼
  1C.1  Schema validation at startup
  1C.2  Config health check on save
     │
     ▼
  1D.1  Create VoiceResult dataclass
  1D.2  Update listen_voice_once() callers
  1D.3  Microphone health check at startup
     │
     ▼
  2A.1  Test utils.py
  2A.2  Test semantic memory
  2A.3  Test episodic memory
  2A.4  Test procedural memory + validation
  2A.5  Test config persistence
     │
     ▼
  2B.1  Test time_date skills
  2B.2  Test remember + forget skills
  2B.3  Test learn + recall skills
  2B.4  Test belgium skills
  2B.5  Test task skills
  2B.6  Test note skills
  2B.7  Test web navigation skills
  2B.8  Test conversation + entertainment + info
  2B.9  Test weather + diag + network
  2B.10 Test voice_sound + ingest + approval
     │
     ▼
  MILESTONE C  (proactive intelligence)
     │
     ▼
  2C.1  Test dispatcher routing
  2C.2  Test dispatcher KB + LLM fallback  ✅
  2D.1  Test server auth
  2D.2  Test server endpoints
  2E.1  Test ollama basic reply
  2E.2  Test ollama follow-up + memory
  2E.3  Test TTS service
  2E.4  Test STT service
  2F.1  Test language parser
  2F.2  Test language translations
     │
     ▼
  MILESTONE D  (user model)
     │
     ▼
  2G.1  End-to-end smoke test
     │
     ▼
  MILESTONE F  (skill chaining)
     │
     ▼
  MILESTONE H  (multi-agent runtime)
     │
     ▼
  MILESTONE E  (knowledge graph)
     │
     ▼
  FUTURE: File system awareness, desktop integration, calendar/email
```

### The One Rule

**Before adding a new capability, make sure the existing capabilities are tested and reliable.** Anora's architecture is excellent. The gap is not in design — it's in verification. Close that gap first, and every future milestone will be faster and safer to build.

---

## 🧠 FUTURE ROADMAP — ANORA BRAIN & INTELLIGENCE EVOLUTION

> Everything below is the next evolution. Phases 0–2 and Milestones A–H are done.
> Direction: Option A — Local-First Personal AI Assistant.
> **Rule: one step = one session.** Each step is small enough to implement + test
> in a single working session without timeout. Do NOT combine steps.

---

### PHASE 2H — PRESSURE RELIEF (Do before Phase 3)

> Goal: Split overloaded files so Phase 3 additions don't create bottlenecks.
> These are pure structural moves — no new behaviour, no new features.
> Every step: move functions → update imports → run tests → confirm 0 regressions.

#### Current pressure audit (April 2026):
```
  1369  anora_services/ollama_service.py    🔴 7 responsibilities
   670  anora_core/memory/learning.py       🟠 6 responsibilities
   633  anora_core/anora_extensions.py      🟠 7 responsibilities
   545  anora_core/memory/store.py          🔴 7 responsibilities (3 memory systems)
   493  anora_core/runtime/dispatcher.py    🟡 6 responsibilities
   433  anora_core/knowledge/reasoning.py   🟡 7 responsibilities
   380  anora_core/knowledge/query.py       🟡 7 responsibilities
```

#### 2H-A. Split `ollama_service.py` (1369 → ~500 + 4 small modules)

**2H-A1 Extract query expansion helpers** ✅ Done (2026-04-02)
- Move `_normalize_terms()`, `_expand_query_terms()`, and the `_SYNONYM_MAP` constant out of `ollama_service.py`.
- New file: `anora_services/query_expansion.py` (~70 lines).
- `ollama_service.py` imports from `query_expansion.py`.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-A2 Extract conversation context tracker**
- Move `_ConversationContext` class, `_resolve_followup_query()`, `_extract_topic()`, `_extract_entities()` out.
- New file: `anora_services/conversation_tracker.py` (~150 lines).
- `ollama_service.py` imports from `conversation_tracker.py`.
- Run tests. Expected: 0 regressions. ✅ 28 + 15 passed.

**2H-A3 Extract memory scoring helpers**
- Move `_to_epoch_seconds()`, `_score_memory_candidate()`, `_get_semantic_memory_snippets()`, `_extract_relevant_memory_snippets()`, `_coerce_text()` out.
- New file: `anora_services/memory_scorer.py` (~200 lines).
- `ollama_service.py` imports from `memory_scorer.py`.
- Run tests. Expected: 0 regressions. ✅ 3 passed.

**2H-A4 Extract intent classification**
- Move `classify_intent_llm()`, `classify_intent_with_fallback()`, `classify_query_intent()`, `_build_intent_context()`, `_extract_json_object()`, and the intent cache out.
- New file: `anora_services/intent_classifier.py` (~250 lines).
- `ollama_service.py` imports from `intent_classifier.py`.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-A5 Verify ollama_service.py is now lean** ✅ Done (2026-04-02)
- After A1–A4, `ollama_service.py` should be ~500 lines: `generate_local_reply()`, `generate_local_reply_stream()`, `summarize_conversation_history()`, and prompt assembly.
- Run full test suite. Confirm 0 regressions. ✅ 1424 passed.
- Update `PROJECT-STRUCTURE.txt` with 4 new files under `anora_services/`. ✅

---

#### 2H-B. Split `memory/store.py` (545 → ~200 + 2 focused stores)

**2H-B1 Extract episodic store** ✅ Done (2026-04-02)
- Move `episodic_all()`, `episodic_add()`, `episodic_search()`, `episodic_recent()` out of `store.py`.
- New file: `anora_core/memory/episodic_store.py` (~100 lines).
- `store.py` imports from `episodic_store.py`. `memory/__init__.py` re-exports.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-B2 Extract procedural store** ✅ Done (2026-04-02)
- Move `procedural_all()`, `procedural_get()`, `procedural_set()`, `procedural_delete()`, `procedural_search()` out of `store.py`.
- New file: `anora_core/memory/procedural_store.py` (~80 lines).
- `store.py` imports from `procedural_store.py`. `memory/__init__.py` re-exports.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-B3 Extract memory validation** ✅ Done (2026-04-02)
- Move `_validate_memory_json_file()`, `validate_critical_memory_files()` out of `store.py`.
- New file: `anora_core/memory/validation.py` (~80 lines).
- `store.py` imports from `validation.py`. `memory/__init__.py` re-exports.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-B4 Verify store.py is now focused** ✅ Done (2026-04-02)
- After B1–B3, `store.py` is ~310 lines (including imports, docstring, thin delegation re-exports for episodic/procedural/validation): semantic memory CRUD (`memory_get/set/all/forget/set_many/clear`), index refresh, language preference, location access, export.
- Run full test suite. Confirm 0 regressions. ✅ 1424 passed.
- Update `PROJECT-STRUCTURE.txt`. ✅ Updated.

---

#### 2H-C. Split `memory/learning.py` (670 → ~300 + 1 module)

**2H-C1 Extract fact extraction and noise filtering** ✅ Done (2026-04-02)
- Moved `FACT_PATTERNS`, `SENSITIVE_HINTS`, `_LEARN_NOISE_PHRASES`, `_normalize_learning_value()`, `_is_learning_value_noisy()`, `propose_facts_from_text()` out.
- New file: `anora_core/memory/fact_extraction.py` (~268 lines).
- `learning.py` imports from `fact_extraction.py`. `memory/__init__.py` re-exports from `fact_extraction`.
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-C2 Verify learning.py is now focused** ✅ Done (2026-04-02)
- After C1, `learning.py` is ~432 lines: pending fact CRUD, approval/rejection, cleanup, `_store_learned_fact()`, plus thin re-exports for backward compat.
- Run full test suite. Confirm 0 regressions. ✅ 1424 passed.
- Update `PROJECT-STRUCTURE.txt`. ✅ Updated.

---

#### 2H-D. Split `knowledge/query.py` (380 → ~150 + 2 modules)

**2H-D1 Extract Belgium scoring helpers** ✅
- Move `_belgium_scoring_tokens()`, `_belgium_topic_score()`, `best_belgium_topic_match()` and related constants out.
- New file: `anora_core/knowledge/belgium_scoring.py` (~100 lines). ✅
- `query.py` imports from `belgium_scoring.py`. `knowledge/__init__.py` re-exports. ✅
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-D2 Extract translation helpers** ✅
- Move `translate_text()`, `should_machine_translate_message()`, `TRANSLATION_LANGUAGE_CODES` out. ✅
- New file: `anora_core/knowledge/translation.py` (~80 lines). ✅
- `query.py` imports from `translation.py`. `knowledge/__init__.py` re-exports. ✅
- Run tests. Expected: 0 regressions. ✅ 1424 passed.

**2H-D3 Verify query.py is now focused** ✅
- After D1–D2, `query.py` is 217 lines (6 core functions + stopwords constant + re-exports from translation.py). ✅
- Run full test suite. Confirm 0 regressions. ✅ 1424 passed.
- Update `PROJECT-STRUCTURE.txt`. ✅ Updated.

---

#### 2H-E. Reduce `anora_extensions.py` glue surface (633 → ~300)

**2H-E1 Extract error recovery** ✅
- Move `ErrorRecovery` class out.
- New file: `anora_core/runtime/error_recovery.py` (~60 lines).
- `anora_extensions.py` keeps a re-import for backward compat.
- Run tests. Expected: 0 regressions. ✅ 1424 passed

**2H-E2 Extract response templates** ✅
- Move `ResponseTemplate` class and Belgium-specific response data out.
- New file: `anora_core/knowledge/response_templates.py` (~120 lines).
- `anora_extensions.py` keeps a re-import for backward compat.
- Run tests. Expected: 0 regressions. ✅ 1424 passed

**2H-E3 Extract service integration** ✅
- Move `ServiceLink`, `IntegrationService` out.
- New file: `anora_core/knowledge/service_links.py` (~80 lines).
- `anora_extensions.py` keeps a re-import for backward compat.
- Run tests. Expected: 0 regressions. ✅ 1424 passed

**2H-E4 Verify anora_extensions.py is now a thin compat layer** ✅
- After E1–E3, should be ~300 lines: `IntentRouter`, `JarvisCoreEnhanced`, `BELGIUM_KB`, and re-exports.
- Result: 276 lines. Defined: IntentRouter, JarvisCoreEnhanced, BELGIUM_KB. All else re-exported.
- Run full test suite. Confirm 0 regressions. ✅ 1424 passed
- Update `PROJECT-STRUCTURE.txt`. ✅

---

#### 2H-F. Final validation

**2H-F1 Run full test suite + update docs** ✅
- Run: `python -m pytest tests/ -x -q` — all tests must pass. ✅ 1424 passed.
- Update `PROJECT-STRUCTURE.txt` with all new files. ✅
- Update `anora_services/` and `anora_core/` sections in this plan. ✅
- Mark Phase 2H as ✅ COMPLETE. ✅

---

### ✅ CHECKPOINT — Phase 2H complete ✅

```
After Phase 2H:
- ollama_service.py:     1369 → ~500 lines
- memory/store.py:        545 → ~200 lines
- memory/learning.py:     670 → ~350 lines
- knowledge/query.py:     380 → ~150 lines
- anora_extensions.py:    633 → ~300 lines
- 13 new focused modules created (no new features, just moves)
- All existing tests still pass
- Phase 3 additions have clean, small target files
```

**Total Phase 2H: 16 steps. One step per session. No timeouts.**

---

### PHASE 3 — SMARTER QUESTION ANSWERING (The Brain)

> Goal: When Anora gets a question, she should be better at finding the right answer.

**3A. Query Understanding (Anora understands what you really mean)**

**3A.1 Add intent sub-classification for questions** ✅ Done (2026-04-02)
- Right now: questions go through one LLM classifier with 4 intents + 8 sub-intents.
- Add finer question categories: factual, opinion, how-to, comparison, calculation, personal, location-based, time-based. ✅
- Each category triggers a different answer strategy (factual → web first, personal → memory first, how-to → procedural memory first). ✅
- New file: `anora_core/knowledge/question_classifier.py` (~155 lines). ✅
  - `QuestionCategory` frozen dataclass, `classify_question()` with regex patterns + LLM sub-intent hint mapping.
  - 8 categories with `CATEGORY_STRATEGY` mapping to answer strategies.
  - Trilingual patterns (EN/NL/FR) for all categories.
- Wired into `_handle_question_intent()` in dispatcher. ✅

---

> **Brainstorm ideas moved to:** `docs/brain storm ideas.txt`
> That file contains all future ideas, subscription model concepts, smart home,
> LAN monitoring, privacy strategy, and more. This plan stays focused on the roadmap.

- Tier-aware rate limiting in `AuthGuard`.
- PIN hash storage in `data/runtime/user_pins.json` (bcrypt, no plaintext).
  - Calculation questions: math engine tried first.
  - Personal questions: memory-first shortcut before LLM.
  - Location questions: Belgium KB check expanded.
  - Web-first gated by existing `should_try_online_fallback_for_unknown`.
- Exported from `anora_core/knowledge/__init__.py`. ✅
- Tests: `tests/test_question_classifier.py` — 61 tests. ✅ 485 passed, 0 regressions.

**3A.2 Add query reformulation** ✅
- When a question is vague ("what's that thing?"), try to reformulate it using conversation context + memory before sending to LLM. ✅
- Build 2-3 candidate reformulations, score them, pick the best. ✅
- New function: `reformulate_query(text, conversation_history, memory_snippets) -> list[str]` in `anora_core/knowledge/query.py`. ✅
- Exported from `anora_core/knowledge/__init__.py`. ✅
- Tests: `tests/test_query_reformulation.py` — 26 tests. ✅

**3A.3 Add disambiguation detection** ✅
- Detect ambiguous queries: "Paris" (France or Texas?), "Apple" (fruit or company?). ✅
- If ambiguity detected AND no context clarifies it → ask the user instead of guessing. ✅
- Use memory + conversation context to auto-resolve when possible ("user lives in Belgium" → Paris = France). ✅
- New function: `detect_ambiguity(text, context) -> Optional[ClarificationQuestion]` in `anora_core/knowledge/query.py`. ✅
- Tests: `tests/test_disambiguation.py` — 35 tests. ✅

**3B. Answer Quality (Anora gives better answers)**

**3B.1 Add answer verification against sources** ✅
- After LLM generates an answer, compare key claims against the injected sources (web, KB, memory). ✅
- If the LLM invented facts not in any source, flag or strip them. ✅
- New function: `verify_answer_against_sources(answer, sources) -> VerifiedAnswer` in `anora_core/knowledge/confidence.py`. ✅
- Tests: `tests/test_answer_verification.py` — 34 tests. ✅

**3B.2 Add multi-source fusion** ✅
- When web + memory + KB all have partial answers, synthesize them intelligently. ✅
- Current behavior: all sources dumped into LLM prompt. New: rank sources by relevance, resolve conflicts, present the best unified answer. ✅
- New function: `fuse_sources(web_ctx, memory_ctx, kb_ctx, query) -> FusedContext` in `anora_core/knowledge/resolver.py`. ✅
- Tests: `tests/test_source_fusion.py` — 34 tests. ✅

**3B.3 Add answer caching with invalidation** ✅
- Cache high-confidence answers to frequently asked questions. ✅
- Invalidate cache when: new memory is added, KB is updated, or answer is older than 24h (for web-sourced facts). ✅
- Extend `anora_core/knowledge/cache.py` with TTL-aware invalidation. ✅
- Tests: extend `tests/test_knowledge_cache.py` — 28 tests. ✅

**3B.4 Add "I don't know" honesty scoring** ✅
- If confidence is very low AND no sources match AND the LLM is clearly guessing, say "I don't know" instead of hallucinating. ✅
- Threshold: if confidence < 0.3 and no web/memory/KB evidence, return an honest "I don't have enough information." ✅
- Update `score_and_refine_answer()` in `answer_scoring.py`. ✅
- Tests: extend `tests/test_confidence_clarification.py` — 37 tests (20 new). ✅

**3C. Learning From Interaction (Anora gets smarter over time)**

**3C.1 Add correction learning** ✅
- When user says "no, that's wrong" or "actually it's X", extract the correction and update memory. ✅
- Detect correction patterns (EN/NL/FR): "no, it's...", "that's not right, ...", "actually...", "nee, het is...", "non, c'est...". ✅
- Store correction as a semantic memory fact with higher trust weight. ✅
- New function: `detect_and_apply_correction(text, last_answer) -> Optional[CorrectionResult]` in `anora_core/memory/learning.py`. ✅
- Tests: `tests/test_correction_learning.py` — 33 tests. ✅

**3C.2 Add answer feedback loop** ✅
- Track which answers the user accepts (continues conversation) vs. rejects (corrects or asks again). ✅
- After 5+ accepted answers on a topic, boost confidence for that topic in future queries. ✅
- Store in episodic memory: `{event: "answer_accepted", topic: "...", confidence: 0.85}`. ✅
- New function: `record_answer_feedback(query, answer, accepted)` in `anora_core/knowledge/confidence.py`. ✅
- Tests: `tests/test_answer_feedback.py` — 23 tests. ✅

**3C.3 Add "teach me" mode** ✅
- Let user explicitly teach Anora: "learn that the capital of Belgium is Brussels". ✅
- Parse structured facts from teaching input and store directly (skip the approval workflow for explicit teaching). ✅
- Extend `skill_learn()` in `skills/memory_skills.py` with better parsing. ✅
- Tests: extend `tests/test_skill_memory.py` — 35 tests (18 new). ✅

---

### PHASE 4 — KNOWLEDGE EXPANSION (More sources, deeper understanding)

> Goal: Give Anora access to more information sources and better ways to search them.
> No new folders required — everything fits in existing `knowledge/` and `memory/`.

**4A. Local Document Intelligence**

**4A.1 Add file system search skill** ✅
- New skill: `skill_filesearch` — search local files by name or content. ✅
- Scope: user-configured folders only (not whole disk). Default: `~/Documents`. ✅
- Config: `filesearch_folders` in `anora_config.json` (list of paths). ✅
- New file: `skills/file_search.py` (~100 lines). ✅
- Tests: `tests/test_skill_filesearch.py`. ✅

**4A.2 Add document summarization skill** ✅
- New skill: `skill_summarize_file` — read a local document (TXT, PDF, DOCX) and summarize it using Ollama. ✅
- Reuse existing ingestion logic from `anora_core/memory/ingest.py` for text extraction. ✅
- New function in `skills/ingest.py` or separate `skills/documents.py`. ✅
- Tests: `tests/test_skill_documents.py`. ✅

**4A.3 Add document Q&A ("ask about this file")** ✅
- Let user ask questions about a specific local document. ✅
- Extract text → chunk → embed → answer using RAG pattern. ✅
- Temporary in-memory FAISS index per document (not persisted). ✅
- New function: `answer_from_document(filepath, question) -> str` in `anora_core/knowledge/document_qa.py` (re-exported from `resolver.py`). ✅
- Tests: `tests/test_document_qa.py` — 14 tests. ✅

**4B. Better Web Intelligence**

**4B.1 Add multi-page web research** ✅
- For complex questions, search multiple pages and synthesize.
- Current: one DDG search + one Wikipedia lookup. New: up to 3 web pages, compare information, note conflicts.
- Extend `anora_core/knowledge/web.py` with `deep_web_search(query, max_pages=3)`. ✅
- Tests: extend web tests. ✅ `tests/test_deep_web_search.py` — 20 tests.

**4B.2 Add news awareness** ✅
- Periodically (every 6h or on demand) fetch headlines from RSS feeds. ✅
- Store as episodic memory with `news` tag. ✅
- Config: `news_rss_feeds` in `anora_config.json` (list of RSS URLs, default: Belgian news). ✅
- New file: `anora_core/knowledge/news.py` (~80 lines). ✅
- Tests: `tests/test_news.py`. ✅ — 18 tests.

**4B.3 Add web source credibility scoring** ✅
- Not all web sources are equal. Score by domain reputation (known reliable domains get higher weight). ✅
- Maintain a small allow-list of trusted Belgian sources (government, official portals). ✅
- New function: `score_source_credibility(url) -> float` in `anora_core/knowledge/web.py`. ✅
- Tests: extend web tests. ✅ `tests/test_web_credibility.py` — 31 tests.

---

### PHASE 5 — DEEPER MEMORY & REASONING (The Long-Term Brain)

> Goal: Anora remembers more, connects facts better, and reasons across knowledge.
> New subfolder: `anora_core/memory/graph/` for knowledge graph operations.

**Folder change:**
```
anora_core/memory/
  graph/                    # NEW — knowledge graph operations
    __init__.py
    nodes.py                # Entity nodes (person, place, concept, event)
    edges.py                # Relationships between entities
    queries.py              # Graph traversal and path-finding queries
```

**5A. Knowledge Graph Foundation**

**5A.1 Define entity nodes** ✅
- Entities: person, place, organization, concept, event, date.
- Each node has: `id`, `type`, `label`, `properties{}`, `created_at`.
- Built from existing entity tags (Milestone E1) — upgrade, not replace.
- New file: `anora_core/memory/graph/nodes.py` (~80 lines).
- Tests: `tests/test_graph_nodes.py` (17 tests, all passing).

**5A.2 Define relationships (edges)** ✅
- Edges: `lives_in`, `works_at`, `knows`, `interested_in`, `born_on`, `related_to`, `mentioned_with`.
- Each edge has: `source_id`, `target_id`, `relation`, `weight`, `evidence` (which memory fact supports it).
- Auto-extract from semantic memory facts: "John lives in Brussels" → `(John) -[lives_in]-> (Brussels)`.
- New file: `anora_core/memory/graph/edges.py` (~80 lines).
- Tests: `tests/test_graph_edges.py` (25 tests, all passing).

**5A.3 Add graph queries** ✅
- "What do I know about Brussels?" → traverse all nodes connected to `Brussels`.
- "How is X related to Y?" → find shortest path between two entities.
- New file: `anora_core/memory/graph/queries.py` (~100 lines).
- Tests: `tests/test_graph_queries.py` (15 tests, all passing).

**5B. Reasoning Improvements**

**5B.1 Add chain-of-thought for complex questions** ✅
- For multi-step questions ("What's the tax rate in Belgium for someone earning €50K?"):
  1. Decompose into sub-questions.
  2. Answer each sub-question using the best source.
  3. Synthesize final answer.
- Current `reasoning.py` does basic decomposition. Upgrade with structured step tracking and source citation per step.
- Extend `anora_core/knowledge/reasoning.py`.
- Tests: extend `tests/test_reasoning_chain_learning.py` (24 tests, all passing).

**5B.2 Add inference from known facts** ✅ done
- If memory says "John lives in Brussels" and "Brussels is in Belgium", Anora should infer "John lives in Belgium" without explicitly being told.
- Simple one-hop inference only (no recursive reasoning loops).
- New function: `infer_from_graph(query, graph) -> list[Inference]` in `anora_core/memory/graph/queries.py`.
- Tests: `tests/test_graph_inference.py` (15 tests, all passing).

**5B.3 Add "why?" explanation support** ✅ done
- When user asks "why do you say that?", Anora shows the reasoning chain and sources.
- Retrieve the last answer's trace (agent trace + source attribution) and present it in natural language.
- New skill: `skill_explain_why` in `skills/info.py`.
- Tests: extend `tests/test_skill_misc_a.py` (24 tests, all passing — 6 new for explain_why).

---

### PHASE 6 — DESKTOP INTEGRATION (Anora becomes part of your workflow)

> Goal: Anora interacts with the local desktop environment.
> No new packages under `anora_core/` — skills + services layer only.

**6A. System Tray & Activation**

**6A.1 Add system tray presence** ✅ DONE
- Anora runs in the system tray with a small icon.
- Right-click menu: "Ask Anora", "Daily Brief", "Tasks", "Mute/Unmute", "Quit".
- New file: `desktop/tray.py` (~100 lines, uses `pystray` library).
- Add `pystray` to `requirements.txt`.

**6A.2 Add global hotkey activation** ✅ DONE
- Press a keyboard shortcut (e.g., `Ctrl+Shift+A`) to open a quick-input window.
- Type a question, get an answer in a popup. No browser needed.
- New file: `desktop/hotkey.py` (~60 lines, uses `keyboard` library).

**6A.3 Add clipboard integration** ✅ DONE
- Skill: `skill_clipboard` — "summarize my clipboard" reads clipboard text and summarizes via Ollama.
- Skill: `skill_clipboard_save` — "save clipboard to notes" stores clipboard content as a note.
- New file: `skills/clipboard.py` (~60 lines).
- Tests: `tests/test_skill_clipboard.py`.

**6B. Notifications**

**6B.1 Add desktop notifications for reminders** ✅ DONE
- When a reminder fires, show a Windows toast notification (not just console output).
- Uses `plyer` library (`anora_core/runtime/notifications.py`).
- Updated `reminder_poll_loop()` in `anora_core/workflow/task_management.py` — both once-off and daily reminders now fire a toast alongside `speaker.speak()`.
- Task deadline alerts (`_poll_task_deadlines`) also show toast notifications.

**6B.2 Add daily brief as morning notification** ✅ DONE
- On first login of the day, `maybe_deliver_brief()` shows a toast notification with a compact summary (first 200 chars).
- Updated `anora_core/runtime/daily_brief.py` — toast fires alongside the spoken brief.

**Phase 6 Test Results (2026-04-05)**
| # | Suite | Result |
|---|-------|--------|
| 6A.1 | System tray (tray.py structure, menu items, helpers) | 11/11 PASSED |
| 6A.2 | Global hotkey (hotkey.py structure, listener, dialog) | 8/8 PASSED |
| 6A.3 | Clipboard skills (structure, SKILLS list, functional mocked tests) | 14/14 PASSED |
| 6B.1 | Desktop notifications (toast API, wiring in reminders/deadlines/brief) | 7/7 PASSED |
| 6B.2 | Daily brief (API, Easter calc, Belgian dates, state round-trip, greeting) | 15/15 PASSED |
| extra | Existing test file (tests/test_skill_clipboard.py) | 1/1 PASSED |

**Total: 56/56 assertions passed across 6 test suites.**

---

### PHASE 7 — MULTI-USER SUPPORT (Optional — only if needed)

> Goal: Let a small group (family/team) use Anora on the local network.
> Only start this after Phases 3–6 are solid for single-user.

**Folder change:**
```
anora_core/
  users/                    # NEW — multi-user management
    __init__.py
    user_manager.py         # User CRUD, authentication, session binding
    isolation.py            # Per-user memory/task/note isolation
```

**7A.1 Add per-user memory isolation** ✅ DONE
- Each user gets their own `memory.json`, `tasks.json`, `notes.json`.
- Storage: `data/users/{user_id}/memory/`, `data/users/{user_id}/runtime/`.
- Shared data stays in `data/knowledge/` (Belgium KB is the same for everyone).

**7A.2 Add user management** ✅ DONE
- Admin can create/delete users via skill or API.
- Each user has their own PIN, profile, and session history.
- New file: `anora_core/users/user_manager.py`.

**7A.3 Add role-based access** ✅ DONE
- Roles: `admin` (full access), `user` (own data only), `guest` (read-only).
- Config commands restricted to admin. Memory/task operations scoped to own user.
- New file: `anora_core/users/access_guard.py` — central RBAC enforcement.
- Dispatcher `_run_skill_safe()` checks `check_skill_access()` before every skill.
- `POST /api/config` blocked for non-admin users.
- `clearmemory` skill requires admin role.
- Per-user permission toggles: internet, microphone, location, file_access, learning, remote_access, tts.
- Initial setup wizard: `anora_core/users/setup.py` (console + API modes).
- Admin skill commands: `skills/user_admin.py` (list/create/delete users, set pin, permissions, disable/enable).

**Phase 7A Test Results (2026-04-05)**
| # | Suite | Result |
|---|-------|--------|
| 1 | UserManager CRUD + permissions | 17/17 PASSED |
| 2 | Isolation paths (UserPaths, overrides) | 5/5 PASSED |
| 3 | Setup wizard API (apply_setup_payload) | 7/7 PASSED |
| 4 | Access guard RBAC (check_skill_access) | 6/6 PASSED |
| 5 | Skill registration (user_admin + aliases) | 4/4 PASSED |
| 6 | Dispatcher RBAC wiring (end-to-end roles) | 11/11 PASSED |

**Total: 50/50 assertions passed across 6 test suites.**

---

### PHASE 7.5 — STABILIZATION & BRAINSTORM PREP (Bridge to new domains)

> Goal: Ensure the full foundation (Phases 3–7) is rock-solid before adding
> entirely new domains (smart home, network, privacy) from the brainstorm plan.
> This is a single checkpoint session — not a multi-week phase.

**7.5.1 Full regression run** ✅ COMPLETE (2026-04-05)
- Run the complete test suite. Every test must pass. Fix any flake or drift.
  - ✅ 1936 passed + 45 subtests passed — 0 failures (162 s).
  - Fixed 1 flake: `test_low_confidence_no_retry_when_unknown_fallback_disabled` — honesty gate (3B.4) intercepted the expected answer; disabled `answer_honesty_enabled` in that test's config since it tests the web-retry skip path, not the honesty gate.
- Verify test count hasn't dropped (baseline: 1424+ tests at Phase 2H).
  - ✅ 1936 tests — **+512 above baseline**.

**7.5.2 Server & API audit** ✅ COMPLETE (2026-04-05)
- Review all `server.py` endpoints: auth, rate-limiting, input validation.
- Phase 7 (multi-user) and Stage A (smart home) both add new endpoints.
- Confirm AuthGuard + TokenManager handle per-user tokens cleanly.
- Document any API gaps that need fixing before new routes are added.

**Endpoint inventory (server.py):**

| Method | Route | Auth | Rate-limited | Input validation |
|--------|-------|------|-------------|-----------------|
| GET | `/`, `/remote` | None (serves UI) | No | — |
| GET | `/api/config` | Token / GUI bypass | IP block check | Token from header or query |
| GET | `/api/sync/data` | Token / GUI bypass | IP block check | Token from header or query |
| POST | `/token` | PIN | Yes (global) | `normalize_pin_value()` |
| POST | `/token/delete` | PIN | Yes (global) | PIN + token field |
| POST | `/api/config` | Token + RBAC (admin) | Yes (global) | `isinstance(updates, dict)` check |
| POST | `/api/command` | Token / GUI bypass | Yes (global) | `text` required, `sanitize_client_location()` |
| POST | `/api/command/stream` | Token / GUI bypass | Yes (global) | Same as `/api/command` |
| POST | `/api/tts` | Token / GUI bypass | Yes (global) | `text` + `speech_language` validated |
| OPTIONS | (all POST/GET routes) | CORS origin check | No | — |

**Security layers (all POST routes):**
1. IP whitelist (`ip_allowed`) → 403
2. IP block check (`auth_guard.is_ip_blocked`) → 429 + Retry-After
3. CORS origin check → 403
4. Global rate limit (`rate_allow`, default 30/min) → 429
5. Route allowlist → 404
6. JSON body parse → 400
7. Token / PIN auth → 401 + brute-force tracking
8. Session approval (optional) → local cancel prompt

**AuthGuard:** Thread-safe, IP-based brute-force protection (8 failures / 5 min → 15 min block). Audit + security alert on every block. Optional emergency shutdown callback.

**TokenManager:** In-memory `{token: expiry}` dict, thread-safe. `issue()`, `validate()`, `revoke()`, `revoke_all()`, `purge()`. Tokens are globally-scoped (not per-user). Per-user identity comes from `request_context["user_id"]` at the command layer, not the token layer.

**API gaps to fix before new routes are added:**

| # | Gap | Severity | Fix guidance |
|---|-----|----------|--------------|
| G1 | **No max body size** — `rfile.read(length)` trusts `Content-Length` with no cap; a malicious client can claim a multi-GB body and exhaust memory. | High | Add `MAX_BODY_BYTES = 1_048_576` (1 MB) guard before `rfile.read()`. |
| G2 | **Tokens are not per-user** — all tokens live in one global dict. Phase 7 added `user_id` in request_context but the token itself carries no user binding. A token issued for user A can be used by user B. | Medium | Stage D explicitly adds per-user PIN/token endpoints. Until then, acceptable for trusted LAN. |
| G3 | **Rate limiter is global, not per-IP** — `rate_allow()` is a single `RateLimiter` instance. One fast client can exhaust the quota for all clients. | Medium | Wrap `RateLimiter` per-IP (dict keyed by IP, with eviction). |
| G4 | **GET `/`, `/remote` has no auth or rate limiting** — the HTML UI is served to any IP. Not a data leak, but allows reconnaissance. | Low | Acceptable for LAN; consider gating behind IP whitelist if exposed externally. |
| G5 | **Auth logic is inline, not a shared middleware** — each endpoint repeats token extraction + validation. New routes will copy-paste the same pattern, risking drift. | Low | Extract a `_require_auth(body, ip, path) -> bool` helper before adding Stage D endpoints. |
| G6 | **No request-level timeout** — `BaseHTTPRequestHandler` has no per-request timeout. A slow-loris client can tie up a thread. | Low | Set `self.timeout = 30` in Handler or on the socket. |

**7.5.3 Dependency pre-install & validation** ✅ COMPLETE (2026-04-05)
- Install brainstorm dependencies into `.venv` and verify no conflicts:
  `paho-mqtt`, `dnspython`, `pystray`, `keyboard`, `pyserial`.
- Run `pip check` — 0 conflicts required.
- Do NOT add to `requirements.txt` yet (that happens in each Stage step).

**Results:**
- `paho-mqtt 2.1.0` — installed ✅
- `dnspython 2.8.0` — installed ✅
- `pystray 0.19.5` — installed ✅ (pulls Pillow, six)
- `keyboard 0.13.5` — installed ✅
- `pyserial 3.5` — installed ✅
- `pip check` — **0 conflicts** ✅

**7.5.4 Documentation sync** ✅ COMPLETE (2026-04-05)
- Update `PROJECT-STRUCTURE.txt` to reflect all Phase 3–7 changes. ✅
- Mark Phases 3C–7 as ✅ COMPLETE in this file's completion status. ✅
- Confirm `BRAINSTORM-STAGED-PLAN.txt` prerequisite block is accurate. ✅
  - Prerequisite block (lines 242–247) states: "Complete REFACTORING_PLAN.md
    Phases 3C through 7, THEN Phase 7.5" — accurate, all prerequisites met.

**7.5.5 Data backup** ✅ **COMPLETE**
- Run `backup_critical_files()` — full snapshot before domain expansion. ✅
- Verify backup integrity (spot-check 2–3 restored files). ✅
- External backup mirrored to `D:\back up and version of anora\anora`. ✅

> After 7.5 is complete, proceed to BRAINSTORM-STAGED-PLAN.txt Stage A.

---

### EXECUTION ORDER (FUTURE)

```
You are here (everything through Phase 2 + Milestones A–H complete)
     │
     ▼
  ┌─ PHASE 3A — Query Understanding ─────────────────────┐
  │  3A.1  Question sub-classification                    │
  │  3A.2  Query reformulation                            │
  │  3A.3  Disambiguation detection                       │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 3B — Answer Quality ──────────────────────────┐
  │  3B.1  Answer verification against sources            │
  │  3B.2  Multi-source fusion                            │
  │  3B.3  Answer caching with invalidation               │
  │  3B.4  "I don't know" honesty scoring                 │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 3C — Learning From Interaction ───────────────┐
  │  3C.1  Correction learning                            │
  │  3C.2  Answer feedback loop                           │
  │  3C.3  "Teach me" mode                                │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 4A — Local Document Intelligence ─────────────┐
  │  4A.1  File system search skill                       │
  │  4A.2  Document summarization skill                   │
  │  4A.3  Document Q&A ("ask about this file")           │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 4B — Better Web Intelligence ─────────────────┐
  │  4B.1  Multi-page web research                        │
  │  4B.2  News awareness (RSS feeds)                     │
  │  4B.3  Web source credibility scoring                 │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 5A — Knowledge Graph Foundation ──────────────┐
  │  5A.1  Define entity nodes                            │
  │  5A.2  Define relationships (edges)                   │
  │  5A.3  Add graph queries                              │
  │                                                       │
  │  Folder: anora_core/memory/graph/                     │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 5B — Reasoning Improvements ──────────────────┐
  │  5B.1  Chain-of-thought for complex questions         │
  │  5B.2  Inference from known facts                     │
  │  5B.3  "Why?" explanation support                     │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 6A — System Tray & Activation ────────────────┐
  │  6A.1  System tray presence                           │
  │  6A.2  Global hotkey activation                       │
  │  6A.3  Clipboard integration                          │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 6B — Notifications ──────────────────────────┐
  │  6B.1  Desktop notifications for reminders            │
  │  6B.2  Daily brief as morning notification            │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 7 — Multi-User (optional) ───────────────────┐
  │  7A.1  Per-user memory isolation                      │
  │  7A.2  User management                                │
  │  7A.3  Role-based access                              │
  │                                                       │
  │  Folder: anora_core/users/                            │
  └───────────────────────────────────────────────────────┘
     │
     ▼
  ┌─ PHASE 7.5 — Stabilization & Brainstorm Prep ───────┐
  │  7.5.1  Full regression run (all tests pass)          │
  │  7.5.2  Server & API audit                            │
  │  7.5.3  Dependency pre-install & validation           │
  │  7.5.4  Documentation sync                            │
  │  7.5.5  Data backup                                   │
  │                                                       │
  │  ── Foundation complete ──                            │
  │  → Proceed to BRAINSTORM-STAGED-PLAN.txt Stage A     │
  └───────────────────────────────────────────────────────┘
```

### Folder Changes Summary

Only two new folders are planned across the entire roadmap:

| Phase | New folder | Purpose |
|-------|-----------|---------|
| 5A | `anora_core/memory/graph/` | Knowledge graph nodes, edges, queries |
| 7A | `anora_core/users/` | Multi-user management (optional, only if needed) |

Everything else fits inside the existing structure. No reorganization needed.

### The Brain Priority

Phase 3 is the brain. It is the most important next step. The order within Phase 3 matters:

1. **3A (Query Understanding)** — Anora must understand the question correctly first. Without this, better answers don't help because she's answering the wrong question.
2. **3B (Answer Quality)** — Once she understands the question, she must give a better answer. Verification, fusion, honesty.
3. **3C (Learning)** — Once she gives good answers, she learns from corrections and feedback to get even better over time.

This is how intelligence works: **understand → answer → learn → repeat**.
