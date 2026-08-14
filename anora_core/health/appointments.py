"""Health appointment management — schedule, retrieve and remind.

Supports adding appointments with optional prep notes, querying upcoming
appointments, and proactive reminders (day before + morning of).

State is persisted to ``data/runtime/health/appointments.json`` by default.

Usage::

    mgr = AppointmentManager()
    mgr.add("oma", "Doctor visit", datetime(2026, 4, 15, 10, 0),
            prep_notes="Bring blood test results")
    upcoming = mgr.get_upcoming("oma", days=14)
    prep = mgr.get_prep(upcoming[0]["id"])
    mgr.remove(upcoming[0]["id"])
"""

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_DEFAULT_STATE_PATH = os.path.join(
    "data", "runtime", "health", "appointments.json"
)

_TS_FMT = "%Y-%m-%dT%H:%M:%S"


class AppointmentManager:
    """Manage health/personal appointments for one or more users.

    Parameters
    ----------
    filepath : str
        Path to the JSON file that persists appointments.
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
                data.setdefault("appointments", [])
                return data
        except Exception:
            return {"appointments": []}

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

    def add(
        self,
        user: str,
        description: str,
        date: datetime,
        prep_notes: str = "",
    ) -> str:
        """Add an appointment and return its unique id.

        Parameters
        ----------
        user : str
            User identifier (e.g. ``"oma"``).
        description : str
            Free-text description, e.g. ``"Doctor visit"``.
        date : datetime
            Appointment date/time.
        prep_notes : str, optional
            Preparation notes, e.g. ``"Bring blood test results"``.

        Returns
        -------
        str
            The generated appointment id.

        Raises
        ------
        ValueError
            If *user* or *description* is empty.
        """
        if not user or not user.strip():
            raise ValueError("user must not be empty")
        if not description or not description.strip():
            raise ValueError("description must not be empty")

        apt_id = uuid.uuid4().hex[:12]
        entry = {
            "id": apt_id,
            "user": user,
            "description": description,
            "date": date.strftime(_TS_FMT),
            "prep_notes": prep_notes,
            "created": datetime.now().strftime(_TS_FMT),
        }

        with self._lock:
            data = self._load_state()
            data["appointments"].append(entry)
            self._save_state(data)

        logger.info(
            "Added appointment %s for %s: %s on %s",
            apt_id, user, description, date,
        )
        return apt_id

    def get_upcoming(
        self,
        user: str,
        days: int = 14,
        now: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """Return appointments for *user* within the next *days* days.

        Past appointments are excluded. Results are sorted by date
        (soonest first).

        Parameters
        ----------
        user : str
            User identifier.
        days : int
            Look-ahead window in days (default 14).
        now : datetime, optional
            Reference time. Defaults to ``datetime.now()``.

        Returns
        -------
        list[dict]
            Matching appointment entries.
        """
        ref = now or datetime.now()
        horizon = ref + timedelta(days=days)

        with self._lock:
            data = self._load_state()

        results: List[Dict[str, Any]] = []
        for entry in data["appointments"]:
            if entry["user"] != user:
                continue
            try:
                apt_date = datetime.strptime(entry["date"], _TS_FMT)
            except (ValueError, KeyError):
                continue
            if ref <= apt_date <= horizon:
                results.append(entry)

        results.sort(key=lambda e: e["date"])
        return results

    def get_prep(self, appointment_id: str) -> Optional[str]:
        """Return prep notes for an appointment, or ``None`` if not found.

        Parameters
        ----------
        appointment_id : str
            The appointment id returned by :meth:`add`.

        Returns
        -------
        str or None
            The prep notes, or ``None`` if the appointment does not exist.
        """
        with self._lock:
            data = self._load_state()

        for entry in data["appointments"]:
            if entry["id"] == appointment_id:
                return entry.get("prep_notes", "")
        return None

    def remove(self, appointment_id: str) -> bool:
        """Remove an appointment by id.

        Parameters
        ----------
        appointment_id : str
            The appointment id to remove.

        Returns
        -------
        bool
            ``True`` if removed, ``False`` if not found.
        """
        with self._lock:
            data = self._load_state()
            before = len(data["appointments"])
            data["appointments"] = [
                a for a in data["appointments"]
                if a["id"] != appointment_id
            ]
            if len(data["appointments"]) == before:
                return False
            self._save_state(data)

        logger.info("Removed appointment %s", appointment_id)
        return True

    def get_reminders(
        self,
        now: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """Return appointments needing a proactive reminder right now.

        Reminder triggers:
        - **day_before**: the evening before (between 18:00–18:59 the
          day before the appointment).
        - **morning_of**: the morning of the appointment (between
          07:00–07:59).

        Each returned dict includes the original appointment fields
        plus a ``"reminder_type"`` key (``"day_before"`` or
        ``"morning_of"``).

        Parameters
        ----------
        now : datetime, optional
            Reference time. Defaults to ``datetime.now()``.

        Returns
        -------
        list[dict]
            Appointments that should be reminded about.
        """
        ref = now or datetime.now()

        with self._lock:
            data = self._load_state()

        reminders: List[Dict[str, Any]] = []
        for entry in data["appointments"]:
            try:
                apt_date = datetime.strptime(entry["date"], _TS_FMT)
            except (ValueError, KeyError):
                continue

            # Past appointments — skip
            if apt_date < ref:
                continue

            day_before = apt_date.date() - timedelta(days=1)
            morning_of = apt_date.date()

            # Day-before reminder: 18:00–18:59 the evening before
            if (ref.date() == day_before
                    and ref.hour == 18):
                reminders.append({**entry, "reminder_type": "day_before"})

            # Morning-of reminder: 07:00–07:59 the day of
            elif (ref.date() == morning_of
                    and ref.hour == 7):
                reminders.append({**entry, "reminder_type": "morning_of"})

        return reminders
