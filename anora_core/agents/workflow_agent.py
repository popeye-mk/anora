"""
Workflow domain agent — wraps ``anora_core.workflow`` for the coordinator.

Responsibilities:
- Task management (list, add, complete, delete, clear done)
- Reminder management (list, add, delete)
- Note management (list, add, delete, search)
- Approval risk assessment
- Proactive brief actions (daily brief, deadline awareness)

The agent does **not** own the background reminder poll loop or speaker
interactions — those remain in the runtime layer.  This class is a thin
orchestration wrapper that the coordinator can dispatch to when a query
involves workflow or productivity actions.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup cost low
# ---------------------------------------------------------------------------

_workflow_loaded = False


def _ensure_workflow():
    global _workflow_loaded
    if _workflow_loaded:
        return
    import anora_core.workflow.task_management  # noqa: F401
    import anora_core.workflow.notes  # noqa: F401
    import anora_core.workflow.approval  # noqa: F401
    _workflow_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_TASK_LIST = "task_list"
_PLAN_TASK_ADD = "task_add"
_PLAN_TASK_DONE = "task_done"
_PLAN_TASK_DELETE = "task_delete"
_PLAN_TASK_CLEAR = "task_clear_done"
_PLAN_REMINDER_LIST = "reminder_list"
_PLAN_REMINDER_ADD = "reminder_add"
_PLAN_REMINDER_DELETE = "reminder_delete"
_PLAN_NOTE_LIST = "note_list"
_PLAN_NOTE_ADD = "note_add"
_PLAN_NOTE_DELETE = "note_delete"
_PLAN_NOTE_SEARCH = "note_search"
_PLAN_APPROVAL = "approval"
_PLAN_BRIEF = "daily_brief"
_PLAN_DEADLINE = "deadline_check"


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_WORKFLOW_KEYWORDS = (
    # Tasks
    "task", "tasks", "to-do", "todo", "to do",
    "add task", "new task", "mark done", "task done", "delete task",
    "clear done", "clear completed",
    # Reminders
    "remind", "reminder", "reminders", "remind me",
    "set reminder", "delete reminder",
    # Notes
    "note", "notes", "add note", "save note", "delete note",
    "search note", "find note",
    # Approvals
    "approve", "approval", "risk",
    # Brief / proactive
    "daily brief", "brief", "what's due", "what is due",
    "deadline", "deadlines", "due today", "due tomorrow",
    "upcoming", "schedule", "agenda",
    # Dutch
    "taak", "taken", "herinnering", "herinner", "notitie", "notities",
    "goedkeuring", "agenda", "planning",
    # French
    "tâche", "tâches", "rappel", "rappels", "rappelle",
    "approbation", "échéance",
)

# Prefixes that belong to other domains — workflow should not grab them.
_REJECT_PREFIXES = (
    "play ", "set timer", "set alarm",
    "open ", "launch ", "run ", "start ",
    "search the web", "google ",
    "turn on", "turn off",
    "navigate to",
    "what is ", "what are ", "who is ", "who are ",
    "tell me about", "explain ",
    "how do ", "how to ",
    # Anti-collision: SmartHome routines — "routine" belongs to smart_home
    "run routine", "create routine", "new routine", "delete routine",
    "list routines", "show routines", "my routines",
    "bedtime routine", "morning routine", "goodnight routine",
    "leaving home routine", "arriving home routine",
    "voer routine uit", "maak routine", "nieuwe routine",
    "verwijder routine", "toon routines",
    "lance routine", "crée routine", "nouvelle routine",
    "routine coucher", "routine matin",
    # Anti-collision: Care domain — medication, family, shopping
    "medication", "medicijn", "médicament", "medicament",
    "shopping list", "boodschappenlijst", "liste de courses",
    "tell mama", "tell papa", "leave a message", "leave message",
)


class WorkflowAgent(AgentContract):
    """Domain agent wrapping the workflow subsystem (tasks, reminders, notes,
    approvals, and proactive brief actions).

    Constructor parameters are callback / config objects injected once at
    registration time so individual ``run()`` calls stay dependency-free.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    task_list_fn : callable, optional
        ``(show_all=False) -> list[dict]`` override for task listing.
    task_add_fn : callable, optional
        ``(text) -> None`` override for adding tasks.
    task_done_fn : callable, optional
        ``(task_id) -> (bool, str)`` override for marking tasks done.
    task_delete_fn : callable, optional
        ``(task_id) -> (bool, str)`` override for deleting tasks.
    task_clear_done_fn : callable, optional
        ``() -> (int, str)`` override for clearing completed tasks.
    reminder_list_fn : callable, optional
        ``() -> list[dict]`` override for reminder listing.
    reminder_add_fn : callable, optional
        ``(hhmm, text) -> (bool, str)`` override for adding reminders.
    reminder_delete_fn : callable, optional
        ``(reminder_id) -> (bool, str)`` override for deleting reminders.
    notes_all_fn : callable, optional
        ``() -> list[dict]`` override for listing notes.
    note_add_fn : callable, optional
        ``(text) -> None`` override for adding notes.
    note_delete_fn : callable, optional
        ``(note_id) -> (bool, str)`` override for deleting notes.
    note_search_fn : callable, optional
        ``(query) -> list[dict]`` override for searching notes.
    approval_risk_fn : callable, optional
        ``(action, target) -> str`` override for risk assessment.
    build_brief_fn : callable, optional
        ``() -> str`` override for daily brief text assembly.
    tasks_due_within_fn : callable, optional
        ``(hours) -> list[dict]`` override for deadline checking.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        task_list_fn: Optional[Callable] = None,
        task_add_fn: Optional[Callable] = None,
        task_done_fn: Optional[Callable] = None,
        task_delete_fn: Optional[Callable] = None,
        task_clear_done_fn: Optional[Callable] = None,
        reminder_list_fn: Optional[Callable] = None,
        reminder_add_fn: Optional[Callable] = None,
        reminder_delete_fn: Optional[Callable] = None,
        notes_all_fn: Optional[Callable] = None,
        note_add_fn: Optional[Callable] = None,
        note_delete_fn: Optional[Callable] = None,
        note_search_fn: Optional[Callable] = None,
        approval_risk_fn: Optional[Callable] = None,
        build_brief_fn: Optional[Callable] = None,
        tasks_due_within_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._task_list_fn = task_list_fn
        self._task_add_fn = task_add_fn
        self._task_done_fn = task_done_fn
        self._task_delete_fn = task_delete_fn
        self._task_clear_done_fn = task_clear_done_fn
        self._reminder_list_fn = reminder_list_fn
        self._reminder_add_fn = reminder_add_fn
        self._reminder_delete_fn = reminder_delete_fn
        self._notes_all_fn = notes_all_fn
        self._note_add_fn = note_add_fn
        self._note_delete_fn = note_delete_fn
        self._note_search_fn = note_search_fn
        self._approval_risk_fn = approval_risk_fn
        self._build_brief_fn = build_brief_fn
        self._tasks_due_within_fn = tasks_due_within_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "workflow"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(
            domains=("workflow", "tasks", "reminders", "notes", "approvals"),
            priority=10,
        )

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Accept queries involving tasks, reminders, notes, approvals, or
        proactive brief / deadline actions."""
        text = ctx.user_text.strip()
        if not text:
            return False

        lower = text.lower()

        # Fast reject: commands owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Positive match: workflow-related keywords
        for kw in _WORKFLOW_KEYWORDS:
            if kw in lower:
                return True

        # Accept if the coordinator explicitly requested workflow via extra
        if ctx.extra.get("require_workflow"):
            return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Decide which workflow operations are needed.

        Returns a plan dict whose keys tell ``execute()`` which operations
        to perform.
        """
        _ensure_workflow()
        lower = ctx.normalized_query or ctx.user_text.lower()
        plan: Dict[str, Any] = {}

        # --- Tasks -------------------------------------------------------
        if any(kw in lower for kw in (
            "clear done", "clear completed", "remove done", "remove completed",
        )):
            plan[_PLAN_TASK_CLEAR] = True
        elif any(kw in lower for kw in ("mark done", "task done", "complete task")):
            plan[_PLAN_TASK_DONE] = True
        elif any(kw in lower for kw in ("delete task", "remove task")):
            plan[_PLAN_TASK_DELETE] = True
        elif any(kw in lower for kw in (
            "add task", "new task", "create task",
            "taak toevoegen", "nieuwe taak",
            "ajouter tâche", "nouvelle tâche",
        )):
            plan[_PLAN_TASK_ADD] = True
        elif any(kw in lower for kw in (
            "task", "tasks", "to-do", "todo", "to do",
            "taken", "taak",
            "tâche", "tâches",
        )):
            plan[_PLAN_TASK_LIST] = True

        # --- Reminders ---------------------------------------------------
        if any(kw in lower for kw in ("delete reminder", "remove reminder")):
            plan[_PLAN_REMINDER_DELETE] = True
        elif any(kw in lower for kw in (
            "remind me", "set reminder", "add reminder",
            "herinner me", "herinnering instellen",
            "rappelle-moi", "ajouter rappel",
        )):
            plan[_PLAN_REMINDER_ADD] = True
        elif any(kw in lower for kw in (
            "reminder", "reminders",
            "herinnering", "herinneringen",
            "rappel", "rappels",
        )):
            plan[_PLAN_REMINDER_LIST] = True

        # --- Notes -------------------------------------------------------
        if any(kw in lower for kw in ("delete note", "remove note")):
            plan[_PLAN_NOTE_DELETE] = True
        elif any(kw in lower for kw in ("search note", "find note")):
            plan[_PLAN_NOTE_SEARCH] = True
        elif any(kw in lower for kw in (
            "add note", "save note", "new note",
            "notitie toevoegen", "nieuwe notitie",
            "ajouter note", "nouvelle note",
        )):
            plan[_PLAN_NOTE_ADD] = True
        elif any(kw in lower for kw in (
            "note", "notes", "notitie", "notities",
        )):
            plan[_PLAN_NOTE_LIST] = True

        # --- Approval ----------------------------------------------------
        if any(kw in lower for kw in ("approval", "approve", "risk", "goedkeuring", "approbation")):
            plan[_PLAN_APPROVAL] = True

        # --- Proactive brief / deadlines ---------------------------------
        if any(kw in lower for kw in (
            "daily brief", "brief", "agenda", "planning",
        )):
            plan[_PLAN_BRIEF] = True

        if any(kw in lower for kw in (
            "deadline", "deadlines", "due today", "due tomorrow",
            "what's due", "what is due", "upcoming",
            "échéance",
        )):
            plan[_PLAN_DEADLINE] = True

        # If nothing matched specifically but we got here via can_handle,
        # default to listing tasks (safe read-only overview)
        if not plan:
            plan[_PLAN_TASK_LIST] = True

        return plan

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Run the planned workflow operations and assemble results.

        Strategy:
        - Read operations (list, search, brief, deadline) always run.
        - Write operations (add, done, delete, clear) report what they
          would do, but actual mutation depends on whether ``tool_permissions``
          allow writes.  By default writes are allowed.
        """
        _ensure_workflow()
        plan = plan or {}
        sources: List[str] = []
        data: Dict[str, Any] = {}
        body_parts: List[str] = []

        write_allowed = ctx.tool_permissions.get("write_workflow", True)

        # -- Task operations -----------------------------------------------
        if plan.get(_PLAN_TASK_LIST):
            tasks = self._get_task_list()
            sources.append("tasks")
            data["tasks"] = tasks
            if tasks:
                lines = [f"- {'[x]' if t.get('done') else '[ ]'} {t.get('text', '')} (id:{t.get('id')})"
                         for t in tasks]
                body_parts.append(f"Tasks ({len(tasks)}):\n" + "\n".join(lines))
            else:
                body_parts.append("No pending tasks.")

        if plan.get(_PLAN_TASK_ADD):
            # Extract task text from user input
            task_text = self._extract_payload(ctx.user_text, (
                "add task", "new task", "create task",
                "taak toevoegen", "nieuwe taak",
                "ajouter tâche", "nouvelle tâche",
            ))
            if task_text and write_allowed:
                self._add_task(task_text)
                sources.append("task-add")
                data["task_added"] = task_text
                body_parts.append(f"Task added: {task_text}")
            elif task_text and not write_allowed:
                body_parts.append(f"Would add task: {task_text} (write not permitted)")
            else:
                body_parts.append("Could not extract task text from the request.")

        if plan.get(_PLAN_TASK_DONE):
            task_id = self._extract_id(ctx.user_text)
            if task_id is not None and write_allowed:
                ok, msg = self._mark_task_done(task_id)
                sources.append("task-done")
                data["task_done"] = {"id": task_id, "ok": ok, "message": msg}
                body_parts.append(msg)
            elif task_id is not None and not write_allowed:
                body_parts.append(f"Would mark task {task_id} done (write not permitted)")
            else:
                body_parts.append("Could not extract task ID from the request.")

        if plan.get(_PLAN_TASK_DELETE):
            task_id = self._extract_id(ctx.user_text)
            if task_id is not None and write_allowed:
                ok, msg = self._delete_task(task_id)
                sources.append("task-delete")
                data["task_deleted"] = {"id": task_id, "ok": ok, "message": msg}
                body_parts.append(msg)
            elif task_id is not None and not write_allowed:
                body_parts.append(f"Would delete task {task_id} (write not permitted)")
            else:
                body_parts.append("Could not extract task ID from the request.")

        if plan.get(_PLAN_TASK_CLEAR):
            if write_allowed:
                removed, msg = self._clear_done_tasks()
                sources.append("task-clear")
                data["tasks_cleared"] = removed
                body_parts.append(msg)
            else:
                body_parts.append("Would clear completed tasks (write not permitted)")

        # -- Reminder operations -------------------------------------------
        if plan.get(_PLAN_REMINDER_LIST):
            reminders = self._get_reminder_list()
            sources.append("reminders")
            data["reminders"] = reminders
            if reminders:
                lines = []
                for r in reminders:
                    if r.get("type") == "daily":
                        lines.append(f"- Daily {r.get('hh', 0):02d}:{r.get('mm', 0):02d} — {r.get('text', '')} (id:{r.get('id')})")
                    else:
                        lines.append(f"- Once — {r.get('text', '')} (id:{r.get('id')})")
                body_parts.append(f"Reminders ({len(reminders)}):\n" + "\n".join(lines))
            else:
                body_parts.append("No active reminders.")

        if plan.get(_PLAN_REMINDER_ADD):
            body_parts.append("Reminder creation requires structured input (time + text). "
                              "Use the skill command: remind me <time> <text>.")
            sources.append("reminder-info")

        if plan.get(_PLAN_REMINDER_DELETE):
            r_id = self._extract_id(ctx.user_text)
            if r_id is not None and write_allowed:
                ok, msg = self._delete_reminder(r_id)
                sources.append("reminder-delete")
                data["reminder_deleted"] = {"id": r_id, "ok": ok, "message": msg}
                body_parts.append(msg)
            elif r_id is not None and not write_allowed:
                body_parts.append(f"Would delete reminder {r_id} (write not permitted)")
            else:
                body_parts.append("Could not extract reminder ID from the request.")

        # -- Note operations -----------------------------------------------
        if plan.get(_PLAN_NOTE_LIST):
            notes = self._get_notes()
            sources.append("notes")
            data["notes"] = notes
            if notes:
                lines = [f"- {n.get('text', '')[:80]} (id:{n.get('id')})" for n in notes]
                body_parts.append(f"Notes ({len(notes)}):\n" + "\n".join(lines))
            else:
                body_parts.append("No notes saved.")

        if plan.get(_PLAN_NOTE_ADD):
            note_text = self._extract_payload(ctx.user_text, (
                "add note", "save note", "new note",
                "notitie toevoegen", "nieuwe notitie",
                "ajouter note", "nouvelle note",
            ))
            if note_text and write_allowed:
                self._add_note(note_text)
                sources.append("note-add")
                data["note_added"] = note_text
                body_parts.append(f"Note saved: {note_text}")
            elif note_text and not write_allowed:
                body_parts.append(f"Would save note: {note_text} (write not permitted)")
            else:
                body_parts.append("Could not extract note text from the request.")

        if plan.get(_PLAN_NOTE_DELETE):
            n_id = self._extract_id(ctx.user_text)
            if n_id is not None and write_allowed:
                ok, msg = self._delete_note(n_id)
                sources.append("note-delete")
                data["note_deleted"] = {"id": n_id, "ok": ok, "message": msg}
                body_parts.append(msg)
            elif n_id is not None and not write_allowed:
                body_parts.append(f"Would delete note {n_id} (write not permitted)")
            else:
                body_parts.append("Could not extract note ID from the request.")

        if plan.get(_PLAN_NOTE_SEARCH):
            query = self._extract_payload(ctx.user_text, (
                "search note", "find note",
            ))
            if query:
                results = self._search_notes(query)
                sources.append("note-search")
                data["note_search_results"] = results
                if results:
                    lines = [f"- {n.get('text', '')[:80]} (id:{n.get('id')})" for n in results]
                    body_parts.append(f"Found {len(results)} note(s):\n" + "\n".join(lines))
                else:
                    body_parts.append(f"No notes matching '{query}'.")
            else:
                body_parts.append("Could not extract search query from the request.")

        # -- Approval risk -------------------------------------------------
        if plan.get(_PLAN_APPROVAL):
            action = ctx.extra.get("approval_action", "")
            target = ctx.extra.get("approval_target", "")
            if action or target:
                risk = self._assess_risk(action, target)
                sources.append("approval")
                data["approval_risk"] = {"action": action, "target": target, "risk": risk}
                body_parts.append(f"Action '{action}' on '{target}' — risk level: {risk}.")
            else:
                body_parts.append("Approval risk assessment requires action and target context.")

        # -- Daily brief ---------------------------------------------------
        if plan.get(_PLAN_BRIEF):
            brief = self._get_brief()
            sources.append("daily-brief")
            data["brief"] = brief
            body_parts.append(brief if brief else "No brief information available.")

        # -- Deadline check ------------------------------------------------
        if plan.get(_PLAN_DEADLINE):
            due_tasks = self._get_due_tasks()
            sources.append("deadlines")
            data["due_tasks"] = due_tasks
            if due_tasks:
                lines = [f"- {t.get('text', '')} (due: {t.get('due_dt', '?')})" for t in due_tasks]
                body_parts.append(f"Tasks due soon ({len(due_tasks)}):\n" + "\n".join(lines))
            else:
                body_parts.append("No tasks due within 24 hours.")

        # -- Result --------------------------------------------------------
        if not body_parts:
            return AgentResult(
                status=AgentStatus.PARTIAL,
                body="",
                confidence=0.0,
                sources=sources,
                data=data,
                error_message="No workflow information found",
            )

        body = "\n\n".join(body_parts)
        confidence = min(0.95, 0.4 + 0.15 * len(sources))
        return AgentResult.success(
            body,
            confidence=confidence,
            sources=sources,
            data=data,
        )

    # ------------------------------------------------------------------
    # Explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        if result.status == AgentStatus.DECLINED:
            return f"[{self.name}] declined"
        if result.status == AgentStatus.ERROR:
            return f"[{self.name}] error: {result.error_message}"
        ops = ", ".join(result.sources) if result.sources else "none"
        return f"[{self.name}] handled: {ops}"

    # ------------------------------------------------------------------
    # Private helpers — delegate to injected callables or defaults
    # ------------------------------------------------------------------

    def _get_task_list(self, show_all: bool = False) -> List[Dict[str, Any]]:
        if self._task_list_fn is not None:
            return self._task_list_fn(show_all=show_all)
        from anora_core.workflow.task_management import task_list
        return task_list(show_all=show_all)

    def _add_task(self, text: str) -> None:
        if self._task_add_fn is not None:
            self._task_add_fn(text)
            return
        from anora_core.workflow.task_management import task_add
        task_add(text)

    def _mark_task_done(self, task_id: int) -> Tuple[bool, str]:
        if self._task_done_fn is not None:
            return self._task_done_fn(task_id)
        from anora_core.workflow.task_management import task_done
        return task_done(task_id)

    def _delete_task(self, task_id: int) -> Tuple[bool, str]:
        if self._task_delete_fn is not None:
            return self._task_delete_fn(task_id)
        from anora_core.workflow.task_management import task_delete
        return task_delete(task_id)

    def _clear_done_tasks(self) -> Tuple[int, str]:
        if self._task_clear_done_fn is not None:
            return self._task_clear_done_fn()
        from anora_core.workflow.task_management import task_clear_done
        return task_clear_done()

    def _get_reminder_list(self) -> List[Dict[str, Any]]:
        if self._reminder_list_fn is not None:
            return self._reminder_list_fn()
        from anora_core.workflow.task_management import reminder_list
        return reminder_list()

    def _add_reminder(self, hhmm: str, text: str) -> Tuple[bool, str]:
        if self._reminder_add_fn is not None:
            return self._reminder_add_fn(hhmm, text)
        from anora_core.workflow.task_management import reminder_add
        return reminder_add(hhmm, text)

    def _delete_reminder(self, reminder_id: int) -> Tuple[bool, str]:
        if self._reminder_delete_fn is not None:
            return self._reminder_delete_fn(reminder_id)
        from anora_core.workflow.task_management import reminder_delete
        return reminder_delete(reminder_id)

    def _get_notes(self) -> List[Dict[str, Any]]:
        if self._notes_all_fn is not None:
            return self._notes_all_fn()
        from anora_core.workflow.notes import notes_all
        return notes_all()

    def _add_note(self, text: str) -> None:
        if self._note_add_fn is not None:
            self._note_add_fn(text)
            return
        from anora_core.workflow.notes import add_note
        add_note(text)

    def _delete_note(self, note_id: int) -> Tuple[bool, str]:
        if self._note_delete_fn is not None:
            return self._note_delete_fn(note_id)
        from anora_core.workflow.notes import note_delete
        return note_delete(note_id)

    def _search_notes(self, query: str) -> List[Dict[str, Any]]:
        if self._note_search_fn is not None:
            return self._note_search_fn(query)
        from anora_core.workflow.notes import note_search
        return note_search(query)

    def _assess_risk(self, action: str, target: str) -> str:
        if self._approval_risk_fn is not None:
            return self._approval_risk_fn(action, target)
        from anora_core.workflow.approval import approval_risk
        return approval_risk(action, target)

    def _get_brief(self) -> str:
        if self._build_brief_fn is not None:
            return self._build_brief_fn()
        try:
            from anora_core.runtime.daily_brief import build_brief_text
            return build_brief_text()
        except Exception as exc:
            _log.warning("daily brief unavailable: %s", exc)
            return ""

    def _get_due_tasks(self, hours: float = 24.0) -> List[Dict[str, Any]]:
        if self._tasks_due_within_fn is not None:
            return self._tasks_due_within_fn(hours)
        from anora_core.workflow.task_management import tasks_due_within
        return tasks_due_within(hours)

    # ------------------------------------------------------------------
    # Text extraction helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _extract_payload(text: str, prefixes: tuple) -> str:
        """Strip a command prefix from user text to get the payload."""
        lower = text.lower()
        for prefix in prefixes:
            idx = lower.find(prefix)
            if idx != -1:
                payload = text[idx + len(prefix):].strip().strip(":").strip()
                if payload:
                    return payload
        return ""

    @staticmethod
    def _extract_id(text: str) -> Optional[int]:
        """Find a numeric ID in the user text."""
        import re
        # Look for explicit "id:NNN" or "id NNN" or "#NNN"
        m = re.search(r'(?:id[:\s]?\s*|#)(\d+)', text, re.I)
        if m:
            return int(m.group(1))
        # Fall back to last number in text
        nums = re.findall(r'\d+', text)
        if nums:
            return int(nums[-1])
        return None
