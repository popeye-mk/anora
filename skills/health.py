"""Health vitals skills — log, query and trend vital signs.

Voice-driven vitals tracking that wraps
:class:`anora_core.health.vitals.VitalsTracker` and
:func:`anora_core.health.trends.analyze_trend`.

Skills
------
- **log_vital** — "my blood pressure is 130/85"
- **vital_history** — "what's my blood pressure trend?"
- **log_weight** — "I weigh 78 kilos" (shortcut)
- **add_appointment** — "doctor on March 15, bring blood results"
- **upcoming_appointments** — "when's my next appointment?"
- **take_a_break** — "remind me to take breaks every 2 hours"
"""

from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from anora_core.health.vitals import VitalsTracker, parse_vital_value
from anora_core.health.trends import analyze_trend, TrendReport
from anora_core.health.appointments import AppointmentManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Module-level VitalsTracker (lazy-loaded)
# ---------------------------------------------------------------------------

_tracker: Optional[VitalsTracker] = None

# ---------------------------------------------------------------------------
# Module-level AppointmentManager (lazy-loaded)
# ---------------------------------------------------------------------------

_appointment_mgr: Optional[AppointmentManager] = None


def set_vitals_tracker(trk: VitalsTracker) -> None:
    """Accept a startup-initialized VitalsTracker.

    Called from ``anora_core.runtime.startup`` so that health skills
    use a pre-configured instance.
    """
    global _tracker
    _tracker = trk


def set_appointment_manager(mgr: AppointmentManager) -> None:
    """Accept a startup-initialized AppointmentManager.

    Called from ``anora_core.runtime.startup`` so that appointment skills
    use a pre-configured instance.
    """
    global _appointment_mgr
    _appointment_mgr = mgr


def _get_tracker() -> VitalsTracker:
    """Return the module-level VitalsTracker, creating one if needed."""
    global _tracker
    if _tracker is None:
        logger.info("VitalsTracker not startup-initialized — creating default instance")
        _tracker = VitalsTracker()
    return _tracker


def _get_appointment_mgr() -> AppointmentManager:
    """Return the module-level AppointmentManager, creating one if needed."""
    global _appointment_mgr
    if _appointment_mgr is None:
        logger.info("AppointmentManager not startup-initialized — creating default instance")
        _appointment_mgr = AppointmentManager()
    return _appointment_mgr


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_speaker_user(speaker) -> str:
    """Extract user identifier from the speaker object."""
    if speaker is None:
        return "default"
    if hasattr(speaker, "user_id"):
        return speaker.user_id
    if hasattr(speaker, "name"):
        return speaker.name
    return "default"


# Vital type display names (EN)
_TYPE_DISPLAY = {
    "blood_pressure": "blood pressure",
    "weight": "weight",
    "heart_rate": "heart rate",
    "temperature": "temperature",
    "glucose": "glucose",
}

# Regex to detect which vital type is being asked about
_VITAL_TYPE_RE = re.compile(
    r"\b(blood\s*pressure|bloeddruk|tension\s*art[ée]rielle|"
    r"weight|gewicht|poids|"
    r"heart\s*rate|hartslag|rythme\s*cardiaque|"
    r"temperature|temperatuur|temp[ée]rature|"
    r"glucose|glycemie|bloedsuiker|glyc[ée]mie)\b",
    re.IGNORECASE,
)

_QUERY_TO_TYPE = {
    "blood pressure": "blood_pressure",
    "bloeddruk": "blood_pressure",
    "tension artérielle": "blood_pressure",
    "tension arterielle": "blood_pressure",
    "weight": "weight",
    "gewicht": "weight",
    "poids": "weight",
    "heart rate": "heart_rate",
    "hartslag": "heart_rate",
    "rythme cardiaque": "heart_rate",
    "temperature": "temperature",
    "temperatuur": "temperature",
    "température": "temperature",
    "glucose": "glucose",
    "glycemie": "glucose",
    "bloedsuiker": "glucose",
    "glycémie": "glucose",
}


def _detect_vital_type(text: str) -> Optional[str]:
    """Detect which vital type the user is asking about."""
    m = _VITAL_TYPE_RE.search(text)
    if m:
        raw = m.group(1).lower().strip()
        # Normalise whitespace
        raw = re.sub(r"\s+", " ", raw)
        return _QUERY_TO_TYPE.get(raw)
    return None


def _format_value(vital_type: str, values: dict) -> str:
    """Format a vital measurement for display."""
    if vital_type == "blood_pressure":
        return f"{values.get('systolic', '?')}/{values.get('diastolic', '?')}"
    if vital_type == "weight":
        return f"{values.get('kg', '?')} kg"
    if vital_type == "heart_rate":
        return f"{values.get('bpm', '?')} bpm"
    if vital_type == "temperature":
        return f"{values.get('celsius', '?')} °C"
    if vital_type == "glucose":
        return f"{values.get('mg_dl', '?')} mg/dl"
    return str(values)


# ---------------------------------------------------------------------------
# Structured health answer templates (E+2.1b)
# ---------------------------------------------------------------------------

# Next-step suggestions keyed by (vital_type, situation).
_NEXT_STEPS: Dict[str, Dict[str, str]] = {
    "blood_pressure": {
        "elevated": "Consider rest and recheck in 30 minutes.",
        "low": "Sit down, drink water, and recheck shortly.",
        "normal": "Keep monitoring regularly.",
        "rising": "Monitor closely; consult your doctor if the trend continues.",
        "falling": "Good progress. Keep it up.",
        "stable": "Stable. Continue current routine.",
    },
    "weight": {
        "significant_change": "Large change detected. Review diet and activity.",
        "rising": "Trending up. Consider reviewing diet and exercise.",
        "falling": "Trending down. Ensure adequate nutrition.",
        "stable": "Stable. Keep it up.",
        "normal": "Keep monitoring weekly.",
    },
    "heart_rate": {
        "elevated": "Rest and recheck. Seek help if symptoms occur.",
        "low": "If dizzy or faint, seek medical advice.",
        "normal": "Keep monitoring regularly.",
        "rising": "Monitor closely; could indicate stress or deconditioning.",
        "falling": "If asymptomatic, likely fine. Keep tracking.",
        "stable": "Stable. Continue current routine.",
    },
    "glucose": {
        "high": "Review recent meals. Consult your care provider if persistent.",
        "normal": "Keep monitoring as scheduled.",
        "rising": "Trending up. Review diet and medication timing.",
        "falling": "Trending down. Watch for hypoglycemia symptoms.",
        "stable": "Stable. Continue current management.",
    },
}


def _compute_comparison(
    vital_type: str,
    current_values: Dict[str, Any],
    history: List[Dict[str, Any]],
) -> Optional[str]:
    """Compare current value with the 7-day average of previous readings.

    Returns a human-readable comparison string or ``None`` if there is
    not enough previous data.
    """
    if len(history) < 2:
        return None

    # Collect entries from the last 7 days, excluding the most recent
    # (which is the current reading just logged).
    now = datetime.now()
    cutoff = now - timedelta(days=7)
    prev_entries = history[:-1]  # everything except current
    recent = []
    for e in prev_entries:
        try:
            ts = datetime.strptime(e["timestamp"], "%Y-%m-%dT%H:%M:%S")
        except (KeyError, ValueError):
            continue
        if ts >= cutoff:
            recent.append(e)

    if not recent:
        return None

    if vital_type == "blood_pressure":
        sys_vals = [e["values"]["systolic"] for e in recent if "systolic" in e.get("values", {})]
        dia_vals = [e["values"]["diastolic"] for e in recent if "diastolic" in e.get("values", {})]
        if not sys_vals:
            return None
        avg_sys = round(sum(sys_vals) / len(sys_vals))
        avg_dia = round(sum(dia_vals) / len(dia_vals)) if dia_vals else 0
        cur_sys = current_values.get("systolic", 0)
        cur_dia = current_values.get("diastolic", 0)
        delta_sys = cur_sys - avg_sys
        delta_dia = cur_dia - avg_dia
        return (
            f"Last week avg: {avg_sys}/{avg_dia}. "
            f"{delta_sys:+d} systolic, {delta_dia:+d} diastolic."
        )

    if vital_type == "weight":
        kg_vals = [e["values"]["kg"] for e in recent if "kg" in e.get("values", {})]
        if not kg_vals:
            return None
        avg_kg = round(sum(kg_vals) / len(kg_vals), 1)
        cur_kg = current_values.get("kg", 0)
        delta = round(cur_kg - avg_kg, 1)
        return f"Last week avg: {avg_kg} kg. {delta:+.1f} kg."

    if vital_type == "heart_rate":
        bpm_vals = [e["values"]["bpm"] for e in recent if "bpm" in e.get("values", {})]
        if not bpm_vals:
            return None
        avg_bpm = round(sum(bpm_vals) / len(bpm_vals))
        cur_bpm = current_values.get("bpm", 0)
        delta = cur_bpm - avg_bpm
        return f"Last week avg: {avg_bpm} bpm. {delta:+d} bpm."

    if vital_type == "glucose":
        mg_vals = [e["values"]["mg_dl"] for e in recent if "mg_dl" in e.get("values", {})]
        if not mg_vals:
            return None
        avg_mg = round(sum(mg_vals) / len(mg_vals), 1)
        cur_mg = current_values.get("mg_dl", 0)
        delta = round(cur_mg - avg_mg, 1)
        return f"Last week avg: {avg_mg} mg/dl. {delta:+.1f} mg/dl."

    return None


def _pick_next_step(vital_type: str, report: Optional[TrendReport]) -> str:
    """Choose the best next-step suggestion based on trend and warnings."""
    steps = _NEXT_STEPS.get(vital_type, {})
    if report and report.warning:
        # Map warning text to a step key
        w = report.warning.lower()
        if "elevated" in w or "high" in w:
            return steps.get("elevated", steps.get("high", ""))
        if "low" in w:
            return steps.get("low", "")
        if "significant" in w or "change" in w:
            return steps.get("significant_change", "")
    if report:
        return steps.get(report.direction, steps.get("normal", ""))
    return steps.get("normal", "")


def format_health_response(
    vital_type: str,
    current_values: Dict[str, Any],
    history: List[Dict[str, Any]],
) -> str:
    """Build a structured health answer: value -> comparison -> interpretation -> next step.

    Parameters
    ----------
    vital_type : str
        One of ``blood_pressure``, ``weight``, ``heart_rate``, ``glucose``.
    current_values : dict
        The measurement just taken, e.g. ``{"systolic": 142, "diastolic": 92}``.
    history : list[dict]
        Full recent history including the current reading (as returned
        by ``VitalsTracker.get_history``).

    Returns
    -------
    str
        Formatted multi-part response.
    """
    display_name = _TYPE_DISPLAY.get(vital_type, vital_type)
    current_display = _format_value(vital_type, current_values)

    parts: List[str] = []

    # 1. Current value
    parts.append(f"{display_name.capitalize()} today: {current_display}.")

    # 2. Comparison with previous
    comparison = _compute_comparison(vital_type, current_values, history)
    if comparison:
        parts.append(comparison)

    # 3. Trend interpretation
    report: Optional[TrendReport] = None
    if len(history) >= 2:
        try:
            report = analyze_trend(history, window_days=30)
            interpretation = report.direction.capitalize()
            if report.warning:
                interpretation += f" ({report.warning})"
            parts.append(interpretation + ".")
        except ValueError:
            pass

    # 4. Next step
    next_step = _pick_next_step(vital_type, report)
    if next_step:
        parts.append(next_step)

    return " ".join(parts)


# ---------------------------------------------------------------------------
# Skill functions
# ---------------------------------------------------------------------------


def skill_log_vital(args: str, speaker) -> object:
    """Log a vital measurement from natural language.

    Examples::

        "my blood pressure is 130/85"
        "I weigh 78 kilos"
        "heart rate 72 bpm"
        "temperature 37.5"
        "glucose 120 mg/dl"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)

    try:
        vital_type, value_dict = parse_vital_value(args)
    except ValueError:
        return rt.CommandResult(
            False,
            "I couldn't understand that vital measurement. "
            "Try something like '130/85' for blood pressure or '78 kg' for weight.",
        )

    tracker = _get_tracker()
    tracker.log_vital(user, vital_type, value_dict)

    display_name = _TYPE_DISPLAY.get(vital_type, vital_type)

    # Use structured template for supported types
    if vital_type in ("blood_pressure", "weight", "heart_rate", "glucose"):
        try:
            history = tracker.get_history(user, vital_type, days=30)
            msg = format_health_response(vital_type, value_dict, history)
            return rt.CommandResult(True, f"Logged {display_name}. {msg}")
        except Exception:
            pass

    # Fallback for temperature or if template fails
    display = _format_value(vital_type, value_dict)
    return rt.CommandResult(
        True,
        f"Logged {display_name}: {display}.",
    )


def skill_vital_history(args: str, speaker) -> object:
    """Show trend and history for a vital type.

    Examples::

        "what's my blood pressure trend?"
        "how's my weight this month?"
        "show heart rate history"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)
    tracker = _get_tracker()

    vital_type = _detect_vital_type(args)
    if not vital_type:
        return rt.CommandResult(
            False,
            "Which vital do you want to check? "
            "Try: blood pressure, weight, heart rate, temperature, or glucose.",
        )

    display_name = _TYPE_DISPLAY.get(vital_type, vital_type)
    history = tracker.get_history(user, vital_type, days=30)

    if not history:
        return rt.CommandResult(
            True,
            f"No {display_name} measurements recorded in the last 30 days.",
        )

    latest = history[-1]
    latest_values = latest.get("values", {})
    latest_display = _format_value(vital_type, latest_values)

    if len(history) < 2:
        return rt.CommandResult(
            True,
            f"Latest {display_name}: {latest_display}. "
            f"Need at least 2 readings for a trend.",
        )

    # Use structured template for supported types
    if vital_type in ("blood_pressure", "weight", "heart_rate", "glucose"):
        try:
            msg = format_health_response(vital_type, latest_values, history)
            return rt.CommandResult(
                True,
                f"{display_name.capitalize()} ({len(history)} readings, 30 days): {msg}",
            )
        except Exception:
            pass

    # Fallback for temperature or if template fails
    try:
        report = analyze_trend(history, window_days=30)
    except ValueError as exc:
        return rt.CommandResult(
            True,
            f"Latest {display_name}: {latest_display}. "
            f"Could not compute trend: {exc}",
        )

    parts = [
        f"{display_name.capitalize()} trend ({len(history)} readings, 30 days):",
        f"  Direction: {report.direction}",
        f"  Average: {report.average}",
        f"  Range: {report.min} – {report.max}",
        f"  Change: {report.change_pct:+.1f}%",
        f"  Latest: {latest_display}",
    ]
    if report.warning:
        parts.append(f"  ⚠ Warning: {report.warning}")

    return rt.CommandResult(True, "\n".join(parts))


def skill_log_weight(args: str, speaker) -> object:
    """Shortcut for logging weight.

    Examples::

        "I weigh 78 kilos"
        "78 kg"
        "172 lbs"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)
    tracker = _get_tracker()

    try:
        vital_type, value_dict = parse_vital_value(args)
    except ValueError:
        vital_type = None
        value_dict = {}

    # If parse_vital_value recognised something other than weight,
    # or failed entirely, try to extract a bare number as kg.
    if vital_type != "weight":
        m = re.search(r"(\d+(?:\.\d+)?)", args)
        if m:
            value_dict = {"kg": round(float(m.group(1)), 2)}
            vital_type = "weight"
        else:
            return rt.CommandResult(
                False,
                "I couldn't understand the weight. Try '78 kg' or '172 lbs'.",
            )

    tracker.log_vital(user, "weight", value_dict)

    # Use structured template
    try:
        history = tracker.get_history(user, "weight", days=30)
        msg = format_health_response("weight", value_dict, history)
        return rt.CommandResult(True, f"Logged weight. {msg}")
    except Exception:
        pass

    display = _format_value("weight", value_dict)
    return rt.CommandResult(True, f"Logged weight: {display}.")


# ---------------------------------------------------------------------------
# Appointment date parsers
# ---------------------------------------------------------------------------

# Month names (EN/NL/FR) → month number
_MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4,
    "may": 5, "june": 6, "july": 7, "august": 8,
    "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4,
    "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    # Dutch
    "januari": 1, "februari": 2, "maart": 3, "mei": 5, "juni": 6,
    "juli": 7, "augustus": 8, "oktober": 10, "décember": 12,
    # French
    "janvier": 1, "février": 2, "mars": 3, "avril": 4, "mai": 5,
    "juin": 6, "juillet": 7, "août": 8, "septembre": 9, "octobre": 10,
    "novembre": 11, "décembre": 12,
}

# Build month-name alternation for regex
_MONTH_NAMES_RE = "|".join(re.escape(k) for k in sorted(_MONTH_MAP.keys(), key=len, reverse=True))

# "March 15" or "15 March" or "march 15th" or "on March 15"
_DATE_RE = re.compile(
    rf"(?:on\s+)?(?:(\d{{1,2}})\s+({_MONTH_NAMES_RE})|({_MONTH_NAMES_RE})\s+(\d{{1,2}})(?:st|nd|rd|th)?)",
    re.IGNORECASE,
)


def _parse_appointment_date(text: str) -> Optional[datetime]:
    """Try to extract a date from natural language (month + day)."""
    m = _DATE_RE.search(text)
    if not m:
        return None
    # Try both capture groups — (day, word) and (word, day) patterns
    candidates = []
    if m.group(1) and m.group(2):
        candidates.append((m.group(1), m.group(2).lower()))
    if m.group(3) and m.group(4):
        candidates.append((m.group(4), m.group(3).lower()))
    # Also do a full scan for all matches
    for match in _DATE_RE.finditer(text):
        if match.group(1) and match.group(2):
            candidates.append((match.group(1), match.group(2).lower()))
        if match.group(3) and match.group(4):
            candidates.append((match.group(4), match.group(3).lower()))
    # Find the first candidate with a valid month name
    for day_str, month_str in candidates:
        month = _MONTH_MAP.get(month_str)
        if month is None:
            continue
        try:
            day = int(day_str)
        except ValueError:
            continue
        now = datetime.now()
        year = now.year
        candidate = datetime(year, month, day)
        if candidate < now:
            candidate = datetime(year + 1, month, day)
        return candidate
    return None


def _extract_prep_notes(text: str) -> str:
    """Extract prep notes from appointment text.

    Looks for patterns like 'bring ...', 'met ...', 'avec ...',
    'prepare ...', or text after a comma.
    """
    # After comma
    comma_idx = text.find(",")
    if comma_idx != -1:
        after = text[comma_idx + 1:].strip()
        if after:
            return after
    # "bring ..."
    m = re.search(r"\b(bring|take|prepare|met|avec|neem mee|meebrengen)\b\s+(.+)", text, re.IGNORECASE)
    if m:
        return m.group(0).strip()
    return ""


def _extract_description(text: str) -> str:
    """Extract the appointment description (the core subject)."""
    # Remove date portion
    cleaned = _DATE_RE.sub("", text).strip()
    # Remove prep notes portion (after comma)
    comma_idx = cleaned.find(",")
    if comma_idx != -1:
        cleaned = cleaned[:comma_idx].strip()
    # Remove leading "on" or common filler
    cleaned = re.sub(r"^(on|at|for|my|add|new|book|schedule|plan|afspraak|rendez-vous)\s+",
                     "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned or "Appointment"


# ---------------------------------------------------------------------------
# Appointment skill functions
# ---------------------------------------------------------------------------


def skill_add_appointment(args: str, speaker) -> object:
    """Add a health/personal appointment from natural language.

    Examples::

        "doctor on March 15, bring blood results"
        "dentist april 20"
        "tandarts op 5 mei, bloedresultaten meebrengen"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)

    date = _parse_appointment_date(args)
    if date is None:
        return rt.CommandResult(
            False,
            "I couldn't find a date. Try something like "
            "'doctor on March 15' or 'dentist april 20'.",
        )

    description = _extract_description(args)
    prep_notes = _extract_prep_notes(args)
    mgr = _get_appointment_mgr()
    apt_id = mgr.add(user, description, date, prep_notes)

    parts = [f"Appointment added: {description} on {date.strftime('%B %d, %Y')}."]
    if prep_notes:
        parts.append(f"Prep: {prep_notes}")
    return rt.CommandResult(True, " ".join(parts))


def skill_upcoming_appointments(args: str, speaker) -> object:
    """Show upcoming appointments.

    Examples::

        "when's my next appointment?"
        "upcoming appointments"
        "wat is mijn volgende afspraak?"
    """
    rt = _rt()
    user = _get_speaker_user(speaker)
    mgr = _get_appointment_mgr()
    upcoming = mgr.get_upcoming(user, days=30)

    if not upcoming:
        return rt.CommandResult(True, "No upcoming appointments in the next 30 days.")

    lines = [f"You have {len(upcoming)} upcoming appointment(s):"]
    for apt in upcoming:
        try:
            dt = datetime.strptime(apt["date"], "%Y-%m-%dT%H:%M:%S")
            date_str = dt.strftime("%B %d, %Y")
        except (ValueError, KeyError):
            date_str = apt.get("date", "?")
        desc = apt.get("description", "Appointment")
        line = f"  • {desc} — {date_str}"
        prep = apt.get("prep_notes", "")
        if prep:
            line += f" (Prep: {prep})"
        lines.append(line)

    return rt.CommandResult(True, "\n".join(lines))


def skill_take_a_break(args: str, speaker) -> object:
    """Set up recurring break reminders using the existing reminder system.

    Examples::

        "remind me to take breaks every 2 hours"
        "take a break every 90 minutes"
        "herinner me om pauze te nemen"
    """
    rt = _rt()
    from anora_core.workflow.task_management import reminder_add

    # Try to extract interval from args (default: 2 hours)
    interval_minutes = 120  # default
    m = re.search(r"(\d+)\s*(hour|hours|uur|heure|heures|h)\b", args, re.IGNORECASE)
    if m:
        interval_minutes = int(m.group(1)) * 60
    else:
        m = re.search(r"(\d+)\s*(minute|minutes|min|minuten|minuut)\b", args, re.IGNORECASE)
        if m:
            interval_minutes = int(m.group(1))

    # Clamp to reasonable range
    if interval_minutes < 15:
        interval_minutes = 15
    if interval_minutes > 480:
        interval_minutes = 480

    # Create break reminders throughout the day (08:00–20:00)
    now = datetime.now()
    start_hour = max(now.hour, 8)
    added = 0
    current_minutes = start_hour * 60
    end_minutes = 20 * 60  # 20:00
    while current_minutes < end_minutes:
        hh = current_minutes // 60
        mm = current_minutes % 60
        hhmm = f"{hh:02d}:{mm:02d}"
        ok, _ = reminder_add(hhmm, "Time to take a break! Stand up, stretch, and rest your eyes.")
        if ok:
            added += 1
        current_minutes += interval_minutes

    if added == 0:
        return rt.CommandResult(
            False,
            "Could not set up break reminders. It may be too late in the day.",
        )

    interval_str = (
        f"{interval_minutes // 60}h{interval_minutes % 60:02d}m"
        if interval_minutes >= 60
        else f"{interval_minutes} minutes"
    )
    return rt.CommandResult(
        True,
        f"Break reminders set! {added} reminder(s) every {interval_str} between now and 20:00.",
    )


# ---------------------------------------------------------------------------
# SKILLS list — auto_discover picks this up
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "log_vital",
        "fn": skill_log_vital,
        "aliases": [
            # English
            "my blood pressure is", "blood pressure",
            "log vital", "log vitals", "record vital",
            "heart rate", "my heart rate is",
            "temperature is", "my temperature is",
            "body temperature", "glucose", "my glucose is", "blood sugar",
            # Dutch
            "mijn bloeddruk is", "bloeddruk",
            "vitaal loggen", "meting vastleggen",
            "mijn hartslag is", "hartslag",
            "mijn temperatuur is", "lichaamstemperatuur",
            "mijn bloedsuiker is", "bloedsuiker",
            "glycemie",
            # French
            "ma tension est", "tension artérielle",
            "enregistrer signe vital",
            "mon rythme cardiaque est", "rythme cardiaque",
            "ma température est", "température corporelle",
            "ma glycémie est", "glycémie",
            # NOTE: bare "température" removed (collided with set_temperature);
            # replaced with "température corporelle" for body temp context
        ],
    },
    {
        "name": "vital_history",
        "fn": skill_vital_history,
        "aliases": [
            # English
            "blood pressure trend", "blood pressure history",
            "weight trend", "weight history",
            "heart rate trend", "heart rate history",
            "vital trend", "vital history", "vitals trend",
            "how is my blood pressure", "how's my blood pressure",
            "how is my weight", "how's my weight",
            "how is my heart rate", "how's my heart rate",
            # Dutch
            "bloeddruk trend", "bloeddruk geschiedenis", "bloeddruktrend",
            "gewicht trend", "gewicht geschiedenis", "gewichtstrend",
            "hartslag trend", "hartslagtrend", "hoe is mijn bloeddruk",
            "hoe is mijn gewicht", "hoe is mijn hartslag",
            "hoe is mijn gewichtstrend",
            # French
            "tendance tension", "historique tension",
            "tendance poids", "historique poids",
            "tendance rythme cardiaque",
            "comment est ma tension",
            "comment est mon poids",
        ],
    },
    {
        "name": "log_weight",
        "fn": skill_log_weight,
        "aliases": [
            # English
            "I weigh", "my weight is", "log weight",
            "record weight",
            # Dutch
            "ik weeg", "mijn gewicht is", "gewicht loggen",
            # French
            "je pèse", "mon poids est", "enregistrer poids",
        ],
    },
    {
        "name": "add_appointment",
        "fn": skill_add_appointment,
        "aliases": [
            # English
            "add appointment", "new appointment", "book appointment",
            "schedule appointment", "doctor appointment",
            "doctor on", "dentist on", "dentist appointment",
            # Dutch
            "afspraak toevoegen", "nieuwe afspraak",
            "afspraak maken", "dokter afspraak",
            "tandarts afspraak",
            # French
            "ajouter rendez-vous", "nouveau rendez-vous",
            "prendre rendez-vous", "rendez-vous médecin",
            "rendez-vous dentiste",
        ],
    },
    {
        "name": "upcoming_appointments",
        "fn": skill_upcoming_appointments,
        "aliases": [
            # English
            "upcoming appointments", "next appointment",
            "when is my next appointment",
            "when's my next appointment",
            "my appointments", "show appointments",
            "my appointment", "time of my appointment",
            "what time is my appointment",
            # Dutch
            "volgende afspraak", "komende afspraken",
            "wanneer is mijn volgende afspraak",
            "mijn afspraken", "toon afspraken",
            # French
            "prochain rendez-vous", "prochains rendez-vous",
            "quand est mon prochain rendez-vous",
            "mes rendez-vous", "afficher rendez-vous",
        ],
    },
    {
        "name": "take_a_break",
        "fn": skill_take_a_break,
        "aliases": [
            # English
            "take a break", "break reminder", "break reminders",
            "remind me to take breaks",
            "remind me to take a break",
            "stretch reminder",
            # Dutch
            "neem een pauze", "pauze herinnering",
            "herinner me om pauze te nemen",
            "pauze nemen",
            # French
            "prendre une pause", "rappel de pause",
            "rappelle-moi de faire une pause",
            "faire une pause",
        ],
    },
]
