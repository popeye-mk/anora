"""Medication escalation logic for elderly care (C2.2).

Provides a poll function that checks for due medications and escalates
through a configurable chain of voice reminders and family alerts.

Escalation chain (normal medications):

* **+0 min**:  voice reminder — *"Time to take your {med}"*
* **+15 min**: louder — *"You haven't taken your {med} yet"*
* **+30 min**: warning — *"Please take your {med}. I'll alert your
  family if you don't respond."*
* **+60 min**: email family member via ``alert_cb``

Critical medications (``critical=True``) escalate **2× faster**:

* **+0 min**, **+7 min**, **+15 min**, **+30 min**

Acknowledgement phrases (multilingual):

* ``"I took my pills"``
* ``"done"``
* ``"genomen"``  (Dutch)
* ``"pris mes médicaments"``  (French)

Usage::

    from anora_core.care.medication_escalation import medication_poll

    events = medication_poll(
        mgr=med_manager,
        user="oma",
        now=datetime.now(),
        speak_cb=speak,
        alert_cb=send_email,
    )
"""

import logging
import threading
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Tuple

from anora_core.care.medication import MedicationManager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Acknowledgement phrases (multilingual)
# ---------------------------------------------------------------------------

ACK_PHRASES: List[str] = [
    "i took my pills",
    "done",
    "genomen",
    "pris mes médicaments",
]

# ---------------------------------------------------------------------------
# Default escalation chains (minutes after due time)
# ---------------------------------------------------------------------------

# Normal medications: +0, +15, +30, +60
DEFAULT_NORMAL_CHAIN: List[int] = [0, 15, 30, 60]

# Critical medications: +0, +7, +15, +30  (2× faster)
DEFAULT_CRITICAL_CHAIN: List[int] = [0, 7, 15, 30]

# ---------------------------------------------------------------------------
# Escalation message templates (levels 1–4)
# ---------------------------------------------------------------------------

_ESCALATION_MESSAGES: Dict[int, str] = {
    1: "Time to take your {med}.",
    2: "You haven't taken your {med} yet.",
    3: "Please take your {med}. I'll alert your family if you don't respond.",
    # Level 4 is handled via alert_cb, no voice message
}


# ---------------------------------------------------------------------------
# Escalation state tracker
# ---------------------------------------------------------------------------

@dataclass
class _MedEscalationState:
    """Tracks the current escalation level for a single dose."""
    user: str
    med_name: str
    scheduled_time: str
    date_str: str
    critical: bool
    last_level: int = 0


@dataclass
class MedicationEscalationEvent:
    """Describes an escalation event returned by :func:`medication_poll`."""
    user: str
    med_name: str
    scheduled_time: str
    level: int          # 1–4
    critical: bool
    minutes_overdue: int
    message: Optional[str] = None   # spoken text (levels 1–3)
    alert_sent: bool = False        # True when level 4 alert was fired


class MedicationEscalationTracker:
    """In-memory tracker for medication escalation state.

    Keeps track of which escalation level has already been fired for
    each ``(user, med, time, date)`` tuple so that the same level is
    not repeated on subsequent poll cycles.

    Parameters
    ----------
    normal_chain : list[int]
        Minute thresholds for normal medications (default ``[0, 15, 30, 60]``).
    critical_chain : list[int]
        Minute thresholds for critical medications (default ``[0, 7, 15, 30]``).
    """

    def __init__(
        self,
        normal_chain: Optional[List[int]] = None,
        critical_chain: Optional[List[int]] = None,
    ) -> None:
        self.normal_chain = list(normal_chain or DEFAULT_NORMAL_CHAIN)
        self.critical_chain = list(critical_chain or DEFAULT_CRITICAL_CHAIN)
        # key → _MedEscalationState
        self._states: Dict[str, _MedEscalationState] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Key helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _key(user: str, med_name: str, time_str: str, date_str: str) -> str:
        return f"{user}|{med_name}|{time_str}|{date_str}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_chain(self, critical: bool) -> List[int]:
        """Return the escalation chain for the given criticality."""
        return self.critical_chain if critical else self.normal_chain

    def current_level(
        self,
        user: str,
        med_name: str,
        time_str: str,
        date_str: str,
        minutes_overdue: int,
        critical: bool,
    ) -> int:
        """Determine the escalation level based on minutes overdue.

        Returns 0 if the dose is not yet due, or 1–4 based on the
        escalation chain thresholds.
        """
        chain = self.get_chain(critical)
        level = 0
        for i, threshold in enumerate(chain):
            if minutes_overdue >= threshold:
                level = i + 1
        return level

    def should_escalate(
        self,
        user: str,
        med_name: str,
        time_str: str,
        date_str: str,
        minutes_overdue: int,
        critical: bool,
    ) -> Optional[int]:
        """Check whether a new escalation level should be fired.

        Returns the new level (1–4) if escalation is needed, or ``None``
        if the current level has already been handled.
        """
        key = self._key(user, med_name, time_str, date_str)
        level = self.current_level(
            user, med_name, time_str, date_str, minutes_overdue, critical,
        )
        if level == 0:
            return None

        with self._lock:
            state = self._states.get(key)
            if state is None:
                state = _MedEscalationState(
                    user=user,
                    med_name=med_name,
                    scheduled_time=time_str,
                    date_str=date_str,
                    critical=critical,
                )
                self._states[key] = state

            if level > state.last_level:
                state.last_level = level
                return level

        return None

    def acknowledge(
        self,
        user: str,
        med_name: str,
        time_str: str,
        date_str: str,
    ) -> bool:
        """Mark a dose as acknowledged, stopping further escalation.

        Returns ``True`` if there was an active escalation state that
        was cleared, ``False`` otherwise.
        """
        key = self._key(user, med_name, time_str, date_str)
        with self._lock:
            if key in self._states:
                del self._states[key]
                return True
        return False

    def acknowledge_all_for_user_med(
        self,
        user: str,
        med_name: str,
        date_str: str,
    ) -> int:
        """Acknowledge all active escalations for a user+med on a date.

        Returns the number of escalation states cleared.
        """
        prefix = f"{user}|{med_name}|"
        suffix = f"|{date_str}"
        cleared = 0
        with self._lock:
            keys_to_remove = [
                k for k in self._states
                if k.startswith(prefix) and k.endswith(suffix)
            ]
            for k in keys_to_remove:
                del self._states[k]
                cleared += 1
        return cleared

    def clear_date(self, date_str: str) -> int:
        """Remove all escalation states for a given date (end-of-day cleanup).

        Returns the number of states cleared.
        """
        with self._lock:
            keys_to_remove = [
                k for k in self._states if k.endswith(f"|{date_str}")
            ]
            for k in keys_to_remove:
                del self._states[k]
            return len(keys_to_remove)

    def is_active(
        self,
        user: str,
        med_name: str,
        time_str: str,
        date_str: str,
    ) -> bool:
        """Return ``True`` if there is an active escalation for this dose."""
        key = self._key(user, med_name, time_str, date_str)
        with self._lock:
            return key in self._states


# ---------------------------------------------------------------------------
# Module-level singleton tracker (used by medication_poll / try_med_ack)
# ---------------------------------------------------------------------------

_default_tracker: Optional[MedicationEscalationTracker] = None
_tracker_lock = threading.Lock()


def get_tracker(
    normal_chain: Optional[List[int]] = None,
    critical_chain: Optional[List[int]] = None,
) -> MedicationEscalationTracker:
    """Return (or create) the module-level escalation tracker singleton."""
    global _default_tracker
    with _tracker_lock:
        if _default_tracker is None:
            _default_tracker = MedicationEscalationTracker(
                normal_chain=normal_chain,
                critical_chain=critical_chain,
            )
        return _default_tracker


# ---------------------------------------------------------------------------
# Poll function — called every cycle from the background loop (C2.2)
# ---------------------------------------------------------------------------

def medication_poll(
    mgr: MedicationManager,
    user: str,
    now: datetime,
    speak_cb: Optional[Callable[[str], Any]] = None,
    alert_cb: Optional[Callable[[dict], Any]] = None,
    *,
    tracker: Optional[MedicationEscalationTracker] = None,
) -> List[MedicationEscalationEvent]:
    """Run one medication escalation poll cycle for *user*.

    Checks all medications that are due (or overdue) for *user* at time
    *now* and fires the appropriate escalation action if a new level has
    been reached since the last poll.

    Parameters
    ----------
    mgr : MedicationManager
        The medication manager holding schedules and acknowledgements.
    user : str
        The user to check.
    now : datetime
        The current wall-clock time.
    speak_cb : callable or None
        ``speak_cb(text)`` — voice output for levels 1–3.
    alert_cb : callable or None
        ``alert_cb(event_dict)`` — email/SMS alert for level 4.
    tracker : MedicationEscalationTracker or None
        Override the escalation tracker (useful for testing).  Defaults
        to the module-level singleton.

    Returns
    -------
    list[MedicationEscalationEvent]
        Events that were fired during this poll cycle (may be empty).
    """
    if tracker is None:
        tracker = get_tracker()

    ukey = user.strip().lower()
    date_str = now.strftime("%Y-%m-%d")

    # Get all schedules for this user
    schedules = mgr.list_schedules(ukey)
    if not schedules:
        return []

    events: List[MedicationEscalationEvent] = []

    # Day-of-week abbreviation map
    _WEEKDAY_TO_DAY = {
        0: "mon", 1: "tue", 2: "wed", 3: "thu",
        4: "fri", 5: "sat", 6: "sun",
    }
    today_abbr = _WEEKDAY_TO_DAY[now.weekday()]

    for sched in schedules:
        med_name = sched["med_name"]
        critical = sched.get("critical", False)
        days = sched.get("days", [])

        # Skip if not scheduled today
        if today_abbr not in days:
            continue

        for time_str in sched.get("times", []):
            # Parse scheduled time
            hour, minute = int(time_str[:2]), int(time_str[3:5])
            scheduled_dt = now.replace(
                hour=hour, minute=minute, second=0, microsecond=0,
            )

            # Not yet due
            if now < scheduled_dt:
                continue

            # Check if already acknowledged in the MedicationManager
            ack_key = mgr._ack_key(ukey, med_name, time_str, date_str)
            state = mgr._load_state()
            if ack_key in state.get("acks", {}):
                # Already taken — ensure no lingering escalation state
                tracker.acknowledge(ukey, med_name, time_str, date_str)
                continue

            # Calculate minutes overdue
            delta = now - scheduled_dt
            minutes_overdue = int(delta.total_seconds() // 60)

            # Check if we need to escalate
            new_level = tracker.should_escalate(
                ukey, med_name, time_str, date_str,
                minutes_overdue, critical,
            )
            if new_level is None:
                continue

            # Build the event
            event = MedicationEscalationEvent(
                user=ukey,
                med_name=med_name,
                scheduled_time=time_str,
                level=new_level,
                critical=critical,
                minutes_overdue=minutes_overdue,
            )

            if new_level <= 3:
                # Voice reminder
                template = _ESCALATION_MESSAGES.get(new_level, "")
                message = template.format(med=med_name)
                event.message = message
                if speak_cb:
                    try:
                        speak_cb(message)
                    except Exception as exc:
                        logger.error(
                            "medication_poll speak_cb error: %s", exc,
                        )
            else:
                # Level 4 — alert family
                alert_event = {
                    "type": "medication_missed_level4",
                    "user": ukey,
                    "med_name": med_name,
                    "scheduled_time": time_str,
                    "minutes_overdue": minutes_overdue,
                    "critical": critical,
                }
                event.alert_sent = True
                if alert_cb:
                    try:
                        alert_cb(alert_event)
                    except Exception as exc:
                        logger.error(
                            "medication_poll alert_cb error: %s", exc,
                        )

            events.append(event)

    return events


# ---------------------------------------------------------------------------
# Acknowledgement detection — trigger phrase matching (C2.2)
# ---------------------------------------------------------------------------

def try_medication_ack(
    mgr: MedicationManager,
    user: str,
    text: str,
    *,
    now: Optional[datetime] = None,
    tracker: Optional[MedicationEscalationTracker] = None,
) -> bool:
    """Check whether *text* contains a medication acknowledgement phrase
    and, if so, acknowledge all due medications for *user*.

    Parameters
    ----------
    mgr : MedicationManager
        The medication manager.
    user : str
        The identified user.
    text : str
        The spoken or typed text to scan for ack phrases.
    now : datetime or None
        Override for the current time.
    tracker : MedicationEscalationTracker or None
        Override the escalation tracker.

    Returns
    -------
    bool
        ``True`` if an ack phrase was matched and at least one dose was
        acknowledged, ``False`` otherwise.
    """
    if now is None:
        now = datetime.now()
    if tracker is None:
        tracker = get_tracker()

    normalised = text.strip().lower()
    matched = any(phrase in normalised for phrase in ACK_PHRASES)
    if not matched:
        return False

    ukey = user.strip().lower()
    date_str = now.strftime("%Y-%m-%d")

    # Acknowledge all due medications for this user
    schedules = mgr.list_schedules(ukey)
    acknowledged_any = False

    for sched in schedules:
        med_name = sched["med_name"]
        result = mgr.acknowledge(ukey, med_name, now)
        if result:
            acknowledged_any = True
            # Clear escalation state
            tracker.acknowledge_all_for_user_med(ukey, med_name, date_str)

    return acknowledged_any


# ---------------------------------------------------------------------------
# Background poll loop (C2.2)
# ---------------------------------------------------------------------------

def medication_poll_loop(
    mgr: MedicationManager,
    users: List[str],
    stop_event: threading.Event,
    *,
    speak_cb: Optional[Callable[[str], Any]] = None,
    alert_cb: Optional[Callable[[dict], Any]] = None,
    tracker: Optional[MedicationEscalationTracker] = None,
    interval_seconds: float = 60.0,
) -> None:
    """Background loop that calls :func:`medication_poll` for each user
    every *interval_seconds*.

    Runs until *stop_event* is set.  Designed to be launched as a daemon
    thread.

    Parameters
    ----------
    mgr : MedicationManager
        The medication manager instance.
    users : list[str]
        List of user identifiers to poll.
    stop_event : threading.Event
        Signals graceful shutdown.
    speak_cb, alert_cb :
        Passed through to :func:`medication_poll`.
    tracker : MedicationEscalationTracker or None
        Override the escalation tracker.
    interval_seconds : float
        Seconds between poll cycles (default 60 = 1 minute).
    """
    while not stop_event.is_set():
        now = datetime.now()
        for user in users:
            try:
                medication_poll(
                    mgr, user, now,
                    speak_cb=speak_cb,
                    alert_cb=alert_cb,
                    tracker=tracker,
                )
            except Exception as exc:
                logger.error(
                    "medication_poll_loop error for user=%s: %s", user, exc,
                )
        stop_event.wait(interval_seconds)


__all__ = [
    "ACK_PHRASES",
    "DEFAULT_NORMAL_CHAIN",
    "DEFAULT_CRITICAL_CHAIN",
    "MedicationEscalationEvent",
    "MedicationEscalationTracker",
    "get_tracker",
    "medication_poll",
    "medication_poll_loop",
    "try_medication_ack",
]
