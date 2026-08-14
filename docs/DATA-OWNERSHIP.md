# Anora Data Ownership

Purpose: define owner modules, read paths, update triggers, recovery sources, and enforced write boundaries for files under data/.

Last validated: 2026-03-22
Validation method: repository code scan plus runtime ownership enforcement review.

## Ownership Rules

1. Each data file has one owner module for runtime writes.
2. Other modules may read owner-managed files, but must not write them directly.
3. Owned JSON files under data/ are enforced centrally by anora_core/utils.py via save_json().
4. scripts/ writers are maintenance-only and must be explicitly listed.
5. Unknown or legacy artifacts remain unassigned until a canonical owner is chosen.

## Startup Validation

Startup now validates these critical files before memory initialization:

- data/memory.json
- data/memory_index.faiss
- data/memory_index_metadata.json
- data/memory_index_state.json

Behavior:

- memory.json: if missing, initialize to {}. If corrupt or non-object JSON, move it to memory.json.corrupt and recreate {}.
- memory_index.faiss, memory_index_metadata.json, memory_index_state.json: validate as a set against current memory.json fingerprint, model, and entry count. If validation fails, rebuild from memory.json.

## Ownership Matrix

### Runtime State

- File: data/anora_config.json
  - Owner module: anora.py
  - Readers: anora.py, server.py config callback path
  - Update trigger: GUI or runtime config updates for non-protected keys
  - Corruption recovery source: in-code CFG defaults or backup copy

- File: data/tasks.json
  - Owner module: anora_core/task_management.py
  - Readers: anora_core/task_management.py, command handlers via anora_core/skills_module.py
  - Update trigger: task add/done/delete/clear operations
  - Corruption recovery source: recreate as {"tasks": []} or restore from backup

- File: data/reminders.json
  - Owner module: anora_core/task_management.py
  - Readers: anora_core/task_management.py, reminder poll loop
  - Update trigger: reminder add/delete/fire state updates
  - Corruption recovery source: recreate as {"reminders": []} or restore from backup

- File: data/notes.json
  - Owner module: anora_core/notes.py
  - Readers: anora_core/notes.py, command handlers via anora_core/skills_module.py
  - Update trigger: note add/delete
  - Corruption recovery source: recreate as {"notes": []} or restore from backup

- File: data/pending.json
  - Owner module: anora_core/learning.py
  - Readers: anora_core/learning.py, anora_core/memory.py export path, diagnostics commands
  - Update trigger: auto-learning extraction, cleanup, approve/reject, explicit clear
  - Corruption recovery source: recreate as {"items": []} or restore from backup

- File: data/approvals.json
  - Owner module: anora_core/approval.py
  - Readers: anora_core/approval.py
  - Update trigger: remembered approval when user selects always
  - Corruption recovery source: recreate as {"remembered": {}} or restore from backup

### Memory and Semantic Index

- File: data/memory.json
  - Owner module: anora_core/memory.py
  - Maintenance writers: scripts/faiss_memory_manager.py
  - Readers: anora.py, anora_core/memory.py, anora_core/learning.py, anora_services/ollama_service.py
  - Update trigger: approved learning facts routed through owner API, explicit memory updates/forget actions, language preference persistence, stopwatch state, startup repair when missing/corrupt
  - Corruption recovery source: recreate as {}, preserve corrupt copy as .corrupt, or restore from backup

- File: data/memory_index.faiss
  - Owner module: anora_services/memory_semantic.py
  - Maintenance writers: scripts/faiss_memory_manager.py, scripts/build_memory_index.py
  - Readers: anora_services/memory_semantic.py
  - Update trigger: semantic index refresh, rebuild, vacuum, incremental update, startup validation repair
  - Corruption recovery source: rebuild from data/memory.json

- File: data/memory_index_metadata.json
  - Owner module: anora_services/memory_semantic.py
  - Maintenance writers: scripts/faiss_memory_manager.py, scripts/build_memory_index.py
  - Readers: anora_services/memory_semantic.py
  - Update trigger: save/rebuild/incremental semantic index operations, startup validation repair
  - Corruption recovery source: restore data/memory_index_metadata.json.backup or rebuild from data/memory.json

- File: data/memory_index_state.json
  - Owner module: anora_services/memory_semantic.py
  - Readers: anora_services/memory_semantic.py
  - Update trigger: index save/rebuild/incremental update writes fingerprint/model/entry count, startup validation repair
  - Corruption recovery source: regenerate during next successful index build

- File: data/memory_index.faiss.backup
  - Owner module: scripts/faiss_memory_manager.py
  - Readers: scripts/faiss_memory_manager.py
  - Update trigger: rebuild/vacuum pre-backup
  - Corruption recovery source: regenerate on next managed rebuild/vacuum

- File: data/memory_index_metadata.json.backup
  - Owner module: scripts/faiss_memory_manager.py
  - Readers: scripts/faiss_memory_manager.py
  - Update trigger: rebuild/vacuum pre-backup
  - Corruption recovery source: regenerate on next managed rebuild/vacuum

- Directory: data/session_memories/
  - Owner module: anora.py via SessionMemoryStore
  - Readers: anora.py session restore path
  - Update trigger: conversation turn persistence
  - Corruption recovery source: recreate empty directory; session files are ephemeral

### Knowledge and Cache

- File: data/knowledge_cache.json
  - Owner module: anora.py
  - Readers: anora.py, anora_services/ollama_service.py
  - Update trigger: knowledge fallback cache insert and expiration pruning
  - Corruption recovery source: recreate as {"items": {}}

- File: data/knowledge_base.db
  - Owner module: scripts/knowledge_db.py
  - Readers: anora.py knowledge DB query path
  - Update trigger: topic seed/init/update via script
  - Corruption recovery source: rerun scripts/knowledge_db.py init and seed

### Security and Transport

- File: data/anora_audit.log
  - Owner module: anora_core/security.py
  - Readers: operational troubleshooting and audit review workflows
  - Update trigger: any audited security or operations event
  - Corruption recovery source: rotate/recreate log; restore history only from backup

- File: data/security_test_state.json
  - Owner module: anora_core/skills_module.py
  - Readers: anora_core/skills_module.py
  - Update trigger: security test alert cooldown updates
  - Corruption recovery source: recreate as {"last_sent_at": 0}

- File: data/cert.pem
  - Owner module: scripts/gen_cert.py
  - Readers: server.py, scripts/PreStart-Anora.ps1, scripts/check_cert.py
  - Update trigger: certificate generation or rotation
  - Corruption recovery source: regenerate cert/key pair using scripts/gen_cert.py

- File: data/key.pem
  - Owner module: scripts/gen_cert.py
  - Readers: server.py, scripts/PreStart-Anora.ps1, scripts/check_cert.py
  - Update trigger: certificate generation or rotation
  - Corruption recovery source: regenerate cert/key pair using scripts/gen_cert.py

### UI Runtime Artifact

- File: data/console.html
  - Owner module: source control / manual asset update process
  - Readers: anora.py remote HTML loader
  - Update trigger: UI asset updates
  - Corruption recovery source: restore from source-controlled version

## Unassigned or Legacy

- data/secrets.json
  - Current condition: present, no active writer found in this scan
  - Action: assign a single owner or remove if obsolete

- data/jarvis_audit.log
  - Current condition: present, no active writer found in this scan
  - Action: deprecate or map to the active audit pipeline

- data/belgian_knowledge.json
  - Current condition: present; runtime prefers anora_core/belgium_kb.py and knowledge DB paths
  - Action: declare canonical owner or archive as legacy

- data/faiss_rollout_checkpoint.json
  - Current condition: present; no active writer found in this scan
  - Action: assign owner or remove after rollout completion

- data/memory_embeddings.pkl
  - Current condition: generated by scripts/build_memory_index.py legacy flow
  - Action: retain only if legacy tooling still matters

- data/memory_index.json
  - Current condition: generated by scripts/build_memory_index.py legacy flow
  - Action: retain only if legacy tooling still matters

- data/learned_memory.txt
  - Current condition: export artifact generated by anora_core/memory.py
  - Action: treat as regenerable export, not an owner-enforced store

- data/_last_token.txt
  - Current condition: present, no active writer found in this scan
  - Action: assign owner or remove as stale artifact

## Enforcement Status

- Implemented: central save_json() ownership gate for owned JSON files under data/
- Implemented: skills-layer memory and pending mutations rerouted through owner APIs
- Implemented: startup validation and repair for memory.json plus the persisted FAISS trio
- Outstanding: assign or remove legacy/untracked artifacts listed above
