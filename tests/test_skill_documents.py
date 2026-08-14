"""Tests for skills/documents.py — summarize skill."""

import os
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- Fake anora module -----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {}
_fake_anora.try_local_llm = MagicMock(return_value="This is a summary.")

# --- Fake ingest module (text extraction) ----------------------------------

_fake_ingest = types.ModuleType("anora_core.memory.ingest")
_fake_ingest.SUPPORTED_EXTENSIONS = {".txt", ".pdf", ".docx", ".py"}
_fake_ingest.extract_text = MagicMock(return_value="Sample extracted text.")

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.memory": types.ModuleType("anora_core.memory"),
    "anora_core.memory.ingest": _fake_ingest,
}

_SKILL_REBINDS = {
    "skills.documents": ["skill_summarize_file"],
}

# Placeholder — conftest re-imports skills.documents and binds this name.
skill_summarize_file = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TempFile:
    """Context manager that creates a temp file with given extension and content."""

    def __init__(self, ext=".txt", content="Hello world"):
        self.ext = ext
        self.content = content
        self.path = None

    def __enter__(self):
        fd, self.path = tempfile.mkstemp(suffix=self.ext)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(self.content)
        return self

    def __exit__(self, *exc):
        if self.path and os.path.exists(self.path):
            os.unlink(self.path)


# =========================================================================
# Tests — argument validation
# =========================================================================

class TestSummarizeValidation(unittest.TestCase):
    """Input validation for skill_summarize_file."""

    def test_empty_args_shows_usage(self):
        result = skill_summarize_file("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_nonexistent_file(self):
        result = skill_summarize_file("/no/such/file_xyz.txt", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("not found", result.message.lower())

    def test_unsupported_extension(self):
        with _TempFile(ext=".zzz", content="data") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("Unsupported", result.message)


# =========================================================================
# Tests — successful summarization
# =========================================================================

class TestSummarizeSuccess(unittest.TestCase):
    """Happy-path summarization."""

    def setUp(self):
        _fake_ingest.extract_text.reset_mock()
        _fake_anora.try_local_llm.reset_mock()
        _fake_ingest.extract_text.return_value = "Sample extracted text."
        _fake_anora.try_local_llm.return_value = "This is a summary."

    def test_summarize_txt(self):
        with _TempFile(ext=".txt", content="Some document content") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("Summary of", result.message)
            self.assertIn("This is a summary.", result.message)
            _fake_ingest.extract_text.assert_called_once_with(t.path)

    def test_summarize_passes_prompt_to_llm(self):
        with _TempFile(ext=".txt", content="content") as t:
            skill_summarize_file(t.path, MagicMock())
            call_args = _fake_anora.try_local_llm.call_args
            prompt = call_args[0][0] if call_args[0] else call_args[1].get("prompt", "")
            self.assertIn("Summarize", prompt)
            self.assertIn("Sample extracted text.", prompt)

    def test_summarize_strips_quotes_from_path(self):
        with _TempFile(ext=".txt") as t:
            quoted = f'"{t.path}"'
            result = skill_summarize_file(quoted, MagicMock())
            self.assertTrue(result.ok)

    def test_speaker_unused(self):
        """Speaker arg should not cause errors."""
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, None)
            self.assertTrue(result.ok)


# =========================================================================
# Tests — extraction failure
# =========================================================================

class TestSummarizeExtractionFailure(unittest.TestCase):
    """When text extraction returns empty."""

    def setUp(self):
        _fake_ingest.extract_text.reset_mock()
        _fake_anora.try_local_llm.reset_mock()

    def test_empty_extraction(self):
        _fake_ingest.extract_text.return_value = ""
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("Could not extract", result.message)

    def test_whitespace_only_extraction(self):
        _fake_ingest.extract_text.return_value = "   \n  \t  "
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("Could not extract", result.message)


# =========================================================================
# Tests — LLM unavailable
# =========================================================================

class TestSummarizeLlmUnavailable(unittest.TestCase):
    """When Ollama returns None."""

    def setUp(self):
        _fake_ingest.extract_text.reset_mock()
        _fake_anora.try_local_llm.reset_mock()
        _fake_ingest.extract_text.return_value = "Valid text."

    def test_llm_returns_none(self):
        _fake_anora.try_local_llm.return_value = None
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("Ollama", result.message)

    def test_llm_returns_empty(self):
        _fake_anora.try_local_llm.return_value = ""
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("Ollama", result.message)


# =========================================================================
# Tests — truncation
# =========================================================================

class TestSummarizeTruncation(unittest.TestCase):
    """Large documents get truncated before sending to LLM."""

    def setUp(self):
        _fake_ingest.extract_text.reset_mock()
        _fake_anora.try_local_llm.reset_mock()
        _fake_anora.try_local_llm.return_value = "A brief overview of the document."

    def test_large_document_truncated(self):
        _fake_ingest.extract_text.return_value = "x" * 20_000
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("truncated", result.message.lower())
            # Verify prompt sent to LLM is truncated
            call_args = _fake_anora.try_local_llm.call_args
            prompt = call_args[0][0] if call_args[0] else call_args[1].get("prompt", "")
            self.assertLessEqual(len(prompt), 13_000)  # 12k text + prompt overhead

    def test_small_document_not_truncated(self):
        _fake_ingest.extract_text.return_value = "Short text."
        with _TempFile(ext=".txt") as t:
            result = skill_summarize_file(t.path, MagicMock())
            self.assertTrue(result.ok)
            self.assertNotIn("truncated", result.message.lower())
