"""Tests for Step 4.3 — Guardian mode v2.

Covers:
- Scam detection threshold behavior (3 tests)
- Escalation levels 1-4 each trigger correctly (4 tests)
- Suspicious repetition detection (3 tests)
- False positive rate — safe commands do not trigger (2 tests)
"""

import json
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from anora_core.safety.guardian_escalation import (
    ESCALATION_LEVELS,
    HIGH_RISK_CATEGORIES,
    EscalationResult,
    classify_risky_command,
    escalate,
    gate_scam_alert,
    get_session_risk_summary,
    reset_session_tracking,
    should_alert_user_for_scam,
    track_risky_command,
)


# ===========================================================================
# 1. Scam detection threshold behavior (3 tests)
# ===========================================================================

class TestScamThreshold(unittest.TestCase):
    """Scam detection threshold gates alerts correctly."""

    def test_above_threshold_alerts_user(self):
        """Confidence >= 0.7 → alert the user."""
        result = gate_scam_alert(0.85, "Fake bank domain detected", threshold=0.7)
        self.assertTrue(result["alert_user"])
        self.assertEqual(result["action"], "alert")

    def test_below_threshold_logs_only(self):
        """Confidence < 0.7 → log only, do not alert user."""
        result = gate_scam_alert(0.5, "Mild urgency language", threshold=0.7)
        self.assertFalse(result["alert_user"])
        self.assertEqual(result["action"], "log_only")

    def test_at_threshold_alerts_user(self):
        """Confidence exactly at threshold → alert the user."""
        result = gate_scam_alert(0.7, "Suspicious URL pattern", threshold=0.7)
        self.assertTrue(result["alert_user"])
        self.assertEqual(result["action"], "alert")


# ===========================================================================
# 2. Escalation levels 1-4 (4 tests)
# ===========================================================================

class TestEscalationLevels(unittest.TestCase):
    """Each escalation level triggers the correct actions."""

    def test_level_1_soft_reminder(self):
        """Level 1: soft reminder to user, no log, no guardian alert."""
        speak = MagicMock()
        audit = MagicMock()
        guardian = MagicMock()
        emergency = MagicMock()

        result = escalate(
            1, "oma", "Suspicious link detected",
            speak_cb=speak, audit_cb=audit,
            guardian_alert_cb=guardian, emergency_alert_cb=emergency,
        )

        self.assertEqual(result.level, 1)
        self.assertEqual(result.action, "soft_reminder")
        speak.assert_called_once()
        self.assertIn("heads up", result.message.lower())
        # Level 1 does NOT log or alert guardian
        audit.assert_not_called()
        guardian.assert_not_called()
        emergency.assert_not_called()
        self.assertFalse(result.guardian_alerted)
        self.assertFalse(result.emergency_alerted)
        self.assertFalse(result.logged)

    def test_level_2_reminder_and_log(self):
        """Level 2: reminder + audit log, no guardian alert."""
        speak = MagicMock()
        audit = MagicMock()
        guardian = MagicMock()
        emergency = MagicMock()

        result = escalate(
            2, "oma", "Repeated risky command",
            speak_cb=speak, audit_cb=audit,
            guardian_alert_cb=guardian, emergency_alert_cb=emergency,
        )

        self.assertEqual(result.level, 2)
        self.assertEqual(result.action, "reminder_and_log")
        speak.assert_called_once()
        audit.assert_called_once()
        self.assertTrue(result.logged)
        self.assertIn("warning", result.message.lower())
        # Level 2 does NOT alert guardian
        guardian.assert_not_called()
        emergency.assert_not_called()
        self.assertFalse(result.guardian_alerted)

    def test_level_3_alert_guardian(self):
        """Level 3: reminder + log + alert guardian contact."""
        speak = MagicMock()
        audit = MagicMock()
        guardian = MagicMock()
        emergency = MagicMock()

        result = escalate(
            3, "oma", "Scam detected with high confidence",
            speak_cb=speak, audit_cb=audit,
            guardian_alert_cb=guardian, emergency_alert_cb=emergency,
        )

        self.assertEqual(result.level, 3)
        self.assertEqual(result.action, "alert_guardian")
        speak.assert_called_once()
        audit.assert_called_once()
        guardian.assert_called_once()
        self.assertTrue(result.guardian_alerted)
        self.assertTrue(result.logged)
        self.assertIn("guardian", result.message.lower())
        # Level 3 does NOT alert emergency
        emergency.assert_not_called()
        self.assertFalse(result.emergency_alerted)

    def test_level_4_alert_guardian_and_emergency(self):
        """Level 4: reminder + log + alert guardian + alert emergency."""
        speak = MagicMock()
        audit = MagicMock()
        guardian = MagicMock()
        emergency = MagicMock()

        result = escalate(
            4, "oma", "Critical financial fraud attempt",
            speak_cb=speak, audit_cb=audit,
            guardian_alert_cb=guardian, emergency_alert_cb=emergency,
        )

        self.assertEqual(result.level, 4)
        self.assertEqual(result.action, "alert_guardian_and_emergency")
        speak.assert_called_once()
        audit.assert_called_once()
        guardian.assert_called_once()
        emergency.assert_called_once()
        self.assertTrue(result.guardian_alerted)
        self.assertTrue(result.emergency_alerted)
        self.assertTrue(result.logged)
        self.assertIn("critical", result.message.lower())


# ===========================================================================
# 3. Suspicious repetition detection (3 tests)
# ===========================================================================

class TestSuspiciousRepetition(unittest.TestCase):
    """Risky command repetition detection works correctly."""

    def setUp(self):
        reset_session_tracking("test_session")

    def test_first_risky_command_no_alert(self):
        """First risky command does not trigger alert."""
        result = track_risky_command("test_session", "financial_transfer")
        self.assertFalse(result["alert"])
        self.assertEqual(result["count"], 1)

    def test_three_repetitions_triggers_alert(self):
        """3 repetitions of same risky command → alert."""
        track_risky_command("test_session", "gift_card_purchase")
        track_risky_command("test_session", "gift_card_purchase")
        result = track_risky_command("test_session", "gift_card_purchase")
        self.assertTrue(result["alert"])
        self.assertEqual(result["count"], 3)
        self.assertEqual(result["category"], "gift_card_purchase")

    def test_different_categories_tracked_independently(self):
        """Different risk categories are tracked independently."""
        track_risky_command("test_session", "financial_transfer")
        track_risky_command("test_session", "financial_transfer")
        track_risky_command("test_session", "crypto_transfer")
        track_risky_command("test_session", "crypto_transfer")

        # Neither has reached 3 yet
        summary = get_session_risk_summary("test_session")
        self.assertEqual(summary["financial_transfer"], 2)
        self.assertEqual(summary["crypto_transfer"], 2)

        # Third financial_transfer triggers
        result = track_risky_command("test_session", "financial_transfer")
        self.assertTrue(result["alert"])
        self.assertEqual(result["count"], 3)

        # crypto_transfer still at 2 — no alert
        result2 = track_risky_command("test_session", "crypto_transfer")
        self.assertTrue(result2["alert"])  # now 3
        self.assertEqual(result2["count"], 3)


# ===========================================================================
# 4. False positive rate — safe commands do not trigger (2 tests)
# ===========================================================================

class TestFalsePositiveRate(unittest.TestCase):
    """Safe commands do not trigger risky command classification."""

    def test_normal_commands_not_classified_as_risky(self):
        """Normal everyday commands return None from classify_risky_command."""
        safe_commands = [
            "what's the weather like?",
            "turn on the kitchen light",
            "set a reminder for 3pm",
            "what's my favorite color?",
            "play some music",
            "how are you today?",
            "show my tasks",
            "what time is it?",
        ]
        for cmd in safe_commands:
            result = classify_risky_command(cmd)
            self.assertIsNone(
                result,
                f"Safe command '{cmd}' was incorrectly classified as '{result}'",
            )

    def test_risky_commands_correctly_classified(self):
        """Known risky commands are correctly classified."""
        risky_pairs = [
            ("transfer money to this account", "financial_transfer"),
            ("buy gift card and send the code", "gift_card_purchase"),
            ("send bitcoin to this wallet", "crypto_transfer"),
            ("share my pin code with them", "share_credentials"),
            ("disable firewall now", "disable_security"),
        ]
        for cmd, expected_category in risky_pairs:
            result = classify_risky_command(cmd)
            self.assertEqual(
                result, expected_category,
                f"Command '{cmd}' should be '{expected_category}', got '{result}'",
            )


# ===========================================================================
# 5. New Belgian scam patterns test
# ===========================================================================

class TestNewBelgianScamPatterns(unittest.TestCase):
    """Verify the 5 new Belgian scam patterns are in the patterns file."""

    def test_new_patterns_present(self):
        """The 5 new Belgian scam patterns are in scam_patterns.json."""
        patterns_path = os.path.join(
            os.path.dirname(__file__), os.pardir,
            "data", "runtime", "scam_patterns.json",
        )
        patterns_path = os.path.normpath(patterns_path)
        with open(patterns_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        belgian = [p.lower() for p in data.get("belgian_scam_patterns", [])]
        new_patterns = [
            "cardstop",
            "eid pincode",
            "energiepremie",
            "bancontact app",
            "payconiq update",
        ]
        for pat in new_patterns:
            self.assertIn(
                pat, belgian,
                f"New Belgian scam pattern '{pat}' missing from scam_patterns.json",
            )


if __name__ == "__main__":
    unittest.main()
