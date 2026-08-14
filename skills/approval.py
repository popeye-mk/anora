"""Approval skills: pending, approve, reject, cleanpending."""

from anora_core.memory.learning import (
    approve_pending,
    clean_pending_facts,
    list_pending,
    reject_pending,
)


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_pending(args, speaker):
    del args, speaker
    rt = _rt()
    items = list_pending()
    if not items:
        return rt.CommandResult(True, rt.localized_text("no_pending"))
    lines = [rt.localized_text("pending_header")]
    for item in items[-10:]:
        confidence = item.get("confidence")
        confidence_txt = f" conf={float(confidence):.2f}" if confidence is not None else ""
        conflict_txt = " conflict" if item.get("conflict_with_current") else ""
        lines.append(
            f"- id {item['id']}: {item['key']} = {item['value']} ({item['source']}{confidence_txt}{conflict_txt})"
        )
    return rt.CommandResult(True, "\n".join(lines))


def skill_approve(args, speaker):
    del speaker
    rt = _rt()
    try:
        item_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: approve <id>")
    ok, message = approve_pending(item_id)
    return rt.CommandResult(ok, message)


def skill_reject(args, speaker):
    del speaker
    rt = _rt()
    try:
        item_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: reject <id>")
    ok, message = reject_pending(item_id)
    return rt.CommandResult(ok, message)


def skill_cleanpending(args, speaker):
    del speaker
    rt = _rt()
    mode = (args or "").strip().lower()
    dry_run = mode in ("dry", "dryrun", "preview", "check")
    removed, message = clean_pending_facts(dry_run=dry_run, triggered_by="command")
    return rt.CommandResult(True, message if message else f"Cleaned pending items: {removed}")


SKILLS = [
    {
        "name": "pending",
        "fn": skill_pending,
        "aliases": ["what's pending", "pending items", "pending facts", "show pending"],
    },
    {
        "name": "approve",
        "fn": skill_approve,
        "aliases": ["confirm", "accept"],
    },
    {
        "name": "reject",
        "fn": skill_reject,
        "aliases": ["deny"],
    },
    {
        "name": "cleanpending",
        "fn": skill_cleanpending,
        "aliases": [
            "clean pending", "cleanup pending", "pending cleanup", "remove risky pending",
        ],
    },
]
