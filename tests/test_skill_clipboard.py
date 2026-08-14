"""Tests for skills/clipboard.py — clipboard summarize & save."""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {
    "speech_language": "english",
    "typed_language": "english",
    "local_llm_enabled": False,
    "ollama_model": "llama3.2:3b",
    "ollama_url": "http://127.0.0.1:11434/api/chat",
}
_fake_anora.audit = MagicMock()
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)
_fake_anora.try_local_llm = MagicMock(return_value=None)
_fake_anora.require_approval = MagicMock(return_value=True)

_fake_core = types.ModuleType("anora_core")

_fake_memory = types.ModuleType("anora_core.memory")
_fake_memory.memory_set_many = MagicMock()

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_core,
    "anora_core.memory": _fake_memory,
}

_SKILL_REBINDS = {
    "skills.clipboard": ["skill_clipboard", "skill_clipboard_save"],
}

# Placeholders — conftest re-imports skill modules and binds these names.
skill_clipboard = skill_clipboard_save = None

_speaker = MagicMock()


# =========================================================================
# skill_clipboard — summarize clipboard
# =========================================================================

class TestSkillClipboard(unittest.TestCase):
    @patch("skills.clipboard._get_clipboard_text", return_value="")
    def test_empty_clipboard(self, _mock):
        result = skill_clipboard("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)
        self.assertIn("empty", result.message.lower())

    @patch("skills.clipboard._get_clipboard_text", return_value="Hello world, this is a test.")
    def test_summarize_success(self, _mock):
        _fake_anora.try_local_llm.return_value = "A greeting and test."
        result = skill_clipboard("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("greeting", result.message)

    @patch("skills.clipboard._get_clipboard_text", return_value="Some text")
    def test_summarize_no_llm(self, _mock):
        _fake_anora.try_local_llm.return_value = None
        result = skill_clipboard("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)
        self.assertIn("no LLM", result.message)


# =========================================================================
# skill_clipboard_save — save clipboard to notes
# =========================================================================

class TestSkillClipboardSave(unittest.TestCase):
    @patch("skills.clipboard._get_clipboard_text", return_value="")
    def test_empty_clipboard(self, _mock):
        result = skill_clipboard_save("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    @patch("skills.clipboard._get_clipboard_text", return_value="Important note content")
    def test_save_default_label(self, _mock):
        _fake_memory.memory_set_many.reset_mock()
        result = skill_clipboard_save("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("clipboard note", result.message)
        _fake_memory.memory_set_many.assert_called_once()
        saved = _fake_memory.memory_set_many.call_args[0][0]
        self.assertEqual(saved[0]["key"], "clipboard note")
        self.assertEqual(saved[0]["value"], "Important note content")

    @patch("skills.clipboard._get_clipboard_text", return_value="My data")
    def test_save_custom_label(self, _mock):
        _fake_memory.memory_set_many.reset_mock()
        result = skill_clipboard_save("meeting notes", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("meeting notes", result.message)
        saved = _fake_memory.memory_set_many.call_args[0][0]
        self.assertEqual(saved[0]["key"], "meeting notes")


if __name__ == "__main__":
    unittest.main()
