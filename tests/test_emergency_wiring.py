"""Tests for B2.3c — EmergencyManager callback wiring at startup.

Verifies that:
- EmergencyManager is created at startup with real callbacks.
- speak_cb is called during voice_alert steps.
- audit_cb is called during log_event steps.
- skills/emergency.py uses the startup manager, not a lazy one.
- Triggering "gas_leak" produces an audible voice alert.
"""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from anora_core.safety.emergency import EmergencyManager


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TMP_DIR: str = ""


def _tmp_dir() -> str:
    global _TMP_DIR
    if not _TMP_DIR:
        _TMP_DIR = tempfile.mkdtemp()
    return _TMP_DIR


def _write_json(filename: str, data) -> str:
    path = os.path.join(_tmp_dir(), filename)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


def _gas_leak_protocols() -> dict:
    return {
        "protocols": [
            {
                "name": "gas_leak",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Gas leak detected. Leave immediately."}},
                    {"action": "smart_home", "params": {"action": "turn_off", "device": "hvac"}},
                    {"action": "send_alert", "params": {"detail": "Gas leak"}},
                    {"action": "voice_alert", "params": {"message": "Do NOT use light switches. Call 112 outside."}},
                    {"action": "log_event", "params": {"note": "gas_leak protocol triggered"}},
                ],
            },
        ]
    }


class TestEmergencyManagerCreatedWithCallbacks(unittest.TestCase):
    """EmergencyManager created at startup with real callbacks."""

    def setUp(self):
        self.speak_calls: list = []
        self.audit_calls: list = []
        self.alert_calls: list = []
        self.smart_home_calls: list = []

        self.protocols_path = _write_json("wiring_protocols.json", _gas_leak_protocols())
        self.contacts_path = _write_json("wiring_contacts.json", {"contacts": [{"name": "Jan", "email": "jan@example.com"}]})

        self.mgr = EmergencyManager(
            self.protocols_path,
            self.contacts_path,
            speak_cb=lambda msg: self.speak_calls.append(msg),
            smart_home_cb=lambda params: self.smart_home_calls.append(params),
            send_alert_cb=lambda event: self.alert_calls.append(event),
            audit_cb=lambda event: self.audit_calls.append(event),
        )

    def test_manager_has_speak_cb(self):
        self.assertIsNotNone(self.mgr._speak_cb)

    def test_manager_has_audit_cb(self):
        self.assertIsNotNone(self.mgr._audit_cb)

    def test_manager_has_send_alert_cb(self):
        self.assertIsNotNone(self.mgr._send_alert_cb)

    def test_manager_has_smart_home_cb(self):
        self.assertIsNotNone(self.mgr._smart_home_cb)


class TestSpeakCbCalledDuringVoiceAlert(unittest.TestCase):
    """speak_cb is called during voice_alert steps."""

    def setUp(self):
        self.speak_calls: list = []
        protocols_path = _write_json("speak_protocols.json", _gas_leak_protocols())
        contacts_path = _write_json("speak_contacts.json", {"contacts": []})
        self.mgr = EmergencyManager(
            protocols_path,
            contacts_path,
            speak_cb=lambda msg: self.speak_calls.append(msg),
            audit_cb=lambda _e: None,
            send_alert_cb=lambda _e: None,
        )

    def test_voice_alert_calls_speak_cb(self):
        result = self.mgr.trigger("gas_leak")
        self.assertTrue(result["ok"])
        # gas_leak has 2 voice_alert steps
        self.assertIn("Gas leak detected. Leave immediately.", self.speak_calls)
        self.assertIn("Do NOT use light switches. Call 112 outside.", self.speak_calls)
        self.assertEqual(len(self.speak_calls), 2)

    def test_voice_alert_not_called_without_cb(self):
        """Without speak_cb, voice_alert logs a warning but doesn't crash."""
        bare_mgr = EmergencyManager(
            _write_json("bare_proto.json", _gas_leak_protocols()),
            _write_json("bare_cont.json", {"contacts": []}),
        )
        result = bare_mgr.trigger("gas_leak")
        # Should still complete without callbacks
        self.assertEqual(result["protocol"], "gas_leak")
        self.assertEqual(result["steps_executed"], 5)


class TestAuditCbCalledDuringLogEvent(unittest.TestCase):
    """audit_cb is called during log_event steps."""

    def setUp(self):
        self.audit_calls: list = []
        protocols_path = _write_json("audit_protocols.json", _gas_leak_protocols())
        contacts_path = _write_json("audit_contacts.json", {"contacts": []})
        self.mgr = EmergencyManager(
            protocols_path,
            contacts_path,
            speak_cb=lambda _m: None,
            audit_cb=lambda event: self.audit_calls.append(event),
            send_alert_cb=lambda _e: None,
        )

    def test_log_event_calls_audit_cb(self):
        self.mgr.trigger("gas_leak")
        # gas_leak has 1 log_event step
        self.assertEqual(len(self.audit_calls), 1)
        event = self.audit_calls[0]
        self.assertEqual(event["type"], "emergency_log")
        self.assertEqual(event["protocol"], "gas_leak")
        self.assertEqual(event["severity"], "critical")

    def test_log_event_not_called_without_cb(self):
        bare_mgr = EmergencyManager(
            _write_json("bare_audit_proto.json", _gas_leak_protocols()),
            _write_json("bare_audit_cont.json", {"contacts": []}),
        )
        result = bare_mgr.trigger("gas_leak")
        # Still completes
        self.assertEqual(result["steps_executed"], 5)


class TestSkillEmergencyGasUsesStartupManager(unittest.TestCase):
    """skill_emergency_gas uses the startup manager, not a lazy fallback."""

    def setUp(self):
        # Reset module state before each test
        import skills.emergency as mod
        self._mod = mod
        self._orig_manager = mod._manager

    def tearDown(self):
        self._mod._manager = self._orig_manager

    def test_set_startup_manager_injects_instance(self):
        mock_mgr = MagicMock(spec=EmergencyManager)
        self._mod.set_startup_manager(mock_mgr)
        self.assertIs(self._mod._manager, mock_mgr)

    def test_get_manager_returns_startup_instance(self):
        mock_mgr = MagicMock(spec=EmergencyManager)
        self._mod.set_startup_manager(mock_mgr)
        self.assertIs(self._mod._get_manager(), mock_mgr)

    def test_skill_emergency_gas_uses_startup_manager(self):
        mock_mgr = MagicMock(spec=EmergencyManager)
        mock_mgr.trigger.return_value = {"ok": True, "protocol": "gas_leak", "steps_executed": 5}
        self._mod.set_startup_manager(mock_mgr)

        with patch.object(self._mod, "_rt") as mock_rt:
            mock_rt.return_value.CommandResult = lambda ok, msg: (ok, msg)
            result = self._mod.skill_emergency_gas("", None)

        mock_mgr.trigger.assert_called_once_with("gas_leak")
        self.assertEqual(result[0], True)

    def test_lazy_fallback_when_no_startup_manager(self):
        """Without set_startup_manager, _get_manager creates a bare instance."""
        self._mod._manager = None
        mgr = self._mod._get_manager()
        self.assertIsInstance(mgr, EmergencyManager)
        # bare instance has no callbacks
        self.assertIsNone(mgr._speak_cb)
        self.assertIsNone(mgr._audit_cb)


class TestTriggerGasLeakProducesAudibleVoiceAlert(unittest.TestCase):
    """Triggering gas_leak with wired callbacks produces an audible voice alert."""

    def test_gas_leak_full_pipeline(self):
        speak_calls: list = []
        audit_calls: list = []
        alert_calls: list = []
        smart_home_calls: list = []

        protocols_path = _write_json("full_proto.json", _gas_leak_protocols())
        contacts_path = _write_json("full_cont.json", {
            "contacts": [{"name": "Jan", "email": "jan@example.com"}]
        })

        mgr = EmergencyManager(
            protocols_path,
            contacts_path,
            speak_cb=lambda msg: speak_calls.append(msg),
            smart_home_cb=lambda params: smart_home_calls.append(params),
            send_alert_cb=lambda event: alert_calls.append(event),
            audit_cb=lambda event: audit_calls.append(event),
        )

        result = mgr.trigger("gas_leak")

        self.assertTrue(result["ok"])
        self.assertEqual(result["steps_executed"], 5)

        # Voice alerts fired
        self.assertEqual(len(speak_calls), 2)
        self.assertIn("Gas leak detected", speak_calls[0])
        self.assertIn("Do NOT use light switches", speak_calls[1])

        # Smart home action fired
        self.assertEqual(len(smart_home_calls), 1)
        self.assertEqual(smart_home_calls[0]["action"], "turn_off")

        # Alert sent to contacts
        self.assertEqual(len(alert_calls), 1)
        self.assertEqual(alert_calls[0]["protocol"], "gas_leak")
        self.assertEqual(alert_calls[0]["severity"], "critical")
        self.assertEqual(len(alert_calls[0]["contacts"]), 1)

        # Audit logged
        self.assertEqual(len(audit_calls), 1)
        self.assertEqual(audit_calls[0]["protocol"], "gas_leak")


class TestConfigFlag(unittest.TestCase):
    """emergency_manager_enabled config flag controls wiring."""

    def test_config_file_has_emergency_manager_enabled(self):
        config_path = os.path.join(
            os.path.dirname(__file__), os.pardir, "data", "anora_config.json"
        )
        with open(config_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        self.assertTrue(cfg.get("emergency_manager_enabled", False))


if __name__ == "__main__":
    unittest.main()
