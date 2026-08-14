"""Tests for skills/location_weather.py, skills/system_diag.py, skills/system_network.py.

Smoke tests: each function runs, returns a CommandResult, doesn't crash.
"""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock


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
    "typed_language": "english",
    "memory_file": "data/memory.json",
    "pending_file": "data/pending.json",
    "notes_file": "data/notes.json",
    "tasks_file": "data/tasks.json",
    "reminders_file": "data/reminders.json",
    "wake_word_required": False,
    "active_listen_mode": False,
    "stt_provider_order": ["google"],
    "internet_fallback_enabled": True,
    "internet_fallback_for_unknown_text": True,
    "knowledge_cache_ttl_seconds": 86400,
    "learn_auto_approve_enabled": False,
    "server_enabled": True,
    "server_port": 8787,
    "remote_token_enabled": True,
    "remote_token_ttl_seconds": 300,
    "require_pin_for_high_risk": True,
    "security_alert_email_to": "",
    "security_test_alert_cooldown_seconds": 3600,
    "security_test_state_file": "data/security/security_test_state.json",
}
_fake_anora.audit = MagicMock()
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)
_fake_anora.request_with_retry = MagicMock(return_value=None)
_fake_anora.require_approval = MagicMock(return_value=True)
_fake_anora.memory_all = MagicMock(return_value={})
_fake_anora.memory_get = MagicMock(return_value="")
_fake_anora.memory_set = MagicMock()
_fake_anora.list_pending = MagicMock(return_value=[])
_fake_anora.notes_all = MagicMock(return_value=[])
_fake_anora.task_list = MagicMock(return_value=[])
_fake_anora.reminder_list = MagicMock(return_value=[])
_fake_anora.knowledge_cache_count = MagicMock(return_value=0)
_fake_anora.get_language_profile = MagicMock(return_value={"display": "English", "default_stt": "en-US"})
_fake_anora.is_location_access_enabled = MagicMock(return_value=False)
_fake_anora.set_location_access_enabled = MagicMock()
_fake_anora.resolve_language_name = MagicMock(return_value="english")
_fake_anora._active_ctx = MagicMock(return_value=MagicMock(
    typed_input=False,
    client_data={"ip": "127.0.0.1"},
))
_fake_anora.send_security_alert = MagicMock()

# --- Stub domain packages ------------------------------------------------

_fake_core = types.ModuleType("anora_core")

# security
_fake_security = types.ModuleType("anora_core.security")
_fake_security.security_alert_config_status = MagicMock(return_value=(False, ["smtp_host"]))
_fake_security.send_security_alert = MagicMock()

# voice
_fake_voice = types.ModuleType("anora_core.voice")
_fake_voice_ops = types.ModuleType("anora_core.voice.operations")
_fake_voice_ops.get_tts_diagnostics = MagicMock(return_value={
    "display": "English",
    "language": "english",
    "effective_backend": "pyttsx3",
    "effective_voice": "default",
    "effective_reason": "fallback",
})

# utils
_fake_utils = types.ModuleType("anora_core.utils")
_fake_utils.data_path = MagicMock(side_effect=lambda p: p)
_fake_utils.load_json = MagicMock(return_value={"last_sent_at": 0})
_fake_utils.now_ts = MagicMock(return_value="2026-04-01T00:00:00Z")
_fake_utils.save_json = MagicMock()

# workflow
_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.require_approval = MagicMock(return_value=True)

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_core,
    "anora_core.security": _fake_security,
    "anora_core.voice": _fake_voice,
    "anora_core.voice.operations": _fake_voice_ops,
    "anora_core.utils": _fake_utils,
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.approval": _fake_approval,
}

_SKILL_REBINDS = {
    "skills.location_weather": ["skill_location", "skill_weather"],
    "skills.system_diag": ["skill_status", "skill_doctor", "skill_voicediag"],
    "skills.system_network": ["skill_sysinfo", "skill_ping", "skill_ip"],
}

# Placeholders — conftest re-imports skill modules and binds these names.
skill_location = skill_weather = None
skill_status = skill_doctor = skill_voicediag = None
skill_sysinfo = skill_ping = skill_ip = None

_speaker = MagicMock()
_speaker.enabled = True


# =========================================================================
# location_weather.py
# =========================================================================

class TestSkillLocation(unittest.TestCase):
    def test_status_when_disabled(self):
        _fake_anora.is_location_access_enabled.return_value = False
        result = skill_location("status", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("OFF", result.message)

    def test_enable(self):
        result = skill_location("on", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        _fake_anora.set_location_access_enabled.assert_called_with(True)

    def test_disable(self):
        result = skill_location("off", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_invalid_command(self):
        result = skill_location("banana", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)


class TestSkillWeather(unittest.TestCase):
    def test_no_city_location_off(self):
        _fake_anora.is_location_access_enabled.return_value = False
        result = skill_weather("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_service_unavailable(self):
        _fake_anora.is_location_access_enabled.return_value = True
        _fake_anora.memory_get.return_value = ""
        result = skill_weather("Brussels", _speaker)
        self.assertIsInstance(result, CommandResult)
        # request_with_retry returns None → weather unavailable
        self.assertFalse(result.ok)


# =========================================================================
# system_diag.py
# =========================================================================

class TestSkillStatus(unittest.TestCase):
    def test_returns_status(self):
        result = skill_status("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("voice_output", result.message)


class TestSkillDoctor(unittest.TestCase):
    def test_returns_diagnostics(self):
        result = skill_doctor("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("Diagnostics", result.message)


class TestSkillVoiceDiag(unittest.TestCase):
    def test_returns_voice_info(self):
        result = skill_voicediag("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("Voice diagnostics", result.message)
        self.assertIn("pyttsx3", result.message)


# =========================================================================
# system_network.py
# =========================================================================

class TestSkillSysinfo(unittest.TestCase):
    def test_returns_system_info(self):
        result = skill_sysinfo("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("OS:", result.message)
        self.assertIn("Python:", result.message)


class TestSkillPing(unittest.TestCase):
    def test_no_host(self):
        result = skill_ping("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_invalid_host(self):
        result = skill_ping("http://evil;rm -rf", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)


class TestSkillIp(unittest.TestCase):
    def test_fallback_to_local(self):
        _fake_anora.request_with_retry.return_value = None
        result = skill_ip("", _speaker)
        self.assertIsInstance(result, CommandResult)
        # Either gets local IP or fails gracefully
        self.assertIn("IP", result.message)


if __name__ == "__main__":
    unittest.main()
