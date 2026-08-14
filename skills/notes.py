"""Notes skills: note, notes, summarize, searchnotes, deletenote."""

from anora_core.workflow.notes import (
    add_note,
    note_delete,
    note_search,
    notes_all,
    summarize_text_basic,
)
from anora_core.workflow.approval import require_approval


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _clean_skill_args(raw: str) -> str:
    """Strip leading colons, dashes, and filler from skill args.

    When the skill registry resolves an alias like "take a note" from
    "Take a note: meeting agenda", the remainder is ": meeting agenda".
    This helper normalises that to "meeting agenda".
    """
    text = (raw or "").strip()
    # Strip leading colon or dash (with optional whitespace)
    if text.startswith(":") or text.startswith("-"):
        text = text[1:].strip()
    return text


def skill_note(args, speaker):
    rt = _rt()
    text = _clean_skill_args(args)
    if not text:
        return rt.CommandResult(False, rt.localized_text("note_usage"))
    if not require_approval("note", text[:80], speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    add_note(text)
    return rt.CommandResult(True, rt.localized_text("note_saved_with_content", content=text[:120]))


def skill_notes(args, speaker):
    del args, speaker
    rt = _rt()
    notes = notes_all()
    if not notes:
        return rt.CommandResult(True, rt.localized_text("no_notes"))
    lines = [rt.localized_text("notes_header")]
    for note in notes[-10:]:
        lines.append(f"- id {note['id']}: {summarize_text_basic(note['text'], 90)}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_summarize(args, speaker):
    del speaker
    rt = _rt()
    try:
        note_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: summarize <note_id>")
    for note in notes_all():
        if int(note["id"]) == note_id:
            return rt.CommandResult(True, summarize_text_basic(note["text"], 420))
    return rt.CommandResult(False, "Note not found.")


def skill_searchnotes(args, speaker):
    del speaker
    rt = _rt()
    query = (args or "").strip()
    if not query:
        return rt.CommandResult(False, "Use: searchnotes <text>")
    matches = note_search(query)
    if not matches:
        return rt.CommandResult(True, "No matching notes.")
    lines = [f"Matching notes for '{query}':"]
    for note in matches[-10:]:
        lines.append(f"- id {note['id']}: {summarize_text_basic(note['text'], 90)}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_deletenote(args, speaker):
    rt = _rt()
    try:
        note_id = int((args or "").strip())
    except Exception:
        return rt.CommandResult(False, "Use: deletenote <id>")
    if not require_approval("deletenote", str(note_id), speaker):
        return rt.CommandResult(False, rt.localized_text("cancelled"))
    ok, message = note_delete(note_id)
    return rt.CommandResult(ok, message)


SKILLS = [
    {
        "name": "note",
        "fn": skill_note,
        "aliases": [
            "add note", "create note", "note this", "jot this down",
            "write that down", "take a note", "make a note",
            "save a note", "new note", "write a note",
            "save to notes", "save to my notes",
            "save this to my notes", "save this to notes",
            # Dutch
            "notitie", "maak een notitie", "maak notitie", "schrijf op", "nieuwe notitie",
            # French
            "note", "prends une note", "ecris ca", "nouvelle note",
        ],
    },
    {
        "name": "notes",
        "fn": skill_notes,
        "aliases": [
            "show notes", "my notes", "list notes", "all notes", "see notes",
            "what are my notes", "read my notes", "open notes",
            # Dutch
            "mijn notities", "toon notities", "laat notities zien",
            # French
            "mes notes", "affiche mes notes", "voir mes notes",
        ],
    },
    {
        "name": "summarize",
        "fn": skill_summarize,
        "aliases": ["summary", "summarize note", "read note"],
    },
    {
        "name": "searchnotes",
        "fn": skill_searchnotes,
        "aliases": ["find notes", "note search", "search my notes", "find note"],
    },
    {
        "name": "deletenote",
        "fn": skill_deletenote,
        "aliases": ["delete note", "remove note", "erase note"],
    },
]
