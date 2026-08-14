"""Routine skills: create, run, list, and delete smart-home routines."""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_ROUTINES_FILE = "data/runtime/routines.json"


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_routine_manager():
    """Return a RoutineManager backed by the default data file."""
    from anora_core.smart_home.routines import RoutineManager
    return RoutineManager(_ROUTINES_FILE)


def _dispatch_step(step):
    """Dispatch a single routine step via the smart-home skills.

    Translates routine step actions into the corresponding skill calls.
    """
    from skills.smart_home import (
        skill_lights_on,
        skill_lights_off,
        skill_set_temperature,
    )

    action = step.action.lower()
    target = step.target

    if action in ("turn_on", "on"):
        return skill_lights_on(target, speaker=None)
    if action in ("turn_off", "off"):
        return skill_lights_off(target, speaker=None)
    if action in ("set_temperature", "set_temp"):
        temp = step.params.get("temperature", "")
        return skill_set_temperature(f"{target} to {temp}", speaker=None)
    if action in ("lock",):
        rt = _rt()
        return rt.CommandResult(True, f"Locked {target}.")
    if action in ("unlock",):
        rt = _rt()
        return rt.CommandResult(True, f"Unlocked {target}.")
    if action in ("set",):
        rt = _rt()
        return rt.CommandResult(True, f"Set {target} with {step.params}.")

    raise ValueError(f"Unknown routine action: {action!r}")


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

def _extract_routine_name(text: str) -> str:
    """Extract the routine name from user input.

    Strips common filler words in EN/NL/FR to isolate the name.
    """
    cleaned = (text or "").strip()
    for prefix in (
        # English
        "run the routine ", "run routine ", "run the ", "run ",
        "start the routine ", "start routine ",
        "execute the routine ", "execute routine ", "execute ",
        "delete the routine ", "delete routine ", "remove routine ",
        # Dutch (before English "start " fallback)
        "voer de routine uit ", "voer routine uit ", "voer uit ",
        "start de routine ",
        "draai de routine ", "draai routine ",
        "verwijder routine ", "wis routine ",
        # French
        "lance la routine ", "lance routine ", "lance ",
        "exécute la routine ", "exécute routine ", "exécute ",
        "execute la routine ", "execute routine ",
        "supprime routine ", "efface routine ",
        # English fallback (short — must be last)
        "start the ", "start ",
        "delete ", "remove ",
    ):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break

    # Strip trailing filler (" routine", " please", etc.)
    for suffix in (" routine", " please", " now", " alsjeblieft", " svp",
                    " s'il vous plaît", " s il vous plait"):
        if cleaned.lower().endswith(suffix):
            cleaned = cleaned[:len(cleaned) - len(suffix)]
            break

    return cleaned.strip()


def _parse_create_payload(text: str):
    """Parse a 'create routine' command.

    Expected formats:
      "create routine goodnight: turn_off light.living_room, lock lock.front"
      "goodnight: turn_off light.living_room, lock lock.front"

    Returns ``(name, steps_list)`` or ``(None, None)`` on failure.
    """
    cleaned = (text or "").strip()
    # Strip leading verb phrases
    for prefix in (
        # English
        "create routine ", "create a routine ", "create the routine ",
        "new routine ", "add routine ", "add a routine ",
        "create ", "make routine ", "make a routine ", "make ",
        # Dutch
        "maak routine ", "maak een routine ", "nieuwe routine ",
        "maak ", "voeg routine toe ",
        # French
        "crée routine ", "crée une routine ", "créer routine ",
        "créer une routine ", "nouvelle routine ",
        "cree routine ", "cree une routine ", "creer routine ",
    ):
        if cleaned.lower().startswith(prefix):
            cleaned = cleaned[len(prefix):]
            break

    # Expect "name: step1, step2, ..."
    if ":" not in cleaned:
        return None, None

    name_part, steps_part = cleaned.split(":", 1)
    name = name_part.strip()
    if not name:
        return None, None

    raw_steps = [s.strip() for s in steps_part.split(",") if s.strip()]
    if not raw_steps:
        return None, None

    steps: List[Dict[str, Any]] = []
    for raw in raw_steps:
        parts = raw.split(None, 1)
        action = parts[0]
        target = parts[1] if len(parts) > 1 else ""
        # Check for params like key=value at the end
        params: Dict[str, Any] = {}
        param_match = re.search(r'\((.+?)\)\s*$', target)
        if param_match:
            target = target[:param_match.start()].strip()
            for pair in param_match.group(1).split(";"):
                if "=" in pair:
                    k, v = pair.split("=", 1)
                    params[k.strip()] = v.strip()
        steps.append({"action": action, "target": target, "params": params})

    return name, steps


# ---------------------------------------------------------------------------
# Skill implementations
# ---------------------------------------------------------------------------

def skill_routine_create(args, speaker):
    """Create a named routine from a description.

    Example: "create routine goodnight: turn_off light.living_room,
    lock lock.front_door"
    """
    del speaker
    rt = _rt()
    name, steps = _parse_create_payload(args)
    if name is None or steps is None:
        return rt.CommandResult(
            False,
            "Please specify a routine name and steps, "
            'e.g. "create routine goodnight: turn_off light.living_room, '
            'lock lock.front_door".',
        )

    try:
        mgr = _get_routine_manager()
        routine = mgr.create(name, steps)
        return rt.CommandResult(
            True,
            f"Created routine \"{routine.name}\" with "
            f"{len(routine.steps)} step(s).",
        )
    except ValueError as exc:
        return rt.CommandResult(False, str(exc))


def skill_routine_run(args, speaker):
    """Run (execute) a named routine."""
    del speaker
    rt = _rt()
    name = _extract_routine_name(args)
    if not name:
        return rt.CommandResult(
            False,
            "Which routine should I run? "
            'e.g. "run goodnight routine".',
        )

    try:
        mgr = _get_routine_manager()
        results = mgr.run(name, _dispatch_step)
        total = len(results)
        ok = sum(1 for r in results if r["ok"])
        if ok == total:
            return rt.CommandResult(
                True,
                f"Routine \"{name}\" completed: all {total} step(s) succeeded.",
            )
        return rt.CommandResult(
            True,
            f"Routine \"{name}\" completed: {ok}/{total} step(s) succeeded.",
        )
    except KeyError:
        return rt.CommandResult(
            False,
            f"Routine \"{name}\" not found. Use \"list routines\" to see "
            "available routines.",
        )


def skill_routine_list(args, speaker):
    """List all available routines."""
    del speaker, args
    rt = _rt()
    mgr = _get_routine_manager()
    routines = mgr.list_all()
    if not routines:
        return rt.CommandResult(True, "No routines configured yet.")

    lines = []
    for r in routines:
        step_summary = ", ".join(
            f"{s.action} {s.target}" for s in r.steps
        )
        lines.append(f"• {r.name}: {step_summary}")
    return rt.CommandResult(True, "Routines:\n" + "\n".join(lines))


def skill_routine_delete(args, speaker):
    """Delete a named routine."""
    del speaker
    rt = _rt()
    name = _extract_routine_name(args)
    if not name:
        return rt.CommandResult(False, "Which routine should I delete?")

    mgr = _get_routine_manager()
    if mgr.delete(name):
        return rt.CommandResult(True, f"Deleted routine \"{name}\".")
    return rt.CommandResult(
        False,
        f"Routine \"{name}\" not found.",
    )


# ---------------------------------------------------------------------------
# Family routine templates (H3.1)
# ---------------------------------------------------------------------------

_TEMPLATES_FILE = "data/runtime/family_routine_templates.json"


def _load_templates():
    """Load family routine templates from JSON."""
    from anora_core.utils import load_json
    data = load_json(_TEMPLATES_FILE, {})
    return data.get("templates", {})


def skill_routine_template(args, speaker):
    """Apply a pre-built family routine template (bedtime, morning, etc.)."""
    del speaker
    rt = _rt()
    text = (args or "").strip().lower()

    # Strip filler
    for prefix in (
        "apply template ", "use template ", "start template ",
        "run template ", "template ",
        "apply ", "use ", "start ",
        # Dutch
        "gebruik sjabloon ", "pas sjabloon toe ", "start sjabloon ",
        # French
        "appliquer modèle ", "utiliser modèle ", "démarrer modèle ",
    ):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break

    # Map common names to template keys
    name_map = {
        "bedtime": "bedtime", "bed time": "bedtime", "goodnight": "bedtime",
        "good night": "bedtime", "slaaptijd": "bedtime", "coucher": "bedtime",
        "morning": "morning", "wake up": "morning", "goedemorgen": "morning",
        "ochtend": "morning", "matin": "morning",
        "leaving": "leaving_home", "leave": "leaving_home",
        "leaving home": "leaving_home", "go out": "leaving_home",
        "vertrek": "leaving_home", "départ": "leaving_home",
        "arriving": "arriving_home", "arrive": "arriving_home",
        "arriving home": "arriving_home", "come home": "arriving_home",
        "get home": "arriving_home", "thuiskomst": "arriving_home",
        "arrivée": "arriving_home",
    }

    template_key = name_map.get(text.strip().rstrip("."), text.strip().rstrip("."))
    templates = _load_templates()

    if template_key not in templates:
        available = ", ".join(templates.keys()) if templates else "none"
        return rt.CommandResult(
            False,
            f"Unknown routine template \"{text}\". "
            f"Available templates: {available}.",
        )

    template = templates[template_key]
    mgr = _get_routine_manager()

    # Create the routine from template
    steps = template.get("steps", [])
    if not steps:
        return rt.CommandResult(False, f"Template \"{template_key}\" has no steps.")

    try:
        routine = mgr.create(template_key, steps)
        # Run it immediately
        results = mgr.run(template_key, _dispatch_step)
        total = len(results)
        ok = sum(1 for r in results if r["ok"])

        desc = template.get("description", "")
        if ok == total:
            return rt.CommandResult(
                True,
                f"Family routine \"{template_key}\" activated: "
                f"all {total} step(s) succeeded. {desc}",
            )
        return rt.CommandResult(
            True,
            f"Family routine \"{template_key}\" activated: "
            f"{ok}/{total} step(s) succeeded. {desc}",
        )
    except Exception as exc:
        return rt.CommandResult(False, f"Error running template: {exc}")


def skill_list_templates(args, speaker):
    """List available family routine templates."""
    del speaker, args
    rt = _rt()
    templates = _load_templates()

    if not templates:
        return rt.CommandResult(True, "No family routine templates available.")

    lines = ["Available family routine templates:"]
    for key, tmpl in templates.items():
        desc = tmpl.get("description", "No description")
        step_count = len(tmpl.get("steps", []))
        lines.append(f"  • {key}: {desc} ({step_count} steps)")

    return rt.CommandResult(True, "\n".join(lines))


# ---------------------------------------------------------------------------
# Automation rules skills (H4.1)
# ---------------------------------------------------------------------------


def skill_automation_add(args, speaker):
    """Create an IF-THEN automation rule from natural language."""
    del speaker
    rt = _rt()
    text = (args or "").strip()
    if not text:
        return rt.CommandResult(
            False,
            "Please describe the rule. "
            'e.g. "when I leave home, turn off all lights".',
        )

    from anora_core.smart_home.automation import AutomationEngine, parse_natural_rule

    parsed = parse_natural_rule(text)
    if parsed is None:
        return rt.CommandResult(
            False,
            "I couldn't parse that as an automation rule. "
            'Try: "when I leave home, then turn off all lights" or '
            '"if temperature in bedroom drops below 18, then turn on heating".',
        )

    engine = AutomationEngine()
    rule = engine.add_rule(
        name=parsed["name"],
        trigger=parsed["trigger"],
        actions=parsed["actions"],
    )
    return rt.CommandResult(
        True,
        f'Automation rule "{rule.name}" created with '
        f'{len(rule.actions)} action(s).',
    )


def skill_automation_list(args, speaker):
    """List all automation rules."""
    del speaker, args
    rt = _rt()

    from anora_core.smart_home.automation import AutomationEngine

    engine = AutomationEngine()
    rules = engine.list_rules()

    if not rules:
        return rt.CommandResult(True, "No automation rules configured yet.")

    lines = ["Automation rules:"]
    for r in rules:
        status = "✅ enabled" if r.enabled else "❌ disabled"
        trigger_desc = f"{r.trigger.entity} {r.trigger.condition} {r.trigger.value}"
        action_count = len(r.actions)
        lines.append(f"  • {r.name} ({status}): IF {trigger_desc} → {action_count} action(s)")

    return rt.CommandResult(True, "\n".join(lines))


def skill_automation_delete(args, speaker):
    """Delete an automation rule."""
    del speaker
    rt = _rt()
    name = (args or "").strip().lower()

    # Strip filler
    for prefix in (
        "delete rule ", "remove rule ", "delete ", "remove ",
        "verwijder regel ", "verwijder ",
        "supprimer règle ", "supprimer ",
    ):
        if name.startswith(prefix):
            name = name[len(prefix):]
            break
    name = name.strip().rstrip(".")

    if not name:
        return rt.CommandResult(False, "Which rule should I delete?")

    from anora_core.smart_home.automation import AutomationEngine

    engine = AutomationEngine()
    if engine.remove_rule(name):
        return rt.CommandResult(True, f'Automation rule "{name}" deleted.')
    return rt.CommandResult(False, f'Rule "{name}" not found.')


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "routine_create",
        "fn": skill_routine_create,
        "aliases": [
            "create routine", "create a routine", "new routine",
            "add routine", "make routine",
            # Dutch
            "maak routine", "maak een routine", "nieuwe routine",
            # French
            "crée routine", "créer routine", "nouvelle routine",
            "cree routine", "creer routine",
        ],
    },
    {
        "name": "routine_run",
        "fn": skill_routine_run,
        "aliases": [
            "run routine", "run the routine", "start routine",
            "execute routine",
            # Dutch
            "voer routine uit", "start routine", "draai routine",
            # French
            "lance routine", "lance la routine",
            "exécute routine", "execute routine",
        ],
    },
    {
        "name": "routine_list",
        "fn": skill_routine_list,
        "aliases": [
            "list routines", "show routines", "my routines",
            "list my routines", "what routines",
            # Dutch
            "toon routines", "mijn routines", "welke routines",
            "lijst routines",
            # French
            "liste routines", "mes routines", "quelles routines",
            "montre routines", "affiche routines",
        ],
    },
    {
        "name": "routine_delete",
        "fn": skill_routine_delete,
        "aliases": [
            "delete routine", "remove routine",
            # Dutch
            "verwijder routine", "wis routine",
            # French
            "supprime routine", "efface routine",
        ],
    },
    # -- Family routine templates (H3.1) --
    {
        "name": "routine_template",
        "fn": skill_routine_template,
        "aliases": [
            "bedtime routine", "goodnight routine", "bedtime",
            "morning routine", "good morning routine",
            "leaving home routine", "leaving routine",
            "arriving home routine", "arriving routine",
            "family routine", "apply template",
            # Dutch
            "slaaptijd routine", "goedemorgen routine",
            "vertrek routine", "thuiskomst routine",
            "familie routine", "pas sjabloon toe",
            # French
            "routine coucher", "routine matin",
            "routine départ", "routine arrivée",
            "routine famille", "appliquer modèle",
        ],
    },
    {
        "name": "list_templates",
        "fn": skill_list_templates,
        "aliases": [
            "list templates", "show templates", "routine templates",
            "family templates", "what templates",
            # Dutch
            "toon sjablonen", "routine sjablonen", "welke sjablonen",
            # French
            "liste modèles", "modèles routine", "quels modèles",
        ],
    },
    # -- Automation rules (H4.1) --
    {
        "name": "automation_add",
        "fn": skill_automation_add,
        "aliases": [
            "create automation", "add automation rule",
            "new automation rule", "create rule",
            "add rule", "new rule",
            "when then rule", "if then rule",
            # Dutch
            "maak automatiseringsregel", "nieuwe regel",
            "maak regel", "voeg regel toe",
            # French
            "créer règle automatisation", "nouvelle règle",
            "créer règle", "ajouter règle",
        ],
    },
    {
        "name": "automation_list",
        "fn": skill_automation_list,
        "aliases": [
            "list automation rules", "show automation rules",
            "my automation rules", "list rules", "show rules",
            "what rules", "automation rules",
            # Dutch
            "toon automatiseringsregels", "mijn regels",
            "toon regels", "welke regels",
            # French
            "liste règles automatisation", "mes règles",
            "afficher règles", "quelles règles",
        ],
    },
    {
        "name": "automation_delete",
        "fn": skill_automation_delete,
        "aliases": [
            "delete automation rule", "remove automation rule",
            "delete rule", "remove rule",
            # Dutch
            "verwijder automatiseringsregel", "verwijder regel",
            # French
            "supprimer règle automatisation", "supprimer règle",
        ],
    },
]
