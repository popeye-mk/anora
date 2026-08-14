"""Tests for skills/notes.py — note, notes, searchnotes, deletenote."""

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


# --- In-memory note store --------------------------------------------------

_note_store: list = []
_next_id = 1


def _reset_store():
    global _next_id
    _note_store.clear()
    _next_id = 1


def _add_note(text):
    global _next_id
    _note_store.append({"id": _next_id, "ts": "2026-04-01T00:00:00Z", "text": text})
    _next_id += 1


def _notes_all():
    return list(_note_store)


def _note_delete(note_id):
    before = len(_note_store)
    _note_store[:] = [n for n in _note_store if int(n["id"]) != int(note_id)]
    removed = before - len(_note_store)
    return removed > 0, "Note deleted." if removed > 0 else "Note not found."


def _note_search(query):
    q = (query or "").strip().lower()
    if not q:
        return []
    return [n for n in _note_store if q in n.get("text", "").lower()]


def _summarize_text_basic(text, max_len=240):
    compact = " ".join((text or "").split())
    if len(compact) <= max_len:
        return compact
    return compact[: max_len - 1] + "\u2026"


# --- Fake anora module ----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.CFG = {"notes_file": "notes.json"}
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)

# --- Stub anora_core.workflow modules so the skill imports resolve ---------

_fake_notes_mod = types.ModuleType("anora_core.workflow.notes")
_fake_notes_mod.add_note = _add_note
_fake_notes_mod.note_delete = _note_delete
_fake_notes_mod.note_search = _note_search
_fake_notes_mod.notes_all = _notes_all
_fake_notes_mod.summarize_text_basic = _summarize_text_basic

_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.require_approval = MagicMock(return_value=True)

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.notes": _fake_notes_mod,
    "anora_core.workflow.approval": _fake_approval,
}

_SKILL_REBINDS = {
    "skills.notes": ["skill_note", "skill_notes", "skill_searchnotes", "skill_deletenote"],
}

# Placeholders — conftest re-imports skills.notes and binds these names.
skill_note = skill_notes = skill_searchnotes = skill_deletenote = None


# =========================================================================
# skill_note (add)
# =========================================================================

class TestSkillNoteAdd(unittest.TestCase):
    """skill_note() adds a note to the store."""

    def setUp(self):
        _reset_store()

    def test_add_note(self):
        result = skill_note("Remember to call dentist", MagicMock())
        self.assertTrue(result.ok)
        self.assertEqual(len(_note_store), 1)
        self.assertEqual(_note_store[0]["text"], "Remember to call dentist")

    def test_add_empty_shows_usage(self):
        result = skill_note("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("note_usage", result.message)


# =========================================================================
# skill_notes (list)
# =========================================================================

class TestSkillNoteList(unittest.TestCase):
    """skill_notes() lists all notes."""

    def setUp(self):
        _reset_store()

    def test_list_empty(self):
        result = skill_notes("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("no_notes", result.message)

    def test_list_shows_notes(self):
        _add_note("Note A")
        _add_note("Note B")
        result = skill_notes("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Note A", result.message)
        self.assertIn("Note B", result.message)


# =========================================================================
# skill_searchnotes
# =========================================================================

class TestSkillNoteSearch(unittest.TestCase):
    """skill_searchnotes() searches notes by keyword."""

    def setUp(self):
        _reset_store()

    def test_search_matching(self):
        _add_note("Grocery list: eggs, milk")
        _add_note("Meeting at 3pm")
        result = skill_searchnotes("grocery", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Grocery", result.message)
        self.assertNotIn("Meeting", result.message)

    def test_search_no_match(self):
        _add_note("Call the plumber")
        result = skill_searchnotes("quantum", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("No matching", result.message)

    def test_search_empty_query(self):
        result = skill_searchnotes("", MagicMock())
        self.assertFalse(result.ok)


# =========================================================================
# skill_deletenote
# =========================================================================

class TestSkillNoteDelete(unittest.TestCase):
    """skill_deletenote() removes a note by ID."""

    def setUp(self):
        _reset_store()

    def test_delete_existing(self):
        _add_note("Temp note")
        result = skill_deletenote("1", MagicMock())
        self.assertTrue(result.ok)
        self.assertEqual(len(_note_store), 0)

    def test_delete_nonexistent(self):
        result = skill_deletenote("999", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("not found", result.message.lower())

    def test_delete_invalid_id(self):
        result = skill_deletenote("abc", MagicMock())
        self.assertFalse(result.ok)


if __name__ == "__main__":
    unittest.main()
