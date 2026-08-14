"""
Anora Task & Reminder Management Module
========================================

Task list and reminder management extracted from anora.py.

Handles:
- Persistent task list (add, done, delete, clear, list)
- Daily and one-time reminder scheduling
- Natural language reminder parsing
- Background reminder poll loop

Dependencies (lazy-imported from anora at call time):
- CFG, audit, load_json, save_json, now_ts, localized_text
"""

import os
import re
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Runtime dependency injection (avoids circular import at module load time)
# ---------------------------------------------------------------------------

def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import (
        CFG,
        audit,
        load_json,
        now_ts,
        save_json,
        localized_text,
    )
    return (
        {"CFG": CFG},
        {
            "audit": audit,
            "load_json": load_json,
            "now_ts": now_ts,
            "save_json": save_json,
            "localized_text": localized_text,
        },
    )


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

def tasks_load() -> dict:
    state, deps = _runtime()
    try:
        return deps["load_json"](state["CFG"]["tasks_file"], {"tasks": []})
    except Exception as exc:
        from anora_core.utils import data_path
        resolved = data_path(state["CFG"]["tasks_file"])
        corrupt_path = resolved + ".corrupt"
        try:
            os.replace(resolved, corrupt_path)
        except OSError:
            pass
        deps["save_json"](state["CFG"]["tasks_file"], {"tasks": []})
        deps["audit"]({"type": "corrupt_file_recovery", "file": resolved,
                        "renamed_to": corrupt_path, "error": str(exc)})
        print(f"[tasks_load] Corrupt file renamed to {corrupt_path}, reset to empty.")
        return {"tasks": []}


def tasks_save(data: dict) -> None:
    state, deps = _runtime()
    deps["save_json"](state["CFG"]["tasks_file"], data)


def task_add(text: str) -> None:
    _, deps = _runtime()
    tasks = tasks_load()
    tasks["tasks"].append(
        {"id": int(time.time() * 1000), "ts": deps["now_ts"](), "text": text, "done": False}
    )
    tasks_save(tasks)
    deps["audit"]({"type": "task_add", "text": text})


def task_done(task_id: int) -> Tuple[bool, str]:
    _, deps = _runtime()
    tasks = tasks_load()
    for task in tasks["tasks"]:
        if int(task["id"]) == int(task_id):
            task["done"] = True
            tasks_save(tasks)
            deps["audit"]({"type": "task_done", "id": task_id})
            return True, "Marked done."
    return False, "Task not found."


def task_delete(task_id: int) -> Tuple[bool, str]:
    _, deps = _runtime()
    tasks = tasks_load()
    before = len(tasks["tasks"])
    tasks["tasks"] = [t for t in tasks["tasks"] if int(t["id"]) != int(task_id)]
    tasks_save(tasks)
    removed = before - len(tasks["tasks"])
    deps["audit"]({"type": "task_delete", "id": task_id, "removed": removed})
    return removed > 0, "Task deleted." if removed > 0 else "Task not found."


def task_clear_done() -> Tuple[int, str]:
    _, deps = _runtime()
    tasks = tasks_load()
    before = len(tasks["tasks"])
    tasks["tasks"] = [t for t in tasks["tasks"] if not t.get("done")]
    tasks_save(tasks)
    removed = before - len(tasks["tasks"])
    deps["audit"]({"type": "task_clear_done", "removed": removed})
    return removed, f"Removed {removed} completed task(s)."


def task_list(show_all: bool = False) -> List[dict]:
    tasks = tasks_load().get("tasks", [])
    if show_all:
        return tasks
    return [t for t in tasks if not t.get("done")]


# ---------------------------------------------------------------------------
# Deadline awareness (C2)
# ---------------------------------------------------------------------------

# Month name tables used by extract_task_due_date()
_MONTH_NAMES_EN = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5,
    "june": 6, "july": 7, "august": 8, "september": 9, "october": 10,
    "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7,
    "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MONTH_NAMES_FR = {
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4,
    "mai": 5, "juin": 6, "juillet": 7, "août": 8, "aout": 8,
    "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
}
_MONTH_NAMES_NL = {
    "januari": 1, "februari": 2, "maart": 3, "april": 4, "mei": 5,
    "juni": 6, "juli": 7, "augustus": 8, "september": 9, "oktober": 10,
    "november": 11, "december": 12,
}
_ALL_MONTH_NAMES: Dict[str, int] = {}
for _m in (_MONTH_NAMES_EN, _MONTH_NAMES_FR, _MONTH_NAMES_NL):
    _ALL_MONTH_NAMES.update(_m)

# Patterns tried in order; first match wins.
# Each pattern must produce a datetime via _parse_due_match().
_DUE_PATTERNS: List[re.Pattern] = [
    # "by tomorrow", "due tomorrow"
    re.compile(r"\b(?:by|due|before|avant|voor|vóór)\s+(tomorrow|morgen|demain)\b", re.I),
    # "by today", "due today"
    re.compile(r"\b(?:by|due|before|avant|voor|vóór)\s+(today|aujourd'hui|vandaag|aujourd'\s*hui)\b", re.I),
    # "by/due YYYY-MM-DD"
    re.compile(r"\b(?:by|due|before|avant|voor|vóór)\s+(\d{4}-\d{2}-\d{2})\b", re.I),
    # "by/due DD/MM/YYYY" or "DD-MM-YYYY"
    re.compile(r"\b(?:by|due|before|avant|voor|vóór)\s+(\d{1,2}[/-]\d{1,2}[/-]\d{4})\b", re.I),
    # "by/due <month name> DD" — "by April 5"
    re.compile(
        r"\b(?:by|due|before|avant|voor|vóór)\s+"
        r"(%s)\s+(\d{1,2})\b" % "|".join(_ALL_MONTH_NAMES.keys()),
        re.I,
    ),
    # "by/due DD <month name>" — "by 5 April"
    re.compile(
        r"\b(?:by|due|before|avant|voor|vóór)\s+"
        r"(\d{1,2})\s+(%s)\b" % "|".join(_ALL_MONTH_NAMES.keys()),
        re.I,
    ),
    # Bare "tomorrow/morgen/demain" anywhere in the text
    re.compile(r"\b(tomorrow|morgen|demain)\b", re.I),
]


def extract_task_due_date(text: str) -> Optional[datetime]:
    """Return a datetime representing when a task is due, parsed from its text.

    Returns ``None`` if no recognisable date expression is found.
    All returned datetimes are set to 23:59:59 of the due day (end-of-day
    deadline convention) so that "due today" fires until midnight.
    """
    if not text:
        return None
    now = datetime.now()
    today = now.replace(hour=23, minute=59, second=59, microsecond=0)
    tomorrow = (now + timedelta(days=1)).replace(hour=23, minute=59, second=59, microsecond=0)

    for pat in _DUE_PATTERNS:
        m = pat.search(text)
        if not m:
            continue
        groups = [g for g in m.groups() if g is not None]
        token = groups[0].lower().strip() if groups else ""

        # Relative keywords
        if token in ("tomorrow", "morgen", "demain"):
            return tomorrow
        if token in ("today", "aujourd'hui", "vandaag", "aujourd' hui"):
            return today

        # YYYY-MM-DD
        try:
            if re.match(r"^\d{4}-\d{2}-\d{2}$", token):
                dt = datetime.strptime(token, "%Y-%m-%d")
                return dt.replace(hour=23, minute=59, second=59)
        except ValueError:
            pass

        # DD/MM/YYYY or DD-MM-YYYY
        try:
            if re.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{4}$", token):
                sep = "/" if "/" in token else "-"
                day, month, year = token.split(sep)
                dt = datetime(int(year), int(month), int(day), 23, 59, 59)
                return dt
        except (ValueError, TypeError):
            pass

        # "Month DD" — groups: (month_name, day)
        if len(groups) == 2:
            try:
                a, b = groups[0].lower(), groups[1].lower()
                if a in _ALL_MONTH_NAMES and b.isdigit():
                    year = now.year
                    dt = datetime(year, _ALL_MONTH_NAMES[a], int(b), 23, 59, 59)
                    # If the date has already passed this year, try next year
                    if dt < now:
                        dt = dt.replace(year=year + 1)
                    return dt
                if b in _ALL_MONTH_NAMES and a.isdigit():
                    year = now.year
                    dt = datetime(year, _ALL_MONTH_NAMES[b], int(a), 23, 59, 59)
                    if dt < now:
                        dt = dt.replace(year=year + 1)
                    return dt
            except (ValueError, TypeError):
                pass

    return None


def tasks_due_within(hours: float = 24.0) -> List[dict]:
    """Return pending tasks whose text contains a due date within *hours* hours from now.

    Each returned task dict is augmented with a ``"due_dt"`` key (a ``datetime``).
    """
    cutoff = datetime.now() + timedelta(hours=hours)
    results = []
    for task in task_list():
        due = extract_task_due_date(task.get("text", ""))
        if due is not None and due <= cutoff:
            results.append({**task, "due_dt": due})
    return results


# ---------------------------------------------------------------------------
# Deadline poll helper — called from reminder_poll_loop (C2)
# ---------------------------------------------------------------------------

# Tracks tasks already announced this session so we don't repeat every minute.
_announced_deadline_ids: set = set()


def _poll_task_deadlines(speaker: Any) -> None:
    """Speak a proactive alert for any task due within 24 hours (once per session)."""
    try:
        _, deps = _runtime()
        due_soon = tasks_due_within(hours=24.0)
        for task in due_soon:
            task_id = task.get("id")
            if task_id in _announced_deadline_ids:
                continue
            _announced_deadline_ids.add(task_id)
            text = task.get("text", "")
            due_dt: datetime = task["due_dt"]
            now = datetime.now()
            hours_left = (due_dt - now).total_seconds() / 3600
            if hours_left <= 1:
                time_label = "less than an hour"
            elif hours_left < 24:
                time_label = f"about {int(hours_left)} hour{'s' if int(hours_left) != 1 else ''}"
            else:
                time_label = "today"
            _deadline_msg = f"Heads up: task due in {time_label} — {text}"
            speaker.speak(_deadline_msg)
            try:
                from anora_core.runtime.notifications import toast
                toast("Anora — Task Deadline", f"Due in {time_label}: {text}")
            except Exception:
                pass
            deps["audit"]({"type": "task_deadline_alert", "id": task_id, "hours_left": round(hours_left, 1)})
    except Exception as exc:
        try:
            _runtime()[1]["audit"]({"type": "task_deadline_poll_error", "error": str(exc)})
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Reminders
# ---------------------------------------------------------------------------

def reminders_load() -> dict:
    state, deps = _runtime()
    try:
        return deps["load_json"](state["CFG"]["reminders_file"], {"reminders": []})
    except Exception as exc:
        from anora_core.utils import data_path
        resolved = data_path(state["CFG"]["reminders_file"])
        corrupt_path = resolved + ".corrupt"
        try:
            os.replace(resolved, corrupt_path)
        except OSError:
            pass
        deps["save_json"](state["CFG"]["reminders_file"], {"reminders": []})
        deps["audit"]({"type": "corrupt_file_recovery", "file": resolved,
                       "renamed_to": corrupt_path, "error": str(exc)})
        print(f"[reminders_load] Corrupt file renamed to {corrupt_path}, reset to empty.")
        return {"reminders": []}


def reminders_save(data: dict) -> None:
    state, deps = _runtime()
    deps["save_json"](state["CFG"]["reminders_file"], data)


def parse_time_hhmm(text: str) -> Optional[Tuple[int, int]]:
    match = re.match(r"^\s*(\d{1,2}):(\d{2})\s*$", text)
    if not match:
        return None
    hh = int(match.group(1))
    mm = int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh, mm


def parse_natural_reminder(text: str) -> Optional[Tuple[str, Dict[str, Any]]]:
    raw = (text or "").strip()
    if not raw:
        return None

    # "in 10m drink water" / "in 5 seconds beep" / "in 2h meeting"
    match = re.match(
        r"^in\s+(\d{1,5})\s*(s|sec|secs|second|seconds|m|min|mins|minute|minutes|h|hr|hrs|hour|hours)\s+(.+)$",
        raw,
        re.I,
    )
    if match:
        amount = int(match.group(1))
        unit = match.group(2).lower()
        body = match.group(3).strip()
        mult = 1
        if unit.startswith("m"):
            mult = 60
        elif unit.startswith("h"):
            mult = 3600
        return "relative", {"seconds": amount * mult, "text": body}

    # "tomorrow 09:30 standup"
    match = re.match(r"^tomorrow\s+(\d{1,2}:\d{2})\s+(.+)$", raw, re.I)
    if match:
        hhmm = match.group(1)
        body = match.group(2).strip()
        parsed = parse_time_hhmm(hhmm)
        if not parsed:
            return None
        hh, mm = parsed
        base = datetime.now() + timedelta(days=1)
        fire_dt = datetime(base.year, base.month, base.day, hh, mm, 0)
        return "once", {"epoch": int(fire_dt.timestamp()), "text": body}

    # "at 17:30 call mom"
    match = re.match(r"^at\s+(\d{1,2}:\d{2})\s+(.+)$", raw, re.I)
    if match:
        hhmm = match.group(1)
        body = match.group(2).strip()
        parsed = parse_time_hhmm(hhmm)
        if not parsed:
            return None
        hh, mm = parsed
        now = datetime.now()
        fire_dt = datetime(now.year, now.month, now.day, hh, mm, 0)
        if fire_dt.timestamp() <= time.time():
            fire_dt = fire_dt + timedelta(days=1)
        return "once", {"epoch": int(fire_dt.timestamp()), "text": body}

    return None


def reminder_add(hhmm: str, text: str) -> Tuple[bool, str]:
    parsed = parse_time_hhmm(hhmm)
    if not parsed:
        return False, "Use time like 17:30"

    _, deps = _runtime()
    hh, mm = parsed
    reminders = reminders_load()
    reminders["reminders"].append(
        {
            "id": int(time.time() * 1000),
            "type": "daily",
            "hh": hh,
            "mm": mm,
            "text": text,
            "ts": deps["now_ts"](),
            "fired_today": False,
            "last_fire_date": None,
        }
    )
    reminders_save(reminders)
    deps["audit"]({"type": "reminder_add", "time": hhmm, "text": text})
    return True, f"Reminder set: {text} at {hh:02d}:{mm:02d} daily"


def reminder_add_once(epoch_s: int, text: str) -> Tuple[bool, str]:
    if epoch_s <= int(time.time()):
        return False, "Reminder time is in the past."

    _, deps = _runtime()
    reminders = reminders_load()
    reminders["reminders"].append(
        {
            "id": int(time.time() * 1000),
            "type": "once",
            "fire_epoch": int(epoch_s),
            "text": text,
            "ts": deps["now_ts"](),
            "fired": False,
        }
    )
    reminders_save(reminders)
    deps["audit"]({"type": "reminder_add_once", "epoch": int(epoch_s), "text": text})
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(int(epoch_s)))
    return True, f"Reminder set: {text} at {when}"


def reminder_list() -> List[dict]:
    return reminders_load().get("reminders", [])


def reminder_delete(reminder_id: int) -> Tuple[bool, str]:
    _, deps = _runtime()
    reminders = reminders_load()
    before = len(reminders.get("reminders", []))
    reminders["reminders"] = [
        r for r in reminders.get("reminders", [])
        if int(r["id"]) != int(reminder_id)
    ]
    reminders_save(reminders)
    removed = before - len(reminders.get("reminders", []))
    deps["audit"]({"type": "reminder_delete", "id": reminder_id, "removed": removed})
    return removed > 0, "Reminder deleted." if removed > 0 else "Reminder not found."


def reminder_poll_loop(speaker: Any, stop_event: threading.Event) -> None:
    while not stop_event.is_set():
        try:
            state, deps = _runtime()
            reminders = reminders_load()
            changed = False
            local_time = time.localtime()
            today = f"{local_time.tm_year:04d}-{local_time.tm_mon:02d}-{local_time.tm_mday:02d}"

            for reminder in reminders.get("reminders", []):
                if reminder.get("type") == "once":
                    if not reminder.get("fired") and int(reminder.get("fire_epoch", 0)) <= int(time.time()):
                        _msg = deps["localized_text"]("reminder_fired", text=reminder.get("text"))
                        speaker.speak(_msg)
                        try:
                            from anora_core.runtime.notifications import toast
                            toast("Anora Reminder", reminder.get("text", _msg))
                        except Exception:
                            pass
                        deps["audit"](
                            {
                                "type": "reminder_fired_once",
                                "id": reminder.get("id"),
                                "text": reminder.get("text"),
                            }
                        )
                        reminder["fired"] = True
                        changed = True
                    continue

                if reminder.get("last_fire_date") != today:
                    reminder["fired_today"] = False

                if (
                    not reminder.get("fired_today")
                    and reminder.get("hh") == local_time.tm_hour
                    and reminder.get("mm") == local_time.tm_min
                ):
                    _msg = deps["localized_text"]("reminder_fired", text=reminder.get("text"))
                    speaker.speak(_msg)
                    try:
                        from anora_core.runtime.notifications import toast
                        toast("Anora Reminder", reminder.get("text", _msg))
                    except Exception:
                        pass
                    deps["audit"](
                        {
                            "type": "reminder_fired",
                            "id": reminder.get("id"),
                            "text": reminder.get("text"),
                        }
                    )
                    reminder["fired_today"] = True
                    reminder["last_fire_date"] = today
                    changed = True

            if changed:
                reminders["reminders"] = [
                    r for r in reminders.get("reminders", [])
                    if not (r.get("type") == "once" and r.get("fired"))
                ]
                reminders_save(reminders)

            # C2: Proactive deadline check — scan tasks for due-soon dates
            _poll_task_deadlines(speaker)

        except Exception as exc:
            try:
                _runtime()[1]["audit"]({"type": "reminder_poll_error", "error": str(exc)})
            except Exception:
                pass

        stop_event.wait(state["CFG"]["reminder_poll_seconds"])


__all__ = [
    "extract_task_due_date",
    "parse_natural_reminder",
    "parse_time_hhmm",
    "reminder_add",
    "reminder_add_once",
    "reminder_delete",
    "reminder_list",
    "reminder_poll_loop",
    "reminders_load",
    "reminders_save",
    "task_add",
    "task_clear_done",
    "task_delete",
    "task_done",
    "task_list",
    "tasks_due_within",
    "tasks_load",
    "tasks_save",
]
