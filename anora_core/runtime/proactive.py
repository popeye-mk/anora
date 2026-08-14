"""Proactive intelligence — mode filtering, deduplication, quiet hours, trilingual.

Hardens all proactive output channels (daily brief, safety alerts, health
reminders, Belgian life updates, network warnings) with four cross-cutting
concerns:

1. **User mode filtering** — ``essential`` users receive only critical alerts;
   ``full`` users receive everything.
2. **Trilingual templates** — every proactive message has EN/NL/FR variants.
3. **Deduplication** — each alert type is tracked in
   ``data/runtime/proactive_state.json``; the same alert is not re-sent
   within its cooldown period.
4. **Quiet hours** — no proactive output during the configured quiet window
   (default 22:00–07:00) unless the alert is critical.

Configuration keys (anora_config.json)
--------------------------------------
proactive_user_mode          – str, ``"full"`` or ``"essential"`` (default ``"full"``)
proactive_quiet_hours_start  – int, hour 0-23 (default 22)
proactive_quiet_hours_end    – int, hour 0-23 (default 7)
proactive_default_cooldown   – int, seconds (default 3600 = 1 hour)
"""

import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Alert categories and their properties
# ---------------------------------------------------------------------------

# Which alert types are allowed for "essential" mode users.
# Everything else is "full" mode only.
ESSENTIAL_ALERT_TYPES = frozenset({
    "safety_alert",
    "emergency",
    "medication_reminder",
    "guardian_alert",
    "authority_impersonation",
    "financial_risk_high",
})

# Default cooldown per alert type (seconds).  Overridable per-type.
DEFAULT_COOLDOWNS: Dict[str, int] = {
    "daily_brief": 86400,           # once per day
    "safety_alert": 300,            # 5 minutes
    "medication_reminder": 900,     # 15 minutes
    "garbage_reminder": 86400,      # once per day
    "tax_reminder": 86400,          # once per day
    "energy_contract_reminder": 86400,
    "network_warning": 600,         # 10 minutes
    "guardian_alert": 300,          # 5 minutes
    "appointment_reminder": 3600,   # 1 hour
    "belgian_date_reminder": 86400, # once per day
    "emergency": 0,                 # never deduplicate emergencies
}


# ---------------------------------------------------------------------------
# Trilingual message templates
# ---------------------------------------------------------------------------

PROACTIVE_TEMPLATES: Dict[str, Dict[str, str]] = {
    # Daily brief greetings
    "good_morning": {
        "en": "Good morning",
        "nl": "Goedemorgen",
        "fr": "Bonjour",
    },
    "good_afternoon": {
        "en": "Good afternoon",
        "nl": "Goedemiddag",
        "fr": "Bon après-midi",
    },
    "good_evening": {
        "en": "Good evening",
        "nl": "Goedenavond",
        "fr": "Bonsoir",
    },
    # Daily brief body
    "brief_tasks_reminders": {
        "en": "{greeting}! You have {task_count} pending {task_label} and {reminder_count} active {reminder_label}.",
        "nl": "{greeting}! Je hebt {task_count} openstaande {task_label} en {reminder_count} actieve {reminder_label}.",
        "fr": "{greeting} ! Vous avez {task_count} {task_label} en attente et {reminder_count} {reminder_label} actifs.",
    },
    "brief_due_soon": {
        "en": "{count} {label} due within the next 24 hours.",
        "nl": "{count} {label} vervallen binnen 24 uur.",
        "fr": "{count} {label} à échéance dans les 24 heures.",
    },
    "brief_last_session": {
        "en": "Last session: {summary}",
        "nl": "Laatste sessie: {summary}",
        "fr": "Dernière session : {summary}",
    },
    "brief_upcoming_dates_single": {
        "en": "Heads up: {dates} is coming up this week.",
        "nl": "Let op: {dates} komt eraan deze week.",
        "fr": "Attention : {dates} arrive cette semaine.",
    },
    "brief_upcoming_dates_multi": {
        "en": "Heads up: {dates} are coming up this week.",
        "nl": "Let op: {dates} komen eraan deze week.",
        "fr": "Attention : {dates} arrivent cette semaine.",
    },
    "brief_top_topics": {
        "en": "Your most frequent topics lately: {topics}.",
        "nl": "Je meest besproken onderwerpen: {topics}.",
        "fr": "Vos sujets les plus fréquents : {topics}.",
    },
    # Task labels
    "task_singular": {"en": "task", "nl": "taak", "fr": "tâche"},
    "task_plural": {"en": "tasks", "nl": "taken", "fr": "tâches"},
    "reminder_singular": {"en": "reminder", "nl": "herinnering", "fr": "rappel"},
    "reminder_plural": {"en": "reminders", "nl": "herinneringen", "fr": "rappels"},
    # Safety alerts
    "safety_network_threat": {
        "en": "⚠️ Network threat detected: {details}",
        "nl": "⚠️ Netwerkbedreiging gedetecteerd: {details}",
        "fr": "⚠️ Menace réseau détectée : {details}",
    },
    "safety_new_device": {
        "en": "New device detected on your network: {details}",
        "nl": "Nieuw apparaat gedetecteerd op je netwerk: {details}",
        "fr": "Nouvel appareil détecté sur votre réseau : {details}",
    },
    # Quiet hours suppression
    "quiet_hours_suppressed": {
        "en": "Alert suppressed during quiet hours: {alert_type}",
        "nl": "Melding onderdrukt tijdens stille uren: {alert_type}",
        "fr": "Alerte supprimée pendant les heures calmes : {alert_type}",
    },
}


def get_template(key: str, lang: str = "en", **kwargs: Any) -> str:
    """Retrieve a trilingual template and format it with kwargs.

    Parameters
    ----------
    key : str
        Template key from :data:`PROACTIVE_TEMPLATES`.
    lang : str
        Language code: ``"en"``, ``"nl"``, or ``"fr"``.
    **kwargs
        Format arguments for the template string.

    Returns
    -------
    str
        Formatted message, falling back to English if lang not found.
    """
    templates = PROACTIVE_TEMPLATES.get(key, {})
    template = templates.get(lang, templates.get("en", ""))
    if not template:
        return ""
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        return template


# ---------------------------------------------------------------------------
# Proactive state persistence (deduplication)
# ---------------------------------------------------------------------------

def _state_path() -> str:
    """Return the path to the proactive state file."""
    try:
        from anora import CFG
        from anora_core.utils import data_path
        return data_path(CFG.get("proactive_state_file", "data/runtime/proactive_state.json"))
    except Exception:
        return os.path.join("data", "runtime", "proactive_state.json")


def load_proactive_state() -> Dict[str, Any]:
    """Load the proactive deduplication state."""
    path = _state_path()
    if not os.path.isfile(path):
        return {"last_sent": {}}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"last_sent": {}}
        if "last_sent" not in data:
            data["last_sent"] = {}
        return data
    except (json.JSONDecodeError, OSError):
        return {"last_sent": {}}


def save_proactive_state(state: Dict[str, Any]) -> None:
    """Persist the proactive deduplication state."""
    path = _state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2)
    os.replace(tmp, path)


def record_alert_sent(alert_type: str, *, state: Optional[Dict] = None) -> Dict[str, Any]:
    """Record that an alert of *alert_type* was just sent.

    Returns the updated state dict.
    """
    if state is None:
        state = load_proactive_state()
    state["last_sent"][alert_type] = datetime.now().isoformat()
    save_proactive_state(state)
    return state


# ---------------------------------------------------------------------------
# Deduplication check
# ---------------------------------------------------------------------------

def is_duplicate_alert(
    alert_type: str,
    *,
    cooldown_seconds: Optional[int] = None,
    state: Optional[Dict] = None,
    now: Optional[datetime] = None,
) -> bool:
    """Check whether *alert_type* was sent within its cooldown window.

    Parameters
    ----------
    alert_type : str
        The alert category (e.g. ``"daily_brief"``, ``"safety_alert"``).
    cooldown_seconds : int, optional
        Override the default cooldown for this type.
    state : dict, optional
        Pre-loaded state (avoids re-reading the file).
    now : datetime, optional
        Override "now" for testing.

    Returns
    -------
    bool
        ``True`` if the alert should be suppressed (duplicate).
    """
    if cooldown_seconds is None:
        try:
            from anora import CFG
            cooldown_seconds = CFG.get("proactive_default_cooldown", 3600)
        except Exception:
            cooldown_seconds = DEFAULT_COOLDOWNS.get(alert_type, 3600)
    else:
        pass  # caller-provided

    # Use type-specific cooldown if available and no override
    if cooldown_seconds == 3600 and alert_type in DEFAULT_COOLDOWNS:
        cooldown_seconds = DEFAULT_COOLDOWNS[alert_type]

    # Emergencies are never deduplicated
    if cooldown_seconds == 0:
        return False

    if state is None:
        state = load_proactive_state()

    last_sent_str = state.get("last_sent", {}).get(alert_type)
    if not last_sent_str:
        return False

    if now is None:
        now = datetime.now()

    try:
        last_sent = datetime.fromisoformat(last_sent_str)
        elapsed = (now - last_sent).total_seconds()
        return elapsed < cooldown_seconds
    except (ValueError, TypeError):
        return False


# ---------------------------------------------------------------------------
# User mode filtering
# ---------------------------------------------------------------------------

def is_allowed_for_user_mode(
    alert_type: str,
    user_mode: str = "full",
) -> bool:
    """Check whether *alert_type* is allowed for the given user mode.

    Parameters
    ----------
    alert_type : str
        The alert category.
    user_mode : str
        ``"full"`` (all alerts) or ``"essential"`` (critical only).

    Returns
    -------
    bool
        ``True`` if the alert should be delivered.
    """
    if user_mode == "full":
        return True
    # Essential mode: only critical alert types
    return alert_type in ESSENTIAL_ALERT_TYPES


# ---------------------------------------------------------------------------
# Quiet hours check
# ---------------------------------------------------------------------------

def is_quiet_hours(
    *,
    now: Optional[datetime] = None,
    start_hour: Optional[int] = None,
    end_hour: Optional[int] = None,
) -> bool:
    """Check whether the current time falls within the quiet hours window.

    Parameters
    ----------
    now : datetime, optional
        Override "now" for testing.
    start_hour : int, optional
        Hour (0-23) when quiet hours begin (default: config or 22).
    end_hour : int, optional
        Hour (0-23) when quiet hours end (default: config or 7).

    Returns
    -------
    bool
        ``True`` if currently in quiet hours.
    """
    if now is None:
        now = datetime.now()

    if start_hour is None or end_hour is None:
        try:
            from anora import CFG
            if start_hour is None:
                start_hour = int(CFG.get("proactive_quiet_hours_start", 22))
            if end_hour is None:
                end_hour = int(CFG.get("proactive_quiet_hours_end", 7))
        except Exception:
            if start_hour is None:
                start_hour = 22
            if end_hour is None:
                end_hour = 7

    hour = now.hour

    if start_hour > end_hour:
        # Wraps midnight: e.g. 22:00 → 07:00
        return hour >= start_hour or hour < end_hour
    elif start_hour < end_hour:
        # Same-day window: e.g. 13:00 → 15:00
        return start_hour <= hour < end_hour
    else:
        # start == end → no quiet hours
        return False


# ---------------------------------------------------------------------------
# Unified proactive gate
# ---------------------------------------------------------------------------

def should_deliver_alert(
    alert_type: str,
    *,
    user_mode: str = "full",
    is_critical: bool = False,
    cooldown_seconds: Optional[int] = None,
    now: Optional[datetime] = None,
    state: Optional[Dict] = None,
    quiet_start: Optional[int] = None,
    quiet_end: Optional[int] = None,
) -> Dict[str, Any]:
    """Unified gate: check mode, dedup, and quiet hours for a proactive alert.

    Parameters
    ----------
    alert_type : str
        The alert category.
    user_mode : str
        ``"full"`` or ``"essential"``.
    is_critical : bool
        If ``True``, bypasses quiet hours (but not dedup or mode filter).
    cooldown_seconds : int, optional
        Override cooldown for dedup check.
    now : datetime, optional
        Override "now" for testing.
    state : dict, optional
        Pre-loaded proactive state.
    quiet_start : int, optional
        Quiet hours start hour.
    quiet_end : int, optional
        Quiet hours end hour.

    Returns
    -------
    dict
        ``{"deliver": bool, "reason": str}``
    """
    # 1. Mode filter
    if not is_allowed_for_user_mode(alert_type, user_mode):
        return {"deliver": False, "reason": "mode_filtered"}

    # 2. Deduplication
    if is_duplicate_alert(alert_type, cooldown_seconds=cooldown_seconds,
                          state=state, now=now):
        return {"deliver": False, "reason": "duplicate"}

    # 3. Quiet hours (critical alerts bypass)
    if not is_critical and is_quiet_hours(now=now, start_hour=quiet_start,
                                          end_hour=quiet_end):
        return {"deliver": False, "reason": "quiet_hours"}

    return {"deliver": True, "reason": "ok"}


# ---------------------------------------------------------------------------
# Language detection helper
# ---------------------------------------------------------------------------

def detect_proactive_language() -> str:
    """Detect the current language for proactive messages.

    Returns ``"en"``, ``"nl"``, or ``"fr"``.
    """
    try:
        from anora import CFG
        lang_name = str(CFG.get("speech_language", "english")).lower()
        if "dutch" in lang_name or "nl" in lang_name:
            return "nl"
        if "french" in lang_name or "fr" in lang_name:
            return "fr"
    except Exception:
        pass
    return "en"


# ---------------------------------------------------------------------------
# Trilingual daily brief builder
# ---------------------------------------------------------------------------

def build_trilingual_greeting(lang: str = "en") -> str:
    """Return a time-of-day greeting in the specified language."""
    hour = datetime.now().hour
    if hour < 12:
        key = "good_morning"
    elif hour < 18:
        key = "good_afternoon"
    else:
        key = "good_evening"
    return get_template(key, lang)
