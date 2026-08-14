"""Tests for anora_core.safety.guardian_alerts — alert delivery."""

import json
import os
import pytest

from anora_core.safety.guardian import GuardianManager
from anora_core.safety.guardian_alerts import (
    CRITICAL_EVENT_TYPES,
    send_guardian_alert,
    get_alert_history,
    _append_alert,
    _format_alert_email,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def config_path(tmp_path):
    return str(tmp_path / "guardian_config.json")


@pytest.fixture()
def alerts_path(tmp_path):
    return str(tmp_path / "guardian_alerts.json")


@pytest.fixture()
def mgr(config_path):
    m = GuardianManager(config_path=config_path)
    m.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "medium")
    return m


# ---------------------------------------------------------------------------
# send_guardian_alert
# ---------------------------------------------------------------------------

class TestSendGuardianAlert:
    def test_alert_sent_when_threshold_met(self, mgr, alerts_path):
        """Medium threshold + medium risk → alert sent."""
        result = send_guardian_alert(
            elderly_user="oma",
            event_type="scam_detected",
            details="Phishing SMS detected targeting KBC",
            risk_level="medium",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
        )
        assert result["alerted"] is True
        assert result["reason"] == "threshold_met"

    def test_alert_not_sent_below_threshold(self, mgr, alerts_path):
        """Medium threshold + low risk → no alert."""
        result = send_guardian_alert(
            elderly_user="oma",
            event_type="suspicious_url",
            details="Mildly suspicious URL",
            risk_level="low",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
        )
        assert result["alerted"] is False
        assert result["reason"] == "below_threshold"

    def test_alert_logged_to_file(self, mgr, alerts_path):
        """Alert entry must be persisted to the log file."""
        send_guardian_alert(
            elderly_user="oma",
            event_type="scam_detected",
            details="Test scam",
            risk_level="high",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
        )
        assert os.path.isfile(alerts_path)
        with open(alerts_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data) == 1
        assert data[0]["event_type"] == "scam_detected"
        assert data[0]["elderly_user"] == "oma"

    def test_email_callback_called(self, mgr, alerts_path):
        """Email callback should be invoked with correct args."""
        emails_sent = []

        def mock_email(to, subject, body):
            emails_sent.append({"to": to, "subject": subject, "body": body})

        send_guardian_alert(
            elderly_user="oma",
            event_type="scam_detected",
            details="Phishing detected",
            risk_level="high",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
            email_cb=mock_email,
        )
        assert len(emails_sent) == 1
        assert emails_sent[0]["to"] == "jan@example.com"
        assert "oma" in emails_sent[0]["subject"]
        assert "Phishing detected" in emails_sent[0]["body"]

    def test_critical_events_always_alert(self, config_path, alerts_path):
        """Critical events bypass threshold — alert even on low threshold."""
        mgr = GuardianManager(config_path=config_path)
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "low")

        result = send_guardian_alert(
            elderly_user="oma",
            event_type="authority_impersonation",
            details="Fake police call",
            risk_level="low",  # low risk but critical event type
            guardian_mgr=mgr,
            alerts_path=alerts_path,
        )
        assert result["alerted"] is True

    def test_no_guardian_configured(self, alerts_path):
        """No guardian → no alert."""
        mgr = GuardianManager(config_path=str(alerts_path + ".cfg"))
        result = send_guardian_alert(
            elderly_user="nobody",
            event_type="scam_detected",
            details="Test",
            risk_level="high",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
        )
        assert result["alerted"] is False
        assert result["reason"] == "no_guardian_configured"

    def test_email_failure_handled(self, mgr, alerts_path):
        """Email callback failure should not crash — logged gracefully."""
        def failing_email(to, subject, body):
            raise ConnectionError("SMTP down")

        result = send_guardian_alert(
            elderly_user="oma",
            event_type="scam_detected",
            details="Test",
            risk_level="high",
            guardian_mgr=mgr,
            alerts_path=alerts_path,
            email_cb=failing_email,
        )
        assert result["alerted"] is True
        assert result["entry"]["email_sent"] is False


# ---------------------------------------------------------------------------
# get_alert_history
# ---------------------------------------------------------------------------

class TestGetAlertHistory:
    def test_empty_history(self, alerts_path):
        assert get_alert_history(alerts_path=alerts_path) == []

    def test_returns_recent_first(self, mgr, alerts_path):
        for i in range(3):
            send_guardian_alert(
                elderly_user="oma",
                event_type=f"event_{i}",
                details=f"Detail {i}",
                risk_level="high",
                guardian_mgr=mgr,
                alerts_path=alerts_path,
            )
        history = get_alert_history(alerts_path=alerts_path)
        assert len(history) == 3
        # Most recent first
        assert history[0]["event_type"] == "event_2"

    def test_filter_by_user(self, config_path, alerts_path):
        mgr = GuardianManager(config_path=config_path)
        mgr.enable_guardian("oma", "jan", "jan@example.com", "+32400000000", "high")
        mgr.enable_guardian("opa", "els", "els@test.be", "+32400000001", "high")

        send_guardian_alert("oma", "event_a", "A", "low", guardian_mgr=mgr, alerts_path=alerts_path)
        send_guardian_alert("opa", "event_b", "B", "low", guardian_mgr=mgr, alerts_path=alerts_path)

        oma_alerts = get_alert_history(elderly_user="oma", alerts_path=alerts_path)
        assert len(oma_alerts) == 1
        assert oma_alerts[0]["elderly_user"] == "oma"

    def test_limit(self, mgr, alerts_path):
        for i in range(10):
            send_guardian_alert(
                "oma", f"event_{i}", f"D{i}", "high",
                guardian_mgr=mgr, alerts_path=alerts_path,
            )
        history = get_alert_history(alerts_path=alerts_path, limit=3)
        assert len(history) == 3


# ---------------------------------------------------------------------------
# Email formatting
# ---------------------------------------------------------------------------

class TestEmailFormatting:
    def test_format_contains_all_fields(self):
        body = _format_alert_email("oma", "scam_detected", "Phishing SMS", "high", "2026-04-28T12:00:00Z")
        assert "oma" in body
        assert "scam_detected" in body
        assert "Phishing SMS" in body
        assert "HIGH" in body
        assert "2026-04-28" in body
