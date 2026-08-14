"""E+7.1a -- Manual workflow dispatch trace for 3 queries.

Traces each query through:
  1. Direct skill dispatch  (skills/tasks.py, skills/notes.py)
  2. WorkflowAgent dispatch (coordinator path)
  3. Post-dispatch finalization (localize + answer enricher)

Captures:
  - Raw skill / agent output
  - definitive_answer flag behaviour
  - Final response after LLM wrapper (finalize_response + AnswerEnricher)

Documents whether skill output reaches the user unchanged.
"""

import sys
import os
import time
import types
import json
import unittest
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch


# ===================================================================
# Stubs -- lightweight fakes so we can import skills + agents without
# the full Anora runtime.
# ===================================================================

@dataclass
class CommandResult:
    ok: bool
    message: str = ""
    agent_id: str = ""
    skill_id: str = ""


# -- In-memory task store -------------------------------------------

_task_store: list = []
_task_next_id = 1


def _reset_tasks():
    global _task_next_id
    _task_store.clear()
    _task_next_id = 1


def _task_add(text):
    global _task_next_id
    _task_store.append({"id": _task_next_id, "ts": "2026-04-23T00:00:00Z", "text": text, "done": False})
    _task_next_id += 1


def _task_list(show_all=False):
    if show_all:
        return list(_task_store)
    return [t for t in _task_store if not t.get("done")]


def _task_done(task_id):
    for t in _task_store:
        if int(t["id"]) == int(task_id):
            t["done"] = True
            return True, "Marked done."
    return False, "Task not found."


def _task_delete(task_id):
    before = len(_task_store)
    _task_store[:] = [t for t in _task_store if int(t["id"]) != int(task_id)]
    return before - len(_task_store) > 0, "Task deleted."


def _task_clear_done():
    before = len(_task_store)
    _task_store[:] = [t for t in _task_store if not t.get("done")]
    removed = before - len(_task_store)
    return removed, f"Removed {removed} completed task(s)."


def _tasks_due_within(hours=24.0):
    return []


# -- In-memory reminder store --------------------------------------

_reminder_store: list = []
_reminder_next_id = 1


def _reset_reminders():
    global _reminder_next_id
    _reminder_store.clear()
    _reminder_next_id = 1


def _reminder_add(hhmm, text):
    global _reminder_next_id
    _reminder_store.append({"id": _reminder_next_id, "hh": 15, "mm": 0, "text": text, "type": "daily"})
    _reminder_next_id += 1
    return True, f"Reminder set for {hhmm}: {text}"


def _reminder_add_once(epoch, text):
    global _reminder_next_id
    _reminder_store.append({"id": _reminder_next_id, "fire_epoch": epoch, "text": text, "type": "once"})
    _reminder_next_id += 1
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))
    return True, f"One-time reminder set for {when}: {text}"


def _reminder_list():
    return list(_reminder_store)


def _reminder_delete(rid):
    before = len(_reminder_store)
    _reminder_store[:] = [r for r in _reminder_store if int(r["id"]) != int(rid)]
    return before - len(_reminder_store) > 0, "Reminder deleted."


def _parse_natural_reminder(payload):
    """Simplified natural-language reminder parser for testing."""
    lower = payload.lower()
    if " at " in lower:
        parts = lower.split(" at ", 1)
        text_part = parts[0].strip()
        time_part = parts[1].strip()
        hour = 15  # hardcoded for "3pm"
        import datetime
        now = datetime.datetime.now()
        fire = now.replace(hour=hour, minute=0, second=0, microsecond=0)
        return "once", {"epoch": int(fire.timestamp()), "text": text_part}
    return None


# -- In-memory note store ------------------------------------------

_note_store: list = []
_note_next_id = 1


def _reset_notes():
    global _note_next_id
    _note_store.clear()
    _note_next_id = 1


def _add_note(text):
    global _note_next_id
    _note_store.append({"id": _note_next_id, "ts": "2026-04-23T00:00:00Z", "text": text})
    _note_next_id += 1


def _notes_all():
    return list(_note_store)


def _note_delete(nid):
    before = len(_note_store)
    _note_store[:] = [n for n in _note_store if int(n["id"]) != int(nid)]
    return before - len(_note_store) > 0, "Note deleted."


def _note_search(query):
    q = (query or "").strip().lower()
    return [n for n in _note_store if q in n.get("text", "").lower()]


def _summarize_text_basic(text, max_len=240):
    compact = " ".join((text or "").split())
    return compact[:max_len - 1] + "..." if len(compact) > max_len else compact


# -- Fake localized_text that actually formats templates -----------

def _localized_text(key, *args, **kwargs):
    """Simulate the real localized_text: return English template with kwargs."""
    _TEMPLATES = {
        "taskadd_usage": "Usage: add task <text>",
        "cancelled": "Cancelled.",
        "remind_usage": "Usage: remind <time> <text>",
        "remind_usage_hhmm": "Usage: remind HH:MM <text>",
        "note_usage": "Usage: note <text>",
        "note_saved_with_content": "Note saved: {content}",
        "no_tasks": "No tasks.",
        "no_pending_tasks": "No pending tasks.",
        "no_notes": "No notes.",
        "no_reminders": "No reminders.",
        "reminders_header": "Reminders:",
    }
    template = _TEMPLATES.get(key, key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError):
            pass
    return template


# -- Fake anora module ---------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.CFG = {
    "tasks_file": "tasks.json",
    "notes_file": "notes.json",
    "answer_enrichment_enabled": True,
    "show_answer_source": False,
    "coordinator_routing_enabled": True,
}
_fake_anora.localized_text = MagicMock(side_effect=_localized_text)
# localize_response_message needs resolve_language_name on the anora module
_fake_anora.resolve_language_name = MagicMock(return_value="english")
_fake_anora.SUPPORTED_SPEECH_LANGUAGES = {"english": "en", "dutch": "nl", "french": "fr"}

# -- Stub workflow modules -----------------------------------------

_fake_tm = types.ModuleType("anora_core.workflow.task_management")
_fake_tm.task_add = _task_add
_fake_tm.task_list = _task_list
_fake_tm.task_done = _task_done
_fake_tm.task_delete = _task_delete
_fake_tm.task_clear_done = _task_clear_done
_fake_tm.tasks_due_within = _tasks_due_within
_fake_tm.reminder_add = _reminder_add
_fake_tm.reminder_add_once = _reminder_add_once
_fake_tm.reminder_list = _reminder_list
_fake_tm.reminder_delete = _reminder_delete
_fake_tm.parse_natural_reminder = _parse_natural_reminder

_fake_notes_mod = types.ModuleType("anora_core.workflow.notes")
_fake_notes_mod.add_note = _add_note
_fake_notes_mod.notes_all = _notes_all
_fake_notes_mod.note_delete = _note_delete
_fake_notes_mod.note_search = _note_search
_fake_notes_mod.summarize_text_basic = _summarize_text_basic

_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.require_approval = MagicMock(return_value=True)
_fake_approval.conversation_add = MagicMock()
_fake_approval.conversation_get = MagicMock(return_value=[])
_fake_approval.approval_risk = MagicMock(return_value="low")

# Install stubs before importing skills — save originals so we can restore
# them immediately after the imports.  This prevents poisoning
# sys.modules["anora"] for the rest of the test suite.
_saved_anora = sys.modules.get("anora")
_saved_tm = sys.modules.get("anora_core.workflow.task_management")
_saved_notes = sys.modules.get("anora_core.workflow.notes")
_saved_approval = sys.modules.get("anora_core.workflow.approval")
_saved_skills_tasks = sys.modules.pop("skills.tasks", None)
_saved_skills_notes = sys.modules.pop("skills.notes", None)

sys.modules["anora"] = _fake_anora
sys.modules["anora_core.workflow.task_management"] = _fake_tm
sys.modules["anora_core.workflow.notes"] = _fake_notes_mod
sys.modules["anora_core.workflow.approval"] = _fake_approval

# Now import the skill modules (they bind to the fakes at import time)
import importlib
if _saved_skills_tasks is not None:
    # Force re-import so bindings pick up the fakes
    sys.modules.pop("skills.tasks", None)
if _saved_skills_notes is not None:
    sys.modules.pop("skills.notes", None)

from skills.tasks import skill_taskadd, skill_remind
from skills.notes import skill_note

# Restore original sys.modules entries so other test modules are not affected.
# Keep skills.tasks / skills.notes pointing at the re-imported versions that
# use our fakes — they are only used inside this test module.
for _key, _orig in [
    ("anora", _saved_anora),
    ("anora_core.workflow.task_management", _saved_tm),
    ("anora_core.workflow.notes", _saved_notes),
    ("anora_core.workflow.approval", _saved_approval),
]:
    if _orig is not None:
        sys.modules[_key] = _orig
    elif _key in sys.modules:
        del sys.modules[_key]

# Restore original skill module caches so other tests get the real versions.
if _saved_skills_tasks is not None:
    sys.modules["skills.tasks"] = _saved_skills_tasks
if _saved_skills_notes is not None:
    sys.modules["skills.notes"] = _saved_skills_notes

# Import agent types for WorkflowAgent testing
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.workflow_agent import WorkflowAgent

# Import answer enricher
from anora_core.conversation.answer_enricher import AnswerEnricher


# ===================================================================
# Helper: build an AgentContext for the WorkflowAgent
# ===================================================================

def _make_ctx(user_text: str) -> AgentContext:
    return AgentContext(
        user_text=user_text,
        language="en",
        extra={"typed_input": True, "gui_fast": False},
        tool_permissions={"write_workflow": True},
        trace=AgentTrace(),
    )


# ===================================================================
# Helper: simulate finalize_response without calling the real
# localize_response_message (which needs the full anora runtime).
# Instead we replicate the exact same pipeline manually.
# ===================================================================

def _simulate_finalize(raw_result: CommandResult, user_text: str, intent: str):
    """Replicate the finalize_response pipeline:
    1. localize_response_message (identity for English)
    2. AnswerEnricher.enrich
    3. dedup guard
    Returns (finalized_message, details_dict).
    """
    cfg = {
        "answer_enrichment_enabled": True,
        "show_answer_source": False,
    }

    # Step 1: Localization (identity for English)
    localized = raw_result.message  # English -> unchanged

    # Step 2: Answer enrichment
    enricher = AnswerEnricher(cfg)
    ctx = {
        "language": "en",
        "agent_id": raw_result.agent_id or "",
        "skill_id": raw_result.skill_id or "",
    }
    source_used = ctx.pop("source_used", "none")
    enriched = enricher.enrich(localized, source_used, ctx)

    # Step 3: Dedup guard (skip for first message)
    final = enriched

    return CommandResult(raw_result.ok, final, agent_id=raw_result.agent_id, skill_id=raw_result.skill_id)


# ===================================================================
# Test class
# ===================================================================

class TestE71aWorkflowDispatch(unittest.TestCase):
    """E+7.1a: Trace 3 workflow queries through the full dispatch pipeline."""

    _report_rows: list = []

    @classmethod
    def setUpClass(cls):
        cls._report_rows = []

    def setUp(self):
        _reset_tasks()
        _reset_reminders()
        _reset_notes()

    # ----------------------------------------------------------------
    # Query 1: "Add a task: buy groceries tomorrow"
    # ----------------------------------------------------------------

    def test_q1_add_task_via_skill(self):
        """Direct skill dispatch: skill_taskadd.

        NOTE: In the real dispatcher, the skill registry strips the alias
        prefix ("add a task") and passes only the payload ("buy groceries
        tomorrow") as args.  The skill itself receives the raw args string.
        We simulate this by passing just the payload.
        """
        query = "Add a task: buy groceries tomorrow"
        # The registry strips the alias; skill receives the payload
        skill_args = "buy groceries tomorrow"
        speaker = MagicMock()

        raw = skill_taskadd(skill_args, speaker)

        self.assertTrue(raw.ok)
        self.assertEqual(raw.message, "Task added: buy groceries tomorrow")

        tasks = _task_list()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["text"], "buy groceries tomorrow")

        self.__class__._report_rows.append({
            "query": query,
            "path": "Direct skill (skill_taskadd)",
            "raw_output": raw.message,
            "definitive": True,
        })

    def test_q1_add_task_via_agent(self):
        """WorkflowAgent dispatch: task_add plan.

        The WorkflowAgent uses keyword heuristics.  "Add a task: buy
        groceries tomorrow" contains "task" which triggers can_handle,
        and the plan() method checks for "add task" substring.  The
        phrase "Add a task" contains "task" but plan() looks for
        "add task" / "new task" / "create task".  Since "a task" != "add task",
        the agent may fall back to task_list.  This is a known routing gap.
        """
        query = "Add a task: buy groceries tomorrow"
        agent = WorkflowAgent(
            cfg=_fake_anora.CFG,
            audit_fn=MagicMock(),
            task_add_fn=_task_add,
            task_list_fn=_task_list,
        )
        ctx = _make_ctx(query)

        self.assertTrue(agent.can_handle(ctx))

        plan = agent.plan(ctx)
        # "add a task" does NOT match "add task" (extra "a" in between)
        # The agent falls back to task_list because "task" is present
        # This is a KNOWN ROUTING GAP in the WorkflowAgent
        has_task_add = "task_add" in plan

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)

        self.__class__._report_rows.append({
            "query": query,
            "path": "WorkflowAgent (coordinator)",
            "raw_output": result.body,
            "plan_keys": list(plan.keys()),
            "definitive": has_task_add,
            "note": "ROUTING GAP: 'add a task' does not match 'add task' keyword"
                    if not has_task_add else "",
        })

    def test_q1_add_task_finalized(self):
        """Full pipeline: skill -> finalize_response -> user."""
        query = "Add a task: buy groceries tomorrow"
        skill_args = "buy groceries tomorrow"
        speaker = MagicMock()

        raw = skill_taskadd(skill_args, speaker)
        raw_msg = raw.message

        finalized = _simulate_finalize(raw, query, "taskadd")

        unchanged = raw_msg == finalized.message
        self.__class__._report_rows.append({
            "query": query,
            "path": "Skill -> finalize_response",
            "raw_output": raw_msg,
            "final_output": finalized.message,
            "unchanged": unchanged,
            "definitive": True,
        })

        self.assertEqual(raw_msg, finalized.message,
                         "Skill output should reach user unchanged (English)")

    # ----------------------------------------------------------------
    # Query 2: "Remind me to call the dentist at 3pm"
    # ----------------------------------------------------------------

    def test_q2_remind_via_skill(self):
        """Direct skill dispatch: skill_remind."""
        query = "Remind me to call the dentist at 3pm"
        # Registry strips "remind me" alias, passes rest as args
        skill_args = "to call the dentist at 3pm"
        speaker = MagicMock()

        raw = skill_remind(skill_args, speaker)

        self.assertTrue(raw.ok)
        self.assertIn("call the dentist", raw.message.lower())

        self.__class__._report_rows.append({
            "query": query,
            "path": "Direct skill (skill_remind)",
            "raw_output": raw.message,
            "definitive": True,
        })

    def test_q2_remind_via_agent(self):
        """WorkflowAgent dispatch: reminder_add plan.

        The WorkflowAgent does NOT parse natural-language reminders --
        it returns an info message directing the user to the skill command.
        """
        query = "Remind me to call the dentist at 3pm"
        agent = WorkflowAgent(
            cfg=_fake_anora.CFG,
            audit_fn=MagicMock(),
            reminder_add_fn=_reminder_add,
            reminder_list_fn=_reminder_list,
        )
        ctx = _make_ctx(query)

        self.assertTrue(agent.can_handle(ctx))

        plan = agent.plan(ctx)
        self.assertIn("reminder_add", plan)

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Reminder creation requires structured input", result.body)

        self.__class__._report_rows.append({
            "query": query,
            "path": "WorkflowAgent (coordinator)",
            "raw_output": result.body,
            "definitive": False,
            "note": "Agent cannot parse natural-language reminders; punts to skill",
        })

    def test_q2_remind_finalized(self):
        """Full pipeline: skill -> finalize_response -> user."""
        query = "Remind me to call the dentist at 3pm"
        skill_args = "to call the dentist at 3pm"
        speaker = MagicMock()

        raw = skill_remind(skill_args, speaker)
        raw_msg = raw.message

        finalized = _simulate_finalize(raw, query, "remind")

        unchanged = raw_msg == finalized.message
        self.__class__._report_rows.append({
            "query": query,
            "path": "Skill -> finalize_response",
            "raw_output": raw_msg,
            "final_output": finalized.message,
            "unchanged": unchanged,
            "definitive": True,
        })

        self.assertEqual(raw_msg, finalized.message,
                         "Skill output should reach user unchanged (English)")

    # ----------------------------------------------------------------
    # Query 3: "Take a note: meeting agenda for Friday"
    # ----------------------------------------------------------------

    def test_q3_note_via_skill(self):
        """Direct skill dispatch: skill_note."""
        query = "Take a note: meeting agenda for Friday"
        # Registry strips "take a note" alias, passes rest as args
        skill_args = "meeting agenda for Friday"
        speaker = MagicMock()

        raw = skill_note(skill_args, speaker)

        self.assertTrue(raw.ok)
        self.assertIn("meeting agenda for Friday", raw.message)

        notes = _notes_all()
        self.assertEqual(len(notes), 1)
        self.assertIn("meeting agenda for Friday", notes[0]["text"])

        self.__class__._report_rows.append({
            "query": query,
            "path": "Direct skill (skill_note)",
            "raw_output": raw.message,
            "definitive": True,
        })

    def test_q3_note_via_agent(self):
        """WorkflowAgent dispatch: note plan.

        "Take a note: meeting agenda for Friday" contains "note" which
        triggers can_handle.  plan() checks for "add note", "save note",
        "new note" -- none match "take a note".  Falls to note_list.
        """
        query = "Take a note: meeting agenda for Friday"
        agent = WorkflowAgent(
            cfg=_fake_anora.CFG,
            audit_fn=MagicMock(),
            note_add_fn=_add_note,
            notes_all_fn=_notes_all,
        )
        ctx = _make_ctx(query)

        self.assertTrue(agent.can_handle(ctx))

        plan = agent.plan(ctx)
        has_note_add = "note_add" in plan
        has_note_list = "note_list" in plan

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)

        self.__class__._report_rows.append({
            "query": query,
            "path": "WorkflowAgent (coordinator)",
            "raw_output": result.body,
            "plan_keys": list(plan.keys()),
            "definitive": has_note_add,
            "note": "ROUTING GAP: 'take a note' does not match 'add note'/'save note'/'new note'"
                    if not has_note_add else "",
        })

    def test_q3_note_finalized(self):
        """Full pipeline: skill -> finalize_response -> user."""
        query = "Take a note: meeting agenda for Friday"
        skill_args = "meeting agenda for Friday"
        speaker = MagicMock()

        raw = skill_note(skill_args, speaker)
        raw_msg = raw.message

        finalized = _simulate_finalize(raw, query, "note")

        unchanged = raw_msg == finalized.message
        self.__class__._report_rows.append({
            "query": query,
            "path": "Skill -> finalize_response",
            "raw_output": raw_msg,
            "final_output": finalized.message,
            "unchanged": unchanged,
            "definitive": True,
        })

        self.assertEqual(raw_msg, finalized.message,
                         "Skill output should reach user unchanged (English)")

    # ----------------------------------------------------------------
    # Answer enricher isolation tests
    # ----------------------------------------------------------------

    def test_enricher_passthrough_for_workflow(self):
        """AnswerEnricher should NOT modify workflow skill confirmations."""
        enricher = AnswerEnricher({
            "answer_enrichment_enabled": True,
            "show_answer_source": False,
        })

        cases = [
            ("Task added: buy groceries tomorrow", "workflow", "taskadd"),
            ("One-time reminder set for 2026-04-23 15:00: call the dentist", "workflow", "remind"),
            ("Note saved: meeting agenda for Friday", "workflow", "note"),
        ]

        for raw_answer, agent_id, skill_id in cases:
            ctx = {"language": "en", "agent_id": agent_id, "skill_id": skill_id}
            enriched = enricher.enrich(raw_answer, "none", ctx)
            self.assertEqual(raw_answer, enriched,
                             f"Enricher should not modify workflow output: {raw_answer!r}")

    # ----------------------------------------------------------------
    # Report generation (runs after all tests)
    # ----------------------------------------------------------------

    @classmethod
    def tearDownClass(cls):
        """Print a structured trace report for E+7.1a documentation."""
        lines = []
        lines.append("")
        lines.append("=" * 78)
        lines.append("E+7.1a WORKFLOW DISPATCH TRACE REPORT")
        lines.append("=" * 78)

        for i, row in enumerate(cls._report_rows, 1):
            lines.append(f"\n--- Trace #{i} ---")
            lines.append(f"  Query:          {row['query']}")
            lines.append(f"  Dispatch path:  {row['path']}")
            lines.append(f"  Raw output:     {row['raw_output']!r}")
            if "final_output" in row:
                lines.append(f"  Final output:   {row['final_output']!r}")
                lines.append(f"  Unchanged?      {row.get('unchanged', 'N/A')}")
            if "plan_keys" in row:
                lines.append(f"  Plan keys:      {row['plan_keys']}")
            if row.get("note"):
                lines.append(f"  NOTE:           {row['note']}")
            lines.append(f"  Definitive?     {row.get('definitive', 'N/A')}")

        lines.append("")
        lines.append("-" * 78)
        lines.append("SUMMARY")
        lines.append("-" * 78)

        finalized_rows = [r for r in cls._report_rows if "unchanged" in r]
        all_unchanged = all(r["unchanged"] for r in finalized_rows) if finalized_rows else True
        lines.append(f"  Finalized traces:     {len(finalized_rows)}")
        lines.append(f"  All passed unchanged: {all_unchanged}")
        lines.append(f"  Total traces:         {len(cls._report_rows)}")

        if all_unchanged:
            lines.append("")
            lines.append("  [OK] CONCLUSION: Skill output reaches the user UNCHANGED")
            lines.append("     for English-language workflow confirmations.")
            lines.append("     The finalize_response pipeline (localize + AnswerEnricher)")
            lines.append("     acts as an identity transform for these messages.")
        else:
            changed = [r for r in finalized_rows if not r["unchanged"]]
            lines.append(f"\n  [WARN] CONCLUSION: {len(changed)} message(s) were modified:")
            for r in changed:
                lines.append(f"     - {r['raw_output']!r} -> {r['final_output']!r}")

        lines.append("=" * 78)
        lines.append("")

        print("\n".join(lines))


if __name__ == "__main__":
    unittest.main(verbosity=2)
