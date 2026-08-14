"""Medication schedule management for elderly care.

Manages medication reminders — each user can have multiple medications
with specific times and days.  The scheduler tracks which doses are due
and whether they have been acknowledged (taken).

Includes missed-dose tracking and compliance reporting.

State is persisted to ``data/runtime/medications.json`` by default.

Usage::

    mgr = MedicationManager()
    mgr.add_schedule("oma", "metformin",
                     times=["08:00", "20:00"],
                     days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
                     critical=True)
    due = mgr.get_due_now("oma", datetime.now())
    mgr.acknowledge("oma", "metformin", datetime.now())

    # Missed-dose tracking
    missed = mgr.get_missed("oma", datetime.now())

    # Compliance reporting
    report = mgr.get_compliance("oma", days=7)
    # → {"metformin": {"taken": 12, "missed": 2, "pct": 85.71}}
"""

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_STATE_PATH = os.path.join("data", "runtime", "medications.json")

# HH:MM validation — 00:00 through 23:59
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")

# Valid day abbreviations
_VALID_DAYS = {"mon", "tue", "wed", "thu", "fri", "sat", "sun"}

# Day abbreviation → Python weekday int (Monday=0 … Sunday=6)
_DAY_TO_WEEKDAY = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3,
    "fri": 4, "sat": 5, "sun": 6,
}

# Due window: medication is considered "due" if current time is within
# this many minutes of the scheduled time.
_DUE_WINDOW_MINUTES = 15


class MedicationManager:
    """Core schedule manager for medication reminders.

    Parameters
    ----------
    filepath : str
        Path to the JSON file that persists schedules and acknowledgements.
        Relative paths are resolved from the project root.
    """

    def __init__(self, filepath: str = _DEFAULT_STATE_PATH) -> None:
        self._state_path = self._resolve(filepath)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Path resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(path: str) -> str:
        """Resolve *path* relative to the project base directory."""
        if os.path.isabs(path):
            return path
        # BASE_DIR = two levels up from this file (anora_core/care/medication.py)
        base = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        return os.path.join(base, path)

    # ------------------------------------------------------------------
    # State I/O (atomic write)
    # ------------------------------------------------------------------

    def _load_state(self) -> Dict[str, Any]:
        """Load persisted state; return empty skeleton on any error."""
        try:
            with open(self._state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                data.setdefault("schedules", {})
                data.setdefault("acks", {})
                return data
        except Exception:
            return {"schedules": {}, "acks": {}}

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
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _user_key(user: str) -> str:
        """Normalise user identifier."""
        key = user.strip().lower()
        if not key:
            raise ValueError("User name must not be empty")
        return key

    @staticmethod
    def _med_key(med_name: str) -> str:
        """Normalise medication name."""
        key = med_name.strip().lower()
        if not key:
            raise ValueError("Medication name must not be empty")
        return key

    @staticmethod
    def _ack_key(user: str, med_name: str, time_str: str, date_str: str) -> str:
        """Build a unique acknowledgement key for a specific dose."""
        return f"{user}|{med_name}|{time_str}|{date_str}"

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def add_schedule(
        self,
        user: str,
        med_name: str,
        times: List[str],
        days: List[str],
        critical: bool = False,
    ) -> bool:
        """Add (or overwrite) a medication schedule for *user*.

        Parameters
        ----------
        user : str
            Unique user identifier (normalised to lowercase).
        med_name : str
            Medication name (normalised to lowercase).
        times : list[str]
            List of daily times in ``HH:MM`` format (24-hour clock).
        days : list[str]
            List of day abbreviations (``mon`` through ``sun``).
        critical : bool
            If ``True``, this medication is flagged as critical (for
            escalation / alerting in downstream modules).

        Returns
        -------
        bool
            ``True`` on success.

        Raises
        ------
        ValueError
            If any time or day value is invalid.
        """
        ukey = self._user_key(user)
        mkey = self._med_key(med_name)

        # Validate times
        if not times:
            raise ValueError("At least one time must be specified")
        for t in times:
            if not _TIME_RE.match(t):
                raise ValueError(
                    f"Invalid time format '{t}'; expected HH:MM (00:00–23:59)"
                )

        # Validate days
        if not days:
            raise ValueError("At least one day must be specified")
        normalised_days = []
        for d in days:
            dl = d.strip().lower()
            if dl not in _VALID_DAYS:
                raise ValueError(
                    f"Invalid day '{d}'; expected one of {sorted(_VALID_DAYS)}"
                )
            normalised_days.append(dl)

        with self._lock:
            state = self._load_state()
            user_scheds = state["schedules"].setdefault(ukey, {})
            user_scheds[mkey] = {
                "med_name": mkey,
                "times": sorted(set(times)),
                "days": sorted(set(normalised_days)),
                "critical": critical,
                "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            }
            self._save_state(state)

        logger.info("Added medication schedule: user=%s med=%s", ukey, mkey)
        return True

    def remove_schedule(self, user: str, med_name: str) -> bool:
        """Remove a medication schedule for *user*.

        Returns ``True`` if the schedule existed and was removed,
        ``False`` if no schedule was found.
        """
        ukey = self._user_key(user)
        mkey = self._med_key(med_name)

        with self._lock:
            state = self._load_state()
            user_scheds = state["schedules"].get(ukey, {})
            if mkey not in user_scheds:
                return False
            del user_scheds[mkey]
            # Clean up empty user entry
            if not user_scheds:
                state["schedules"].pop(ukey, None)
            self._save_state(state)

        logger.info("Removed medication schedule: user=%s med=%s", ukey, mkey)
        return True

    def list_schedules(self, user: str) -> List[Dict[str, Any]]:
        """Return all medication schedules for *user*.

        Returns
        -------
        list[dict]
            Each dict contains ``med_name``, ``times``, ``days``,
            ``critical``, and ``created_at``.
        """
        ukey = self._user_key(user)

        with self._lock:
            state = self._load_state()

        user_scheds = state["schedules"].get(ukey, {})
        return list(user_scheds.values())

    def get_due_now(
        self,
        user: str,
        now: datetime,
    ) -> List[Dict[str, Any]]:
        """Return medications due for *user* at time *now*.

        A medication is "due" when:
        1. The current day-of-week matches one of the scheduled days.
        2. The current time is within ±15 minutes of a scheduled time.
        3. The dose has not yet been acknowledged for today.

        Parameters
        ----------
        user : str
            User identifier.
        now : datetime
            The current date/time to check against.

        Returns
        -------
        list[dict]
            Each dict contains ``med_name``, ``scheduled_time``,
            ``critical``, and ``days``.
        """
        ukey = self._user_key(user)

        with self._lock:
            state = self._load_state()

        user_scheds = state["schedules"].get(ukey, {})
        acks = state.get("acks", {})
        date_str = now.strftime("%Y-%m-%d")
        current_weekday = now.weekday()  # Monday=0 … Sunday=6

        due = []
        for sched in user_scheds.values():
            # Check if today is a scheduled day
            sched_weekdays = {_DAY_TO_WEEKDAY[d] for d in sched["days"]}
            if current_weekday not in sched_weekdays:
                continue

            for t in sched["times"]:
                # Parse scheduled time
                hour, minute = int(t[:2]), int(t[3:5])
                scheduled_dt = now.replace(
                    hour=hour, minute=minute, second=0, microsecond=0
                )

                # Check if within ±15-minute window
                delta = abs((now - scheduled_dt).total_seconds())
                if delta > _DUE_WINDOW_MINUTES * 60:
                    continue

                # Check if already acknowledged
                ak = self._ack_key(ukey, sched["med_name"], t, date_str)
                if ak in acks:
                    continue

                due.append({
                    "med_name": sched["med_name"],
                    "scheduled_time": t,
                    "critical": sched.get("critical", False),
                    "days": sched["days"],
                })

        return due

    def acknowledge(
        self,
        user: str,
        med_name: str,
        timestamp: datetime,
    ) -> bool:
        """Mark a medication dose as taken.

        Acknowledges all scheduled times for *med_name* that fall within
        the ±15-minute window of *timestamp* on that date.  If no
        matching schedule is found, acknowledges the closest time for
        the day.

        Parameters
        ----------
        user : str
            User identifier.
        med_name : str
            Medication name.
        timestamp : datetime
            The time the user acknowledged taking the medication.

        Returns
        -------
        bool
            ``True`` if at least one dose was acknowledged.
        """
        ukey = self._user_key(user)
        mkey = self._med_key(med_name)
        date_str = timestamp.strftime("%Y-%m-%d")

        with self._lock:
            state = self._load_state()
            user_scheds = state["schedules"].get(ukey, {})
            sched = user_scheds.get(mkey)
            if sched is None:
                return False

            acks = state.setdefault("acks", {})
            acknowledged = False

            # Try to match times within the due window
            for t in sched["times"]:
                hour, minute = int(t[:2]), int(t[3:5])
                scheduled_dt = timestamp.replace(
                    hour=hour, minute=minute, second=0, microsecond=0
                )
                delta = abs((timestamp - scheduled_dt).total_seconds())
                if delta <= _DUE_WINDOW_MINUTES * 60:
                    ak = self._ack_key(ukey, mkey, t, date_str)
                    acks[ak] = {
                        "user": ukey,
                        "med_name": mkey,
                        "scheduled_time": t,
                        "acked_at": timestamp.isoformat(),
                    }
                    acknowledged = True

            # Fallback: if no window match, ack the closest time today
            if not acknowledged and sched["times"]:
                closest_time = min(
                    sched["times"],
                    key=lambda t: abs(
                        (
                            timestamp.replace(
                                hour=int(t[:2]),
                                minute=int(t[3:5]),
                                second=0,
                                microsecond=0,
                            )
                            - timestamp
                        ).total_seconds()
                    ),
                )
                ak = self._ack_key(ukey, mkey, closest_time, date_str)
                acks[ak] = {
                    "user": ukey,
                    "med_name": mkey,
                    "scheduled_time": closest_time,
                    "acked_at": timestamp.isoformat(),
                }
                acknowledged = True

            if acknowledged:
                self._save_state(state)

        if acknowledged:
            logger.info("Acknowledged medication: user=%s med=%s", ukey, mkey)
        return acknowledged

    # ------------------------------------------------------------------
    # Missed-dose tracking
    # ------------------------------------------------------------------

    def get_missed(
        self,
        user: str,
        now: datetime,
    ) -> List[Dict[str, Any]]:
        """Return unacknowledged past-due doses for *user* as of *now*.

        A dose is "missed" when:
        1. The scheduled day matches a day up to and including today.
        2. The scheduled time + due window has already passed.
        3. No acknowledgement exists for that dose on that date.

        Only today's doses are checked (doses from previous days are not
        retroactively scanned — use :meth:`get_compliance` for historical
        reporting).

        Parameters
        ----------
        user : str
            User identifier.
        now : datetime
            The current date/time to check against.

        Returns
        -------
        list[dict]
            Each dict contains ``med_name``, ``scheduled_time``,
            ``critical``, and ``date``.
        """
        ukey = self._user_key(user)

        with self._lock:
            state = self._load_state()

        user_scheds = state["schedules"].get(ukey, {})
        acks = state.get("acks", {})
        date_str = now.strftime("%Y-%m-%d")
        current_weekday = now.weekday()

        missed: List[Dict[str, Any]] = []
        for sched in user_scheds.values():
            sched_weekdays = {_DAY_TO_WEEKDAY[d] for d in sched["days"]}
            if current_weekday not in sched_weekdays:
                continue

            for t in sched["times"]:
                hour, minute = int(t[:2]), int(t[3:5])
                scheduled_dt = now.replace(
                    hour=hour, minute=minute, second=0, microsecond=0,
                )
                # Dose is past due when now > scheduled_time + window
                if now <= scheduled_dt + timedelta(minutes=_DUE_WINDOW_MINUTES):
                    continue  # still within or before the due window

                # Check if already acknowledged
                ak = self._ack_key(ukey, sched["med_name"], t, date_str)
                if ak in acks:
                    continue

                missed.append({
                    "med_name": sched["med_name"],
                    "scheduled_time": t,
                    "critical": sched.get("critical", False),
                    "date": date_str,
                })

        return missed

    # ------------------------------------------------------------------
    # Compliance reporting
    # ------------------------------------------------------------------

    def get_compliance(
        self,
        user: str,
        days: int = 7,
        *,
        now: Optional[datetime] = None,
    ) -> Dict[str, Dict[str, Any]]:
        """Calculate medication compliance over the last *days* days.

        For each medication the user is scheduled to take, counts how
        many doses were taken (acknowledged) vs. missed over the
        look-back period.

        Parameters
        ----------
        user : str
            User identifier.
        days : int
            Number of days to look back (default 7).  The range is
            ``[today - days + 1 … today]`` inclusive.
        now : datetime, optional
            Override "today" for testing.  Defaults to
            ``datetime.now()``.

        Returns
        -------
        dict[str, dict]
            Keyed by medication name.  Each value is::

                {"taken": int, "missed": int, "pct": float}

            where ``pct`` is the percentage of scheduled doses that
            were acknowledged, rounded to two decimal places.
        """
        if now is None:
            now = datetime.now()

        ukey = self._user_key(user)

        with self._lock:
            state = self._load_state()

        user_scheds = state["schedules"].get(ukey, {})
        acks = state.get("acks", {})

        report: Dict[str, Dict[str, Any]] = {}

        for sched in user_scheds.values():
            med = sched["med_name"]
            taken = 0
            total = 0
            sched_weekdays = {_DAY_TO_WEEKDAY[d] for d in sched["days"]}

            for offset in range(days):
                day_dt = now - timedelta(days=offset)
                day_str = day_dt.strftime("%Y-%m-%d")
                day_weekday = day_dt.weekday()

                if day_weekday not in sched_weekdays:
                    continue

                for t in sched["times"]:
                    total += 1
                    ak = self._ack_key(ukey, med, t, day_str)
                    if ak in acks:
                        taken += 1

            missed = total - taken
            pct = round((taken / total) * 100, 2) if total > 0 else 100.0
            report[med] = {"taken": taken, "missed": missed, "pct": pct}

        return report
