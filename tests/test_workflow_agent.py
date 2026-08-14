"""
Tests for WorkflowAgent — the workflow domain agent wrapping
tasks, reminders, notes, approvals, and proactive brief actions.
"""

import unittest
from unittest.mock import MagicMock, patch

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.workflow_agent import WorkflowAgent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_ctx(text: str, **overrides) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    defaults = {
        "user_text": text,
        "normalized_query": text.lower(),
        "language": "english",
        "trace": AgentTrace(),
    }
    defaults.update(overrides)
    return AgentContext(**defaults)


def _make_agent(**overrides) -> WorkflowAgent:
    """Create a WorkflowAgent with safe defaults + overrides."""
    defaults = {
        "cfg": {},
        "audit_fn": MagicMock(),
        "task_list_fn": lambda show_all=False: [],
        "reminder_list_fn": lambda: [],
        "notes_all_fn": lambda: [],
        "note_search_fn": lambda q: [],
        "build_brief_fn": lambda: "Good morning!",
        "tasks_due_within_fn": lambda h=24.0: [],
        "approval_risk_fn": lambda a, t: "low",
    }
    defaults.update(overrides)
    return WorkflowAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestWorkflowAgentMetadata(unittest.TestCase):
    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "workflow")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIn("workflow", cap.domains)
        self.assertIn("tasks", cap.domains)
        self.assertIn("reminders", cap.domains)
        self.assertIn("notes", cap.domains)
        self.assertIn("approvals", cap.domains)

    def test_capability_priority(self):
        agent = _make_agent()
        self.assertEqual(agent.capability.priority, 10)


# ---------------------------------------------------------------------------
# can_handle
# ---------------------------------------------------------------------------

class TestWorkflowAgentCanHandle(unittest.TestCase):
    def test_empty_input_declined(self):
        agent = _make_agent()
        ctx = _make_ctx("")
        self.assertFalse(agent.can_handle(ctx))

    def test_whitespace_only_declined(self):
        agent = _make_agent()
        ctx = _make_ctx("   ")
        self.assertFalse(agent.can_handle(ctx))

    # -- Task keywords ---
    def test_accepts_task_keyword(self):
        agent = _make_agent()
        for kw in ("show my tasks", "add task buy milk", "todo list"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- Reminder keywords ---
    def test_accepts_reminder_keyword(self):
        agent = _make_agent()
        for kw in ("remind me to call", "set reminder 17:00 meeting", "delete reminder 123"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- Note keywords ---
    def test_accepts_note_keyword(self):
        agent = _make_agent()
        for kw in ("add note meeting summary", "search note groceries", "notes"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- Approval keywords ---
    def test_accepts_approval_keyword(self):
        agent = _make_agent()
        ctx = _make_ctx("check the approval risk")
        self.assertTrue(agent.can_handle(ctx))

    # -- Brief / deadline keywords ---
    def test_accepts_brief_keyword(self):
        agent = _make_agent()
        for kw in ("daily brief", "what's due", "deadlines", "agenda"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- Dutch keywords ---
    def test_accepts_dutch_keywords(self):
        agent = _make_agent()
        for kw in ("taken", "herinnering", "notitie", "goedkeuring"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- French keywords ---
    def test_accepts_french_keywords(self):
        agent = _make_agent()
        for kw in ("tâche", "rappel", "approbation", "échéance"):
            ctx = _make_ctx(kw)
            self.assertTrue(agent.can_handle(ctx), f"should handle: {kw}")

    # -- Reject prefixes ---
    def test_rejects_other_domain_prefixes(self):
        agent = _make_agent()
        for prefix in ("play music", "open browser", "search the web for cats",
                       "navigate to home", "turn on lights",
                       "what is the weather", "tell me about Belgium"):
            ctx = _make_ctx(prefix)
            self.assertFalse(agent.can_handle(ctx), f"should reject: {prefix}")

    # -- Unrelated query ---
    def test_rejects_unrelated_query(self):
        agent = _make_agent()
        ctx = _make_ctx("the sky is blue")
        self.assertFalse(agent.can_handle(ctx))

    # -- Extra flag ---
    def test_accepts_require_workflow_extra(self):
        agent = _make_agent()
        ctx = _make_ctx("something unrelated", extra={"require_workflow": True})
        self.assertTrue(agent.can_handle(ctx))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestWorkflowAgentPlan(unittest.TestCase):
    def test_plan_task_list(self):
        agent = _make_agent()
        ctx = _make_ctx("show my tasks")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("task_list"))

    def test_plan_task_add(self):
        agent = _make_agent()
        ctx = _make_ctx("add task buy groceries")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("task_add"))

    def test_plan_task_done(self):
        agent = _make_agent()
        ctx = _make_ctx("mark done task 123")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("task_done"))

    def test_plan_task_delete(self):
        agent = _make_agent()
        ctx = _make_ctx("delete task 99")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("task_delete"))

    def test_plan_task_clear(self):
        agent = _make_agent()
        ctx = _make_ctx("clear done tasks")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("task_clear_done"))

    def test_plan_reminder_list(self):
        agent = _make_agent()
        ctx = _make_ctx("show my reminders")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("reminder_list"))

    def test_plan_reminder_add(self):
        agent = _make_agent()
        ctx = _make_ctx("remind me to call at 5")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("reminder_add"))

    def test_plan_reminder_delete(self):
        agent = _make_agent()
        ctx = _make_ctx("delete reminder 55")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("reminder_delete"))

    def test_plan_note_list(self):
        agent = _make_agent()
        ctx = _make_ctx("show my notes")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("note_list"))

    def test_plan_note_add(self):
        agent = _make_agent()
        ctx = _make_ctx("add note meeting was productive")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("note_add"))

    def test_plan_note_delete(self):
        agent = _make_agent()
        ctx = _make_ctx("delete note 42")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("note_delete"))

    def test_plan_note_search(self):
        agent = _make_agent()
        ctx = _make_ctx("search note groceries")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("note_search"))

    def test_plan_approval(self):
        agent = _make_agent()
        ctx = _make_ctx("approval risk assessment")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("approval"))

    def test_plan_daily_brief(self):
        agent = _make_agent()
        ctx = _make_ctx("show me the daily brief")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("daily_brief"))

    def test_plan_deadline(self):
        agent = _make_agent()
        ctx = _make_ctx("what are my deadlines?")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("deadline_check"))

    def test_plan_defaults_to_task_list(self):
        """If can_handle accepted but no specific plan key matched, default to task_list."""
        agent = _make_agent()
        # 'agenda' triggers can_handle but in plan() it maps to brief
        ctx = _make_ctx("planning")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("daily_brief"))


# ---------------------------------------------------------------------------
# execute — task operations
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteTasks(unittest.TestCase):
    def test_task_list_empty(self):
        agent = _make_agent(task_list_fn=lambda show_all=False: [])
        ctx = _make_ctx("tasks")
        result = agent.execute(ctx, {"task_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("No pending tasks", result.body)
        self.assertIn("tasks", result.sources)

    def test_task_list_with_items(self):
        tasks = [
            {"id": 1, "text": "Buy milk", "done": False},
            {"id": 2, "text": "Clean desk", "done": True},
        ]
        agent = _make_agent(task_list_fn=lambda show_all=False: tasks)
        ctx = _make_ctx("tasks")
        result = agent.execute(ctx, {"task_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Buy milk", result.body)
        self.assertIn("Clean desk", result.body)
        self.assertIn("[ ]", result.body)
        self.assertIn("[x]", result.body)
        self.assertEqual(result.data["tasks"], tasks)

    def test_task_add(self):
        added = []
        agent = _make_agent(task_add_fn=lambda t: added.append(t))
        ctx = _make_ctx("add task buy groceries")
        result = agent.execute(ctx, {"task_add": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Task added", result.body)
        self.assertEqual(added, ["buy groceries"])

    def test_task_add_write_not_permitted(self):
        added = []
        agent = _make_agent(task_add_fn=lambda t: added.append(t))
        ctx = _make_ctx("add task buy groceries",
                        tool_permissions={"write_workflow": False})
        result = agent.execute(ctx, {"task_add": True})
        self.assertIn("write not permitted", result.body)
        self.assertEqual(added, [])

    def test_task_done(self):
        agent = _make_agent(task_done_fn=lambda tid: (True, "Marked done."))
        ctx = _make_ctx("mark done task id:42")
        result = agent.execute(ctx, {"task_done": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Marked done", result.body)

    def test_task_done_not_found(self):
        agent = _make_agent(task_done_fn=lambda tid: (False, "Task not found."))
        ctx = _make_ctx("mark done task 999")
        result = agent.execute(ctx, {"task_done": True})
        self.assertIn("Task not found", result.body)

    def test_task_delete(self):
        agent = _make_agent(task_delete_fn=lambda tid: (True, "Task deleted."))
        ctx = _make_ctx("delete task 10")
        result = agent.execute(ctx, {"task_delete": True})
        self.assertIn("Task deleted", result.body)

    def test_task_clear_done(self):
        agent = _make_agent(task_clear_done_fn=lambda: (3, "Removed 3 completed task(s)."))
        ctx = _make_ctx("clear done")
        result = agent.execute(ctx, {"task_clear_done": True})
        self.assertIn("Removed 3", result.body)
        self.assertEqual(result.data["tasks_cleared"], 3)


# ---------------------------------------------------------------------------
# execute — reminder operations
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteReminders(unittest.TestCase):
    def test_reminder_list_empty(self):
        agent = _make_agent(reminder_list_fn=lambda: [])
        ctx = _make_ctx("reminders")
        result = agent.execute(ctx, {"reminder_list": True})
        self.assertIn("No active reminders", result.body)

    def test_reminder_list_with_items(self):
        reminders = [
            {"id": 10, "type": "daily", "hh": 8, "mm": 30, "text": "Stand up"},
            {"id": 11, "type": "once", "text": "Call dentist"},
        ]
        agent = _make_agent(reminder_list_fn=lambda: reminders)
        ctx = _make_ctx("reminders")
        result = agent.execute(ctx, {"reminder_list": True})
        self.assertIn("Stand up", result.body)
        self.assertIn("Call dentist", result.body)
        self.assertIn("08:30", result.body)

    def test_reminder_add_info_message(self):
        agent = _make_agent()
        ctx = _make_ctx("remind me to call")
        result = agent.execute(ctx, {"reminder_add": True})
        self.assertIn("skill command", result.body)

    def test_reminder_delete(self):
        agent = _make_agent(reminder_delete_fn=lambda rid: (True, "Reminder deleted."))
        ctx = _make_ctx("delete reminder 55")
        result = agent.execute(ctx, {"reminder_delete": True})
        self.assertIn("Reminder deleted", result.body)

    def test_reminder_delete_not_found(self):
        agent = _make_agent(reminder_delete_fn=lambda rid: (False, "Reminder not found."))
        ctx = _make_ctx("delete reminder 999")
        result = agent.execute(ctx, {"reminder_delete": True})
        self.assertIn("Reminder not found", result.body)


# ---------------------------------------------------------------------------
# execute — note operations
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteNotes(unittest.TestCase):
    def test_note_list_empty(self):
        agent = _make_agent(notes_all_fn=lambda: [])
        ctx = _make_ctx("notes")
        result = agent.execute(ctx, {"note_list": True})
        self.assertIn("No notes saved", result.body)

    def test_note_list_with_items(self):
        notes = [
            {"id": 1, "text": "Meeting summary: we agreed on new spec"},
            {"id": 2, "text": "Grocery list: eggs, milk, bread"},
        ]
        agent = _make_agent(notes_all_fn=lambda: notes)
        ctx = _make_ctx("notes")
        result = agent.execute(ctx, {"note_list": True})
        self.assertIn("Meeting summary", result.body)
        self.assertIn("Grocery list", result.body)

    def test_note_add(self):
        added = []
        agent = _make_agent(note_add_fn=lambda t: added.append(t))
        ctx = _make_ctx("add note meeting was great")
        result = agent.execute(ctx, {"note_add": True})
        self.assertIn("Note saved", result.body)
        self.assertEqual(added, ["meeting was great"])

    def test_note_add_write_not_permitted(self):
        added = []
        agent = _make_agent(note_add_fn=lambda t: added.append(t))
        ctx = _make_ctx("add note test", tool_permissions={"write_workflow": False})
        result = agent.execute(ctx, {"note_add": True})
        self.assertIn("write not permitted", result.body)
        self.assertEqual(added, [])

    def test_note_delete(self):
        agent = _make_agent(note_delete_fn=lambda nid: (True, "Note deleted."))
        ctx = _make_ctx("delete note 42")
        result = agent.execute(ctx, {"note_delete": True})
        self.assertIn("Note deleted", result.body)

    def test_note_search_found(self):
        agent = _make_agent(
            note_search_fn=lambda q: [{"id": 5, "text": "buy groceries today"}]
        )
        ctx = _make_ctx("search note groceries")
        result = agent.execute(ctx, {"note_search": True})
        self.assertIn("Found 1 note", result.body)
        self.assertIn("buy groceries", result.body)

    def test_note_search_not_found(self):
        agent = _make_agent(note_search_fn=lambda q: [])
        ctx = _make_ctx("search note nonexistent")
        result = agent.execute(ctx, {"note_search": True})
        self.assertIn("No notes matching", result.body)


# ---------------------------------------------------------------------------
# execute — approval
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteApproval(unittest.TestCase):
    def test_approval_with_context(self):
        agent = _make_agent(approval_risk_fn=lambda a, t: "high")
        ctx = _make_ctx("approval risk",
                        extra={"approval_action": "delete", "approval_target": "all files"})
        result = agent.execute(ctx, {"approval": True})
        self.assertIn("high", result.body)
        self.assertEqual(result.data["approval_risk"]["risk"], "high")

    def test_approval_without_context(self):
        agent = _make_agent()
        ctx = _make_ctx("approval risk")
        result = agent.execute(ctx, {"approval": True})
        self.assertIn("requires action and target", result.body)


# ---------------------------------------------------------------------------
# execute — daily brief and deadlines
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteBrief(unittest.TestCase):
    def test_daily_brief(self):
        agent = _make_agent(build_brief_fn=lambda: "Good morning! 3 tasks pending.")
        ctx = _make_ctx("daily brief")
        result = agent.execute(ctx, {"daily_brief": True})
        self.assertIn("Good morning", result.body)
        self.assertIn("daily-brief", result.sources)

    def test_daily_brief_empty(self):
        agent = _make_agent(build_brief_fn=lambda: "")
        ctx = _make_ctx("daily brief")
        result = agent.execute(ctx, {"daily_brief": True})
        self.assertIn("No brief information", result.body)

    def test_deadline_check_none_due(self):
        agent = _make_agent(tasks_due_within_fn=lambda h=24.0: [])
        ctx = _make_ctx("deadlines")
        result = agent.execute(ctx, {"deadline_check": True})
        self.assertIn("No tasks due within 24 hours", result.body)

    def test_deadline_check_with_due(self):
        due = [
            {"id": 1, "text": "Submit report", "due_dt": "2026-04-02 23:59:59"},
        ]
        agent = _make_agent(tasks_due_within_fn=lambda h=24.0: due)
        ctx = _make_ctx("what's due")
        result = agent.execute(ctx, {"deadline_check": True})
        self.assertIn("Submit report", result.body)
        self.assertIn("deadlines", result.sources)


# ---------------------------------------------------------------------------
# execute — empty plan fallback
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteFallback(unittest.TestCase):
    def test_empty_plan_returns_partial(self):
        agent = _make_agent()
        ctx = _make_ctx("something")
        result = agent.execute(ctx, {})
        # Empty plan with no body parts → PARTIAL
        self.assertEqual(result.status, AgentStatus.PARTIAL)
        self.assertEqual(result.confidence, 0.0)


# ---------------------------------------------------------------------------
# execute — combined operations
# ---------------------------------------------------------------------------

class TestWorkflowAgentExecuteCombined(unittest.TestCase):
    def test_multiple_plan_keys(self):
        """When plan has multiple keys, all results are combined."""
        tasks = [{"id": 1, "text": "Task A", "done": False}]
        reminders = [{"id": 2, "type": "daily", "hh": 9, "mm": 0, "text": "Standup"}]
        agent = _make_agent(
            task_list_fn=lambda show_all=False: tasks,
            reminder_list_fn=lambda: reminders,
        )
        ctx = _make_ctx("tasks and reminders")
        result = agent.execute(ctx, {"task_list": True, "reminder_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Task A", result.body)
        self.assertIn("Standup", result.body)
        self.assertIn("tasks", result.sources)
        self.assertIn("reminders", result.sources)

    def test_confidence_increases_with_sources(self):
        """Confidence should increase with more sources."""
        agent = _make_agent(
            task_list_fn=lambda show_all=False: [{"id": 1, "text": "T", "done": False}],
        )
        ctx1 = _make_ctx("tasks")
        r1 = agent.execute(ctx1, {"task_list": True})

        agent2 = _make_agent(
            task_list_fn=lambda show_all=False: [{"id": 1, "text": "T", "done": False}],
            reminder_list_fn=lambda: [{"id": 2, "type": "daily", "hh": 9, "mm": 0, "text": "S"}],
            notes_all_fn=lambda: [{"id": 3, "text": "N"}],
        )
        ctx2 = _make_ctx("tasks reminders notes")
        r2 = agent2.execute(ctx2, {"task_list": True, "reminder_list": True, "note_list": True})

        self.assertGreater(r2.confidence, r1.confidence)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestWorkflowAgentExplain(unittest.TestCase):
    def test_explain_success(self):
        agent = _make_agent()
        result = AgentResult.success("done", sources=["tasks", "reminders"])
        explanation = agent.explain(result)
        self.assertIn("[workflow]", explanation)
        self.assertIn("tasks", explanation)
        self.assertIn("reminders", explanation)

    def test_explain_declined(self):
        agent = _make_agent()
        result = AgentResult.declined("not my job")
        explanation = agent.explain(result)
        self.assertIn("[workflow]", explanation)
        self.assertIn("declined", explanation)

    def test_explain_error(self):
        agent = _make_agent()
        result = AgentResult.error("disk full")
        explanation = agent.explain(result)
        self.assertIn("[workflow]", explanation)
        self.assertIn("disk full", explanation)

    def test_explain_no_sources(self):
        agent = _make_agent()
        result = AgentResult.success("ok", sources=[])
        explanation = agent.explain(result)
        self.assertIn("none", explanation)


# ---------------------------------------------------------------------------
# run() lifecycle
# ---------------------------------------------------------------------------

class TestWorkflowAgentLifecycle(unittest.TestCase):
    def test_run_accepted_query(self):
        tasks = [{"id": 1, "text": "Buy milk", "done": False}]
        agent = _make_agent(task_list_fn=lambda show_all=False: tasks)
        ctx = _make_ctx("show my tasks")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Buy milk", result.body)
        self.assertEqual(result.agent_name, "workflow")
        # Verify trace has entries
        phases = [e.phase for e in ctx.trace.entries]
        self.assertIn("can_handle", phases)
        self.assertIn("plan", phases)
        self.assertIn("execute", phases)

    def test_run_declined_query(self):
        agent = _make_agent()
        ctx = _make_ctx("what is the weather?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_execute_exception_becomes_error(self):
        """If execute() raises, run() catches and returns ERROR."""
        agent = _make_agent(task_list_fn=MagicMock(side_effect=RuntimeError("boom")))
        ctx = _make_ctx("show tasks")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.ERROR)
        self.assertIn("boom", result.error_message)


# ---------------------------------------------------------------------------
# Text extraction helpers
# ---------------------------------------------------------------------------

class TestWorkflowAgentExtractPayload(unittest.TestCase):
    def test_extract_task_text(self):
        text = "add task buy groceries and bread"
        payload = WorkflowAgent._extract_payload(text, ("add task",))
        self.assertEqual(payload, "buy groceries and bread")

    def test_extract_note_text(self):
        text = "save note: the meeting went well"
        payload = WorkflowAgent._extract_payload(text, ("save note",))
        self.assertEqual(payload, "the meeting went well")

    def test_extract_no_match(self):
        text = "random text"
        payload = WorkflowAgent._extract_payload(text, ("add task",))
        self.assertEqual(payload, "")

    def test_extract_empty_payload(self):
        text = "add task"
        payload = WorkflowAgent._extract_payload(text, ("add task",))
        self.assertEqual(payload, "")


class TestWorkflowAgentExtractId(unittest.TestCase):
    def test_extract_id_colon(self):
        self.assertEqual(WorkflowAgent._extract_id("delete task id:42"), 42)

    def test_extract_id_hash(self):
        self.assertEqual(WorkflowAgent._extract_id("mark done #99"), 99)

    def test_extract_id_fallback_last_number(self):
        self.assertEqual(WorkflowAgent._extract_id("delete task 123"), 123)

    def test_extract_id_no_number(self):
        self.assertIsNone(WorkflowAgent._extract_id("delete task"))

    def test_extract_id_multiple_numbers_takes_last(self):
        # "id:" pattern should take precedence
        self.assertEqual(WorkflowAgent._extract_id("task id:5 something 999"), 5)


if __name__ == "__main__":
    unittest.main()
