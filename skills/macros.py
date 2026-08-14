"""Macro skill: define, list, delete, and run named skill sequences.

Users can create named macros that chain multiple skills together:
    "create macro morning routine = time + weather + tasks"

Macros are stored in procedural memory and triggered by name:
    "run morning routine"
"""

import re
from typing import List, Optional, Tuple


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

# Pattern: "create macro <name> = <step1> + <step2> + ..."
# Also accept "define macro", "add macro", "new macro", "save macro"
_RE_DEFINE = re.compile(
    r"^(?:create|define|add|new|save)\s+macro\s+(.+?)\s*=\s*(.+)$",
    re.I,
)

# Separators between steps: " + ", " and ", ", "
_RE_SEP = re.compile(r"\s*(?:\+|,|\band\b)\s*")


def _parse_definition(text: str) -> Optional[Tuple[str, List[str]]]:
    """Parse a macro definition string.

    Returns (macro_name, [step1, step2, ...]) or None.
    """
    m = _RE_DEFINE.match(text.strip())
    if not m:
        return None
    raw_name = m.group(1).strip()
    raw_steps = m.group(2).strip()
    if not raw_name or not raw_steps:
        return None
    name = _normalize_name(raw_name)
    steps = [s.strip() for s in _RE_SEP.split(raw_steps) if s.strip()]
    if not steps:
        return None
    return name, steps


def _normalize_name(name: str) -> str:
    """Lowercase, collapse whitespace, strip punctuation edges."""
    n = re.sub(r"[^a-z0-9\s]", "", name.lower())
    return re.sub(r"\s+", "_", n).strip("_")


# ---------------------------------------------------------------------------
# Skill functions
# ---------------------------------------------------------------------------

def skill_macro_create(args, speaker):
    """Create or update a macro definition."""
    rt = _rt()
    text = (args or "").strip()
    parsed = _parse_definition(text)
    if not parsed:
        return rt.CommandResult(
            False,
            "Use: create macro <name> = <skill1> + <skill2> + ...\n"
            "Example: create macro morning routine = time + weather + tasks",
        )
    name, steps = parsed
    from anora_core.memory.store import procedural_set
    procedural_set(
        name,
        f"Macro: run {', '.join(steps)} in sequence",
        steps,
        source="macro",
        triggered_by="macro_create",
    )
    return rt.CommandResult(
        True,
        f"Macro '{name}' saved with {len(steps)} steps: {' → '.join(steps)}.",
    )


def skill_macro_list(args, speaker):
    """List all saved macros."""
    del args, speaker
    rt = _rt()
    from anora_core.memory.store import procedural_all
    procs = procedural_all()
    macros = {k: v for k, v in procs.items() if v.get("source") == "macro"}
    if not macros:
        return rt.CommandResult(True, "No macros defined yet. Use: create macro <name> = <skill1> + <skill2>")
    lines = ["Saved macros:"]
    for name, proc in sorted(macros.items()):
        steps = proc.get("steps", [])
        lines.append(f"  - {name}: {' → '.join(steps)}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_macro_delete(args, speaker):
    """Delete a macro by name."""
    del speaker
    rt = _rt()
    raw = (args or "").strip()
    if not raw:
        return rt.CommandResult(False, "Use: delete macro <name>")
    name = _normalize_name(raw)
    from anora_core.memory.store import procedural_get, procedural_delete
    proc = procedural_get(name)
    if not proc or proc.get("source") != "macro":
        return rt.CommandResult(False, f"No macro named '{name}' found.")
    procedural_delete(name)
    return rt.CommandResult(True, f"Macro '{name}' deleted.")


def skill_macro_run(args, speaker):
    """Run a macro by name, executing its steps in sequence."""
    rt = _rt()
    raw = (args or "").strip()
    if not raw:
        return rt.CommandResult(False, "Use: run macro <name>")
    name = _normalize_name(raw)
    from anora_core.memory.store import procedural_get
    proc = procedural_get(name)
    if not proc or proc.get("source") != "macro":
        return rt.CommandResult(False, f"No macro named '{name}' found.")
    steps = proc.get("steps", [])
    if not steps:
        return rt.CommandResult(False, f"Macro '{name}' has no steps.")

    from anora_core.conversation.chaining import execute_skill_chain

    def _dispatch(action_text, **kwargs):
        skill_name, skill_args = rt.REG.resolve(action_text)
        if skill_name and skill_name in rt.REG.skills:
            return rt.REG.skills[skill_name](skill_args, speaker)
        return rt.CommandResult(False, f"Unknown skill in macro: '{action_text}'")

    rt.audit({"type": "macro_run", "name": name, "steps": steps})
    chain = execute_skill_chain(steps, _dispatch)
    header = f"Macro '{name}' ({len(steps)} steps):\n"
    return rt.CommandResult(chain.ok, header + chain.message)


# ---------------------------------------------------------------------------
# Macro resolution helper (called from SkillRegistry)
# ---------------------------------------------------------------------------

def resolve_macro(text: str):
    """Check if *text* matches a stored macro name.

    Returns (macro_name, steps) if found, else None.
    Called by SkillRegistry.resolve() as a fallback when no skill matches.
    """
    name = _normalize_name(text)
    if not name:
        return None
    try:
        from anora_core.memory.store import procedural_get
        proc = procedural_get(name)
        if proc and proc.get("source") == "macro":
            return name, proc.get("steps", [])
    except Exception:
        pass
    return None


SKILLS = [
    {
        "name": "macro_create",
        "fn": skill_macro_create,
        "aliases": [
            "create macro", "define macro", "add macro",
            "new macro", "save macro",
        ],
    },
    {
        "name": "macro_list",
        "fn": skill_macro_list,
        "aliases": [
            "list macros", "show macros", "my macros", "macros",
        ],
    },
    {
        "name": "macro_delete",
        "fn": skill_macro_delete,
        "aliases": [
            "delete macro", "remove macro",
        ],
    },
    {
        "name": "macro_run",
        "fn": skill_macro_run,
        "aliases": [
            "run macro", "execute macro", "play macro",
        ],
    },
]
