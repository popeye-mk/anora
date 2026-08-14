"""Self-evolving skills — voice/text commands for Anora's self-awareness,
diagnosis, repair, skill creation, and autonomous evolution.

Skills
------
- **self_health** — "check your health" / "how are you doing internally"
- **self_diagnose** — "diagnose yourself" / "find your problems"
- **self_repair** — "fix your tests" / "repair yourself"
- **self_build** — "build me a skill that ..." / "create a new skill"
- **self_scores** — "check your RAGAS scores" / "how are your scores"
- **self_skills** — "what skills do you have" / "list your skills"
- **self_agents** — "what agents do you have" / "list your agents"
- **self_fixes** — "show your fix history" / "what have you fixed"
- **self_index** — "rebuild your index" / "refresh your knowledge"

Stage K — Autonomous Evolution:
- **run_evolution** — "run evolution cycle" / "evolve now" / "fix yourself now"
- **evolution_status** — "what did you do last night" / "evolution report"
- **implement_stage** — "implement stage F.1" / "start stage K5.1"
- **fix_myself** — "fix this problem" / "there is a bug in ..."
"""

from __future__ import annotations

import logging
import os
import traceback
from typing import Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports to avoid circular dependencies and heavy startup cost
# ---------------------------------------------------------------------------

_sa = None  # SelfAwareness instance (cached)
# Project root = parent of the skills/ folder this file lives in
# (was hardcoded "V:/jarvis" from the Windows era — broke every
#  self-awareness skill on Linux with FileNotFoundError).
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_sa():
    """Return cached SelfAwareness instance."""
    global _sa
    if _sa is None:
        try:
            from anora_core.self_evolving import SelfAwareness
            _sa = SelfAwareness(_PROJECT_ROOT)
        except Exception as exc:
            logger.error("Failed to create SelfAwareness: %s", exc)
            return None
    return _sa


# ---------------------------------------------------------------------------
# Skill: self_health — "check your health"
# ---------------------------------------------------------------------------

def skill_self_health(args: str, speaker) -> "CommandResult":
    """Report Anora's internal health status."""
    rt = _rt()
    try:
        sa = _get_sa()
        if sa is None:
            return rt.CommandResult(False, "Self-awareness module not available.")

        sa.ensure_index()
        report = sa.get_health_report()

        lines = [
            "Here's my internal health report:",
            f"  Index fresh: {'yes' if report['index_fresh'] else 'no — needs rebuild'}",
            f"  Indexed code chunks: {report['index_chunk_count']}",
            f"  Skills registered: {report['skill_count']}",
            f"  Agents registered: {report['agent_count']}",
        ]

        fix_stats = report.get("fix_stats", {})
        total = fix_stats.get("total_fixes", 0)
        if total > 0:
            rate = fix_stats.get("success_rate", 0)
            lines.append(f"  Total fixes made: {total} (success rate: {rate:.0%})")
        else:
            lines.append("  No fixes recorded yet.")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_health failed: %s", exc)
        return rt.CommandResult(False, f"Health check failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_diagnose — "diagnose yourself"
# ---------------------------------------------------------------------------

def skill_self_diagnose(args: str, speaker) -> "CommandResult":
    """Run a quick diagnosis to find problems."""
    rt = _rt()
    try:
        from anora_core.self_evolving import DiagnosisEngine

        engine = DiagnosisEngine(_PROJECT_ROOT, run_tests=False)
        report = engine.run_quick_check()

        if report.healthy:
            return rt.CommandResult(True,
                "I ran a quick diagnosis. Everything looks healthy! "
                "No critical issues found.")

        lines = [
            f"Diagnosis found {len(report.issues)} issue(s):",
        ]
        for issue in report.issues[:5]:
            icon = "CRITICAL" if issue.severity == "critical" else \
                   "WARNING" if issue.severity == "warning" else "INFO"
            lines.append(f"  [{icon}] {issue.summary}")
            if issue.suggested_action:
                lines.append(f"    → {issue.suggested_action}")

        if len(report.issues) > 5:
            lines.append(f"  ... and {len(report.issues) - 5} more.")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_diagnose failed: %s", exc)
        return rt.CommandResult(False, f"Diagnosis failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_repair — "fix your tests" / "repair yourself"
# ---------------------------------------------------------------------------

def skill_self_repair(args: str, speaker) -> "CommandResult":
    """Attempt to auto-repair diagnosed issues."""
    rt = _rt()
    try:
        from anora_core.self_evolving import DiagnosisEngine, RepairEngine

        # First diagnose
        diag = DiagnosisEngine(_PROJECT_ROOT, run_tests=False)
        report = diag.run_quick_check()

        if report.healthy:
            return rt.CommandResult(True,
                "I checked myself and found no issues to repair. All healthy!")

        # Then repair
        repair = RepairEngine(_PROJECT_ROOT, run_tests=False)
        batch = repair.repair_all(report.issues, max_repairs=5)

        lines = [
            f"Repair results:",
            f"  Issues found: {batch.total_issues}",
            f"  Repaired: {batch.repaired}",
            f"  Failed: {batch.failed}",
            f"  Skipped: {batch.skipped}",
        ]
        if batch.needs_human > 0:
            lines.append(f"  Needs your help: {batch.needs_human}")
        lines.append(f"  Success rate: {batch.success_rate:.0%}")
        lines.append(f"  Duration: {batch.total_duration_seconds:.1f}s")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_repair failed: %s", exc)
        return rt.CommandResult(False, f"Repair failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_build — "build me a skill that ..."
# ---------------------------------------------------------------------------

def skill_self_build(args: str, speaker) -> "CommandResult":
    """Create a new skill from a description."""
    rt = _rt()

    if not args or not args.strip():
        return rt.CommandResult(False,
            "Tell me what skill to build. For example: "
            "'build me a skill that tracks water intake'")

    try:
        from anora_core.self_evolving import EvolutionCoordinator

        coord = EvolutionCoordinator(_PROJECT_ROOT)
        # Always preview first (dry_run=True) for safety
        result = coord.create_skill(args.strip(), dry_run=True)

        if result.success:
            lines = [
                f"I can build a skill called '{result.skill_name}'.",
                f"It would create:",
                f"  skills/{result.skill_name}.py",
                f"  tests/test_{result.skill_name}.py",
            ]
            if result.similar_skills:
                lines.append(f"  Note: similar skills exist: {', '.join(result.similar_skills)}")
            lines.append("")
            lines.append("This is a preview. To actually create it, "
                         "run the command again with 'confirm' at the end.")
            return rt.CommandResult(True, "\n".join(lines))
        else:
            return rt.CommandResult(False,
                f"Could not generate skill: {result.error}")

    except Exception as exc:
        logger.error("self_build failed: %s", exc)
        return rt.CommandResult(False, f"Skill creation failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_build_confirm — "confirm build skill"
# ---------------------------------------------------------------------------

def skill_self_build_confirm(args: str, speaker) -> "CommandResult":
    """Actually create and activate a new skill (after preview)."""
    rt = _rt()

    if not args or not args.strip():
        return rt.CommandResult(False,
            "Tell me what skill to build. For example: "
            "'confirm build a skill that tracks water intake'")

    try:
        from anora_core.self_evolving import EvolutionCoordinator

        coord = EvolutionCoordinator(_PROJECT_ROOT)
        result = coord.create_skill(args.strip(), dry_run=False)

        if result.success:
            return rt.CommandResult(True,
                f"Skill '{result.skill_name}' created and activated!\n"
                f"  File: skills/{result.skill_name}.py\n"
                f"  Tests: tests/test_{result.skill_name}.py\n"
                f"You can use it right away after restarting me.")
        else:
            return rt.CommandResult(False,
                f"Skill creation failed at stage '{result.stage}': {result.error}")

    except Exception as exc:
        logger.error("self_build_confirm failed: %s", exc)
        return rt.CommandResult(False, f"Skill creation failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_scores — "check your RAGAS scores"
# ---------------------------------------------------------------------------

def skill_self_scores(args: str, speaker) -> "CommandResult":
    """Show current RAGAS evaluation scores."""
    rt = _rt()
    try:
        from anora_core.self_evolving import RAGASMonitor

        monitor = RAGASMonitor(_PROJECT_ROOT)
        summary = monitor.get_current_summary()

        if summary is None:
            return rt.CommandResult(True,
                "No evaluation data available yet. "
                "Run the eval batch first: python scripts/run_eval_batch.py")

        passed = "PASSED" if summary.passed else "NOT YET"
        lines = [
            "My RAGAS evaluation scores:",
            f"  Faithfulness: {summary.mean_faithfulness:.3f} (need >= 0.50)",
            f"  Relevancy:    {summary.mean_relevancy:.3f} (need >= 0.60)",
            f"  Combined:     {summary.ragas_combined:.3f} (need >= 0.60)",
            f"  Hit rate:     {summary.retrieval_hit_rate_pct:.1f}%",
            f"  Latency:      {summary.mean_latency_ms:.0f}ms",
            f"  Status:       {passed}",
        ]

        # Check for weak spots
        weak = monitor.find_weak_spots()
        if weak:
            lines.append(f"  Weak spots:   {len(weak)} found")
            for w in weak[:3]:
                lines.append(f"    - {w.category}={w.name}: {w.metric}={w.value:.3f}")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_scores failed: %s", exc)
        return rt.CommandResult(False, f"Score check failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_skills — "what skills do you have"
# ---------------------------------------------------------------------------

def skill_self_skills(args: str, speaker) -> "CommandResult":
    """List all registered skills from the codebase index."""
    rt = _rt()
    try:
        sa = _get_sa()
        if sa is None:
            return rt.CommandResult(False, "Self-awareness module not available.")

        sa.ensure_index()
        skills = sa.what_skills_exist()

        if not skills:
            return rt.CommandResult(True, "No skills found in my index. Try rebuilding: 'rebuild your index'")

        lines = [f"I have {len(skills)} skills:"]
        for name, info in sorted(skills.items()):
            alias_count = len(info.aliases)
            langs = ", ".join(info.languages)
            lines.append(f"  - {name} ({alias_count} aliases, {langs})")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_skills failed: %s", exc)
        return rt.CommandResult(False, f"Skill listing failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_agents — "what agents do you have"
# ---------------------------------------------------------------------------

def skill_self_agents(args: str, speaker) -> "CommandResult":
    """List all registered agents from the codebase index."""
    rt = _rt()
    try:
        sa = _get_sa()
        if sa is None:
            return rt.CommandResult(False, "Self-awareness module not available.")

        sa.ensure_index()
        agents = sa.what_agents_exist()

        if not agents:
            return rt.CommandResult(True, "No agents found in my index. Try rebuilding: 'rebuild your index'")

        lines = [f"I have {len(agents)} agents:"]
        for name, info in sorted(agents.items()):
            domains = ", ".join(info.domains) if info.domains else "general"
            lines.append(f"  - {name} ({info.class_name}) — domains: {domains}, priority: {info.priority}")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_agents failed: %s", exc)
        return rt.CommandResult(False, f"Agent listing failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_fixes — "show your fix history"
# ---------------------------------------------------------------------------

def skill_self_fixes(args: str, speaker) -> "CommandResult":
    """Show recent fix history."""
    rt = _rt()
    try:
        from anora_core.self_evolving import FixMemory

        fm = FixMemory("data/self_evolving/fix_history.json")
        recent = fm.get_recent(10)

        if not recent:
            return rt.CommandResult(True, "No fixes recorded yet. I haven't repaired anything.")

        stats = fm.get_stats()
        lines = [
            f"Fix history ({stats['total_fixes']} total, "
            f"{stats['successful']} successful, {stats['failed']} failed):",
        ]
        for fix in recent[:5]:
            status = "OK" if fix.succeeded else "FAIL" if fix.outcome else "PENDING"
            model = fix.model_used or "unknown"
            lines.append(f"  [{status}] {model}: {fix.description[:60]}")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("self_fixes failed: %s", exc)
        return rt.CommandResult(False, f"Fix history failed: {exc}")


# ---------------------------------------------------------------------------
# Skill: self_index — "rebuild your index"
# ---------------------------------------------------------------------------

def skill_self_index(args: str, speaker) -> "CommandResult":
    """Rebuild the FAISS codebase index."""
    rt = _rt()
    try:
        sa = _get_sa()
        if sa is None:
            return rt.CommandResult(False, "Self-awareness module not available.")

        success = sa.force_rebuild()
        if success:
            report = sa.get_health_report()
            return rt.CommandResult(True,
                f"Index rebuilt successfully!\n"
                f"  Chunks indexed: {report['index_chunk_count']}\n"
                f"  Skills found: {report['skill_count']}\n"
                f"  Agents found: {report['agent_count']}")
        else:
            return rt.CommandResult(False, "Index rebuild failed. Check logs for details.")

    except Exception as exc:
        logger.error("self_index failed: %s", exc)
        return rt.CommandResult(False, f"Index rebuild failed: {exc}")


# ---------------------------------------------------------------------------
# Stage K Skills: Autonomous Evolution
# ---------------------------------------------------------------------------


def skill_run_evolution(args: str, speaker) -> "CommandResult":
    """Run the full evolution cycle now (manual trigger)."""
    rt = _rt()
    try:
        from anora_core.self_evolving.scheduler import EvolutionScheduler

        # Try to get the scheduler from the app if available
        try:
            import anora
            scheduler = getattr(anora, 'evolution_scheduler', None)
        except Exception:
            scheduler = None

        if scheduler is None:
            # Create a temporary scheduler for manual run
            scheduler = EvolutionScheduler(config_path="data/anora_config.json")

        report = scheduler.run_now()

        if report.cycle_skipped:
            return rt.CommandResult(True,
                f"Evolution cycle skipped: {report.skip_reason}")

        lines = [
            "Evolution cycle complete!",
            f"  Issues found: {report.issues_found}",
            f"  Fixed by me: {report.issues_fixed_by_anora}",
        ]
        if report.issues_fixed_by_claude > 0:
            lines.append(f"  Fixed by Claude: {report.issues_fixed_by_claude}")
        if report.issues_unresolved > 0:
            lines.append(f"  Unresolved: {report.issues_unresolved}")
        lines.append(f"  Tests: {report.tests_before} → {report.tests_after}")
        lines.append(f"  Duration: {report.duration_seconds:.1f}s")

        if report.issues_found == 0:
            lines.append("  All healthy! Nothing to fix.")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("run_evolution failed: %s", exc)
        return rt.CommandResult(False, f"Evolution cycle failed: {exc}")


def skill_evolution_status(args: str, speaker) -> "CommandResult":
    """Report what Anora did last night (evolution status)."""
    rt = _rt()
    try:
        from anora_core.self_evolving.scheduler import EvolutionScheduler

        try:
            import anora
            scheduler = getattr(anora, 'evolution_scheduler', None)
        except Exception:
            scheduler = None

        if scheduler is None:
            scheduler = EvolutionScheduler(config_path="data/anora_config.json")

        report = scheduler.get_last_report()

        if report is None:
            return rt.CommandResult(True,
                "No evolution report yet. I haven't run an overnight cycle.")

        return rt.CommandResult(True, report.summary_text())

    except Exception as exc:
        logger.error("evolution_status failed: %s", exc)
        return rt.CommandResult(False, f"Status check failed: {exc}")


def skill_implement_stage(args: str, speaker) -> "CommandResult":
    """Implement a stage step from the brainstorm plan (developer interface)."""
    rt = _rt()

    if not args or not args.strip():
        return rt.CommandResult(False,
            "Tell me which step to implement. For example: "
            "'implement stage F.1' or 'implement stage K5.1'")

    try:
        from anora_core.self_evolving.stage_reader import StageReader

        reader = StageReader("docs/BRAINSTORM-STAGED-PLAN-v2.txt")

        # Extract step ID from args
        step_id = args.strip().upper()
        # Remove common prefixes
        for prefix in ["STAGE ", "STEP ", "IMPLEMENT "]:
            if step_id.startswith(prefix):
                step_id = step_id[len(prefix):]

        step = reader.get_step(step_id.strip())
        if step is None:
            # List available pending steps
            pending = reader.list_pending_steps()
            if pending:
                step_list = ", ".join(s.step_id for s in pending[:10])
                return rt.CommandResult(False,
                    f"Step '{step_id}' not found. Available pending steps: {step_list}")
            return rt.CommandResult(False,
                f"Step '{step_id}' not found in the plan file.")

        if step.done:
            return rt.CommandResult(True,
                f"Step {step.step_id} ({step.title}) is already marked as DONE.")

        lines = [
            f"Step {step.step_id}: {step.title}",
            "",
            "This step requires implementation by Roo/Claude.",
            "Here's what needs to be done:",
            "",
        ]
        if step.files_to_create:
            lines.append(f"  Files to create: {', '.join(step.files_to_create)}")
        if step.files_to_modify:
            lines.append(f"  Files to modify: {', '.join(step.files_to_modify)}")
        if step.tests_to_write:
            lines.append(f"  Tests to write: {', '.join(step.tests_to_write)}")
        if step.config_keys:
            lines.append(f"  Config keys: {', '.join(step.config_keys.keys())}")

        lines.append("")
        lines.append("To implement this step, ask Roo in VS Code:")
        lines.append(f"  'Implement step {step.step_id} from the brainstorm plan'")

        return rt.CommandResult(True, "\n".join(lines))

    except Exception as exc:
        logger.error("implement_stage failed: %s", exc)
        return rt.CommandResult(False, f"Stage implementation failed: {exc}")


def skill_fix_myself(args: str, speaker) -> "CommandResult":
    """Anora tries to fix a described problem."""
    rt = _rt()

    if not args or not args.strip():
        return rt.CommandResult(False,
            "Tell me what problem to fix. For example: "
            "'fix the error in skills/camera.py' or "
            "'there is a bug in the memory agent'")

    try:
        from anora_core.self_evolving import DiagnosisEngine, RepairEngine
        from anora_core.self_evolving.diagnosis import Issue

        # Create an issue from the description
        issue = Issue(
            issue_id="user_reported",
            category="user_report",
            severity="warning",
            summary=args.strip()[:200],
            details=f"User reported: {args.strip()}",
            suggested_action="Investigate and fix the described problem.",
        )

        repair = RepairEngine(_PROJECT_ROOT, run_tests=False)
        result = repair.repair_issue(issue)

        if hasattr(result, 'success') and result.success:
            return rt.CommandResult(True,
                f"I found and fixed the problem!\n"
                f"  Model used: {getattr(result, 'model_used', 'unknown')}\n"
                f"  File: {getattr(result, 'file_path', 'unknown')}")
        else:
            error = getattr(result, 'error', 'unknown error')
            return rt.CommandResult(False,
                f"I tried to fix it but couldn't. Error: {error}\n"
                f"You may need to ask Roo to help with this one.")

    except Exception as exc:
        logger.error("fix_myself failed: %s", exc)
        return rt.CommandResult(False, f"Self-fix failed: {exc}")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "self_health",
        "fn": skill_self_health,
        "aliases": [
            # English
            "check your health", "how are you internally", "internal health",
            "self health", "system health", "are you healthy",
            "check yourself", "self check",
            # Dutch
            "controleer je gezondheid", "hoe gaat het intern",
            "interne gezondheid", "zelfcontrole",
            "ben je gezond", "controleer jezelf",
            # French
            "vérifie ta santé", "comment vas-tu en interne",
            "santé interne", "auto-contrôle",
            "es-tu en bonne santé", "vérifie-toi",
        ],
    },
    {
        "name": "self_diagnose",
        "fn": skill_self_diagnose,
        "aliases": [
            # English
            "diagnose yourself", "find your problems", "self diagnose",
            "run diagnosis", "what is wrong with you",
            "find issues", "check for problems",
            # Dutch
            "diagnose jezelf", "vind je problemen", "zelfdiagnose",
            "voer diagnose uit", "wat is er mis met je",
            "zoek problemen",
            # French
            "diagnostique-toi", "trouve tes problèmes", "auto-diagnostic",
            "lance un diagnostic", "qu'est-ce qui ne va pas",
            "cherche les problèmes",
        ],
    },
    {
        "name": "self_repair",
        "fn": skill_self_repair,
        "aliases": [
            # English
            "fix your tests", "repair yourself", "self repair",
            "fix yourself", "auto repair", "fix your problems",
            "heal yourself",
            # Dutch
            "repareer je tests", "herstel jezelf", "zelfreparatie",
            "repareer jezelf", "automatisch herstellen",
            "los je problemen op",
            # French
            "répare tes tests", "répare-toi", "auto-réparation",
            "corrige-toi", "réparation automatique",
            "résous tes problèmes",
        ],
    },
    {
        "name": "self_build",
        "fn": skill_self_build,
        "aliases": [
            # English
            "build me a skill", "create a new skill", "make a skill",
            "build a skill", "new skill", "generate a skill",
            "I want a skill that", "can you build",
            # Dutch
            "bouw me een vaardigheid", "maak een nieuwe vaardigheid",
            "nieuwe vaardigheid", "genereer een vaardigheid",
            "ik wil een vaardigheid die",
            # French
            "construis-moi une compétence", "crée une nouvelle compétence",
            "nouvelle compétence", "génère une compétence",
            "je veux une compétence qui",
        ],
    },
    {
        "name": "self_build_confirm",
        "fn": skill_self_build_confirm,
        "aliases": [
            # English
            "confirm build skill", "yes build it", "activate the skill",
            "confirm create skill",
            # Dutch
            "bevestig bouw vaardigheid", "ja bouw het",
            "activeer de vaardigheid",
            # French
            "confirme la compétence", "oui construis-la",
            "active la compétence",
        ],
    },
    {
        "name": "self_scores",
        "fn": skill_self_scores,
        "aliases": [
            # English
            "check your RAGAS scores", "how are your scores",
            "RAGAS scores", "evaluation scores", "self scores",
            "show your scores", "quality scores",
            # Dutch
            "controleer je RAGAS scores", "hoe zijn je scores",
            "evaluatie scores", "toon je scores", "kwaliteitsscores",
            # French
            "vérifie tes scores RAGAS", "comment sont tes scores",
            "scores d'évaluation", "montre tes scores",
            "scores de qualité",
        ],
    },
    {
        "name": "self_skills",
        "fn": skill_self_skills,
        "aliases": [
            # English
            "what skills do you have", "list your skills",
            "show your skills", "your skills", "all skills",
            "what can you do list",
            # Dutch
            "welke vaardigheden heb je", "toon je vaardigheden",
            "lijst van vaardigheden", "je vaardigheden",
            "alle vaardigheden",
            # French
            "quelles compétences as-tu", "liste tes compétences",
            "montre tes compétences", "tes compétences",
            "toutes les compétences",
        ],
    },
    {
        "name": "self_agents",
        "fn": skill_self_agents,
        "aliases": [
            # English
            "what agents do you have", "list your agents",
            "show your agents", "your agents", "all agents",
            # Dutch
            "welke agents heb je", "toon je agents",
            "lijst van agents", "je agents", "alle agents",
            # French
            "quels agents as-tu", "liste tes agents",
            "montre tes agents", "tes agents", "tous les agents",
        ],
    },
    {
        "name": "self_fixes",
        "fn": skill_self_fixes,
        "aliases": [
            # English
            "show your fix history", "what have you fixed",
            "fix history", "repair history", "your fixes",
            "show fixes", "recent fixes",
            # Dutch
            "toon je reparatiegeschiedenis", "wat heb je gerepareerd",
            "reparatiegeschiedenis", "je reparaties",
            "toon reparaties", "recente reparaties",
            # French
            "montre ton historique de réparations",
            "qu'as-tu réparé", "historique de réparations",
            "tes réparations", "réparations récentes",
            # NOTE: "wat heb je gerepareerd" and "qu'as-tu réparé" kept here
            # (removed from evolution_status to resolve collision)
        ],
    },
    {
        "name": "self_index",
        "fn": skill_self_index,
        "aliases": [
            # English
            "rebuild your index", "refresh your knowledge",
            "update your index", "reindex yourself",
            "rebuild index", "refresh index",
            # Dutch
            "herbouw je index", "vernieuw je kennis",
            "update je index", "herindexeer jezelf",
            # French
            "reconstruis ton index", "rafraîchis tes connaissances",
            "mets à jour ton index", "réindexe-toi",
        ],
    },
    # ── Stage K: Autonomous Evolution Skills ──────────────────────────
    {
        "name": "run_evolution",
        "fn": skill_run_evolution,
        "aliases": [
            # English
            "run evolution cycle", "evolve now", "self improve now",
            "fix yourself now", "run nightly cycle",
            "run evolution", "evolution cycle",
            # Dutch
            "voer evolutiecyclus uit", "verbeter jezelf nu",
            "herstel jezelf nu", "nachtcyclus nu",
            "evolutiecyclus uitvoeren",
            # French
            "lancer cycle évolution", "évolue maintenant",
            "améliore-toi maintenant", "cycle nocturne maintenant",
            "lancer l'évolution",
        ],
    },
    {
        "name": "evolution_status",
        "fn": skill_evolution_status,
        "aliases": [
            # English
            "what did you do last night", "evolution report",
            "self evolution status", "what did you fix",
            "overnight report", "what did you improve",
            "evolution status",
            # Dutch
            "wat heb je vannacht gedaan", "evolutierapport",
            "wat heb je vannacht gerepareerd", "nachtrapport",
            "wat heb je verbeterd", "evolutie status",
            # French
            "qu'as-tu fait cette nuit", "rapport évolution",
            "qu'as-tu réparé cette nuit", "rapport nocturne",
            "qu'as-tu amélioré", "statut évolution",
        ],
    },
    {
        "name": "implement_stage",
        "fn": skill_implement_stage,
        "aliases": [
            # English
            "implement stage", "start stage", "build stage",
            "do stage", "work on stage", "implement step",
            # Dutch
            "implementeer stap", "begin met stap", "bouw stap",
            "doe stap", "werk aan stap",
            # French
            "implémenter étape", "commencer étape", "construire étape",
            "faire étape", "travailler sur étape",
        ],
    },
    {
        "name": "fix_myself",
        "fn": skill_fix_myself,
        "aliases": [
            # English
            "fix this problem", "you have a bug",
            "there is a bug in", "fix the error in",
            "fix this bug", "fix the problem",
            # Dutch
            "herstel dit probleem",
            "je hebt een bug", "er zit een bug in",
            "los de fout op in", "los dit probleem op",
            # French
            "répare ce problème",
            "tu as un bug", "il y a un bug dans",
            "corrige l'erreur dans", "résous ce problème",
            # NOTE: "repair yourself"/"repareer jezelf"/"répare-toi" removed
            # (kept in self_repair to resolve collision)
        ],
    },
]
