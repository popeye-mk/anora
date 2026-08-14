# FILES TO ADD TO ANORA'S FAISS CODEBASE INDEX

> **Purpose**: Complete list of files that must be indexed so Anora has
> full self-knowledge from day one.
>
> **Indexed by**: `CodebaseIndexer.scan_codebase()` in
> [`codebase_indexer.py`](codebase_indexer.py)
>
> **Index location**: `data/self_evolving/codebase_index.faiss`
> **Metadata**: `data/self_evolving/codebase_index_metadata.json`
> **State**: `data/self_evolving/codebase_index_state.json`

---

## HOW INDEXING WORKS

The `CodebaseIndexer` already scans these directories automatically:
```python
scan_dirs = ["skills", "anora_core", "tests", "scripts", "anora_services"]
# Plus top-level .py files (anora.py, server.py, test_queries.py)
```

It skips:
```python
_SKIP_DIRS = {
    "__pycache__", ".git", ".github", ".vscode", "node_modules",
    "OllamaApp", "OllamaData", "assets", "desktop", "data",
    "ollama", "plans", "docs", "languages",
}
_SKIP_FILES = {"__init__.py"}
```

**To build the index:**
```python
from anora_core.self_evolving import CodebaseIndexer
indexer = CodebaseIndexer("V:/jarvis")
chunks = indexer.scan_codebase()
indexer.build_index(chunks)
print(f"Indexed {len(chunks)} chunks")
```

---

## STAGE 1: CORE SELF-KNOWLEDGE (INDEX IMMEDIATELY)

These files give Anora knowledge of her own self-evolving system.
**Priority: CRITICAL — index these first.**

### Self-Evolving Modules (12 files)
```
anora_core/self_evolving/codebase_indexer.py
anora_core/self_evolving/fix_memory.py
anora_core/self_evolving/self_awareness.py
anora_core/self_evolving/test_runner.py
anora_core/self_evolving/ragas_monitor.py
anora_core/self_evolving/diagnosis.py
anora_core/self_evolving/code_generator.py
anora_core/self_evolving/safety_guard.py
anora_core/self_evolving/repair_engine.py
anora_core/self_evolving/skill_generator.py
anora_core/self_evolving/skill_validator.py
anora_core/self_evolving/evolution_coordinator.py
```

### Self-Evolving Tests (12 files)
```
tests/test_codebase_indexer.py
tests/test_fix_memory.py
tests/test_self_awareness.py
tests/test_diagnosis_test_runner.py
tests/test_diagnosis_ragas_monitor.py
tests/test_diagnosis_engine.py
tests/test_code_generator.py
tests/test_safety_guard.py
tests/test_repair_engine.py
tests/test_skill_generator.py
tests/test_skill_validator.py
tests/test_evolution_coordinator.py
```

### Constitution & Docs (index as module_doc chunks)
```
anora_core/self_evolving/ANORA_CONSTITUTION.md
anora_core/self_evolving/HOW-TO-USE-ANORA-SELF-EVOLVING.md
anora_core/self_evolving/BOOTSTRAP_PROMPT.md
anora_core/self_evolving/FAISS_INDEX_FILES.md
```

> **Note**: The indexer currently only parses `.py` files. To index `.md` files,
> extend `scan_codebase()` to read markdown files as `module_doc` chunks,
> or manually add them to the metadata JSON.

---

## STAGE 2: SKILL KNOWLEDGE (INDEX NEXT)

These files give Anora knowledge of all her skills and how they work.
**Priority: HIGH — needed for skill generation and repair.**

### All Skill Files (29 files)
```
skills/approval.py
skills/belgian_life.py
skills/care.py
skills/clipboard.py
skills/conversation.py
skills/documents.py
skills/emergency.py
skills/entertainment.py
skills/family.py
skills/file_search.py
skills/health.py
skills/info.py
skills/ingest.py
skills/location_weather.py
skills/macros.py
skills/memory_skills.py
skills/network_admin.py
skills/notes.py
skills/privacy.py
skills/routines.py
skills/scam_check.py
skills/smart_home.py
skills/system_diag.py
skills/system_network.py
skills/tasks.py
skills/time_date.py
skills/user_admin.py
skills/voice_sound.py
skills/web_navigation.py
```

### Skill Registry
```
anora_core/skill_registry.py
```

---

## STAGE 3: AGENT KNOWLEDGE (INDEX NEXT)

These files give Anora knowledge of her agent routing system.
**Priority: HIGH — needed for understanding request flow.**

### All Agent Files (16 files)
```
anora_core/agents/base.py
anora_core/agents/types.py
anora_core/agents/registry.py
anora_core/agents/coordinator.py
anora_core/agents/collaboration.py
anora_core/agents/context_builder.py
anora_core/agents/observability.py
anora_core/agents/adoption.py
anora_core/agents/care_agent.py
anora_core/agents/conversation_agent.py
anora_core/agents/health_agent.py
anora_core/agents/knowledge_agent.py
anora_core/agents/memory_agent.py
anora_core/agents/network_agent.py
anora_core/agents/privacy_agent.py
anora_core/agents/profile_agent.py
anora_core/agents/safety_agent.py
anora_core/agents/smart_home_agent.py
anora_core/agents/workflow_agent.py
```

---

## STAGE 4: CORE RUNTIME (INDEX NEXT)

These files give Anora knowledge of her runtime architecture.
**Priority: MEDIUM — needed for understanding how she processes requests.**

### Runtime
```
anora.py
server.py
anora_core/runtime/app_facade.py
anora_core/runtime/coordinator_orchestration.py
anora_core/runtime/dispatcher.py
anora_core/runtime/fast_paths.py
anora_core/runtime/routing_patterns.py
anora_core/runtime/request_context.py
anora_core/runtime/startup.py
anora_core/runtime/session.py
anora_core/runtime/daily_brief.py
anora_core/runtime/notifications.py
anora_core/runtime/parallel.py
anora_core/runtime/post_dispatch.py
anora_core/runtime/error_recovery.py
anora_core/runtime/sync.py
```

### Config
```
anora_core/config/schema.py
anora_core/config/persistence.py
anora_core/config/runtime.py
```

### Utils & Resilience
```
anora_core/utils.py
anora_core/resilience.py
anora_core/reporting.py
anora_core/prompts.py
anora_core/skills_module.py
anora_core/anora_extensions.py
```

---

## STAGE 5: DOMAIN MODULES (INDEX LAST)

These files give Anora knowledge of her domain-specific functionality.
**Priority: LOWER — useful for deep self-knowledge but not critical for self-repair.**

### Knowledge
```
anora_core/knowledge/web.py
anora_core/knowledge/query.py
anora_core/knowledge/resolver.py
anora_core/knowledge/cache.py
anora_core/knowledge/confidence.py
anora_core/knowledge/llm.py
anora_core/knowledge/news.py
anora_core/knowledge/document_qa.py
anora_core/knowledge/answer_quality.py
anora_core/knowledge/answer_scoring.py
anora_core/knowledge/belgium_kb.py
anora_core/knowledge/belgium_scoring.py
anora_core/knowledge/kb_service.py
anora_core/knowledge/question_classifier.py
anora_core/knowledge/reasoning.py
anora_core/knowledge/response_templates.py
anora_core/knowledge/service_links.py
anora_core/knowledge/translation.py
```

### Memory
```
anora_core/memory/store.py
anora_core/memory/episodic_store.py
anora_core/memory/procedural_store.py
anora_core/memory/fact_extraction.py
anora_core/memory/learning.py
anora_core/memory/validation.py
anora_core/memory/entity_tags.py
anora_core/memory/ingest.py
anora_core/memory/graph/nodes.py
anora_core/memory/graph/edges.py
anora_core/memory/graph/queries.py
```

### Care
```
anora_core/care/checkin.py
anora_core/care/medication.py
anora_core/care/medication_escalation.py
anora_core/care/fall_detection.py
anora_core/care/family_hub.py
```

### Safety
```
anora_core/safety/emergency.py
anora_core/safety/panic.py
anora_core/safety/scam_analyzer.py
```

### Privacy
```
anora_core/privacy/dashboard.py
anora_core/privacy/encryption.py
anora_core/privacy/vault.py
anora_core/privacy/audit_report.py
```

### Health
```
anora_core/health/vitals.py
anora_core/health/trends.py
anora_core/health/appointments.py
```

### Smart Home
```
anora_core/smart_home/ha_client.py
anora_core/smart_home/mqtt_client.py
anora_core/smart_home/device_registry.py
anora_core/smart_home/routines.py
anora_core/smart_home/discovery.py
```

### Network
```
anora_core/network/device_inventory.py
anora_core/network/device_poller.py
anora_core/network/dns_filter.py
anora_core/network/dns_proxy.py
anora_core/network/blocklists.py
anora_core/network/traffic_monitor.py
```

### Security
```
anora_core/security/audit.py
anora_core/security/auth.py
```

### Voice
```
anora_core/voice/operations.py
anora_core/voice/simplified_mode.py
anora_core/voice/wake_listener.py
```

### Conversation
```
anora_core/conversation/answer_enricher.py
anora_core/conversation/chaining.py
anora_core/conversation/disambiguation.py
anora_core/conversation/history.py
anora_core/conversation/references.py
anora_core/conversation/session_store.py
anora_core/conversation/summaries.py
anora_core/conversation/topics.py
```

### Profile
```
anora_core/profile/adaptation.py
anora_core/profile/models.py
anora_core/profile/query_adaptation.py
anora_core/profile/store.py
```

### Users
```
anora_core/users/access_guard.py
anora_core/users/isolation.py
anora_core/users/setup.py
anora_core/users/user_manager.py
```

### Workflow
```
anora_core/workflow/approval.py
anora_core/workflow/notes.py
anora_core/workflow/task_management.py
```

### Services
```
anora_services/ollama_service.py
anora_services/stt_service.py
anora_services/tts_service.py
anora_services/voice_io_manager.py
```

---

## STAGE 6: TESTS (INDEX FOR COVERAGE AWARENESS)

All test files in `tests/` are automatically indexed by `scan_codebase()`.
There are 150+ test files. The indexer extracts:
- Test function names and their content
- Import statements (to map test → module coverage)
- Module docstrings

---

## STAGE 7: SCRIPTS (INDEX FOR TOOLING AWARENESS)

```
scripts/eval_ragas.py
scripts/eval_mrr.py
scripts/eval_multilingual_retrieval.py
scripts/run_eval_batch.py
scripts/pre_stage_check.py
scripts/audit_skill_aliases.py
scripts/test_skill_coverage.py
scripts/intent_stress_test.py
scripts/build_memory_index.py
scripts/index_kb_to_faiss.py
scripts/faiss_memory_manager.py
scripts/knowledge_db.py
scripts/rebuild_knowledge_index.py
scripts/capture_hardware.py
scripts/update_blocklists.py
scripts/update_oui_database.py
scripts/update_threat_ips.py
scripts/fix_ground_truth_e1_1.py
scripts/migrate_belgium_kb_to_sqlite.py
```

---

## TOTAL FILE COUNT

| Stage | Files | Priority |
|-------|-------|----------|
| 1. Self-Evolving | 24 + 4 md | CRITICAL |
| 2. Skills | 30 | HIGH |
| 3. Agents | 19 | HIGH |
| 4. Core Runtime | 22 | MEDIUM |
| 5. Domain Modules | ~70 | LOWER |
| 6. Tests | 150+ | AUTO |
| 7. Scripts | 19 | LOW |
| **Total** | **~340 files** | |

---

## HOW TO BUILD THE FULL INDEX

```python
from anora_core.self_evolving import CodebaseIndexer

# Build full index (all stages at once)
indexer = CodebaseIndexer("V:/jarvis", "data/self_evolving")
chunks = indexer.scan_codebase()
success = indexer.build_index(chunks)

print(f"Indexed: {len(chunks)} chunks")
print(f"Success: {success}")

# Verify
print(f"Fresh: {indexer.is_fresh()}")

# Search test
results = indexer.search("how does the skill registry resolve aliases?")
for r in results:
    print(f"  [{r.chunk.chunk_type}] {r.chunk.name} in {r.chunk.file_path} (score: {r.score:.3f})")
```

### Rebuild When Stale
```python
# Auto-rebuild only if codebase changed
indexer.rebuild_if_stale()

# Force rebuild
from anora_core.self_evolving import SelfAwareness
sa = SelfAwareness("V:/jarvis")
sa.force_rebuild()
```

---

*End of FAISS_INDEX_FILES.md — complete file list for Anora's self-knowledge.*
