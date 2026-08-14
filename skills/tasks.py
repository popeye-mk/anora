"""Tasks and reminders skills: taskadd, tasks, taskdone, taskdelete, clearcompleted,
remind, reminders, reminderdelete."""

import time

from anora_core.workflow.task_management import (
    parse_natural_reminder,
    reminder_add,
    reminder_add_once,
    reminder_delete,
    reminder_list,
    task_add,
    task_clear_done,
    task_delete,
    task_done,
    task_list,
)
from anora_core.workflow.approval import require_approval


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _clean_skill_args(raw: str) -> str:
    """Strip leading colons, dashes, and filler from skill args.

    When the skill registry resolves an alias like "add task" from
    "Add a task: buy groceries", the remainder is ": buy groceries".
    This helper normalises that to "buy groceries".
    """
    text = (raw or "").strip()
    # Strip leading colon or dash (with optional whitespace)
    if text.startswith(":") or text.startswith("-"):
        text = text[1:].strip()
    return text


# --- Tasks ---

def skill_taskadd(args, speaker):
    rt = _rt()
    text = _clean_skill_args(args)
    if not text:
        return rt.CommandResult(False, rt.localized_text("taskadd_usage"))
    if not require_approval("taskadd", text[:80], speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    task_add(text)
    return rt.CommandResult(True, f"Task added: {text}")


def skill_tasks(args, speaker):
    del speaker
    rt = _rt()
    show_all = (args or "").strip().lower() in ("all", "*")
    tasks = task_list(show_all=show_all)
    if not tasks:
        return rt.CommandResult(
            True,
            rt.localized_text("no_tasks") if show_all else rt.localized_text("no_pending_tasks"),
        )
    count = len(tasks)
    lines = [f"Tasks ({count}):"]
    for task in tasks[-15:]:
        status = "done" if task.get("done") else "todo"
        lines.append(f"- [{status}] {task['text']}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_taskdone(args, speaker):
    rt = _rt()
    try:
        task_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: taskdone <id>")
    if not require_approval("taskdone", str(task_id), speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    ok, message = task_done(task_id)
    return rt.CommandResult(ok, message)


def skill_taskdelete(args, speaker):
    rt = _rt()
    try:
        task_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: taskdelete <id>")
    if not require_approval("taskdelete", str(task_id), speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    ok, message = task_delete(task_id)
    return rt.CommandResult(ok, message)


def skill_clearcompleted(args, speaker):
    del args
    rt = _rt()
    if not require_approval("clearcompleted", "completed tasks", speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    removed, message = task_clear_done()
    return rt.CommandResult(removed >= 0, message)


# --- Reminders ---

def skill_remind(args, speaker):
    rt = _rt()
    payload = _clean_skill_args(args)
    if not payload:
        return rt.CommandResult(False, rt.localized_text("remind_usage"))

    natural = parse_natural_reminder(payload)
    if natural:
        mode, info = natural
        if mode == "relative":
            seconds = int(info["seconds"])
            text = str(info["text"])
            if not require_approval("remind", f"in {seconds}s {text[:60]}", speaker):
                return rt.CommandResult(False, rt.localized_text("cancelled"))
            ok, message = reminder_add_once(int(time.time()) + seconds, text)
            return rt.CommandResult(ok, message)
        if mode == "once":
            epoch = int(info["epoch"])
            text = str(info["text"])
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))
            if not require_approval("remind", f"{when} {text[:60]}", speaker):
                return rt.CommandResult(False, rt.localized_text("cancelled"))
            ok, message = reminder_add_once(epoch, text)
            return rt.CommandResult(ok, message)

    parts = payload.split(" ", 1)
    if len(parts) < 2:
        return rt.CommandResult(False, rt.localized_text("remind_usage_hhmm"))
    hhmm, text = parts[0], parts[1].strip()
    if not require_approval("remind", f"{hhmm} {text[:60]}", speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    ok, message = reminder_add(hhmm, text)
    return rt.CommandResult(ok, message)


def skill_reminders(args, speaker):
    del args, speaker
    rt = _rt()
    reminders = reminder_list()
    if not reminders:
        return rt.CommandResult(True, rt.localized_text("no_reminders"))
    lines = [rt.localized_text("reminders_header")]
    for reminder in reminders[-25:]:
        if reminder.get("type") == "once":
            epoch = int(reminder.get("fire_epoch", 0))
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(epoch))
            lines.append(f"- id {reminder['id']} once at {when} => {reminder['text']}")
        else:
            lines.append(
                f"- id {reminder['id']} daily at {reminder['hh']:02d}:{reminder['mm']:02d} => {reminder['text']}"
            )
    return rt.CommandResult(True, "\n".join(lines))


def skill_reminderdelete(args, speaker):
    rt = _rt()
    try:
        reminder_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: reminderdelete <id>")
    if not require_approval("reminderdelete", str(reminder_id), speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    ok, message = reminder_delete(reminder_id)
    return rt.CommandResult(ok, message)


SKILLS = [
    {
        "name": "taskadd",
        "fn": skill_taskadd,
        "aliases": [
            "addtask", "add task", "create task", "new task",
            "i need to", "add to my list", "put on my list",
            # NL
            "voeg taak toe", "nieuwe taak",
            # FR
            "ajoute une tâche", "ajoute une tache", "nouvelle tâche",
        ],
    },
    {
        "name": "tasks",
        "fn": skill_tasks,
        "aliases": [
            "my tasks", "todo list", "show tasks", "tasks list",
            "what's on my list", "my to do",
            # NL
            "mijn taken", "takenlijst", "toon taken",
            "wat staat er op mijn takenlijst",
            "wat staat er op mijn lijst",
            # FR
            "mes tâches", "mes taches", "liste de tâches",
            "quelles sont mes tâches", "quelles sont mes taches",
            "afficher tâches",
        ],
    },
    {
        "name": "taskdone",
        "fn": skill_taskdone,
        "aliases": ["done", "complete task", "mark done", "finished"],
    },
    {
        "name": "taskdelete",
        "fn": skill_taskdelete,
        "aliases": ["delete task", "remove task", "cancel task"],
    },
    {
        "name": "clearcompleted",
        "fn": skill_clearcompleted,
        "aliases": ["clear completed", "clear done", "remove completed"],
    },
    {
        "name": "remind",
        "fn": skill_remind,
        "aliases": [
            "reminder", "set reminder", "remind me", "create reminder",
            # NL
            "herinner mij", "herinner me", "herinner me eraan", "herinnering",
            # FR
            "rappelle-moi", "rappel",
        ],
    },
    {
        "name": "reminders",
        "fn": skill_reminders,
        "aliases": [
            "show reminders", "my reminders", "list reminders",
            # NL
            "mijn herinneringen", "toon herinneringen",
            "welke herinneringen heb ik",
            # FR
            "mes rappels", "afficher rappels",
            "quels rappels ai-je",
        ],
    },
    {
        "name": "reminderdelete",
        "fn": skill_reminderdelete,
        "aliases": ["delete reminder", "remove reminder"],
    },
]
