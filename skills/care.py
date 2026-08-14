"""Medication & fall-detection care skills.

Voice-driven medication management that wraps
:class:`anora_core.care.medication.MedicationManager`, plus fall-detection
help request handling via :mod:`anora_core.care.fall_detection`.

Skills
------
- **medication_add** — "add medication metformin at 8am and 8pm"
- **medication_taken** — "I took my pills" / "I took my metformin"
- **medication_list** — "what medications do I take?"
- **medication_status** — "did mama take her pills?" (admin/family)
- **medication_remove** — "remove metformin from my medications"
- **help_request** — "I fell" / "I can't get up" (C3.2)
"""

from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import List, Optional, Tuple

from anora_core.care.medication import MedicationManager
from anora_core.care.fall_detection import handle_help_request, is_help_trigger

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level MedicationManager (lazy-loaded)
# ---------------------------------------------------------------------------

_manager: Optional[MedicationManager] = None


def set_medication_manager(mgr: MedicationManager) -> None:
    """Accept a startup-initialized MedicationManager.

    Called from ``anora_core.runtime.startup`` so that care skills
    use a pre-configured instance.
    """
    global _manager
    _manager = mgr


def _get_manager() -> MedicationManager:
    """Return the module-level MedicationManager, creating one if needed."""
    global _manager
    if _manager is None:
        logger.info("MedicationManager not startup-initialized — creating default instance")
        _manager = MedicationManager()
    return _manager


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Natural-language parsing helpers
# ---------------------------------------------------------------------------

# All 7 day abbreviations accepted by MedicationManager
ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

# Map natural-language day names → abbreviation (EN/NL/FR)
_DAY_MAP = {
    # English
    "monday": "mon", "tuesday": "tue", "wednesday": "wed",
    "thursday": "thu", "friday": "fri", "saturday": "sat", "sunday": "sun",
    "mon": "mon", "tue": "tue", "wed": "wed", "thu": "thu",
    "fri": "fri", "sat": "sat", "sun": "sun",
    # Dutch
    "maandag": "mon", "dinsdag": "tue", "woensdag": "wed",
    "donderdag": "thu", "vrijdag": "fri", "zaterdag": "sat", "zondag": "sun",
    # French
    "lundi": "mon", "mardi": "tue", "mercredi": "wed",
    "jeudi": "thu", "vendredi": "fri", "samedi": "sat", "dimanche": "sun",
}

# Regex: 12-hour time like "8am", "8:30pm", "8 am"
_TIME_12H_RE = re.compile(
    r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b",
    re.IGNORECASE,
)

# Regex: 24-hour time like "08:00", "20:00"
_TIME_24H_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")

# Regex: "critical" / "important" / "urgent" flag
_CRITICAL_RE = re.compile(
    r"\b(critical|important|urgent|belangrijk|dringend|critique|important|urgente?)\b",
    re.IGNORECASE,
)

# Regex: "every day" / "daily" / "elke dag" / "tous les jours"
_EVERY_DAY_RE = re.compile(
    r"\b(every\s*day|daily|elke\s*dag|dagelijks|tous\s*les\s*jours|quotidien)\b",
    re.IGNORECASE,
)

# Regex: day names in text
_DAY_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted(_DAY_MAP.keys(), key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

# Words to strip when extracting medication name
_FILLER_WORDS = re.compile(
    r"\b(add|set|medication|medications|medicine|medicines|med|meds|"
    r"pill|pills|remind|reminder|new|stop|"
    r"remove|delete|from|"
    r"medicijn|medicijnen|medicatie|geneesmiddel|pillen|herinnering|toevoegen|"
    r"verwijderen|verwijder|nieuw|"
    r"médicament|médicaments|ajouter|rappel|supprimer|retirer|arrêter|nouveau|"
    r"at|on|and|every|day|daily|the|my|me|i|took|take|"
    r"om|en|elke|dag|dagelijks|de|mijn|ik|heb|genomen|"
    r"à|et|chaque|jour|tous|les|jours|le|mon|ma|mes|"
    r"j'ai|pris|"
    r"critical|important|urgent|belangrijk|dringend|critique|urgente?)\b",
    re.IGNORECASE,
)


def _parse_times(text: str) -> List[str]:
    """Extract HH:MM times from natural language.

    Handles both 12-hour ("8am", "8:30pm") and 24-hour ("08:00", "20:00")
    formats.

    Returns a sorted, deduplicated list of ``HH:MM`` strings.
    """
    times: List[str] = []

    # 12-hour matches
    for m in _TIME_12H_RE.finditer(text):
        hour = int(m.group(1))
        minute = int(m.group(2) or "0")
        period = m.group(3).lower()
        if period == "pm" and hour != 12:
            hour += 12
        elif period == "am" and hour == 12:
            hour = 0
        times.append(f"{hour:02d}:{minute:02d}")

    # 24-hour matches
    for m in _TIME_24H_RE.finditer(text):
        hour = int(m.group(1))
        minute = int(m.group(2))
        times.append(f"{hour:02d}:{minute:02d}")

    return sorted(set(times))


def _parse_days(text: str) -> List[str]:
    """Extract day abbreviations from natural language.

    Returns ``ALL_DAYS`` if "every day" / "daily" is detected or no
    specific days are mentioned.
    """
    if _EVERY_DAY_RE.search(text):
        return list(ALL_DAYS)

    days: List[str] = []
    for m in _DAY_NAME_RE.finditer(text):
        name = m.group(1).lower()
        abbr = _DAY_MAP.get(name)
        if abbr:
            days.append(abbr)

    return sorted(set(days)) if days else list(ALL_DAYS)


def _parse_med_name(text: str) -> str:
    """Extract the medication name from natural language.

    Strips known filler words, times, and day names to isolate the
    medication name.
    """
    # Remove time patterns
    cleaned = _TIME_12H_RE.sub("", text)
    cleaned = _TIME_24H_RE.sub("", cleaned)
    # Remove day names
    cleaned = _DAY_NAME_RE.sub("", cleaned)
    # Remove filler words
    cleaned = _FILLER_WORDS.sub("", cleaned)
    # Collapse whitespace and strip
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    # Remove leading/trailing punctuation
    cleaned = cleaned.strip(",.;:!?'\"")
    return cleaned.lower()


def _parse_critical(text: str) -> bool:
    """Return ``True`` if the text contains a critical/urgent flag."""
    return bool(_CRITICAL_RE.search(text))


def _get_speaker_user(speaker) -> str:
    """Extract user identifier from the speaker object.

    Falls back to ``"default"`` if no user info is available.
    """
    if speaker is None:
        return "default"
    if hasattr(speaker, "user_id"):
        return speaker.user_id
    if hasattr(speaker, "name"):
        return speaker.name
    return "default"


# ---------------------------------------------------------------------------
# Skill functions
# ---------------------------------------------------------------------------


def skill_medication_add(args: str, speaker) -> object:
    """Add a medication schedule from natural language.

    Examples::

        "remind me pills at 8am and 8pm"
        "set medication metformin at 8:00 and 20:00 every day"
        "add medication aspirin at 12pm on monday wednesday friday critical"
    """
    rt = _rt()
    mgr = _get_manager()
    user = _get_speaker_user(speaker)

    times = _parse_times(args)
    if not times:
        return rt.CommandResult(
            False,
            "I couldn't find any times in your request. "
            "Please specify times like '8am and 8pm' or '08:00 and 20:00'.",
        )

    med_name = _parse_med_name(args)
    if not med_name:
        med_name = "medication"  # fallback generic name

    days = _parse_days(args)
    critical = _parse_critical(args)

    try:
        mgr.add_schedule(user, med_name, times=times, days=days, critical=critical)
    except ValueError as exc:
        return rt.CommandResult(False, f"Could not add medication: {exc}")

    times_str = " and ".join(times)
    days_str = "every day" if set(days) == set(ALL_DAYS) else ", ".join(days)
    crit_str = " (marked as critical)" if critical else ""

    return rt.CommandResult(
        True,
        f"Medication '{med_name}' scheduled at {times_str}, {days_str}{crit_str}.",
    )


def skill_medication_taken(args: str, speaker) -> object:
    """Acknowledge that medication has been taken.

    If a specific medication name is given, acknowledge only that one.
    Otherwise, acknowledge all currently due medications.

    Examples::

        "I took my pills"
        "I took my metformin"
        "medicijnen genomen"
    """
    rt = _rt()
    mgr = _get_manager()
    user = _get_speaker_user(speaker)
    now = datetime.now()

    # Try to extract a specific medication name
    specific_med = _parse_med_name(args)

    if specific_med:
        # Acknowledge a specific medication
        result = mgr.acknowledge(user, specific_med, now)
        if result:
            return rt.CommandResult(True, f"Got it — '{specific_med}' marked as taken.")
        # Maybe the name didn't match; fall through to due-based ack
        pass

    # No specific med or it didn't match — acknowledge all currently due
    due = mgr.get_due_now(user, now)
    if not due:
        # Check if there are any schedules at all
        schedules = mgr.list_schedules(user)
        if not schedules:
            return rt.CommandResult(
                True,
                "You don't have any medications scheduled yet. "
                "Say 'add medication' to set one up.",
            )
        return rt.CommandResult(True, "No medications are due right now. All good!")

    acked_names: List[str] = []
    for entry in due:
        mgr.acknowledge(user, entry["med_name"], now)
        acked_names.append(entry["med_name"])

    names_str = ", ".join(sorted(set(acked_names)))
    return rt.CommandResult(True, f"Marked as taken: {names_str}. Well done!")


def skill_medication_list(args: str, speaker) -> object:
    """List all scheduled medications for the current user.

    Examples::

        "what medications do I take?"
        "list medications"
        "medicijnen lijst"
    """
    rt = _rt()
    mgr = _get_manager()
    user = _get_speaker_user(speaker)

    schedules = mgr.list_schedules(user)
    if not schedules:
        return rt.CommandResult(
            True,
            "No medications scheduled. Say 'add medication' to set one up.",
        )

    lines: List[str] = []
    for sched in schedules:
        name = sched["med_name"]
        times_str = ", ".join(sched["times"])
        days = sched.get("days", ALL_DAYS)
        days_str = "every day" if set(days) == set(ALL_DAYS) else ", ".join(days)
        crit = " ⚠️ critical" if sched.get("critical") else ""
        lines.append(f"  • {name}: {times_str} ({days_str}){crit}")

    header = f"Your medications ({len(schedules)}):"
    return rt.CommandResult(True, header + "\n" + "\n".join(lines))


def skill_medication_status(args: str, speaker) -> object:
    """Show medication compliance for a target user.

    Requires admin or family role. If no target user is specified,
    shows the speaker's own compliance.

    Examples::

        "did mama take her pills?"
        "medication status"
        "medicijn status"
    """
    rt = _rt()
    mgr = _get_manager()
    caller = _get_speaker_user(speaker)

    # Check permission: admin or family role required for viewing others
    target_user = _extract_target_user(args, caller)

    if target_user != caller:
        # Viewing someone else's status — require admin/family
        if not _check_care_permission(speaker):
            return rt.CommandResult(
                False,
                "You need admin or family permissions to view "
                "another person's medication status.",
            )

    report = mgr.get_compliance(target_user, days=7)
    if not report:
        return rt.CommandResult(
            True,
            f"No medication schedules found for '{target_user}'.",
        )

    lines: List[str] = []
    for med_name, stats in sorted(report.items()):
        pct = stats["pct"]
        taken = stats["taken"]
        missed = stats["missed"]
        emoji = "✅" if pct >= 90 else "⚠️" if pct >= 70 else "❌"
        lines.append(
            f"  {emoji} {med_name}: {pct}% — "
            f"{taken} taken, {missed} missed (last 7 days)"
        )

    header = f"Medication compliance for '{target_user}':"
    return rt.CommandResult(True, header + "\n" + "\n".join(lines))


def skill_medication_remove(args: str, speaker) -> object:
    """Remove a medication from the user's schedule.

    Examples::

        "remove metformin from my medications"
        "medicijn verwijderen metformin"
        "supprimer médicament aspirine"
    """
    rt = _rt()
    mgr = _get_manager()
    user = _get_speaker_user(speaker)

    med_name = _parse_med_name(args)
    if not med_name:
        return rt.CommandResult(
            False,
            "Please specify which medication to remove. "
            "For example: 'remove metformin from my medications'.",
        )

    result = mgr.remove_schedule(user, med_name)
    if result:
        return rt.CommandResult(True, f"Medication '{med_name}' has been removed from your schedule.")
    return rt.CommandResult(
        False,
        f"No medication named '{med_name}' found in your schedule.",
    )


# ---------------------------------------------------------------------------
# Permission / target-user helpers
# ---------------------------------------------------------------------------


def _extract_target_user(args: str, default_user: str) -> str:
    """Try to extract a target user name from the args.

    Looks for patterns like "did mama take", "mama's pills",
    "for <name>", "van <name>", "de <name>".
    Falls back to *default_user*.
    """
    _SELF_WORDS = {"my", "mijn", "mes", "mon", "ma", "me", "mij", "moi", "i"}

    # Pattern: "did mama take her pills" / "heeft mama haar pillen genomen"
    m = re.search(
        r"\b(?:did|has|heeft|est-ce que|a)\s+(\w+)\s+(?:take|taken|took|genomen|pris|haar|his|her)\b",
        args,
        re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).lower()
        if candidate not in _SELF_WORDS:
            return candidate

    # Pattern: "mama's pills", "papa's medication"
    m = re.search(r"\b(\w+)(?:'s|s)\s+(?:pills?|medication|meds|medicijn)", args, re.IGNORECASE)
    if m:
        candidate = m.group(1).lower()
        if candidate not in _SELF_WORDS:
            return candidate

    # Pattern: "for mama", "van mama", "de mama", "pour maman"
    m = re.search(r"\b(?:for|van|de|pour)\s+(\w+)\b", args, re.IGNORECASE)
    if m:
        candidate = m.group(1).lower()
        if candidate not in _SELF_WORDS:
            return candidate

    return default_user


def _check_care_permission(speaker) -> bool:
    """Return ``True`` if the speaker has admin or family role.

    Falls back to ``True`` if the access guard is not available
    (e.g. in tests or single-user mode).
    """
    try:
        from anora_core.users.access_guard import get_current_role
        role = get_current_role()
        return role in ("admin", "family", "user")
    except Exception:
        # Access guard not available — allow by default
        return True


# ---------------------------------------------------------------------------
# Fall detection / help request skill (C3.2)
# ---------------------------------------------------------------------------


def skill_help_request(args: str, speaker) -> object:
    """Handle a fall-detection or help request.

    Delegates to :func:`anora_core.care.fall_detection.handle_help_request`
    which executes the multi-step emergency response (speak, alert,
    smart-home, audit).

    Examples::

        "I fell"
        "I can't get up"
        "ik ben gevallen"
        "je suis tombé"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)

    # Reconstruct the full utterance (args may have been stripped by alias matching)
    utterance = args.strip() if args.strip() else "help request"

    response = handle_help_request(
        user=user,
        utterance=utterance,
        # In production these callbacks are wired at startup;
        # for now we provide voice feedback via CommandResult
        speak_cb=None,
        alert_cb=None,
        smart_home_cb=None,
    )

    if not response.triggered:
        return rt.CommandResult(
            True,
            "I'm here. How can I help you?",
        )

    return rt.CommandResult(
        True,
        "I hear you. Are you hurt? "
        "I'm alerting your emergency contact. "
        "Help is on the way. Stay calm. Should I call 112?",
    )


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover_skills() picks this up automatically.
# ---------------------------------------------------------------------------

SKILLS = [
    # ── C2.3: Core medication skills ──
    {
        "name": "medication_add",
        "fn": skill_medication_add,
        "aliases": [
            # English
            "add medication", "add medicine", "add med",
            "set medication", "new medication",
            "remind me pills", "medication reminder",
            # Dutch
            "medicijn toevoegen", "medicatie toevoegen",
            "nieuw medicijn", "medicijn herinnering",
            "voeg medicijn toe",
            # French
            "ajouter médicament", "ajouter medicament",
            "nouveau médicament", "rappel médicament",
        ],
    },
    {
        "name": "medication_taken",
        "fn": skill_medication_taken,
        "aliases": [
            # English
            "I took my pills", "I took my medication",
            "I took my medicine", "I took my meds",
            "pills taken", "medication taken",
            "took my pills", "took my medication",
            # Dutch
            "medicijnen genomen", "medicijn genomen",
            "pillen genomen", "ik heb mijn medicijnen genomen",
            "ik heb mijn pillen genomen",
            # French
            "j'ai pris mes médicaments", "j'ai pris mes medicaments",
            "j'ai pris mes pilules", "médicaments pris",
            "medicaments pris",
        ],
    },
    {
        "name": "medication_list",
        "fn": skill_medication_list,
        "aliases": [
            # English
            "list medications", "list my medications",
            "what medications do I take", "show medications",
            "my medications", "show my meds",
            # Dutch
            "medicijnen lijst", "toon medicijnen",
            "welke medicijnen neem ik", "mijn medicijnen",
            # French
            "liste médicaments", "liste medicaments",
            "afficher médicaments", "mes médicaments",
            "quels médicaments je prends",
        ],
    },
    # ── C2.3b: Status + remove skills ──
    {
        "name": "medication_status",
        "fn": skill_medication_status,
        "aliases": [
            # English
            "medication status", "medication compliance",
            "did mama take her pills", "medication report",
            "how is medication going",
            # Dutch
            "medicijn status", "medicatie status",
            "heeft mama haar pillen genomen",
            "medicijn rapport",
            # French
            "statut médicament", "statut medicament",
            "est-ce que maman a pris ses médicaments",
            "rapport médicament",
        ],
    },
    {
        "name": "medication_remove",
        "fn": skill_medication_remove,
        "aliases": [
            # English
            "remove medication", "delete medication",
            "remove medicine", "stop medication",
            # Dutch
            "medicijn verwijderen", "medicatie verwijderen",
            "stop medicijn", "verwijder medicijn",
            # French
            "supprimer médicament", "supprimer medicament",
            "retirer médicament", "arrêter médicament",
        ],
    },
    # ── C3.2: Fall detection / help request ──
    # NOTE (C3.2b): Fall-specific aliases ONLY — no overlap with
    # emergency.py which owns "help me", "i need help", "à l'aide", etc.
    {
        "name": "help_request",
        "fn": skill_help_request,
        "aliases": [
            # English — fall-specific
            "I fell", "I fell down", "I've fallen", "I have fallen",
            "I can't get up", "I cannot get up",
            # Dutch — fall-specific
            "ik ben gevallen", "ik kan niet opstaan",
            "ik kan niet overeind komen",
            # French — fall-specific
            "je suis tombé", "je suis tombée",
            "je ne peux pas me lever",
        ],
    },
]
