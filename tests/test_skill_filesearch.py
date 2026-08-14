"""Tests for skills/file_search.py — filesearch skill."""

import os
import sys
import tempfile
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


# --- Fake anora module -----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {"filesearch_folders": []}

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
}

_SKILL_REBINDS = {
    "skills.file_search": ["skill_filesearch"],
}

# Placeholder — conftest re-imports skills.file_search and binds this name.
skill_filesearch = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TempTree:
    """Context manager that creates a temp directory with sample files."""

    def __enter__(self):
        self.tmpdir = tempfile.mkdtemp()
        # Create sample files.
        self._write("readme.txt", "Welcome to the project.")
        self._write("notes.txt", "Buy milk and eggs.")
        self._write("report.csv", "name,score\nAlice,95\nBob,82")
        subdir = os.path.join(self.tmpdir, "sub")
        os.makedirs(subdir, exist_ok=True)
        self._write(os.path.join("sub", "data.log"), "error: disk full\ninfo: ok")
        return self

    def __exit__(self, *exc):
        import shutil
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, relpath, content):
        fpath = os.path.join(self.tmpdir, relpath)
        with open(fpath, "w", encoding="utf-8") as f:
            f.write(content)


# =========================================================================
# Tests — search by name
# =========================================================================

class TestFileSearchByName(unittest.TestCase):
    """skill_filesearch() searches files by filename."""

    def test_empty_args_shows_usage(self):
        result = skill_filesearch("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_search_by_name_match(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("readme", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("readme.txt", result.message)
            self.assertIn("1 file(s)", result.message)

    def test_search_by_name_no_match(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("nonexistent_xyz", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("No files matched", result.message)

    def test_search_by_name_multiple_matches(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch(".txt", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("2 file(s)", result.message)

    def test_search_by_name_in_subdirectory(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("data.log", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("data.log", result.message)


# =========================================================================
# Tests — search by content
# =========================================================================

class TestFileSearchByContent(unittest.TestCase):
    """skill_filesearch('content:...') searches file contents."""

    def test_content_empty_text_shows_usage(self):
        result = skill_filesearch("content:", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    def test_content_match(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("content:milk", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("notes.txt", result.message)

    def test_content_no_match(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("content:zzz_no_way", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("No files matched", result.message)

    def test_content_case_insensitive(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("content:ALICE", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("report.csv", result.message)

    def test_content_search_in_subdirectory(self):
        with _TempTree() as t:
            _fake_anora.CFG["filesearch_folders"] = [t.tmpdir]
            result = skill_filesearch("content:disk full", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("data.log", result.message)


# =========================================================================
# Tests — config / folder handling
# =========================================================================

class TestFileSearchConfig(unittest.TestCase):
    """Folder configuration edge cases."""

    def test_invalid_folder_ignored(self):
        _fake_anora.CFG["filesearch_folders"] = ["/this/path/does/not/exist"]
        result = skill_filesearch("anything", MagicMock())
        # Falls back to default folder; no crash.
        self.assertTrue(result.ok)

    def test_empty_config_falls_back(self):
        _fake_anora.CFG["filesearch_folders"] = []
        result = skill_filesearch("anything", MagicMock())
        self.assertTrue(result.ok)
