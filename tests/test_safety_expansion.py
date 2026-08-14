"""Step 2.5 — SAFETY test expansion (45 tests).

Covers:
  • All panic word triggers (EN/NL/FR)
  • Gas/fire/intruder emergency paths
  • Guardian mode escalation levels
  • Edge: ambiguous input that should NOT trigger safety
  • Scam analyzer edge cases
  • Guardian alert delivery
"""

import json
import os
import tempfile
import unittest
from typing import Any, Dict, List
from unittest.mock import MagicMock

from anora_core.safety.panic import (
    DEFAULT_WORDS,
    check_panic_trigger,
    load_panic_config,
    register_panic_word,
    remove_panic_word,
    save_panic_config,
)
from anora_core.safety.emergency import (
    VALID_ACTIONS,
    EmergencyManager,
    EmergencyProtocol,
    EmergencyStep,
)
from anora_core.safety.guardian import GuardianManager, VALID_ALERT_LEVELS
from anora_core.safety.guardian_alerts import (
    CRITICAL_EVENT_TYPES,
    send_guardian_alert,
    get_alert_history,
)
from anora_core.safety.scam_analyzer import ScamAnalyzer, ScamResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _TempConfigMixin:
    """Provide a fresh temp dir for each test."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()

    def _path(self, name: str) -> str:
        return os.path.join(self._tmpdir, name)


def _write_json(tmpdir: str, filename: str, data: Any) -> str:
    path = os.path.join(tmpdir, filename)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return path


class _Recorder:
    """Callback recorder."""
    def __init__(self):
        self.calls: List[Any] = []

    def __call__(self, *args, **kwargs):
        self.calls.append(args[0] if len(args) == 1 else args)


def _default_protocols() -> dict:
    return {
        "protocols": [
            {
                "name": "gas_leak",
                "severity": "critical",
                "steps": [
                    {"action": "voice_alert", "params": {"message": "Gas leak detected. Leave immediately."}},
                    {"action": "smart_home", "params": {"action": "turn_off", "device": "hvac"}},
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
                    {"action": "smart_home", "params": {"action": "unlock_all_locks"}},
                    {"action": "send_alert", "params": {"detail": "Fire detected", "include_address": True}},
                    {"action": "log_event", "params": {"note": "fire protocol triggered"}},
                ],
            },
            {
                "name": "intruder",
                "severity": "high",
                "steps": [
                    {"action": "log_event", "params": {"note": "intruder detected"}},
                    {"action": "smart_home", "params": {"action": "lock_interior_doors"}},
                    {"action": "camera_snapshot", "params": {"camera": "all"}},
                    {"action": "send_alert", "params": {"detail": "Intruder detected"}},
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
        ]
    }


def _default_contacts() -> dict:
    return {
        "contacts": [
            {"name": "Jan", "email": "jan@example.com", "phone": "+32123456"},
        ]
    }


# ===========================================================================
# 1. PANIC WORD TRIGGERS — all languages
# ===========================================================================

class TestPanicAllLanguages(_TempConfigMixin, unittest.TestCase):
    """Verify every default panic word triggers correctly."""

    def _cfg(self):
        return self._path("panic.json")

    def test_en_red_alert(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("red alert", self._cfg()), "intruder")

    def test_en_code_red(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("code red", self._cfg()), "intruder")

    def test_en_panic(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("panic", self._cfg()), "medical")

    def test_nl_code_rood(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("code rood", self._cfg()), "intruder")

    def test_nl_noodgeval(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("noodgeval", self._cfg()), "medical")

    def test_nl_paniek(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("paniek", self._cfg()), "medical")

    def test_fr_code_rouge(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("code rouge", self._cfg()), "intruder")

    def test_fr_alerte_rouge(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("alerte rouge", self._cfg()), "intruder")

    def test_fr_panique(self):
        save_panic_config(self._cfg(), {"words": DEFAULT_WORDS})
        self.assertEqual(check_panic_trigger("panique", self._cfg()), "medical")


# ===========================================================================
# 2. AMBIGUOUS INPUT — should NOT trigger safety
# ===========================================================================

class TestAmbiguousNoTrigger(_TempConfigMixin, unittest.TestCase):
    """Inputs that sound alarming but should NOT trigger panic."""

    def _cfg(self):
        save_panic_config(self._path("panic.json"), {"words": DEFAULT_WORDS})
        return self._path("panic.json")

    def test_weather_question(self):
        self.assertIsNone(check_panic_trigger("what is the weather today", self._cfg()))

    def test_movie_discussion(self):
        self.assertIsNone(check_panic_trigger("I watched a movie about a fire last night", self._cfg()))

    def test_cooking_reference(self):
        self.assertIsNone(check_panic_trigger("turn on the stove for cooking", self._cfg()))

    def test_historical_reference(self):
        self.assertIsNone(check_panic_trigger("the great fire of london was in 1666", self._cfg()))

    def test_game_reference(self):
        self.assertIsNone(check_panic_trigger("I played a game called code breaker", self._cfg()))

    def test_music_reference(self):
        self.assertIsNone(check_panic_trigger("play the song red by taylor swift", self._cfg()))

    def test_color_discussion(self):
        self.assertIsNone(check_panic_trigger("my favorite color is red", self._cfg()))

    def test_empty_string(self):
        self.assertIsNone(check_panic_trigger("", self._cfg()))

    def test_whitespace_only(self):
        self.assertIsNone(check_panic_trigger("   ", self._cfg()))


# ===========================================================================
# 3. GAS / FIRE / INTRUDER EMERGENCY PATHS
# ===========================================================================

class TestGasLeakEmergencyPath(_TempConfigMixin, unittest.TestCase):
    """Gas leak protocol must execute all safety steps."""

    def test_gas_leak_turns_off_hvac(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        sh = _Recorder()
        mgr = EmergencyManager(pp, cp, smart_home_cb=sh, speak_cb=_Recorder(),
                               send_alert_cb=_Recorder(), audit_cb=_Recorder())
        mgr.trigger("gas_leak")
        self.assertTrue(any(c.get("action") == "turn_off" for c in sh.calls if isinstance(c, dict)))

    def test_gas_leak_sends_alert_with_address(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        alert = _Recorder()
        mgr = EmergencyManager(pp, cp, send_alert_cb=alert, speak_cb=_Recorder(),
                               smart_home_cb=_Recorder(), audit_cb=_Recorder())
        mgr.trigger("gas_leak")
        self.assertEqual(len(alert.calls), 1)
        self.assertIn("Gas leak", alert.calls[0]["detail"])

    def test_gas_leak_warns_about_light_switches(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak, smart_home_cb=_Recorder(),
                               send_alert_cb=_Recorder(), audit_cb=_Recorder())
        mgr.trigger("gas_leak")
        self.assertTrue(any("light switches" in str(m) for m in speak.calls))


class TestFireEmergencyPath(_TempConfigMixin, unittest.TestCase):
    """Fire protocol must unlock doors and alert."""

    def test_fire_unlocks_doors(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        sh = _Recorder()
        mgr = EmergencyManager(pp, cp, smart_home_cb=sh, speak_cb=_Recorder(),
                               send_alert_cb=_Recorder(), audit_cb=_Recorder())
        mgr.trigger("fire")
        self.assertTrue(any(c.get("action") == "unlock_all_locks" for c in sh.calls if isinstance(c, dict)))

    def test_fire_severity_is_critical(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        mgr = EmergencyManager(pp, cp)
        proto = mgr.get_protocol("fire")
        self.assertEqual(proto.severity, "critical")

    def test_fire_sends_alert(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        alert = _Recorder()
        mgr = EmergencyManager(pp, cp, send_alert_cb=alert, speak_cb=_Recorder(),
                               smart_home_cb=_Recorder(), audit_cb=_Recorder())
        mgr.trigger("fire")
        self.assertEqual(len(alert.calls), 1)


class TestIntruderEmergencyPath(_TempConfigMixin, unittest.TestCase):
    """Intruder protocol must be silent (no voice) and take snapshots."""

    def test_intruder_locks_doors(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        sh = _Recorder()
        mgr = EmergencyManager(pp, cp, smart_home_cb=sh, speak_cb=_Recorder(),
                               send_alert_cb=_Recorder(), audit_cb=_Recorder(),
                               camera_cb=_Recorder())
        mgr.trigger("intruder")
        self.assertTrue(any(c.get("action") == "lock_interior_doors" for c in sh.calls if isinstance(c, dict)))

    def test_intruder_takes_camera_snapshot(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        cam = _Recorder()
        mgr = EmergencyManager(pp, cp, camera_cb=cam, speak_cb=_Recorder(),
                               smart_home_cb=_Recorder(), send_alert_cb=_Recorder(),
                               audit_cb=_Recorder())
        mgr.trigger("intruder")
        self.assertEqual(len(cam.calls), 1)

    def test_intruder_is_silent(self):
        pp = _write_json(self._tmpdir, "proto.json", _default_protocols())
        cp = _write_json(self._tmpdir, "contacts.json", _default_contacts())
        speak = _Recorder()
        mgr = EmergencyManager(pp, cp, speak_cb=speak, smart_home_cb=_Recorder(),
                               send_alert_cb=_Recorder(), audit_cb=_Recorder(),
                               camera_cb=_Recorder())
        mgr.trigger("intruder")
        self.assertEqual(len(speak.calls), 0)


# ===========================================================================
# 4. GUARDIAN MODE ESCALATION LEVELS
# ===========================================================================

class TestGuardianEscalationLevels(unittest.TestCase):
    """Verify all guardian alert levels work correctly."""

    def _mgr(self, tmp_path=None):
        path = os.path.join(tempfile.mkdtemp(), "guardian.json")
        return GuardianManager(config_path=path)

    def test_high_alerts_on_low_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "high")
        self.assertTrue(mgr.should_alert("oma", "low"))

    def test_high_alerts_on_medium_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "high")
        self.assertTrue(mgr.should_alert("oma", "medium"))

    def test_high_alerts_on_high_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "high")
        self.assertTrue(mgr.should_alert("oma", "high"))

    def test_medium_ignores_low_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "medium")
        self.assertFalse(mgr.should_alert("oma", "low"))

    def test_medium_alerts_on_medium_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "medium")
        self.assertTrue(mgr.should_alert("oma", "medium"))

    def test_low_ignores_low_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "low")
        self.assertFalse(mgr.should_alert("oma", "low"))

    def test_low_ignores_medium_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "low")
        self.assertFalse(mgr.should_alert("oma", "medium"))

    def test_low_alerts_on_high_risk(self):
        mgr = self._mgr()
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "low")
        self.assertTrue(mgr.should_alert("oma", "high"))

    def test_no_guardian_never_alerts(self):
        mgr = self._mgr()
        self.assertFalse(mgr.should_alert("nobody", "high"))


# ===========================================================================
# 5. GUARDIAN ALERT DELIVERY
# ===========================================================================

class TestGuardianAlertDelivery(unittest.TestCase):
    """Verify guardian alert sending and logging."""

    def _setup(self):
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "guardian.json")
        alerts_path = os.path.join(tmpdir, "alerts.json")
        mgr = GuardianManager(config_path=config_path)
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "medium")
        return mgr, alerts_path

    def test_alert_sent_when_threshold_met(self):
        mgr, alerts_path = self._setup()
        result = send_guardian_alert("oma", "scam_detected", "Phishing email", "high",
                                    guardian_mgr=mgr, alerts_path=alerts_path)
        self.assertTrue(result["alerted"])

    def test_alert_not_sent_below_threshold(self):
        mgr, alerts_path = self._setup()
        result = send_guardian_alert("oma", "scam_detected", "Minor issue", "low",
                                    guardian_mgr=mgr, alerts_path=alerts_path)
        self.assertFalse(result["alerted"])
        self.assertEqual(result["reason"], "below_threshold")

    def test_critical_event_always_alerts(self):
        mgr, alerts_path = self._setup()
        # Set low threshold (only alerts on high risk)
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400", "low")
        result = send_guardian_alert("oma", "authority_impersonation",
                                    "Fake police call", "low",
                                    guardian_mgr=mgr, alerts_path=alerts_path)
        self.assertTrue(result["alerted"])

    def test_no_guardian_configured(self):
        tmpdir = tempfile.mkdtemp()
        config_path = os.path.join(tmpdir, "guardian.json")
        alerts_path = os.path.join(tmpdir, "alerts.json")
        mgr = GuardianManager(config_path=config_path)
        result = send_guardian_alert("nobody", "scam_detected", "Test", "high",
                                    guardian_mgr=mgr, alerts_path=alerts_path)
        self.assertFalse(result["alerted"])
        self.assertEqual(result["reason"], "no_guardian_configured")

    def test_alert_persisted_to_log(self):
        mgr, alerts_path = self._setup()
        send_guardian_alert("oma", "scam_detected", "Phishing", "high",
                           guardian_mgr=mgr, alerts_path=alerts_path)
        history = get_alert_history("oma", alerts_path=alerts_path)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["event_type"], "scam_detected")

    def test_email_callback_invoked(self):
        mgr, alerts_path = self._setup()
        email_cb = MagicMock()
        send_guardian_alert("oma", "scam_detected", "Phishing", "high",
                           guardian_mgr=mgr, alerts_path=alerts_path,
                           email_cb=email_cb)
        email_cb.assert_called_once()
        args = email_cb.call_args[0]
        self.assertEqual(args[0], "jan@example.com")


# ===========================================================================
# 6. SCAM ANALYZER EDGE CASES
# ===========================================================================

class TestScamAnalyzerEdgeCases(unittest.TestCase):
    """Scam analyzer edge cases and Belgian-specific patterns."""

    def _analyzer(self):
        tmpdir = tempfile.mkdtemp()
        patterns_path = os.path.join(tmpdir, "scam_patterns.json")
        patterns = {
            "urgency_phrases": [
                "act now", "urgent", "immediately", "your account will be blocked",
                "agissez maintenant", "dringend",
            ],
            "fake_bank_domains": [
                "kbc-verify.be", "belfius-secure.com", "ing-login.be",
            ],
            "belgian_scam_patterns": [
                "itsme", "fod financien", "spf finances",
            ],
            "suspicious_url_patterns": [
                ".xyz", ".click", ".top", ".buzz",
            ],
            "prize_scam_phrases": [
                "you won", "congratulations you have been selected",
                "claim your prize",
            ],
            "fake_delivery_phrases": [
                "bpost", "dhl", "postnl",
            ],
        }
        with open(patterns_path, "w", encoding="utf-8") as fh:
            json.dump(patterns, fh)
        return ScamAnalyzer(patterns_path)

    def test_empty_text_not_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("")
        self.assertFalse(result.is_scam)
        self.assertEqual(result.confidence, 0.0)

    def test_whitespace_only_not_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("   ")
        self.assertFalse(result.is_scam)

    def test_normal_text_not_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Hello, how are you today?")
        self.assertFalse(result.is_scam)

    def test_fake_bank_domain_detected(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Click here: kbc-verify.be to verify your account")
        self.assertTrue(result.is_scam)
        self.assertIn("fake_bank", result.matched_categories)

    def test_urgency_language_detected(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Act now or your account will be blocked! Visit http://evil.xyz")
        self.assertTrue(result.is_scam)

    def test_prize_scam_detected(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("Congratulations you have been selected to win €10000! Claim your prize at http://prize.click")
        self.assertTrue(result.is_scam)
        self.assertIn("prize_scam", result.matched_categories)

    def test_normal_bpost_mention_not_scam(self):
        """Mentioning bpost in normal conversation should NOT trigger scam."""
        analyzer = self._analyzer()
        result = analyzer.analyze_text("I need to go to bpost to send a package")
        self.assertFalse(result.is_scam)

    def test_bpost_with_suspicious_url_is_scam(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("bpost: your package is waiting. Click http://bpost-track.xyz")
        self.assertTrue(result.is_scam)

    def test_scam_result_has_confidence(self):
        analyzer = self._analyzer()
        result = analyzer.analyze_text("urgent! kbc-verify.be click now")
        self.assertGreater(result.confidence, 0.0)
        self.assertLessEqual(result.confidence, 1.0)


if __name__ == "__main__":
    unittest.main()
