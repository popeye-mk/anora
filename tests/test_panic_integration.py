"""Tests for B3.2 — Panic detection wired into dispatcher.

Verifies that:
- Panic words bypass all normal routing (fast-path, coordinator, LLM).
- Panic detection is disabled when config flag is false.
- Panic works from web console (typed) input.
- Panic works from voice input.
- Normal speech still routes normally (no false triggers).
- End-to-end: "code rood" → EmergencyManager fires.
"""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from anora_core.knowledge.web import CommandResult
from anora_core.safety.panic import (
    DEFAULT_CONFIG_PATH,
    check_panic_trigger,
    save_panic_config,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_panic_config(tmp_dir: str, words: dict | None = None) -> str:
    """Write a panic config file and return its path."""
    path = os.path.join(tmp_dir, "panic_config.json")
    config = {"words": words or {"code red": "intruder", "code rood": "intruder", "panic": "medical"}}
    save_panic_config(path, config)
    return path


def _make_protocols(tmp_dir: str) -> str:
    """Write a minimal emergency_protocols.json and return its path."""
    path = os.path.join(tmp_dir, "emergency_protocols.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(
            {
                "protocols": [
                    {
                        "name": "intruder",
                        "severity": "high",
                        "steps": [
                            {"action": "log_event", "params": {"note": "intruder detected"}},
                        ],
                    },
                    {
                        "name": "medical",
                        "severity": "high",
                        "steps": [
                            {"action": "voice_alert", "params": {"message": "Medical emergency."}},
                            {"action": "log_event", "params": {"note": "medical triggered"}},
                        ],
                    },
                ]
            },
            fh,
        )
    return path


def _make_contacts(tmp_dir: str) -> str:
    """Write a minimal emergency_contacts.json and return its path."""
    path = os.path.join(tmp_dir, "emergency_contacts.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"contacts": []}, fh)
    return path


def _mock_anora(cfg: dict | None = None):
    """Return a fake anora module with the fields dispatcher.py expects."""
    a = MagicMock()
    a.CFG = cfg or {"panic_detection_enabled": True}
    a.REG = MagicMock()
    a.REG.skills = {}
    a.REG.resolve.return_value = (None, "")
    a.REG.get_skill_catalog.return_value = None
    a._last_bot_reply = [""]
    a._active_request_context = [None]
    a.detect_response_language.return_value = "en"
    a.resolve_language_name.return_value = "English"
    a.should_enforce_wake_word.return_value = False
    a.extract_language_switch_request.return_value = None
    a.RequestContext = MagicMock(return_value=MagicMock())
    a.should_try_online_fallback_for_unknown.return_value = False
    a.try_local_llm.return_value = None
    a._svc_classify_intent = MagicMock(return_value={"intent": "CHITCHAT", "sub_intent": "", "confidence": 0.5, "source": "mock"})
    return a


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestPanicBypassesNormalRouting(unittest.TestCase):
    """Panic words must short-circuit handle_command before normal routing."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._panic_cfg = _make_panic_config(self._tmpdir)
        self._protocols = _make_protocols(self._tmpdir)
        self._contacts = _make_contacts(self._tmpdir)

    @patch("anora_core.runtime.dispatcher._anora")
    @patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", new_callable=lambda: property(lambda self: self._panic_cfg))
    def test_panic_word_bypasses_normal_routing(self, _mock_cfg_path, mock_anora_fn):
        """'code red' triggers emergency protocol, never reaches fast-path or LLM."""
        from anora_core.safety.emergency import EmergencyManager

        mock_a = _mock_anora()
        mock_anora_fn.return_value = mock_a

        mgr = EmergencyManager(self._protocols, self._contacts)
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager", return_value=mgr), \
             patch("anora_core.runtime.dispatcher._try_fast_path") as mock_fast, \
             patch("anora_core.runtime.dispatcher._try_coordinator_route") as mock_coord, \
             patch("anora_core.runtime.dispatcher._classify_and_prefetch") as mock_llm:
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("code red", speaker, typed_input=True, bypass_wake_word=True)

        self.assertTrue(result.ok)
        self.assertIn("intruder", result.message)
        self.assertIn("activated", result.message)
        # Fast-path, coordinator, and LLM must NOT have been called.
        mock_fast.assert_not_called()
        mock_coord.assert_not_called()
        mock_llm.assert_not_called()

    @patch("anora_core.runtime.dispatcher._anora")
    def test_panic_disabled_when_config_flag_false(self, mock_anora_fn):
        """When panic_detection_enabled is false, panic words are ignored."""
        mock_a = _mock_anora(cfg={"panic_detection_enabled": False})
        mock_anora_fn.return_value = mock_a
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager") as mock_mgr, \
             patch("anora_core.runtime.dispatcher._try_fast_path", return_value=CommandResult(True, "fast")), \
             patch("anora_core.runtime.dispatcher.adapt_for_query", return_value=MagicMock(effective_expertise="normal", effective_tone="normal")):
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("code red", speaker, typed_input=True, bypass_wake_word=True)

        # EmergencyManager.trigger should NOT have been called.
        mock_mgr.assert_not_called()

    @patch("anora_core.runtime.dispatcher._anora")
    def test_panic_works_from_web_console_typed_input(self, mock_anora_fn):
        """Typed web console input triggers panic detection."""
        from anora_core.safety.emergency import EmergencyManager

        mock_a = _mock_anora()
        mock_anora_fn.return_value = mock_a

        mgr = EmergencyManager(self._protocols, self._contacts)
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager", return_value=mgr):
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("code red", speaker, typed_input=True, bypass_wake_word=True)

        self.assertTrue(result.ok)
        self.assertIn("intruder", result.message)
        self.assertIn("activated", result.message)

    @patch("anora_core.runtime.dispatcher._anora")
    def test_panic_works_from_voice_input(self, mock_anora_fn):
        """Voice input (non-typed) triggers panic detection."""
        from anora_core.safety.emergency import EmergencyManager

        mock_a = _mock_anora()
        mock_a.should_enforce_wake_word.return_value = False
        mock_anora_fn.return_value = mock_a

        mgr = EmergencyManager(self._protocols, self._contacts)
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager", return_value=mgr):
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("panic", speaker, typed_input=False, bypass_wake_word=True)

        self.assertTrue(result.ok)
        self.assertIn("medical", result.message)
        self.assertIn("activated", result.message)

    @patch("anora_core.runtime.dispatcher._anora")
    def test_normal_speech_routes_normally(self, mock_anora_fn):
        """Non-panic speech must NOT trigger emergency protocol."""
        mock_a = _mock_anora()
        mock_anora_fn.return_value = mock_a
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager") as mock_mgr, \
             patch("anora_core.runtime.dispatcher._try_fast_path", return_value=CommandResult(True, "It is 3 PM.")), \
             patch("anora_core.runtime.dispatcher.adapt_for_query", return_value=MagicMock(effective_expertise="normal", effective_tone="normal")):
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("what time is it", speaker, typed_input=True, bypass_wake_word=True)

        self.assertTrue(result.ok)
        # Emergency should never have been invoked.
        mock_mgr.assert_not_called()

    @patch("anora_core.runtime.dispatcher._anora")
    def test_end_to_end_code_rood_triggers_emergency(self, mock_anora_fn):
        """End-to-end: 'code rood' (Dutch) → EmergencyManager.trigger('intruder')."""
        from anora_core.safety.emergency import EmergencyManager

        mock_a = _mock_anora()
        mock_anora_fn.return_value = mock_a

        audit_cb = MagicMock()
        mgr = EmergencyManager(self._protocols, self._contacts, audit_cb=audit_cb)
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager", return_value=mgr):
            from anora_core.runtime.dispatcher import handle_command
            result = handle_command("code rood", speaker, typed_input=True, bypass_wake_word=True)

        self.assertTrue(result.ok)
        self.assertIn("intruder", result.message)
        self.assertIn("activated", result.message)
        # audit_cb should have been called by EmergencyManager for the
        # log_event step inside the intruder protocol.
        self.assertTrue(audit_cb.called)


class TestPanicAuditTrail(unittest.TestCase):
    """Panic triggers must produce an audit event."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._panic_cfg = _make_panic_config(self._tmpdir)
        self._protocols = _make_protocols(self._tmpdir)
        self._contacts = _make_contacts(self._tmpdir)

    @patch("anora_core.runtime.dispatcher._anora")
    def test_panic_trigger_emits_audit_event(self, mock_anora_fn):
        """Dispatcher must call _audit with type='panic_trigger'."""
        from anora_core.safety.emergency import EmergencyManager

        mock_a = _mock_anora()
        mock_anora_fn.return_value = mock_a

        mgr = EmergencyManager(self._protocols, self._contacts)
        speaker = MagicMock()

        with patch("anora_core.safety.panic.DEFAULT_CONFIG_PATH", self._panic_cfg), \
             patch("skills.emergency._get_manager", return_value=mgr):
            from anora_core.runtime.dispatcher import handle_command
            handle_command("code red", speaker, typed_input=True, bypass_wake_word=True)

        # _audit is called via mock_a.audit
        audit_calls = [c for c in mock_a.audit.call_args_list if c[0][0].get("type") == "panic_trigger"]
        self.assertEqual(len(audit_calls), 1)
        self.assertEqual(audit_calls[0][0][0]["protocol"], "intruder")


if __name__ == "__main__":
    unittest.main()
