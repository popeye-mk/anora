"""
Anora Notes Module
==================

Simple note-taking system: create, delete, search and summarise notes.

Key Functions:
- notes_all(): Return all stored notes
- add_note(): Add a new note
- note_delete(): Remove a note by ID
- note_search(): Filter notes by keyword
- summarize_text_basic(): Truncate text to readable summary

Dependencies:
- load_json/save_json/now_ts from anora_core.utils
- CFG, audit from anora (lazy import to avoid circular dependency)
"""

import os
import time
from typing import List, Tuple

from anora_core.utils import load_json, save_json, now_ts, data_path


def _cfg():
    from anora import CFG
    return CFG


def _audit(event: dict) -> None:
    from anora import audit
    audit(event)


def notes_all() -> List[dict]:
    try:
        return load_json(_cfg()["notes_file"], {"notes": []}).get("notes", [])
    except Exception as exc:
        resolved = data_path(_cfg()["notes_file"])
        corrupt_path = resolved + ".corrupt"
        try:
            os.replace(resolved, corrupt_path)
        except OSError:
            pass
        save_json(_cfg()["notes_file"], {"notes": []})
        _audit({"type": "corrupt_file_recovery", "file": resolved,
                "renamed_to": corrupt_path, "error": str(exc)})
        print(f"[notes_all] Corrupt file renamed to {corrupt_path}, reset to empty.")
        return []


def add_note(text: str) -> None:
    cfg = _cfg()
    notes = load_json(cfg["notes_file"], {"notes": []})
    notes["notes"].append({"id": int(time.time() * 1000), "ts": now_ts(), "text": text})
    save_json(cfg["notes_file"], notes)
    _audit({"type": "note_add", "text": text})


def note_delete(note_id: int) -> Tuple[bool, str]:
    cfg = _cfg()
    notes = load_json(cfg["notes_file"], {"notes": []})
    before = len(notes["notes"])
    notes["notes"] = [note for note in notes["notes"] if int(note["id"]) != int(note_id)]
    save_json(cfg["notes_file"], notes)
    removed = before - len(notes["notes"])
    _audit({"type": "note_delete", "id": note_id, "removed": removed})
    return removed > 0, "Note deleted." if removed > 0 else "Note not found."


def note_search(query: str) -> List[dict]:
    query = (query or "").strip().lower()
    if not query:
        return []
    return [note for note in notes_all() if query in note.get("text", "").lower()]


def summarize_text_basic(text: str, max_len: int = 240) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= max_len:
        return compact
    # Try to cut at a sentence boundary
    truncated = compact[:max_len]
    for sep in (". ", "! ", "? "):
        last = truncated.rfind(sep)
        if last >= max_len // 2:  # only if we keep at least half
            return truncated[: last + 1].rstrip()
    # Fall back to word boundary
    last_space = truncated.rfind(" ")
    if last_space >= max_len // 2:
        return truncated[:last_space].rstrip() + "..."
    return truncated.rstrip() + "..."
