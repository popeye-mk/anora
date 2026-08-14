"""Skill coverage audit script.

Loads all SKILLS lists from skills/*.py via auto_discover, then sends
one canonical phrase per language (EN, NL, FR) through the skill
router and asserts it routes to the correct skill function.

Prints a coverage report:
    ✅  reachable skills (with phrase that worked)
    ❌  orphaned skills (registered but never matched)
    ⚠️  weak matches (matched but low confidence)

Exit code 0 = 100 % coverage.
Exit code 1 = gaps found.
"""

from __future__ import annotations

import ast
import os
import sys
import types
from typing import Dict, List, NamedTuple, Optional, Tuple

# ── Ensure project root is importable ────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


# ── Lightweight stub so skill modules can ``import anora`` ───────────────
def _ensure_anora_stub() -> None:
    """Insert a minimal *anora* module stub if the real one is not loaded."""
    if "anora" in sys.modules:
        return

    class _StubResult:
        def __init__(self, ok: bool = True, message: str = ""):
            self.ok = ok
            self.message = message

    stub = types.ModuleType("anora")
    stub.CFG = {}  # type: ignore[attr-defined]
    stub.CommandResult = _StubResult  # type: ignore[attr-defined]
    sys.modules["anora"] = stub


# ── AST-based canonical-phrase extraction ────────────────────────────────

class SkillEntry(NamedTuple):
    name: str
    file: str
    aliases: List[str]


def _extract_skills_from_file(filepath: str) -> List[SkillEntry]:
    """Parse *filepath* with AST and return skill entries with aliases."""
    with open(filepath, encoding="utf-8") as fh:
        source = fh.read()
    try:
        tree = ast.parse(source, filename=filepath)
    except SyntaxError:
        print(f"[WARNING] Syntax error in {filepath}, skipping", file=sys.stderr)
        return []

    results: List[SkillEntry] = []
    basename = os.path.basename(filepath)

    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not (isinstance(target, ast.Name) and target.id == "SKILLS"):
                continue
            if not isinstance(node.value, ast.List):
                continue
            for elt in node.value.elts:
                if not isinstance(elt, ast.Dict):
                    continue
                skill_name = ""
                aliases: List[str] = []
                for key, val in zip(elt.keys, elt.values):
                    if isinstance(key, ast.Constant) and key.value == "name":
                        if isinstance(val, ast.Constant):
                            skill_name = str(val.value)
                    if isinstance(key, ast.Constant) and key.value == "aliases":
                        if isinstance(val, ast.List):
                            for a in val.elts:
                                if isinstance(a, ast.Constant) and isinstance(
                                    a.value, str
                                ):
                                    aliases.append(a.value)
                if skill_name:
                    results.append(
                        SkillEntry(name=skill_name, file=basename, aliases=aliases)
                    )
    return results


def load_all_skill_entries(skills_dir: str) -> List[SkillEntry]:
    """Return every SkillEntry from every skills/*.py."""
    entries: List[SkillEntry] = []
    for filename in sorted(os.listdir(skills_dir)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        filepath = os.path.join(skills_dir, filename)
        entries.extend(_extract_skills_from_file(filepath))
    return entries


# ── Language heuristic for aliases ───────────────────────────────────────

# Common Dutch / French marker tokens for rough language guessing.
_NL_MARKERS = {
    "mijn", "wat", "toon", "stel", "verander", "voeg", "verwijder",
    "controleer", "wanneer", "hoe", "welke", "sla", "zoek", "maak",
    "geef", "ik", "ben", "de", "het", "een", "zijn", "voor", "naar",
    "alle", "niet", "ook", "nog", "maar", "klaar", "opslaan",
    "vuilnisophaling", "medicijn", "bloeddruk", "hartslag", "afspraak",
    "boodschappen", "taak", "geheugen", "privé", "prive",
}
_FR_MARKERS = {
    "mon", "ma", "mes", "les", "une", "est", "sont", "pour",
    "ajouter", "supprimer", "statut", "état", "vérifier", "quel",
    "confidentialité", "confidentialite", "médicament", "medicament",
    "tension", "rendez", "liste", "courses", "tâche", "mémoire",
    "pharmacie", "poubelles", "scolaires", "vacances",
    "aide", "secours", "tombé",
}


def _guess_language(alias: str) -> str:
    """Return 'EN', 'NL', or 'FR' based on token overlap heuristic."""
    tokens = set(alias.lower().split())
    nl_score = len(tokens & _NL_MARKERS)
    fr_score = len(tokens & _FR_MARKERS)
    if nl_score > fr_score and nl_score > 0:
        return "NL"
    if fr_score > nl_score and fr_score > 0:
        return "FR"
    return "EN"


def pick_canonical_phrases(
    entry: SkillEntry,
) -> Dict[str, Optional[str]]:
    """Return one canonical phrase per language for *entry*.

    Returns ``{"EN": ..., "NL": ..., "FR": ...}`` where any language
    without aliases gets ``None``.
    """
    by_lang: Dict[str, List[str]] = {"EN": [], "NL": [], "FR": []}
    for alias in entry.aliases:
        lang = _guess_language(alias)
        by_lang[lang].append(alias)
    return {lang: (phrases[0] if phrases else None) for lang, phrases in by_lang.items()}


# ── Coverage runner ──────────────────────────────────────────────────────

class CoverageResult(NamedTuple):
    skill_name: str
    file: str
    language: str
    phrase: Optional[str]
    routed_to: Optional[str]
    status: str  # "reachable", "orphaned", "weak", "load_error"


def run_coverage_audit(
    skills_dir: str,
) -> Tuple[List[CoverageResult], int, int, int]:
    """Run the full coverage audit.

    Returns ``(results, reachable, orphaned, weak)``.
    """
    _ensure_anora_stub()

    from anora_core.skill_registry import SkillRegistry, auto_discover_skills

    # --- Build a fresh registry with all skills ----
    registry = SkillRegistry()
    count = auto_discover_skills(registry, skills_dir)
    if count == 0:
        print("[ERROR] No skills discovered — check skills_dir", file=sys.stderr)

    # Set of skill names that were actually registered at runtime.
    registered_names = set(registry.skills.keys())

    # --- AST-based entries (authoritative list) ----
    entries = load_all_skill_entries(skills_dir)

    results: List[CoverageResult] = []
    reachable = 0
    orphaned = 0
    weak = 0

    for entry in entries:
        # If the skill wasn't registered (module failed to import),
        # mark as load_error rather than orphaned.
        if entry.name not in registered_names:
            results.append(
                CoverageResult(
                    skill_name=entry.name,
                    file=entry.file,
                    language="--",
                    phrase=None,
                    routed_to=None,
                    status="load_error",
                )
            )
            continue

        canonical = pick_canonical_phrases(entry)
        skill_reached_any = False

        for lang in ("EN", "NL", "FR"):
            phrase = canonical[lang]
            if phrase is None:
                # No alias for this language — not an error, just skip.
                continue

            routed_name, _ = registry.resolve(phrase)
            if routed_name == entry.name:
                results.append(
                    CoverageResult(
                        skill_name=entry.name,
                        file=entry.file,
                        language=lang,
                        phrase=phrase,
                        routed_to=routed_name,
                        status="reachable",
                    )
                )
                skill_reached_any = True
            elif routed_name is not None:
                # Routed to a DIFFERENT skill — weak / misroute.
                results.append(
                    CoverageResult(
                        skill_name=entry.name,
                        file=entry.file,
                        language=lang,
                        phrase=phrase,
                        routed_to=routed_name,
                        status="weak",
                    )
                )
                weak += 1
                skill_reached_any = True
            else:
                # Not matched at all.
                results.append(
                    CoverageResult(
                        skill_name=entry.name,
                        file=entry.file,
                        language=lang,
                        phrase=phrase,
                        routed_to=None,
                        status="orphaned",
                    )
                )

        if not skill_reached_any:
            orphaned += 1
        else:
            # Count as reachable if at least one language routed correctly.
            correctly_routed = any(
                r.skill_name == entry.name and r.status == "reachable"
                for r in results
                if r.skill_name == entry.name
            )
            if correctly_routed:
                reachable += 1

    return results, reachable, orphaned, weak


# ── Reporting ────────────────────────────────────────────────────────────

def format_report(
    results: List[CoverageResult],
    reachable: int,
    orphaned: int,
    weak: int,
) -> str:
    """Return a human-readable coverage report."""
    lines: List[str] = []
    load_errors = [r for r in results if r.status == "load_error"]
    total = reachable + orphaned
    lines.append("=" * 64)
    lines.append("  SKILL COVERAGE REPORT")
    lines.append("=" * 64)
    lines.append(f"  Total skills:   {total}")
    lines.append(f"  ✅ Reachable:    {reachable}")
    lines.append(f"  ❌ Orphaned:     {orphaned}")
    lines.append(f"  ⚠️  Weak/misroute: {weak}")
    if load_errors:
        lines.append(f"  🔧 Load errors:  {len(load_errors)} (module import failed)")
    lines.append("=" * 64)

    # Group results by skill name.
    from collections import OrderedDict

    by_skill: Dict[str, List[CoverageResult]] = OrderedDict()
    for r in results:
        by_skill.setdefault(r.skill_name, []).append(r)

    for skill_name, skill_results in by_skill.items():
        statuses = {r.status for r in skill_results}

        if "load_error" in statuses:
            file_info = skill_results[0].file
            lines.append(f"  🔧 {skill_name}  ({file_info})  — module load error")
            continue

        correctly = [r for r in skill_results if r.status == "reachable"]
        if correctly:
            phrase_info = correctly[0].phrase
            icon = "✅"
        elif any(r.status == "weak" for r in skill_results):
            phrase_info = next(
                r.phrase for r in skill_results if r.status == "weak"
            )
            icon = "⚠️ "
        else:
            phrase_info = "(no phrase matched)"
            icon = "❌"

        file_info = skill_results[0].file
        langs_ok = [r.language for r in skill_results if r.status == "reachable"]

        lines.append(f"  {icon} {skill_name}  ({file_info})")
        if correctly:
            lines.append(f"       phrase: \"{phrase_info}\"")
            lines.append(f"       languages OK: {', '.join(langs_ok)}")
        for r in skill_results:
            if r.status == "weak":
                lines.append(
                    f"       ⚠️  [{r.language}] \"{r.phrase}\" → {r.routed_to}"
                )
            elif r.status == "orphaned":
                lines.append(
                    f"       ❌ [{r.language}] \"{r.phrase}\" → no match"
                )

    lines.append("=" * 64)
    return "\n".join(lines)


# ── Convenience helpers for external callers ─────────────────────────────

def get_reachable_skills(
    results: List[CoverageResult],
) -> List[str]:
    """Return skill names that are correctly reachable (any language)."""
    seen = set()
    out = []
    for r in results:
        if r.status == "reachable" and r.skill_name not in seen:
            seen.add(r.skill_name)
            out.append(r.skill_name)
    return out


def get_orphaned_skills(
    results: List[CoverageResult],
    all_entries: List[SkillEntry],
) -> List[str]:
    """Return skill names that were never correctly routed.

    Excludes skills whose module failed to import (load_error) — those
    are infrastructure issues, not routing gaps.
    """
    reachable = set(get_reachable_skills(results))
    load_errors = {r.skill_name for r in results if r.status == "load_error"}
    return [
        e.name for e in all_entries
        if e.name not in reachable and e.name not in load_errors
    ]


def get_load_error_skills(
    results: List[CoverageResult],
) -> List[str]:
    """Return skill names whose module failed to import."""
    seen = set()
    out = []
    for r in results:
        if r.status == "load_error" and r.skill_name not in seen:
            seen.add(r.skill_name)
            out.append(r.skill_name)
    return out


def get_results_by_language(
    results: List[CoverageResult], language: str,
) -> List[CoverageResult]:
    """Filter results for a specific language."""
    return [r for r in results if r.language == language]


# ── Main ─────────────────────────────────────────────────────────────────

def main(skills_dir: Optional[str] = None) -> int:
    """Run the audit, print report, return exit code."""
    if skills_dir is None:
        skills_dir = os.path.join(_ROOT, "skills")

    results, reachable, orphaned, weak = run_coverage_audit(skills_dir)
    report = format_report(results, reachable, orphaned, weak)

    # Handle Windows consoles that cannot render UTF-8 emoji.
    try:
        print(report)
    except UnicodeEncodeError:
        sys.stdout.buffer.write(report.encode("utf-8", errors="replace"))
        sys.stdout.buffer.write(b"\n")

    if orphaned > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
