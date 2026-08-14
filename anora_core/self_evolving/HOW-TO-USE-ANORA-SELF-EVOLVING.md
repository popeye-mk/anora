# HOW TO USE ANORA SELF-EVOLVING

> **For Stoja** — Plain language guide
> **Updated**: 2026-04-26

---

## WHAT CAN ANORA DO BY HERSELF RIGHT NOW?

| Task | Can she do it? | How? |
|------|---------------|------|
| Know her own code | ✅ YES | FAISS index of her codebase |
| Find problems (failing tests, bad scores) | ✅ YES | DiagnosisEngine |
| Fix simple bugs (imports, typos, config) | ✅ YES | RepairEngine + llama3.2:3b |
| Fix medium bugs (test failures) | ✅ YES | RepairEngine + qwen2.5-coder:7b |
| Fix hard bugs (new logic) | ✅ YES | RepairEngine + Claude API |
| Build new skills from description | ✅ YES | EvolutionCoordinator |
| Roll back if she breaks something | ✅ YES | SafetyGuard auto-rollback |
| Build a whole new Stage (F, G, H...) | ✅ YES | EvolutionCoordinator + StageReader |
| Run herself on a schedule (nightly) | ✅ YES | EvolutionScheduler (03:00 nightly) |
| Voice commands for self-evolving | ✅ YES | skills/self_evolving.py |
| Never hallucinate | ✅ YES | ConfidenceGuard |
| Get smarter over time | ✅ YES | QualityTracker + nightly loop |
| Tell you what she did overnight | ✅ YES | Morning voice report via Piper |
| Contact Claude when stuck | ✅ YES | _ask_claude() → Roo escalation |

**Bottom line**: Anora can diagnose, repair, build skills, and implement new
stages — all by voice or automatically overnight. She contacts Claude via Roo
when she's stuck. Every morning she tells you what she did while you slept.

---

## WHAT ANORA DOES OVERNIGHT

| Time  | Action                                    |
|-------|-------------------------------------------|
| 03:00 | DiagnosisEngine.run_full_check()          |
| 03:01 | RepairEngine fixes issues (max 3 per try) |
| 03:xx | Claude API called if stuck                |
| 03:xx | QualityTracker issues repaired            |
| 03:xx | SkillGenerator builds missing skills      |
| 03:xx | EvolutionReport saved to disk             |
| 07:00 | Morning brief includes overnight report   |

---

## THE 5 THINGS YOU'LL ACTUALLY DO

### 1. CHECK IF ANORA IS HEALTHY

Open a terminal in VS Code (Ctrl+`) and paste:

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import SelfAwareness
sa = SelfAwareness('V:/jarvis')
sa.ensure_index()
r = sa.get_health_report()
print(f'Index fresh: {r[\"index_fresh\"]}')
print(f'Skills: {r[\"skill_count\"]}')
print(f'Agents: {r[\"agent_count\"]}')
print(f'Fixes done: {r[\"fix_stats\"][\"total_fixes\"]}')
"
```

**Or by voice**: "Anora, check your health"

### 2. FIND PROBLEMS

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import DiagnosisEngine
engine = DiagnosisEngine('V:/jarvis', run_tests=False)
report = engine.run_quick_check()
print(report.summary_text())
"
```

**Or by voice**: "Anora, diagnose yourself"

This checks RAGAS scores and index freshness WITHOUT running all 5000+ tests.
If you want the full check (takes ~1 minute):

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import DiagnosisEngine
engine = DiagnosisEngine('V:/jarvis', run_tests=True)
report = engine.run_full_check()
print(report.summary_text())
"
```

### 3. LET ANORA FIX PROBLEMS

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import DiagnosisEngine, RepairEngine
diag = DiagnosisEngine('V:/jarvis', run_tests=False)
report = diag.run_quick_check()
if not report.healthy:
    repair = RepairEngine('V:/jarvis', run_tests=False)
    batch = repair.repair_all(report.issues, max_repairs=5)
    print(batch.summary_text())
else:
    print('All healthy! Nothing to fix.')
"
```

**Or by voice**: "Anora, fix yourself" or "Anora, repair yourself"

**What happens**:
- Anora reads the problem
- Picks the right AI model (small for easy, big for hard)
- Generates a fix
- Checks the fix is safe (syntax OK, not too big, no dangerous code)
- Creates a backup of the original file
- Applies the fix
- Runs tests to verify
- If tests break → automatically rolls back to the backup
- Records what she did in her fix history

### 4. ASK ANORA TO BUILD A NEW SKILL

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import EvolutionCoordinator
coord = EvolutionCoordinator('V:/jarvis')
result = coord.create_skill(
    'Track daily water intake. Commands: add glasses, show today, reset counter.',
    dry_run=True
)
if result.success:
    print('Preview looks good!')
    print(f'Skill: {result.skill_name}')
    print(f'Would create: skills/{result.skill_name}.py')
    print(f'Would create: tests/test_{result.skill_name}.py')
else:
    print(f'Failed: {result.error}')
"
```

**Or by voice**: "Anora, build me a skill that tracks water intake"

**dry_run=True** means she generates the code but doesn't save it.
Change to `dry_run=False` to actually create the files.

### 5. RUN THE EVOLUTION CYCLE NOW

```
cd V:\jarvis
python -c "
from anora_core.self_evolving import EvolutionScheduler
scheduler = EvolutionScheduler(config_path='data/anora_config.json')
report = scheduler.run_now()
print(report.summary_text())
"
```

**Or by voice**: "Anora, run evolution cycle" or "Anora, evolve now"

### 6. CHECK WHAT ANORA DID LAST NIGHT

**By voice**: "Anora, what did you do last night?" or "Anora, evolution report"

---

## VOICE COMMANDS FOR SELF-EVOLUTION

| EN | NL | FR |
|----|----|----|
| "check your health" | "controleer je gezondheid" | "vérifie ta santé" |
| "diagnose yourself" | "diagnose jezelf" | "diagnostique-toi" |
| "fix yourself" | "repareer jezelf" | "répare-toi" |
| "build me a skill" | "bouw me een vaardigheid" | "construis-moi une compétence" |
| "check your RAGAS scores" | "controleer je RAGAS scores" | "vérifie tes scores RAGAS" |
| "what skills do you have" | "welke vaardigheden heb je" | "quelles compétences as-tu" |
| "show your fix history" | "toon je reparatiegeschiedenis" | "montre ton historique" |
| "rebuild your index" | "herbouw je index" | "reconstruis ton index" |
| "run evolution cycle" | "voer evolutiecyclus uit" | "lancer cycle évolution" |
| "what did you do last night" | "wat heb je vannacht gedaan" | "qu'as-tu fait cette nuit" |
| "implement stage F.1" | "implementeer stap F.1" | "implémenter étape F.1" |
| "fix this problem" | "herstel dit probleem" | "répare ce problème" |

---

## HOW TO BUILD THE NEXT STAGE (F, G, H...)

Anora can now read the brainstorm plan and attempt to implement steps herself.
For complex steps, she'll escalate to Claude via Roo.

### By voice:
Say: "Anora, implement stage F.1"

### By terminal:
```
cd V:\jarvis
python -c "
from anora_core.self_evolving import StageReader
reader = StageReader('docs/BRAINSTORM-STAGED-PLAN-v2.txt')
pending = reader.list_pending_steps('F')
for s in pending:
    print(f'{s.step_id}: {s.title}')
"
```

### Via Roo (for complex steps):

1. **Open VS Code** with the Roo extension
2. **Tell Roo**:
   ```
   Read docs/BRAINSTORM-STAGED-PLAN-v2.txt and implement Stage F step by step.
   Follow the STEP RULES. ONE STEP = ONE SESSION. Run tests after each step.
   Read anora_core/self_evolving/ANORA_CONSTITUTION.md for my patterns.
   ```
3. **Roo reads the plan**, implements one step at a time
4. **You approve** each change
5. **Tests run** after each step
6. **Anora learns** from the new code when her index refreshes

### The relationship:
```
BRAINSTORM PLAN (docs/BRAINSTORM-STAGED-PLAN-v2.txt)
  = The WHAT (what to build, in what order)
  = Written for Roo/Claude to follow

ANORA CONSTITUTION (anora_core/self_evolving/ANORA_CONSTITUTION.md)
  = The HOW (patterns, rules, formats)
  = Written for both Anora and Roo to follow

THIS DOCUMENT (HOW-TO-USE-ANORA-SELF-EVOLVING.md)
  = The COMMANDS (what you type to make things happen)
  = Written for you (Stoja)
```

---

## ZERO HALLUCINATION — CONFIDENCE GUARD

Anora now has a ConfidenceGuard that checks every LLM-generated response:

- If the answer is **grounded** in retrieved context → passes through normally
- If the answer is **NOT grounded** → Anora says "I don't have reliable information about that" instead of making something up
- Skill responses with `definitive_answer=True` **bypass** the guard (they're factual)

This means Anora will never confidently state something she can't back up.

---

## QUALITY TRACKING — SELF-IMPROVEMENT

Anora tracks her own quality scores over time:

- **Faithfulness**: Is the answer grounded in context?
- **Relevancy**: Does the answer actually answer the question?
- **Routing accuracy**: Did the right agent handle it?

Every night, the QualityTracker generates issues for weak areas, and the
RepairEngine automatically tries to fix them. Anora gets measurably smarter
over time without you doing anything.

---

## WHEN ANORA CALLS CLAUDE (COSTS MONEY)

Anora tries local models first (free). She only calls Claude when:
1. The problem is too complex for local models
2. Both `llama3.2:3b` AND `qwen2.5-coder:7b` failed

**How to check if she used Claude**:
```
cd V:\jarvis
python -c "
from anora_core.self_evolving import FixMemory
fm = FixMemory('data/self_evolving/fix_history.json')
for fix in fm.get_recent(10):
    model = fix.model_used or 'none'
    status = 'OK' if fix.succeeded else 'FAIL'
    print(f'[{status}] {model}: {fix.description[:60]}')
"
```

**How to prevent Claude calls**: Don't set the `ANTHROPIC_API_KEY` environment
variable. Without it, Anora will only use local models.

---

## WHEN ANORA NEEDS YOUR HELP

She'll tell you in the repair report:

```python
report.needs_human = True
report.skip_reason = "File server.py requires human approval"
```

**What to do**:
1. Read the issue summary
2. Open the file in VS Code
3. Fix it yourself OR ask Roo to fix it
4. Run tests: `python -m pytest tests/ --tb=short -q`

---

## APPROVE OR REJECT WHAT SHE BUILDS

### Preview first (always recommended):
```
cd V:\jarvis
python -c "
from anora_core.self_evolving import EvolutionCoordinator
coord = EvolutionCoordinator('V:/jarvis')
result = coord.create_skill('your description here', dry_run=True)
if result.generation:
    print('=== SKILL CODE ===')
    print(result.generation.skill_code[:500])
    print('=== VALIDATION ===')
    if result.validation:
        print(result.validation.summary)
"
```

### Approve (create the files):
Change `dry_run=True` to `dry_run=False` and run again.

### Reject / Undo:
```
cd V:\jarvis
python -c "
from anora_core.self_evolving import EvolutionCoordinator
coord = EvolutionCoordinator('V:/jarvis')
coord.rollback_skill('skill_name_here')
print('Rolled back!')
"
```

---

## QUICK REFERENCE CARD

| What you want | Command |
|---------------|---------|
| Check health | `python -c "from anora_core.self_evolving import SelfAwareness; sa=SelfAwareness('V:/jarvis'); sa.ensure_index(); print(sa.get_health_report())"` |
| Find problems | `python -c "from anora_core.self_evolving import DiagnosisEngine; print(DiagnosisEngine('V:/jarvis',run_tests=False).run_quick_check().summary_text())"` |
| Fix problems | See section 3 above (multi-line command) |
| Build a skill | See section 4 above (multi-line command) |
| Run evolution | `python -c "from anora_core.self_evolving import EvolutionScheduler; print(EvolutionScheduler().run_now().summary_text())"` |
| Check RAGAS | See section 5 in old version |
| Run all tests | `python -m pytest tests/ --tb=short -q` |
| Pre-stage gate | `python scripts/pre_stage_check.py` |
| Build next stage | Ask Roo in VS Code (see section above) |

---

*End of HOW-TO-USE-ANORA-SELF-EVOLVING.md — plain language guide for Stoja.*
