# ANORA — Protection & Intellectual Property Notice

## ⚠️ PROPRIETARY SOFTWARE — ALL RIGHTS RESERVED

**Anora** is proprietary software. Unauthorized copying, distribution, modification,
reverse engineering, decompilation, or any form of reproduction of this software,
its source code, skills, knowledge base, memory indexes, configuration files,
or any associated data is **strictly prohibited**.

---

## 1. Intellectual Property Protection

This project and all its components are protected intellectual property:

- **Source Code**: All `.py`, `.js`, `.ps1`, `.sh` files and scripts
- **Skills System**: All files under `skills/` — custom skill logic, routing, and behavior
- **Knowledge Base**: All data under `data/knowledge/`, `data/memory/`, and FAISS indexes
- **Configuration**: All config files including `anora_config.json`, `secrets.json`
- **Prompt Engineering**: All system prompts, grounding rules, confidence gates, and uncertainty ladders
- **Architecture**: The multi-agent coordinator/dispatcher design, collaboration policies, and workflow patterns
- **Evaluation Data**: Ground truth datasets, RAGAS benchmarks, and evaluation pipelines
- **Training Data**: Seed memories, knowledge embeddings, and domain-specific content

## 2. Anti-Theft & Anti-Replication Measures

### 2.1 What Is Protected
| Component | Protection Level | Notes |
|-----------|-----------------|-------|
| Core engine (`anora.py`, `anora_core/`) | **CRITICAL** | Main orchestration logic |
| Skills (`skills/`) | **CRITICAL** | Unique skill implementations |
| Services (`anora_services/`) | **CRITICAL** | Semantic memory, intent classification, scoring |
| FAISS indexes (`data/memory/`) | **HIGH** | Trained embeddings and knowledge vectors |
| Knowledge DB (`data/knowledge/`) | **HIGH** | Curated Belgium-specific knowledge |
| Evaluation pipeline (`scripts/eval_*.py`) | **HIGH** | Quality assurance methodology |
| Secrets & credentials (`data/secrets.json`, `data/vault/`) | **CRITICAL** | Never share or expose |
| User data (`data/users/`, `data/memory/memory.json`) | **CRITICAL** | Personal user information |

### 2.2 Prohibited Actions
1. **No Copying**: Do not copy, clone, or duplicate this software or any part of it without explicit written permission from the owner.
2. **No Distribution**: Do not share, upload, publish, or distribute any files from this project.
3. **No Reverse Engineering**: Do not decompile, disassemble, or reverse engineer any compiled or obfuscated components.
4. **No Derivative Works**: Do not create derivative works, forks, or modified versions without authorization.
5. **No Skill Extraction**: Do not extract, replicate, or re-implement individual skills or the skill routing system.
6. **No Knowledge Theft**: Do not extract, export, or replicate the knowledge base, FAISS indexes, or seed memories.
7. **No Prompt Theft**: Do not copy or replicate system prompts, grounding rules, or prompt engineering patterns.
8. **No API Abuse**: Do not expose internal APIs or services to unauthorized third parties.

### 2.3 Technical Safeguards
- **Memory encryption**: Sensitive user data is stored with encryption at rest
- **Secrets isolation**: Credentials stored in `data/vault/` with restricted access
- **Audit logging**: All memory operations are logged for tamper detection
- **Integrity checks**: FAISS index state includes fingerprints to detect unauthorized modifications
- **Local-first architecture**: All processing runs locally — no data leaves the device unless explicitly authorized

## 3. Data Privacy Protection

Anora processes personal data locally and adheres to:
- **GDPR compliance**: User data stays on-device, no cloud transmission without consent
- **Data minimization**: Only necessary data is collected and stored
- **Right to erasure**: Users can delete all their data at any time via `memory forget` commands
- **Transparency**: Users can inspect all stored data via `memory recall` commands

## 4. Security Boundaries

### Files That Must NEVER Be Shared
```
data/secrets.json          — API keys, tokens, credentials
data/vault/                — Encrypted secrets store
data/users/                — User profiles and personal data
data/memory/memory.json    — Personal memory facts
data/memory/*.faiss        — Trained embedding indexes
.env                       — Environment variables (if present)
```

### Files That Must Be Handled With Care
```
anora_config.json          — System configuration
skills/                    — Proprietary skill implementations
anora_services/            — Core service logic
anora_core/                — Architecture and workflow logic
```

## 5. Incident Response

If you suspect unauthorized access, copying, or theft of Anora components:

1. **Immediately** change all credentials in `data/secrets.json`
2. **Rotate** any API keys that may have been exposed
3. **Review** audit logs in `data/logs/` for suspicious activity
4. **Rebuild** FAISS indexes if tampering is suspected (`python scripts/faiss_memory_manager.py --rebuild`)
5. **Document** the incident with timestamps and evidence

## 6. License

This software is **NOT open source**. No license is granted for use, modification,
or distribution unless explicitly provided in writing by the owner. All rights reserved.

---

**© 2026 Anora Project — All Rights Reserved**

*This notice must remain intact in all copies or substantial portions of the software.*
*Removal of this notice is itself a violation of the protection terms.*
