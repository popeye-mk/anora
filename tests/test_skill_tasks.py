"""Tests for skills/tasks.py — taskadd, tasks, taskdone, taskdelete, clearcompleted."""

import sys
import time
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- In-memory task store --------------------------------------------------

_task_store: dict = {"tasks": []}
_next_id = 1


def _reset_store():
    global _next_id
    _task_store["tasks"] = []
    _next_id = 1


def _task_add(text):
    global _next_id
    _task_store["tasks"].append(
        {"id": _next_id, "ts": "2026-04-01T00:00:00Z", "text": text, "done": False}
    )
    _next_id += 1


def _task_done(task_id):
    for t in _task_store["tasks"]:
        if int(t["id"]) == int(task_id):
            t["done"] = True
            return True, "Marked done."
    return False, "Task not found."


def _task_delete(task_id):
    before = len(_task_store["tasks"])
    _task_store["tasks"] = [t for t in _task_store["tasks"] if int(t["id"]) != int(task_id)]
    removed = before - len(_task_store["tasks"])
    return removed > 0, "Task deleted." if removed > 0 else "Task not found."


def _task_list(show_all=False):
    if show_all:
        return list(_task_store["tasks"])
    return [t for t in _task_store["tasks"] if not t.get("done")]


def _task_clear_done():
    before = len(_task_store["tasks"])
    _task_store["tasks"] = [t for t in _task_store["tasks"] if not t.get("done")]
    removed = before - len(_task_store["tasks"])
    return removed, f"Removed {removed} completed task(s)."


# --- Fake anora module ----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.CFG = {"tasks_file": "tasks.json"}
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)

# --- Stub anora_core.workflow modules so the skill imports resolve ---------

_fake_tm = types.ModuleType("anora_core.workflow.task_management")
_fake_tm.task_add = _task_add
_fake_tm.task_done = _task_done
_fake_tm.task_delete = _task_delete
_fake_tm.task_list = _task_list
_fake_tm.task_clear_done = _task_clear_done
_fake_tm.parse_natural_reminder = MagicMock(return_value=None)
_fake_tm.reminder_add = MagicMock(return_value=(True, "Reminder set."))
_fake_tm.reminder_add_once = MagicMock(return_value=(True, "Reminder set."))
_fake_tm.reminder_delete = MagicMock(return_value=(True, "Deleted."))
_fake_tm.reminder_list = MagicMock(return_value=[])

_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.require_approval = MagicMock(return_value=True)

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.task_management": _fake_tm,
    "anora_core.workflow.approval": _fake_approval,
}

_SKILL_REBINDS = {
    "skills.tasks": [
        "skill_taskadd", "skill_tasks", "skill_taskdone",
        "skill_taskdelete", "skill_clearcompleted",
    ],
}

# Placeholders — conftest re-imports skills.tasks and binds these names.
skill_taskadd = skill_tasks = skill_taskdone = None
skill_taskdelete = skill_clearcompleted = None


# =========================================================================
# skill_taskadd
# =========================================================================

class TestSkillTaskAdd(unittest.TestCase):
    """skill_taskadd() adds a task to the store."""

    def setUp(self):
        _reset_store()

    def test_add_task(self):
        result = skill_taskadd("Buy groceries", MagicMock())
        self.assertTrue(result.ok)
        self.assertEqual(len(_task_store["tasks"]), 1)
        self.assertEqual(_task_store["tasks"][0]["text"], "Buy groceries")

    def test_add_empty_shows_usage(self):
        result = skill_taskadd("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("taskadd_usage", result.message)


# =========================================================================
# skill_tasks (list)
# =========================================================================

class TestSkillTaskList(unittest.TestCase):
    """skill_tasks() lists pending or all tasks."""

    def setUp(self):
        _reset_store()

    def test_list_empty(self):
        result = skill_tasks("", MagicMock())
        self.assertTrue(result.ok)
        # Returns the localized_text key for no tasks
        self.assertIn("no_pending_tasks", result.message)

    def test_list_pending_hides_done(self):
        _task_add("Task A")
        _task_add("Task B")
        _task_done(1)
        result = skill_tasks("", MagicMock())
        self.assertTrue(result.ok)
        self.assertNotIn("Task A", result.message)
        self.assertIn("Task B", result.message)

    def test_list_all_shows_done(self):
        _task_add("Task A")
        _task_done(1)
        result = skill_tasks("all", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Task A", result.message)
        self.assertIn("done", result.message)


# =========================================================================
# skill_taskdone
# =========================================================================

class TestSkillTaskDone(unittest.TestCase):
    """skill_taskdone() marks a task as completed."""

    def setUp(self):
        _reset_store()

    def test_complete_existing_task(self):
        _task_add("Do laundry")
        result = skill_taskdone("1", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("done", result.message.lower())
        self.assertTrue(_task_store["tasks"][0]["done"])

    def test_complete_nonexistent_task(self):
        result = skill_taskdone("999", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("not found", result.message.lower())

    def test_complete_invalid_id(self):
        result = skill_taskdone("abc", MagicMock())
        self.assertFalse(result.ok)


# =========================================================================
# skill_taskdelete
# =========================================================================

class TestSkillTaskDelete(unittest.TestCase):
    """skill_taskdelete() removes a task by ID."""

    def setUp(self):
        _reset_store()

    def test_delete_existing_task(self):
        _task_add("Temp task")
        result = skill_taskdelete("1", MagicMock())
        self.assertTrue(result.ok)
        self.assertEqual(len(_task_store["tasks"]), 0)

    def test_delete_nonexistent_task(self):
        result = skill_taskdelete("999", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("not found", result.message.lower())


# =========================================================================
# skill_clearcompleted
# =========================================================================

class TestSkillClearCompleted(unittest.TestCase):
    """skill_clearcompleted() removes all done tasks."""

    def setUp(self):
        _reset_store()

    def test_clear_done_tasks(self):
        _task_add("Task A")
        _task_add("Task B")
        _task_done(1)
        result = skill_clearcompleted("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("1", result.message)  # "Removed 1 completed task(s)."
        self.assertEqual(len(_task_store["tasks"]), 1)
        self.assertEqual(_task_store["tasks"][0]["text"], "Task B")

    def test_clear_none_done(self):
        _task_add("Task A")
        result = skill_clearcompleted("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("0", result.message)


if __name__ == "__main__":
    unittest.main()
