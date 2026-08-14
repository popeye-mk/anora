"""Check-in schedule management for elderly care.

Manages daily check-in calls — each user (e.g. "oma") gets a scheduled
greeting at a fixed time.  If the user does not respond, escalation
contacts are available for downstream alerting (C1.2).

State is persisted to ``data/runtime/checkin_state.json`` by default.

Usage::

    mgr = CheckInManager()
    mgr.add_schedule("oma", "09:00", "Good morning Oma, how are you?",
                      "en", ["jan@example.com"])
    mgr.record_response("oma", "2026-04-08T09:12:34")
    mgr.list_schedules()
"""

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_STATE_PATH = os.path.join("data", "runtime", "checkin_state.json")
_DEFAULT_CONTACTS_PATH = os.path.join("data", "runtime", "emergency_contacts.json")

# HH:MM validation — 00:00 through 23:59
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# Greeting window — how many minutes around scheduled time to fire greeting
_GREETING_WINDOW_MINUTES = 5


@dataclass
class MissedCheckIn:
    """Represents a missed check-in with escalation level."""
    user: str
    scheduled_time: str
    minutes_overdue: int
    escalation_level: int  # 1-4
    escalation_contacts: List[str]


class CheckInManager:
    """Core schedule manager for daily elderly-care check-ins.

    Parameters
    ----------
    state_path : str
        Path to the JSON file that persists schedules and responses.
        Relative paths are resolved from the project root (``BASE_DIR``).
    contacts_path : str
        Path to the emergency-contacts JSON file.  Reserved for future
        escalation integration (C1.2); not actively read in this version.
    """

    def __init__(
        self,
        state_path: str = _DEFAULT_STATE_PATH,
        contacts_path: str = _DEFAULT_CONTACTS_PATH,
    ) -> None:
        self._state_path = self._resolve(state_path)
        self._contacts_path = self._resolve(contacts_path)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Path resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(path: str) -> str:
        """Resolve *path* relative to the project base directory."""
        if os.path.isabs(path):
            return path
        # BASE_DIR = two levels up from this file (anora_core/care/checkin.py)
        base = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(base, path)

    # ------------------------------------------------------------------
    # State I/O (atomic write)
    # ------------------------------------------------------------------

    def _load_state(self) -> Dict[str, Any]:
        """Load persisted state; return empty skeleton on any error."""
        try:
            with open(self._state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                # Ensure expected top-level keys exist
                data.setdefault("schedules", {})
                data.setdefault("responses", {})
                return data
        except Exception:
            return {"schedules": {}, "responses": {}}

    def _save_state(self, data: Dict[str, Any]) -> None:
        """Persist *data* atomically (write-tmp then replace)."""
        os.makedirs(os.path.dirname(self._state_path), exist_ok=True)
        tmp = self._state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self._state_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_schedule(
        self,
        user: str,
        time_str: str,
        greeting: str,
        language: str = "en",
        escalation_contacts: Optional[List[str]] = None,
    ) -> bool:
        """Add (or overwrite) a daily check-in schedule for *user*.

        Parameters
        ----------
        user : str
            Unique user identifier (normalised to lowercase).
        time_str : str
            Daily check-in time in ``HH:MM`` format (24-hour clock).
        greeting : str
            The spoken/displayed greeting text.
        language : str
            Language code for the greeting (e.g. ``"en"``, ``"nl"``).
        escalation_contacts : list[str] | None
            Email addresses (or phone numbers) to alert on missed check-in.

        Returns
        -------
        bool
            ``True`` on success.

        Raises
        ------
        ValueError
            If *time_str* is not a valid ``HH:MM`` string.
        """
        if not _TIME_RE.match(time_str):
            raise ValueError(
                f"Invalid time format '{time_str}'; expected HH:MM (00:00–23:59)"
            )

        key = user.strip().lower()
        if not key:
            raise ValueError("User name must not be empty")

        with self._lock:
            state = self._load_state()
            state["schedules"][key] = {
                "user": key,
                "time": time_str,
                "greeting": greeting,
                "language": language,
                "escalation_contacts": list(escalation_contacts or []),
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self._save_state(state)
        return True

    def remove_schedule(self, user: str) -> bool:
        """Remove the check-in schedule for *user*.

        Returns ``True`` if the schedule existed and was removed,
        ``False`` if no schedule was found for *user*.
        """
        key = user.strip().lower()
        with self._lock:
            state = self._load_state()
            if key not in state["schedules"]:
                return False
            del state["schedules"][key]
            # Also clean up any response history for this user
            state["responses"].pop(key, None)
            self._save_state(state)
        return True

    def list_schedules(self) -> List[Dict[str, Any]]:
        """Return all configured check-in schedules as a list of dicts."""
        state = self._load_state()
        return list(state.get("schedules", {}).values())

    def record_response(self, user: str, timestamp: str) -> bool:
        """Record that *user* responded at *timestamp*.

        Parameters
        ----------
        user : str
            The user who responded.
        timestamp : str
            ISO-8601 datetime string (e.g. ``"2026-04-08T09:12:34"``).
            The date portion (``YYYY-MM-DD``) is extracted automatically.

        Returns
        -------
        bool
            ``True`` if the user has a configured schedule (response recorded),
            ``False`` otherwise (response still recorded for safety, but
            indicates a potential misconfiguration).
        """
        key = user.strip().lower()
        # Extract date portion from ISO timestamp
        date_str = timestamp[:10]  # "YYYY-MM-DD"

        with self._lock:
            state = self._load_state()
            has_schedule = key in state.get("schedules", {})

            if key not in state["responses"]:
                state["responses"][key] = {}
            state["responses"][key][date_str] = timestamp

            self._save_state(state)
        return has_schedule

    def get_response(self, user: str, date_str: str) -> Optional[str]:
        """Return the response timestamp for *user* on *date_str*, or ``None``.

        Parameters
        ----------
        user : str
            The user to look up.
        date_str : str
            Date in ``YYYY-MM-DD`` format.
        """
        key = user.strip().lower()
        state = self._load_state()
        return state.get("responses", {}).get(key, {}).get(date_str)

    # ------------------------------------------------------------------
    # Missed check-in escalation (C1.1b)
    # ------------------------------------------------------------------

    def check_missed(self, now: datetime) -> List[MissedCheckIn]:
        """Return a list of :class:`MissedCheckIn` for every user who has
        not responded today and whose scheduled time has already passed.

        Escalation levels:

        * **Level 1** (0–30 min overdue): repeat the greeting.
        * **Level 2** (30–60 min): louder prompt — *"Please respond"*.
        * **Level 3** (60–90 min): *"I'm going to alert your family"*.
        * **Level 4** (90+ min): email escalation contact.

        Parameters
        ----------
        now : datetime
            The current wall-clock time (naive or tz-aware — only the
            date and time-of-day components are used).

        Returns
        -------
        list[MissedCheckIn]
            One entry per overdue user, sorted by ``minutes_overdue``
            descending (most urgent first).  Empty list if everyone
            has responded or no schedules are due yet.
        """
        state = self._load_state()
        date_str = now.strftime("%Y-%m-%d")
        results: List[MissedCheckIn] = []

        for key, sched in state.get("schedules", {}).items():
            # Already responded today?
            if state.get("responses", {}).get(key, {}).get(date_str):
                continue

            # Parse scheduled time
            sched_time_str = sched.get("time", "")
            match = _TIME_RE.match(sched_time_str)
            if not match:
                continue
            sched_hour, sched_min = int(match.group(1)), int(match.group(2))
            scheduled_dt = now.replace(
                hour=sched_hour, minute=sched_min, second=0, microsecond=0,
            )

            # Not yet due
            if now < scheduled_dt:
                continue

            delta = now - scheduled_dt
            minutes_overdue = int(delta.total_seconds() // 60)

            # Determine escalation level
            if minutes_overdue >= 90:
                level = 4
            elif minutes_overdue >= 60:
                level = 3
            elif minutes_overdue >= 30:
                level = 2
            else:
                level = 1

            results.append(MissedCheckIn(
                user=key,
                scheduled_time=sched_time_str,
                minutes_overdue=minutes_overdue,
                escalation_level=level,
                escalation_contacts=list(sched.get("escalation_contacts", [])),
            ))

        # Most urgent first
        results.sort(key=lambda m: m.minutes_overdue, reverse=True)
        return results

    # ------------------------------------------------------------------
    # Greeting retrieval (C1.1b)
    # ------------------------------------------------------------------

    def get_greeting(self, user: str, now: datetime) -> Optional[str]:
        """Return the greeting text for *user* if *now* falls within the
        greeting window (±5 minutes of the scheduled time).

        Parameters
        ----------
        user : str
            The user to look up (case-insensitive).
        now : datetime
            The current wall-clock time.

        Returns
        -------
        str or None
            The greeting text if within the window, ``None`` otherwise
            (including when the user has no schedule).
        """
        key = user.strip().lower()
        state = self._load_state()
        sched = state.get("schedules", {}).get(key)
        if sched is None:
            return None

        sched_time_str = sched.get("time", "")
        match = _TIME_RE.match(sched_time_str)
        if not match:
            return None

        sched_hour, sched_min = int(match.group(1)), int(match.group(2))
        scheduled_dt = now.replace(
            hour=sched_hour, minute=sched_min, second=0, microsecond=0,
        )

        delta = abs((now - scheduled_dt).total_seconds())
        if delta <= _GREETING_WINDOW_MINUTES * 60:
            return sched.get("greeting")
        return None


# ---------------------------------------------------------------------------
# Trigger phrases for response detection (C1.2)
# ---------------------------------------------------------------------------

RESPONSE_TRIGGER_PHRASES: List[str] = [
    "i'm fine",
    "i'm here",
    "goed",
    "ça va",
    "ik ben er",
    "hier ben ik",
]

# Escalation messages per level (spoken via speak_cb)
_ESCALATION_MESSAGES: Dict[int, str] = {
    1: "{greeting}",
    2: "{user}, please respond. Are you okay?",
    3: "{user}, I'm going to alert your family if you don't respond soon.",
}


# ---------------------------------------------------------------------------
# Poll function — called every cycle from the background loop (C1.2)
# ---------------------------------------------------------------------------

def check_in_poll(
    mgr: CheckInManager,
    *,
    speak_cb: Optional[Callable[[str], Any]] = None,
    send_alert_cb: Optional[Callable[[dict], Any]] = None,
    audit_cb: Optional[Callable[[dict], Any]] = None,
    now: Optional[datetime] = None,
) -> List[MissedCheckIn]:
    """Run one check-in poll cycle.

    For each user with a missed check-in:

    * **Level 1–3**: call *speak_cb* with an appropriate escalation message.
    * **Level 4**: call *send_alert_cb* to email escalation contacts.

    Parameters
    ----------
    mgr : CheckInManager
        The manager instance holding schedules and responses.
    speak_cb : callable or None
        ``speak_cb(text)`` — used for level 1–3 voice prompts.
    send_alert_cb : callable or None
        ``send_alert_cb(event_dict)`` — used for level 4 email escalation.
    audit_cb : callable or None
        ``audit_cb(event_dict)`` — audit logging callback.
    now : datetime or None
        Override for the current time (useful for testing).  Defaults to
        ``datetime.now()``.

    Returns
    -------
    list[MissedCheckIn]
        The missed check-ins that were processed (may be empty).
    """
    if now is None:
        now = datetime.now()

    missed = mgr.check_missed(now)
    if not missed:
        return []

    for m in missed:
        # Retrieve the greeting for context
        state = mgr._load_state()
        sched = state.get("schedules", {}).get(m.user, {})
        greeting = sched.get("greeting", f"Hello {m.user}, are you there?")

        if m.escalation_level <= 3:
            # Voice prompt
            template = _ESCALATION_MESSAGES.get(m.escalation_level, greeting)
            message = template.format(user=m.user, greeting=greeting)
            if speak_cb:
                try:
                    speak_cb(message)
                except Exception as exc:
                    logger.error("check_in_poll speak_cb error: %s", exc)
            if audit_cb:
                try:
                    audit_cb({
                        "type": "checkin_escalation",
                        "user": m.user,
                        "level": m.escalation_level,
                        "minutes_overdue": m.minutes_overdue,
                        "message": message,
                    })
                except Exception:
                    pass
        else:
            # Level 4 — email escalation
            alert_event = {
                "type": "checkin_missed_level4",
                "user": m.user,
                "scheduled_time": m.scheduled_time,
                "minutes_overdue": m.minutes_overdue,
                "escalation_contacts": m.escalation_contacts,
            }
            if send_alert_cb:
                try:
                    send_alert_cb(alert_event)
                except Exception as exc:
                    logger.error("check_in_poll send_alert_cb error: %s", exc)
            if audit_cb:
                try:
                    audit_cb({
                        "type": "checkin_escalation",
                        "user": m.user,
                        "level": 4,
                        "minutes_overdue": m.minutes_overdue,
                        "contacts": m.escalation_contacts,
                    })
                except Exception:
                    pass

    return missed


# ---------------------------------------------------------------------------
# Background poll loop (C1.2)
# ---------------------------------------------------------------------------

def check_in_poll_loop(
    mgr: CheckInManager,
    stop_event: threading.Event,
    *,
    speak_cb: Optional[Callable[[str], Any]] = None,
    send_alert_cb: Optional[Callable[[dict], Any]] = None,
    audit_cb: Optional[Callable[[dict], Any]] = None,
    interval_seconds: float = 300.0,
) -> None:
    """Background loop that calls :func:`check_in_poll` every *interval_seconds*.

    Runs until *stop_event* is set.  Designed to be launched as a daemon
    thread from :func:`anora_core.runtime.startup.run_main`.

    Parameters
    ----------
    mgr : CheckInManager
        The manager instance.
    stop_event : threading.Event
        Signals graceful shutdown.
    speak_cb, send_alert_cb, audit_cb :
        Passed through to :func:`check_in_poll`.
    interval_seconds : float
        Seconds between poll cycles (default 300 = 5 minutes).
    """
    while not stop_event.is_set():
        try:
            check_in_poll(
                mgr,
                speak_cb=speak_cb,
                send_alert_cb=send_alert_cb,
                audit_cb=audit_cb,
            )
        except Exception as exc:
            logger.error("check_in_poll_loop error: %s", exc)
            if audit_cb:
                try:
                    audit_cb({"type": "checkin_poll_error", "error": str(exc)})
                except Exception:
                    pass

        stop_event.wait(interval_seconds)


# ---------------------------------------------------------------------------
# Response detection — trigger phrase matching (C1.2)
# ---------------------------------------------------------------------------

def try_checkin_response(
    mgr: CheckInManager,
    user: str,
    text: str,
    *,
    audit_cb: Optional[Callable[[dict], Any]] = None,
    now: Optional[datetime] = None,
) -> bool:
    """Check whether *text* contains a trigger phrase and, if so, record
    a check-in response for *user*.

    Called from the voice/command pipeline when a user is identified and
    has a pending check-in.

    Parameters
    ----------
    mgr : CheckInManager
        The manager instance.
    user : str
        The identified user (e.g. ``"oma"``).
    text : str
        The spoken or typed text to scan for trigger phrases.
    audit_cb : callable or None
        Audit logging callback.
    now : datetime or None
        Override for the current time.

    Returns
    -------
    bool
        ``True`` if a trigger phrase was matched and the response was
        recorded, ``False`` otherwise.
    """
    if now is None:
        now = datetime.now()

    normalised = text.strip().lower()
    matched = any(phrase in normalised for phrase in RESPONSE_TRIGGER_PHRASES)
    if not matched:
        return False

    # Check if user actually has a pending check-in today
    date_str = now.strftime("%Y-%m-%d")
    existing = mgr.get_response(user, date_str)
    if existing:
        # Already responded today — nothing to do
        return False

    timestamp = now.strftime("%Y-%m-%dT%H:%M:%S")
    mgr.record_response(user, timestamp)

    if audit_cb:
        try:
            audit_cb({
                "type": "checkin_response_recorded",
                "user": user,
                "timestamp": timestamp,
                "trigger_text": normalised[:120],
            })
        except Exception:
            pass

    return True


__all__ = [
    "CheckInManager",
    "MissedCheckIn",
    "RESPONSE_TRIGGER_PHRASES",
    "check_in_poll",
    "check_in_poll_loop",
    "try_checkin_response",
]
