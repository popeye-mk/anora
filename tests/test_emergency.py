"""Tests for anora_core.safety.emergency — EmergencyManager protocol engine."""

import json
import os
import tempfile
import unittest
from typing import Any, Dict, List

from anora_core.safety.emergency import (
    VALID_ACTIONS,
    EmergencyManager,
    EmergencyProtocol,
    EmergencyStep,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_TMP_DIR: str = ""


def _tmp_dir() -> str:
    global _TMP_DIR
    if not _TMP_DIR:
        _TMP_DIR = tempfile.mkdtemp()
    return _TMP_DIR


def _write_json(filename: str, data: Any) -> str:
    path = os.path.join(_tmp_dir(), filename)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


def _default_protocols() -> dict:
    return {
        "protocols": [
            {
                "name": "gas_leak",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Gas leak detected. Leave immediately."}},
                    {"action": "smart_home", "params": {"action": "turn_off", "device": "hvac", "also": "open smart windows if available"}},
                    {"action": "send_alert", "params": {"detail": "Gas leak detected", "include_address": True}},
                    {"action": "voice_alert", "params": {"message": "Do NOT use light switches. Call 112 outside."}},
                    {"action": "log_event", "params": {"note": "gas_leak protocol triggered"}},
                ],
            },
            {
                "name": "fire",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Fire protocol activated. Leave now."}},
                    {"action": "smart_home", "params": {"action": "unlock_all_locks", "also": "turn on all lights"}},
                    {"action": "send_alert", "params": {"detail": "Fire detected", "include_address": True}},
                    {"action": "log_event", "params": {"note": "fire protocol triggered"}},
                ],
            },
            {
                "name": "intruder",
                "severity": "high",
                "steps": [
                    {"action": "log_event", "params": {"note": "intruder detected"}},
                    {"action": "smart_home", "params": {"action": "lock_interior_doors", "also": "exterior lights on"}},
                    {"action": "camera_snapshot", "params": {"camera": "all"}},
                    {"action": "send_alert", "params": {"detail": "Intruder detected", "include_snapshots": True}},
                ],
            },
            {
                "name": "medical",
                "severity": "high",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Medical emergency. Contacting help."}},
                    {"action": "send_alert", "params": {"detail": "Medical emergency"}},
                    {"action": "voice_alert", "params": {"message": "Should I guide you through CPR?"}},
                    {"action": "log_event", "params": {"note": "medical protocol triggered"}},
                ],
            },
            {
                "name": "flood",
                "severity": "high",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Water leak detected."}},
                    {"action": "smart_home", "params": {"action": "shut_off_water_valve"}},
                    {"action": "send_alert", "params": {"detail": "Water leak / flood detected"}},
                    {"action": "log_event", "params": {"note": "flood protocol triggered"}},
                ],
            },
            {
                "name": "empty_protocol",
                "severity": "low",
                "steps": [],
            },
        ]
    }


def _default_contacts() -> dict:
    return {
        "contacts": [
            {"name": "Jan", "email": "jan@example.com", "phone": "+32123456"},
        ]
    }


class _Recorder:
    """Callback recorder that stores every call for later assertions."""

    def __init__(self) -> None:
        self.calls: List[Any] = []

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append(args[0] if len(args) == 1 else args)


# ---------------------------------------------------------------------------
# Dataclass tests
# ---------------------------------------------------------------------------

class TestEmergencyStepDataclass(unittest.TestCase):
    def test_defaults(self) -> None:
        step = EmergencyStep(action="voice_alert")
        self.assertEqual(step.action, "voice_alert")
        self.assertEqual(step.params, {})

    def test_with_params(self) -> None:
        step = EmergencyStep(action="smart_home", params={"device": "hvac"})
        self.assertEqual(step.params["device"], "hvac")


class TestEmergencyProtocolDataclass(unittest.TestCase):
    def test_defaults(self) -> None:
        proto = EmergencyProtocol(name="test", severity="low")
        self.assertEqual(proto.name, "test")
        self.assertEqual(proto.severity, "low")
        self.assertEqual(proto.steps, [])

    def test_with_steps(self) -> None:
        steps = [EmergencyStep(action="voice_alert")]
        proto = EmergencyProtocol(name="fire", severity="critical", steps=steps)
        self.assertEqual(len(proto.steps), 1)


class TestValidActions(unittest.TestCase):
    def test_expected_actions(self) -> None:
        for action in ("voice_alert", "smart_home", "send_alert", "log_event", "camera_snapshot"):
            self.assertIn(action, VALID_ACTIONS)


# ---------------------------------------------------------------------------
# EmergencyManager — loading
# ---------------------------------------------------------------------------

class TestEmergencyManagerLoading(unittest.TestCase):
    def test_load_protocols(self) -> None:
        pp = _write_json("proto.json", _default_protocols())
        cp = _write_json("contacts.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        self.assertIn("gas_leak", mgr.list_protocols())
        self.assertIn("intruder", mgr.list_protocols())

    def test_load_contacts(self) -> None:
        pp = _write_json("proto2.json", _default_protocols())
        cp = _write_json("contacts2.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        self.assertEqual(len(mgr._contacts), 1)
        self.assertEqual(mgr._contacts[0]["name"], "Jan")

    def test_missing_protocol_file(self) -> None:
        cp = _write_json("contacts3.json", _default_contacts())
        mgr = EmergencyManager("/nonexistent/proto.json", cp)
        self.assertEqual(mgr.list_protocols(), [])

    def test_missing_contacts_file(self) -> None:
        pp = _write_json("proto3.json", _default_protocols())
        mgr = EmergencyManager(pp, "/nonexistent/contacts.json")
        self.assertEqual(mgr._contacts, [])

    def test_corrupt_protocol_json(self) -> None:
        path = os.path.join(_tmp_dir(), "corrupt.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("{bad json")
        cp = _write_json("contacts4.json", _default_contacts())
        mgr = EmergencyManager(path, cp)
        self.assertEqual(mgr.list_protocols(), [])

    def test_get_protocol(self) -> None:
        pp = _write_json("proto_gp.json", _default_protocols())
        cp = _write_json("contacts_gp.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        proto = mgr.get_protocol("gas_leak")
        self.assertIsNotNone(proto)
        self.assertEqual(proto.severity, "critical")
        self.assertIsNone(mgr.get_protocol("nonexistent"))

    def test_reload(self) -> None:
        pp = _write_json("proto_reload.json", {"protocols": []})
        cp = _write_json("contacts_reload.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        self.assertEqual(mgr.list_protocols(), [])

        with open(pp, "w", encoding="utf-8") as fh:
            json.dump(_default_protocols(), fh)
        mgr.reload()
        self.assertIn("gas_leak", mgr.list_protocols())


# ---------------------------------------------------------------------------
# Trigger — step execution order
# ---------------------------------------------------------------------------

class TestTriggerExecutesSteps(unittest.TestCase):
    def setUp(self) -> None:
        self.pp = _write_json("proto_trigger.json", _default_protocols())
        self.cp = _write_json("contacts_trigger.json", _default_contacts())
        self.speak = _Recorder()
        self.smart_home = _Recorder()
        self.send_alert = _Recorder()
        self.audit = _Recorder()
        self.camera = _Recorder()
        self.mgr = EmergencyManager(
            self.pp,
            self.cp,
            speak_cb=self.speak,
            smart_home_cb=self.smart_home,
            send_alert_cb=self.send_alert,
            audit_cb=self.audit,
            camera_cb=self.camera,
        )

    def test_trigger_gas_leak_all_steps(self) -> None:
        result = self.mgr.trigger("gas_leak")
        self.assertTrue(result["ok"])
        self.assertEqual(result["protocol"], "gas_leak")
        self.assertEqual(result["steps_executed"], 5)

    def test_trigger_gas_leak_step_order(self) -> None:
        """Steps must execute in the exact order defined."""
        order: List[str] = []
        self.mgr._speak_cb = lambda m: order.append("voice_alert")
        self.mgr._smart_home_cb = lambda p: order.append("smart_home")
        self.mgr._send_alert_cb = lambda e: order.append("send_alert")
        self.mgr._audit_cb = lambda e: order.append("log_event")
        self.mgr.trigger("gas_leak")
        self.assertEqual(order, ["voice_alert", "smart_home", "send_alert", "voice_alert", "log_event"])

    def test_trigger_intruder_step_order(self) -> None:
        order: List[str] = []
        self.mgr._audit_cb = lambda e: order.append("log_event")
        self.mgr._smart_home_cb = lambda p: order.append("smart_home")
        self.mgr._camera_cb = lambda p: order.append("camera_snapshot")
        self.mgr._send_alert_cb = lambda e: order.append("send_alert")
        self.mgr.trigger("intruder")
        self.assertEqual(order, ["log_event", "smart_home", "camera_snapshot", "send_alert"])


# ---------------------------------------------------------------------------
# Trigger — voice_alert step calls speak callback
# ---------------------------------------------------------------------------

class TestVoiceAlertStep(unittest.TestCase):
    def test_voice_alert_calls_speak(self) -> None:
        pp = _write_json("proto_va.json", {
            "protocols": [{
                "name": "test_voice",
                "severity": "high",
                "steps": [{"action": "voice_alert", "params": {"message": "Fire!"}}],
            }]
        })
        cp = _write_json("contacts_va.json", {"contacts": []})
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak)
        mgr.trigger("test_voice")
        self.assertEqual(len(speak.calls), 1)
        self.assertEqual(speak.calls[0], "Fire!")

    def test_voice_alert_default_message(self) -> None:
        pp = _write_json("proto_va2.json", {
            "protocols": [{
                "name": "test_voice2",
                "severity": "high",
                "steps": [{"action": "voice_alert", "params": {}}],
            }]
        })
        cp = _write_json("contacts_va2.json", {"contacts": []})
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak)
        mgr.trigger("test_voice2")
        self.assertEqual(speak.calls[0], "Emergency alert!")

    def test_voice_alert_no_callback(self) -> None:
        """No speak_cb → step completes without error."""
        pp = _write_json("proto_va3.json", {
            "protocols": [{
                "name": "test_voice3",
                "severity": "high",
                "steps": [{"action": "voice_alert", "params": {"message": "Hi"}}],
            }]
        })
        cp = _write_json("contacts_va3.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)  # no speak_cb
        result = mgr.trigger("test_voice3")
        self.assertTrue(result["ok"])


# ---------------------------------------------------------------------------
# Trigger — send_alert step calls email/alert function
# ---------------------------------------------------------------------------

class TestSendAlertStep(unittest.TestCase):
    def test_send_alert_calls_callback(self) -> None:
        pp = _write_json("proto_sa.json", {
            "protocols": [{
                "name": "test_alert",
                "severity": "critical",
                "steps": [{"action": "send_alert", "params": {"detail": "Help"}}],
            }]
        })
        contacts = {"contacts": [{"name": "Jan", "email": "jan@example.com"}]}
        cp = _write_json("contacts_sa.json", contacts)
        alert = _Recorder()
        mgr = EmergencyManager(pp, cp, send_alert_cb=alert)
        mgr.trigger("test_alert")
        self.assertEqual(len(alert.calls), 1)
        event = alert.calls[0]
        self.assertEqual(event["type"], "emergency_alert")
        self.assertEqual(event["protocol"], "test_alert")
        self.assertEqual(event["severity"], "critical")
        self.assertEqual(event["detail"], "Help")
        self.assertEqual(len(event["contacts"]), 1)

    def test_send_alert_no_callback(self) -> None:
        pp = _write_json("proto_sa2.json", {
            "protocols": [{
                "name": "test_alert2",
                "severity": "high",
                "steps": [{"action": "send_alert", "params": {}}],
            }]
        })
        cp = _write_json("contacts_sa2.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)  # no send_alert_cb
        result = mgr.trigger("test_alert2")
        self.assertTrue(result["ok"])


# ---------------------------------------------------------------------------
# Trigger — unknown protocol returns error
# ---------------------------------------------------------------------------

class TestUnknownProtocol(unittest.TestCase):
    def test_unknown_protocol(self) -> None:
        pp = _write_json("proto_unk.json", _default_protocols())
        cp = _write_json("contacts_unk.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        result = mgr.trigger("nonexistent_protocol")
        self.assertFalse(result["ok"])
        self.assertIn("Unknown protocol", result["error"])

    def test_unknown_protocol_name_in_error(self) -> None:
        pp = _write_json("proto_unk2.json", {"protocols": []})
        cp = _write_json("contacts_unk2.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        result = mgr.trigger("xyz")
        self.assertIn("xyz", result["error"])


# ---------------------------------------------------------------------------
# Trigger — empty steps list handled gracefully
# ---------------------------------------------------------------------------

class TestEmptySteps(unittest.TestCase):
    def test_empty_steps_returns_ok(self) -> None:
        pp = _write_json("proto_empty.json", {
            "protocols": [{"name": "noop", "severity": "low", "steps": []}]
        })
        cp = _write_json("contacts_empty.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        result = mgr.trigger("noop")
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps_executed"], 0)

    def test_empty_steps_note(self) -> None:
        pp = _write_json("proto_empty2.json", _default_protocols())
        cp = _write_json("contacts_empty2.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        result = mgr.trigger("empty_protocol")
        self.assertIn("note", result)


# ---------------------------------------------------------------------------
# Additional edge-case tests
# ---------------------------------------------------------------------------

class TestLogEventStep(unittest.TestCase):
    def test_log_event_calls_audit(self) -> None:
        pp = _write_json("proto_log.json", {
            "protocols": [{
                "name": "test_log",
                "severity": "medium",
                "steps": [{"action": "log_event", "params": {"note": "test entry"}}],
            }]
        })
        cp = _write_json("contacts_log.json", {"contacts": []})
        audit = _Recorder()
        mgr = EmergencyManager(pp, cp, audit_cb=audit)
        mgr.trigger("test_log")
        self.assertEqual(len(audit.calls), 1)
        event = audit.calls[0]
        self.assertEqual(event["type"], "emergency_log")
        self.assertEqual(event["protocol"], "test_log")
        self.assertEqual(event["note"], "test entry")


class TestSmartHomeStep(unittest.TestCase):
    def test_smart_home_calls_callback(self) -> None:
        pp = _write_json("proto_sh.json", {
            "protocols": [{
                "name": "test_sh",
                "severity": "high",
                "steps": [{"action": "smart_home", "params": {"action": "lock", "device": "doors"}}],
            }]
        })
        cp = _write_json("contacts_sh.json", {"contacts": []})
        sh = _Recorder()
        mgr = EmergencyManager(pp, cp, smart_home_cb=sh)
        mgr.trigger("test_sh")
        self.assertEqual(len(sh.calls), 1)
        self.assertEqual(sh.calls[0]["device"], "doors")


class TestCameraSnapshotStep(unittest.TestCase):
    def test_camera_calls_callback(self) -> None:
        pp = _write_json("proto_cam.json", {
            "protocols": [{
                "name": "test_cam",
                "severity": "high",
                "steps": [{"action": "camera_snapshot", "params": {"camera": "front"}}],
            }]
        })
        cp = _write_json("contacts_cam.json", {"contacts": []})
        cam = _Recorder()
        mgr = EmergencyManager(pp, cp, camera_cb=cam)
        mgr.trigger("test_cam")
        self.assertEqual(len(cam.calls), 1)
        self.assertEqual(cam.calls[0]["camera"], "front")

    def test_camera_no_callback_ok(self) -> None:
        """Deferred camera — no callback configured is fine."""
        pp = _write_json("proto_cam2.json", {
            "protocols": [{
                "name": "test_cam2",
                "severity": "high",
                "steps": [{"action": "camera_snapshot", "params": {}}],
            }]
        })
        cp = _write_json("contacts_cam2.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        result = mgr.trigger("test_cam2")
        self.assertTrue(result["ok"])


class TestStepFailureHandling(unittest.TestCase):
    def test_failing_step_reports_error(self) -> None:
        pp = _write_json("proto_fail.json", {
            "protocols": [{
                "name": "test_fail",
                "severity": "high",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "ok"}},
                    {"action": "smart_home", "params": {}},
                ],
            }]
        })
        cp = _write_json("contacts_fail.json", {"contacts": []})

        def bad_sh(_: dict) -> None:
            raise RuntimeError("smart home offline")

        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak, smart_home_cb=bad_sh)
        result = mgr.trigger("test_fail")
        self.assertFalse(result["ok"])
        self.assertEqual(result["steps_executed"], 2)  # both attempted
        self.assertIn("smart home offline", result["errors"][0])
        # voice_alert still executed
        self.assertEqual(len(speak.calls), 1)


class TestListProtocols(unittest.TestCase):
    def test_list_empty(self) -> None:
        pp = _write_json("proto_le.json", {"protocols": []})
        cp = _write_json("contacts_le.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        self.assertEqual(mgr.list_protocols(), [])

    def test_list_multiple(self) -> None:
        pp = _write_json("proto_lm.json", _default_protocols())
        cp = _write_json("contacts_lm.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        names = mgr.list_protocols()
        self.assertEqual(len(names), 6)
        for expected in ("gas_leak", "fire", "intruder", "medical", "flood", "empty_protocol"):
            self.assertIn(expected, names)


# ---------------------------------------------------------------------------
# Contact management — B2.1b
# ---------------------------------------------------------------------------

class TestAddContactPersists(unittest.TestCase):
    """test add_contact persists to file."""

    def test_add_contact_persists_to_file(self) -> None:
        pp = _write_json("proto_ac.json", {"protocols": []})
        cp = _write_json("contacts_ac.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        result = mgr.add_contact("Alice", "alice@example.com", "+32111", "daughter")
        self.assertTrue(result["ok"])
        self.assertEqual(result["contact"]["name"], "Alice")
        self.assertEqual(result["contact"]["email"], "alice@example.com")
        self.assertEqual(result["contact"]["phone"], "+32111")
        self.assertEqual(result["contact"]["relationship"], "daughter")

        # Verify persisted to disk
        with open(cp, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["contacts"]), 1)
        self.assertEqual(data["contacts"][0]["name"], "Alice")

    def test_add_multiple_contacts(self) -> None:
        pp = _write_json("proto_ac2.json", {"protocols": []})
        cp = _write_json("contacts_ac2.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        mgr.add_contact("Alice", "alice@example.com")
        mgr.add_contact("Bob", "bob@example.com", "+32222", "son")

        with open(cp, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["contacts"]), 2)

    def test_add_contact_defaults(self) -> None:
        """Phone and relationship default to empty strings."""
        pp = _write_json("proto_ac3.json", {"protocols": []})
        cp = _write_json("contacts_ac3.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        result = mgr.add_contact("Eve", "eve@example.com")
        self.assertTrue(result["ok"])
        self.assertEqual(result["contact"]["phone"], "")
        self.assertEqual(result["contact"]["relationship"], "")


class TestRemoveContactDeletes(unittest.TestCase):
    """test remove_contact deletes."""

    def test_remove_contact_deletes(self) -> None:
        pp = _write_json("proto_rc.json", {"protocols": []})
        cp = _write_json("contacts_rc.json", {
            "contacts": [
                {"name": "Alice", "email": "alice@example.com", "phone": "", "relationship": ""},
                {"name": "Bob", "email": "bob@example.com", "phone": "", "relationship": ""},
            ]
        })
        mgr = EmergencyManager(pp, cp)

        result = mgr.remove_contact("Alice")
        self.assertTrue(result["ok"])
        self.assertEqual(result["removed"]["name"], "Alice")

        # Only Bob remains
        self.assertEqual(len(mgr.list_contacts()), 1)
        self.assertEqual(mgr.list_contacts()[0]["name"], "Bob")

        # Persisted to disk
        with open(cp, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["contacts"]), 1)

    def test_remove_contact_case_insensitive(self) -> None:
        pp = _write_json("proto_rci.json", {"protocols": []})
        cp = _write_json("contacts_rci.json", {
            "contacts": [{"name": "Alice", "email": "a@b.com", "phone": "", "relationship": ""}]
        })
        mgr = EmergencyManager(pp, cp)
        result = mgr.remove_contact("alice")
        self.assertTrue(result["ok"])
        self.assertEqual(len(mgr.list_contacts()), 0)

    def test_remove_nonexistent_contact(self) -> None:
        pp = _write_json("proto_rnc.json", {"protocols": []})
        cp = _write_json("contacts_rnc.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        result = mgr.remove_contact("Nobody")
        self.assertFalse(result["ok"])
        self.assertIn("not found", result["error"])


class TestListContactsReturnsAll(unittest.TestCase):
    """test list_contacts returns all."""

    def test_list_contacts_returns_all(self) -> None:
        contacts = {
            "contacts": [
                {"name": "Alice", "email": "alice@example.com", "phone": "+32111", "relationship": "daughter"},
                {"name": "Bob", "email": "bob@example.com", "phone": "+32222", "relationship": "son"},
                {"name": "Carol", "email": "carol@example.com", "phone": "+32333", "relationship": "neighbour"},
            ]
        }
        pp = _write_json("proto_lc.json", {"protocols": []})
        cp = _write_json("contacts_lc.json", contacts)
        mgr = EmergencyManager(pp, cp)

        result = mgr.list_contacts()
        self.assertEqual(len(result), 3)
        names = [c["name"] for c in result]
        self.assertIn("Alice", names)
        self.assertIn("Bob", names)
        self.assertIn("Carol", names)

    def test_list_contacts_empty(self) -> None:
        pp = _write_json("proto_lce.json", {"protocols": []})
        cp = _write_json("contacts_lce.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)
        self.assertEqual(mgr.list_contacts(), [])

    def test_list_contacts_returns_copy(self) -> None:
        """Modifying the returned list must not affect internal state."""
        pp = _write_json("proto_lcr.json", {"protocols": []})
        cp = _write_json("contacts_lcr.json", {
            "contacts": [{"name": "Jan", "email": "jan@example.com", "phone": "", "relationship": ""}]
        })
        mgr = EmergencyManager(pp, cp)
        result = mgr.list_contacts()
        result.clear()
        self.assertEqual(len(mgr.list_contacts()), 1)


class TestProtocolWithNoContactsWarns(unittest.TestCase):
    """test protocol with no contacts warns."""

    def test_send_alert_no_contacts_warns(self) -> None:
        """Triggering a send_alert step with 0 contacts logs a warning."""
        pp = _write_json("proto_nc.json", {
            "protocols": [{
                "name": "warn_test",
                "severity": "high",
                "steps": [{"action": "send_alert", "params": {"detail": "SOS"}}],
            }]
        })
        cp = _write_json("contacts_nc.json", {"contacts": []})
        alert = _Recorder()
        with self.assertLogs("anora_core.safety.emergency", level="WARNING") as cm:
            mgr = EmergencyManager(pp, cp, send_alert_cb=alert)
            mgr.trigger("warn_test")
        self.assertTrue(
            any("no emergency contacts configured" in msg for msg in cm.output)
        )
        # Callback still called (with empty contacts list)
        self.assertEqual(len(alert.calls), 1)
        self.assertEqual(alert.calls[0]["contacts"], [])

    def test_send_alert_with_contacts_no_warning(self) -> None:
        """No warning when contacts exist."""
        pp = _write_json("proto_nw.json", {
            "protocols": [{
                "name": "no_warn",
                "severity": "high",
                "steps": [{"action": "send_alert", "params": {}}],
            }]
        })
        cp = _write_json("contacts_nw.json", {
            "contacts": [{"name": "Jan", "email": "jan@example.com"}]
        })
        alert = _Recorder()
        mgr = EmergencyManager(pp, cp, send_alert_cb=alert)
        # Should NOT log the "no emergency contacts" warning
        with self.assertRaises(AssertionError):
            with self.assertLogs("anora_core.safety.emergency", level="WARNING") as cm:
                mgr.trigger("no_warn")


# ---------------------------------------------------------------------------
# Built-in protocol validation — B2.2
# ---------------------------------------------------------------------------

class TestBuiltInProtocolsValid(unittest.TestCase):
    """test each built-in protocol has valid steps."""

    def setUp(self) -> None:
        self.pp = _write_json("proto_builtin.json", _default_protocols())
        self.cp = _write_json("contacts_builtin.json", _default_contacts())
        self.mgr = EmergencyManager(self.pp, self.cp)

    def test_all_builtin_protocols_loaded(self) -> None:
        for name in ("gas_leak", "fire", "intruder", "medical", "flood"):
            proto = self.mgr.get_protocol(name)
            self.assertIsNotNone(proto, f"{name} not loaded")

    def test_each_protocol_has_at_least_one_step(self) -> None:
        for name in ("gas_leak", "fire", "intruder", "medical", "flood"):
            proto = self.mgr.get_protocol(name)
            self.assertGreater(len(proto.steps), 0, f"{name} has no steps")

    def test_all_steps_use_valid_actions(self) -> None:
        for name in ("gas_leak", "fire", "intruder", "medical", "flood"):
            proto = self.mgr.get_protocol(name)
            for step in proto.steps:
                self.assertIn(
                    step.action, VALID_ACTIONS,
                    f"{name}: invalid action '{step.action}'",
                )

    def test_critical_protocols_severity(self) -> None:
        for name in ("gas_leak", "fire"):
            proto = self.mgr.get_protocol(name)
            self.assertEqual(proto.severity, "critical", f"{name} should be critical")

    def test_high_protocols_severity(self) -> None:
        for name in ("intruder", "medical", "flood"):
            proto = self.mgr.get_protocol(name)
            self.assertEqual(proto.severity, "high", f"{name} should be high")


class TestGasLeakExecutesInCorrectOrder(unittest.TestCase):
    """test gas_leak executes in correct order."""

    def test_gas_leak_step_sequence(self) -> None:
        pp = _write_json("proto_gas_order.json", _default_protocols())
        cp = _write_json("contacts_gas_order.json", _default_contacts())
        order: List[str] = []
        mgr = EmergencyManager(
            pp, cp,
            speak_cb=lambda m: order.append(f"voice_alert:{m}"),
            smart_home_cb=lambda p: order.append("smart_home"),
            send_alert_cb=lambda e: order.append("send_alert"),
            audit_cb=lambda e: order.append("log_event"),
        )
        result = mgr.trigger("gas_leak")
        self.assertTrue(result["ok"])
        self.assertEqual(result["steps_executed"], 5)
        # Exact sequence per spec
        self.assertEqual(order[0], "voice_alert:Gas leak detected. Leave immediately.")
        self.assertEqual(order[1], "smart_home")
        self.assertEqual(order[2], "send_alert")
        self.assertEqual(order[3], "voice_alert:Do NOT use light switches. Call 112 outside.")
        self.assertEqual(order[4], "log_event")


class TestIntruderHasNoVoiceAlert(unittest.TestCase):
    """test intruder has no voice_alert step (silent mode)."""

    def test_intruder_no_voice_alert_action(self) -> None:
        pp = _write_json("proto_intr_silent.json", _default_protocols())
        cp = _write_json("contacts_intr_silent.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        proto = mgr.get_protocol("intruder")
        actions = [step.action for step in proto.steps]
        self.assertNotIn("voice_alert", actions, "intruder must NOT have voice_alert (silent mode)")

    def test_intruder_trigger_never_speaks(self) -> None:
        pp = _write_json("proto_intr_silent2.json", _default_protocols())
        cp = _write_json("contacts_intr_silent2.json", _default_contacts())
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak,
                               smart_home_cb=_Recorder(),
                               send_alert_cb=_Recorder(),
                               audit_cb=_Recorder(),
                               camera_cb=_Recorder())
        mgr.trigger("intruder")
        self.assertEqual(len(speak.calls), 0, "intruder protocol must not call speak_cb")


class TestMedicalProtocolIncludesCPR(unittest.TestCase):
    """test medical protocol includes CPR guidance step."""

    def test_medical_has_cpr_guidance(self) -> None:
        pp = _write_json("proto_med_cpr.json", _default_protocols())
        cp = _write_json("contacts_med_cpr.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        proto = mgr.get_protocol("medical")
        messages = [
            step.params.get("message", "")
            for step in proto.steps
            if step.action == "voice_alert"
        ]
        cpr_found = any("CPR" in msg for msg in messages)
        self.assertTrue(cpr_found, "medical protocol must include CPR guidance step")

    def test_medical_trigger_speaks_cpr(self) -> None:
        pp = _write_json("proto_med_cpr2.json", _default_protocols())
        cp = _write_json("contacts_med_cpr2.json", _default_contacts())
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak,
                               send_alert_cb=_Recorder(),
                               audit_cb=_Recorder())
        mgr.trigger("medical")
        cpr_spoken = any("CPR" in msg for msg in speak.calls)
        self.assertTrue(cpr_spoken, "medical trigger must speak CPR guidance")


class TestDuplicateContactNameRejected(unittest.TestCase):
    """test duplicate contact name rejected."""

    def test_duplicate_exact_name_rejected(self) -> None:
        pp = _write_json("proto_dup.json", {"protocols": []})
        cp = _write_json("contacts_dup.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        mgr.add_contact("Alice", "alice@example.com")
        result = mgr.add_contact("Alice", "alice2@example.com")
        self.assertFalse(result["ok"])
        self.assertIn("already exists", result["error"])
        # Only one contact in list
        self.assertEqual(len(mgr.list_contacts()), 1)

    def test_duplicate_case_insensitive_rejected(self) -> None:
        pp = _write_json("proto_dupc.json", {"protocols": []})
        cp = _write_json("contacts_dupc.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        mgr.add_contact("Alice", "alice@example.com")
        result = mgr.add_contact("alice", "alice2@example.com")
        self.assertFalse(result["ok"])
        self.assertIn("already exists", result["error"])

    def test_duplicate_not_persisted(self) -> None:
        """Rejected duplicate must not be written to disk."""
        pp = _write_json("proto_dupn.json", {"protocols": []})
        cp = _write_json("contacts_dupn.json", {"contacts": []})
        mgr = EmergencyManager(pp, cp)

        mgr.add_contact("Alice", "alice@example.com")
        mgr.add_contact("Alice", "another@example.com")

        with open(cp, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["contacts"]), 1)


if __name__ == "__main__":
    unittest.main()
