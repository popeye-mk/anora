"""Sync payload assembly for remote clients.

Provides a single function that collects notes, tasks, reminders, and memory
so that server.py does not need to import multiple domain modules inline.
"""

from typing import Any, Callable, Dict, Optional


def assemble_sync_data(
    get_config_cb: Optional[Callable[[], Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """Build the full sync payload for offline mobile clients.

    Returns a dict ready to be serialised as JSON.  All domain imports are
    performed inside the function to avoid circular-import issues at module
    load time.
    """
    from anora_core.memory import memory_all
    from anora_core.workflow.notes import notes_all
    from anora_core.workflow.task_management import reminder_list, task_list

    return {
        "ok": True,
        "notes": notes_all(),
        "tasks": task_list(show_all=True),
        "reminders": reminder_list(),
        "memory": {k: v for k, v in memory_all().items() if not k.startswith("doc:")},
        "config": get_config_cb() if get_config_cb else {},
    }
