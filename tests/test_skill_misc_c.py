"""Tests for skills/voice_sound.py, skills/ingest.py, skills/approval.py.

Smoke tests: each function runs, returns a CommandResult, doesn't crash.
"""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so skill modules can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {
    "speech_language": "english",
    "download_ingest_folder": "downloads",
    "download_tracker_file": "data/runtime/download_ingested.json",
}
_fake_anora.audit = MagicMock()
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)

# --- Stub domain packages -------------------------------------------------

# anora_core.memory.learning — imported at module level by skills/approval.py
_fake_learning = types.ModuleType("anora_core.memory.learning")
_fake_learning.approve_pending = MagicMock(return_value=(True, "Approved."))
_fake_learning.clean_pending_facts = MagicMock(return_value=(2, "Cleaned 2 items."))
_fake_learning.list_pending = MagicMock(return_value=[])
_fake_learning.reject_pending = MagicMock(return_value=(True, "Rejected."))

# anora_core.memory.ingest — lazy import inside skill_ingest_downloads
_fake_ingest_mod = types.ModuleType("anora_core.memory.ingest")
_fake_ingest_mod.scan_and_ingest = MagicMock(
    return_value={"ingested": 2, "scanned": 5, "skipped": 3}
)
_fake_ingest_mod.list_ingested = MagicMock(return_value=[])

# anora_core.knowledge.web — lazy import inside skill_ingest_downloads
_fake_web = types.ModuleType("anora_core.knowledge.web")
_fake_web.CommandResult = CommandResult   # same class so isinstance() works

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.memory": types.ModuleType("anora_core.memory"),
    "anora_core.memory.learning": _fake_learning,
    "anora_core.memory.ingest": _fake_ingest_mod,
    "anora_core.knowledge": types.ModuleType("anora_core.knowledge"),
    "anora_core.knowledge.web": _fake_web,
}

_SKILL_REBINDS = {
    "skills.voice_sound": [
        "skill_mute", "skill_unmute", "skill_volumedown",
        "skill_volumemute", "skill_volumeup",
    ],
    "skills.ingest": ["skill_ingest_downloads"],
    "skills.approval": ["skill_approve", "skill_cleanpending", "skill_pending", "skill_reject"],
}

# Placeholders — conftest re-imports skill modules and binds these names.
skill_mute = skill_unmute = skill_volumedown = skill_volumemute = skill_volumeup = None
skill_ingest_downloads = None
skill_approve = skill_cleanpending = skill_pending = skill_reject = None

_speaker = MagicMock()


# =========================================================================
# voice_sound.py
# =========================================================================

class TestVoiceSound(unittest.TestCase):
    def setUp(self):
        _fake_anora.audit.reset_mock()
        _speaker.reset_mock()

    def test_mute_returns_ok_command_result(self):
        result = skill_mute(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        _speaker.mute.assert_called_once()

    def test_unmute_returns_ok_command_result(self):
        result = skill_unmute(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        _speaker.unmute.assert_called_once()

    @patch("skills.voice_sound.subprocess.run")
    def test_volumeup_returns_ok_command_result(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        result = skill_volumeup(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    @patch("skills.voice_sound.subprocess.run")
    def test_volumedown_returns_ok_command_result(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        result = skill_volumedown(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    @patch("skills.voice_sound.subprocess.run")
    def test_volumemute_returns_ok_command_result(self, mock_run):
        mock_run.return_value = MagicMock(returncode=0)
        result = skill_volumemute(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    @patch(
        "skills.voice_sound.subprocess.run",
        side_effect=OSError("powershell unavailable"),
    )
    def test_volumeup_subprocess_failure_returns_failure_result(self, _mock_run):
        result = skill_volumeup(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)
        self.assertIn("Volume control failed", result.message)


# =========================================================================
# ingest.py
# =========================================================================

class TestIngest(unittest.TestCase):
    def setUp(self):
        _fake_ingest_mod.scan_and_ingest.reset_mock()
        _fake_ingest_mod.list_ingested.reset_mock()

    def test_status_empty_returns_ok_command_result(self):
        _fake_ingest_mod.list_ingested.return_value = []
        result = skill_ingest_downloads("status", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_list_with_entries_includes_filename(self):
        _fake_ingest_mod.list_ingested.return_value = [
            {"filename": "report.pdf", "chunks": 4, "ingested_at": "2026-01-10"},
        ]
        result = skill_ingest_downloads("list", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("report.pdf", result.message)

    def test_scan_success_returns_ok_command_result(self):
        _fake_ingest_mod.scan_and_ingest.return_value = {
            "ingested": 3, "scanned": 5, "skipped": 2,
        }
        result = skill_ingest_downloads("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("3", result.message)

    def test_scan_no_files_returns_failure_result(self):
        _fake_ingest_mod.scan_and_ingest.return_value = {
            "ingested": 0, "scanned": 0, "skipped": 0,
        }
        result = skill_ingest_downloads("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_scan_all_already_ingested_returns_ok(self):
        _fake_ingest_mod.scan_and_ingest.return_value = {
            "ingested": 0, "scanned": 4, "skipped": 4,
        }
        result = skill_ingest_downloads("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)


# =========================================================================
# approval.py
# =========================================================================

class TestApproval(unittest.TestCase):
    def setUp(self):
        _fake_learning.list_pending.reset_mock()
        _fake_learning.approve_pending.reset_mock()
        _fake_learning.reject_pending.reset_mock()
        _fake_learning.clean_pending_facts.reset_mock()

    def test_pending_empty_returns_ok_command_result(self):
        _fake_learning.list_pending.return_value = []
        result = skill_pending(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_pending_with_items_includes_key_in_message(self):
        _fake_learning.list_pending.return_value = [
            {
                "id": 1,
                "key": "user_name",
                "value": "Alice",
                "source": "conversation",
                "confidence": 0.9,
            }
        ]
        result = skill_pending(None, _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("user_name", result.message)

    def test_approve_invalid_args_returns_failure(self):
        result = skill_approve("notanumber", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_approve_valid_id_delegates_and_returns_ok(self):
        _fake_learning.approve_pending.return_value = (True, "Approved id=1.")
        result = skill_approve("1", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        _fake_learning.approve_pending.assert_called_once_with(1)

    def test_reject_invalid_args_returns_failure(self):
        result = skill_reject("bad", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_reject_valid_id_delegates_and_returns_ok(self):
        _fake_learning.reject_pending.return_value = (True, "Rejected.")
        result = skill_reject("2", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        _fake_learning.reject_pending.assert_called_once_with(2)

    def test_cleanpending_dry_run_returns_ok_command_result(self):
        _fake_learning.clean_pending_facts.return_value = (
            0, "Dry run: 0 items would be removed."
        )
        result = skill_cleanpending("dry", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        args, kwargs = _fake_learning.clean_pending_facts.call_args
        self.assertTrue(kwargs.get("dry_run", args[0] if args else False))

    def test_cleanpending_live_returns_ok_command_result(self):
        _fake_learning.clean_pending_facts.return_value = (3, "Cleaned 3 stale items.")
        result = skill_cleanpending("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)


if __name__ == "__main__":
    unittest.main()
