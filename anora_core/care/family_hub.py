"""Family communication hub — messages, shared lists, and chore management.

Provides a single :class:`FamilyHub` that manages:

- **Messages** (C4.1): leave/read/mark-read inter-family messages
- **Shared lists** (C4.2): household shopping, todo, groceries lists
- **Chores** (C4.3): assign, complete, and track recurring chores

All state is persisted to JSON files under ``data/runtime/``.

Usage::

    hub = FamilyHub()
    hub.leave_message("lucas", "mama", "I'll be late", datetime.now())
    msgs = hub.get_messages("mama")
    hub.mark_read(msgs[0]["id"])

    hub.add_to_list("shopping", "milk", "lucas")
    items = hub.get_list("shopping")

    hub.assign_chore("trash", "lucas", "every thursday", "papa")
    hub.complete_chore("trash", "lucas", datetime.now())
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import uuid
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_MESSAGES_PATH = os.path.join("data", "runtime", "family_messages.json")
_DEFAULT_LISTS_PATH = os.path.join("data", "runtime", "shared_lists.json")
_DEFAULT_CHORES_PATH = os.path.join("data", "runtime", "chores.json")

# Built-in list names
_BUILTIN_LISTS = ("shopping", "todo", "groceries")

# Schedule parsing patterns
_DAILY_RE = re.compile(
    r"\b(daily|every\s*day|elke\s*dag|dagelijks|tous\s*les\s*jours|quotidien)\b",
    re.IGNORECASE,
)

_DAY_MAP = {
    # English
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
    "mon": 0, "tue": 1, "wed": 2, "thu": 3,
    "fri": 4, "sat": 5, "sun": 6,
    # Dutch
    "maandag": 0, "dinsdag": 1, "woensdag": 2, "donderdag": 3,
    "vrijdag": 4, "zaterdag": 5, "zondag": 6,
    # French
    "lundi": 0, "mardi": 1, "mercredi": 2, "jeudi": 3,
    "vendredi": 4, "samedi": 5, "dimanche": 6,
}

_DAY_NAME_RE = re.compile(
    r"\b(" + "|".join(sorted(_DAY_MAP.keys(), key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)

# Weekday int → English name (for display)
_WEEKDAY_NAMES = [
    "monday", "tuesday", "wednesday", "thursday",
    "friday", "saturday", "sunday",
]


def parse_schedule(schedule_str: str) -> Dict[str, Any]:
    """Parse a human-readable schedule string into a structured dict.

    Returns a dict with:
    - ``"type"``: ``"daily"`` or ``"weekly"``
    - ``"days"``: list of weekday ints (0=Monday … 6=Sunday)

    Examples::

        parse_schedule("daily")           → {"type": "daily", "days": [0,1,2,3,4,5,6]}
        parse_schedule("every thursday")  → {"type": "weekly", "days": [3]}
        parse_schedule("every monday")    → {"type": "weekly", "days": [0]}
    """
    if _DAILY_RE.search(schedule_str):
        return {"type": "daily", "days": list(range(7))}

    days: List[int] = []
    for m in _DAY_NAME_RE.finditer(schedule_str):
        name = m.group(1).lower()
        day_int = _DAY_MAP.get(name)
        if day_int is not None:
            days.append(day_int)

    if days:
        return {"type": "weekly", "days": sorted(set(days))}

    # Fallback: treat as daily
    return {"type": "daily", "days": list(range(7))}


class FamilyHub:
    """Family communication hub — messages, shared lists, and chores.

    Parameters
    ----------
    messages_path : str
        Path to the JSON file for family messages.
    lists_path : str
        Path to the JSON file for shared lists.
    chores_path : str
        Path to the JSON file for chore assignments.
    """

    def __init__(
        self,
        messages_path: str = _DEFAULT_MESSAGES_PATH,
        lists_path: str = _DEFAULT_LISTS_PATH,
        chores_path: str = _DEFAULT_CHORES_PATH,
    ) -> None:
        self._messages_path = self._resolve(messages_path)
        self._lists_path = self._resolve(lists_path)
        self._chores_path = self._resolve(chores_path)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Path resolution & persistence helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(path: str) -> str:
        """Resolve a relative path from the project root."""
        if os.path.isabs(path):
            return path
        return os.path.abspath(path)

    def _load_json(self, path: str) -> Any:
        """Load JSON from *path*, returning an empty structure on failure."""
        try:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    return json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Failed to load %s: %s", path, exc)
        return None

    def _save_json(self, path: str, data: Any) -> None:
        """Atomically write *data* as JSON to *path*."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False, default=str)
        # Atomic rename (best-effort on Windows)
        try:
            os.replace(tmp, path)
        except OSError:
            # Fallback: direct write
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False, default=str)

    # ==================================================================
    # C4.1 — Messages
    # ==================================================================

    def _load_messages(self) -> List[Dict[str, Any]]:
        data = self._load_json(self._messages_path)
        if isinstance(data, list):
            return data
        return []

    def _save_messages(self, messages: List[Dict[str, Any]]) -> None:
        self._save_json(self._messages_path, messages)

    def leave_message(
        self,
        from_user: str,
        to_user: str,
        text: str,
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Leave a message from *from_user* to *to_user*.

        Returns the created message dict.
        """
        if timestamp is None:
            timestamp = datetime.now()

        msg = {
            "id": str(uuid.uuid4()),
            "from_user": from_user.lower().strip(),
            "to_user": to_user.lower().strip(),
            "text": text,
            "timestamp": timestamp.isoformat(),
            "read": False,
        }

        with self._lock:
            messages = self._load_messages()
            messages.append(msg)
            self._save_messages(messages)

        logger.info(
            "Message from '%s' to '%s': %s",
            from_user, to_user, text[:50],
        )
        return msg

    def get_messages(self, user: str) -> List[Dict[str, Any]]:
        """Return all unread messages for *user*.

        Each message dict has: id, from_user, text, timestamp, read.
        """
        user_lower = user.lower().strip()
        with self._lock:
            messages = self._load_messages()
        return [
            m for m in messages
            if m.get("to_user") == user_lower and not m.get("read", False)
        ]

    def mark_read(self, message_id: str) -> bool:
        """Mark a message as read by its ID.

        Returns ``True`` if the message was found and marked.
        """
        with self._lock:
            messages = self._load_messages()
            for msg in messages:
                if msg.get("id") == message_id:
                    msg["read"] = True
                    self._save_messages(messages)
                    return True
        return False

    def get_unread_count(self, user: str) -> int:
        """Return the number of unread messages for *user*."""
        return len(self.get_messages(user))

    def get_login_announcement(self, user: str) -> Optional[str]:
        """Return an announcement string if *user* has unread messages.

        Returns ``None`` if no unread messages.
        """
        count = self.get_unread_count(user)
        if count > 0:
            plural = "s" if count != 1 else ""
            return (
                f"You have {count} message{plural}. "
                f"Say 'read messages' to hear them."
            )
        return None

    # ==================================================================
    # C4.2 — Shared Lists
    # ==================================================================

    def _load_lists(self) -> Dict[str, List[Dict[str, Any]]]:
        data = self._load_json(self._lists_path)
        if isinstance(data, dict):
            return data
        # Initialize with built-in lists
        return {name: [] for name in _BUILTIN_LISTS}

    def _save_lists(self, lists: Dict[str, List[Dict[str, Any]]]) -> None:
        self._save_json(self._lists_path, lists)

    def add_to_list(
        self,
        list_name: str,
        item: str,
        added_by: str,
    ) -> Dict[str, Any]:
        """Add an item to a shared list.

        Returns the created item dict.
        """
        list_key = list_name.lower().strip()
        entry = {
            "item": item.strip(),
            "added_by": added_by.lower().strip(),
            "timestamp": datetime.now().isoformat(),
        }

        with self._lock:
            lists = self._load_lists()
            if list_key not in lists:
                lists[list_key] = []
            lists[list_key].append(entry)
            self._save_lists(lists)

        logger.info("Added '%s' to list '%s' by '%s'", item, list_name, added_by)
        return entry

    def remove_from_list(self, list_name: str, item: str) -> bool:
        """Remove an item from a shared list (case-insensitive match).

        Returns ``True`` if the item was found and removed.
        """
        list_key = list_name.lower().strip()
        item_lower = item.strip().lower()

        with self._lock:
            lists = self._load_lists()
            if list_key not in lists:
                return False

            original_len = len(lists[list_key])
            lists[list_key] = [
                e for e in lists[list_key]
                if e.get("item", "").lower() != item_lower
            ]

            if len(lists[list_key]) < original_len:
                self._save_lists(lists)
                return True
        return False

    def get_list(self, list_name: str) -> List[Dict[str, Any]]:
        """Return all items in a shared list.

        Each item dict has: item, added_by, timestamp.
        """
        list_key = list_name.lower().strip()
        with self._lock:
            lists = self._load_lists()
        return lists.get(list_key, [])

    def clear_list(self, list_name: str) -> bool:
        """Clear all items from a shared list.

        Returns ``True`` if the list existed.
        """
        list_key = list_name.lower().strip()
        with self._lock:
            lists = self._load_lists()
            if list_key in lists:
                lists[list_key] = []
                self._save_lists(lists)
                return True
        return False

    def list_all_lists(self) -> List[str]:
        """Return the names of all shared lists."""
        with self._lock:
            lists = self._load_lists()
        return sorted(lists.keys())

    # ==================================================================
    # C4.3 — Chore Management
    # ==================================================================

    def _load_chores(self) -> Dict[str, Any]:
        data = self._load_json(self._chores_path)
        if isinstance(data, dict):
            return data
        return {"assignments": [], "completions": []}

    def _save_chores(self, chores: Dict[str, Any]) -> None:
        self._save_json(self._chores_path, chores)

    def assign_chore(
        self,
        chore_name: str,
        person: str,
        schedule_str: str,
        assigned_by: str,
    ) -> Dict[str, Any]:
        """Assign a chore to a person with a recurring schedule.

        Parameters
        ----------
        chore_name : str
            Name of the chore (e.g. "take out the trash").
        person : str
            Who is responsible.
        schedule_str : str
            Human-readable schedule: "daily", "every thursday", etc.
        assigned_by : str
            Who assigned the chore.

        Returns the created assignment dict.
        """
        schedule = parse_schedule(schedule_str)
        assignment = {
            "id": str(uuid.uuid4()),
            "chore_name": chore_name.lower().strip(),
            "person": person.lower().strip(),
            "schedule": schedule,
            "schedule_str": schedule_str,
            "assigned_by": assigned_by.lower().strip(),
            "created": datetime.now().isoformat(),
        }

        with self._lock:
            chores = self._load_chores()
            chores.setdefault("assignments", []).append(assignment)
            self._save_chores(chores)

        logger.info(
            "Chore '%s' assigned to '%s' (%s) by '%s'",
            chore_name, person, schedule_str, assigned_by,
        )
        return assignment

    def complete_chore(
        self,
        chore_name: str,
        person: str,
        timestamp: Optional[datetime] = None,
    ) -> Dict[str, Any]:
        """Mark a chore as completed.

        Returns the completion record.
        """
        if timestamp is None:
            timestamp = datetime.now()

        completion = {
            "id": str(uuid.uuid4()),
            "chore_name": chore_name.lower().strip(),
            "person": person.lower().strip(),
            "timestamp": timestamp.isoformat(),
        }

        with self._lock:
            chores = self._load_chores()
            chores.setdefault("completions", []).append(completion)
            self._save_chores(chores)

        logger.info(
            "Chore '%s' completed by '%s' at %s",
            chore_name, person, timestamp.isoformat(),
        )
        return completion

    def get_chores(self, person: str) -> List[Dict[str, Any]]:
        """Return all chore assignments for *person*."""
        person_lower = person.lower().strip()
        with self._lock:
            chores = self._load_chores()
        return [
            a for a in chores.get("assignments", [])
            if a.get("person") == person_lower
        ]

    def get_pending_chores(
        self,
        person: str,
        now: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        """Return chores due today that have not been completed today.

        Parameters
        ----------
        person : str
            The person to check.
        now : datetime, optional
            Current time (defaults to ``datetime.now()``).
        """
        if now is None:
            now = datetime.now()

        today_weekday = now.weekday()  # 0=Monday … 6=Sunday
        today_date = now.date()
        person_lower = person.lower().strip()

        with self._lock:
            chores = self._load_chores()

        assignments = chores.get("assignments", [])
        completions = chores.get("completions", [])

        # Build set of chores completed today by this person
        completed_today = set()
        for c in completions:
            if c.get("person") != person_lower:
                continue
            try:
                comp_date = datetime.fromisoformat(c["timestamp"]).date()
                if comp_date == today_date:
                    completed_today.add(c["chore_name"])
            except (ValueError, KeyError):
                continue

        pending = []
        for a in assignments:
            if a.get("person") != person_lower:
                continue
            schedule = a.get("schedule", {})
            scheduled_days = schedule.get("days", [])
            if today_weekday in scheduled_days:
                if a["chore_name"] not in completed_today:
                    pending.append(a)

        return pending

    def get_chore_status(self, chore_name: str) -> Dict[str, Any]:
        """Return the status of a chore: who is assigned and when last done.

        Returns a dict with:
        - ``"chore_name"``: the chore name
        - ``"assigned_to"``: list of people assigned
        - ``"last_completion"``: dict with person + timestamp, or ``None``
        """
        chore_lower = chore_name.lower().strip()

        with self._lock:
            chores = self._load_chores()

        assigned_to = [
            a["person"]
            for a in chores.get("assignments", [])
            if a.get("chore_name") == chore_lower
        ]

        # Find most recent completion
        last_completion = None
        for c in chores.get("completions", []):
            if c.get("chore_name") != chore_lower:
                continue
            if last_completion is None:
                last_completion = c
            else:
                try:
                    if c["timestamp"] > last_completion["timestamp"]:
                        last_completion = c
                except (KeyError, TypeError):
                    continue

        return {
            "chore_name": chore_lower,
            "assigned_to": assigned_to,
            "last_completion": last_completion,
        }

    def get_all_pending_today(
        self,
        now: Optional[datetime] = None,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """Return pending chores for all household members today.

        Returns a dict mapping person → list of pending chore assignments.
        """
        if now is None:
            now = datetime.now()

        with self._lock:
            chores = self._load_chores()

        # Collect all unique persons
        persons = set()
        for a in chores.get("assignments", []):
            persons.add(a.get("person", ""))

        result: Dict[str, List[Dict[str, Any]]] = {}
        for person in persons:
            if not person:
                continue
            pending = self.get_pending_chores(person, now)
            if pending:
                result[person] = pending

        return result
