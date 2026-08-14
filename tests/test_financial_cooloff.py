"""Tests for anora_core.safety.financial_cooloff."""

import pytest

from anora_core.safety.financial_cooloff import (
    request_financial_cooloff,
    get_pending_cooloffs,
    CooloffResult,
)


@pytest.fixture()
def cooloff_path(tmp_path):
    return str(tmp_path / "cooloffs.json")


class TestRequestCooloff:
    def test_small_amount_approved(self, cooloff_path):
        result = request_financial_cooloff("oma", 50, cooloff_path=cooloff_path)
        assert result.status == "approved"
        assert result.cooloff_hours == 0

    def test_medium_amount_1h_cooloff(self, cooloff_path):
        result = request_financial_cooloff("oma", 200, cooloff_path=cooloff_path)
        assert result.status == "pending"
        assert result.cooloff_hours == 1
        assert result.guardian_notified is False

    def test_large_amount_4h_guardian(self, cooloff_path):
        result = request_financial_cooloff("oma", 1000, cooloff_path=cooloff_path)
        assert result.status == "pending"
        assert result.cooloff_hours == 4
        assert result.guardian_notified is True

    def test_very_large_amount_24h_pin(self, cooloff_path):
        result = request_financial_cooloff("oma", 10000, cooloff_path=cooloff_path)
        assert result.status == "pending"
        assert result.cooloff_hours == 24
        assert result.guardian_notified is True
        assert result.require_pin is True

    def test_reminder_message_generated(self, cooloff_path):
        result = request_financial_cooloff(
            "oma", 500, recipient="unknown person", cooloff_path=cooloff_path
        )
        assert "€500" in result.reminder_message
        assert "unknown person" in result.reminder_message
        assert "red flag" in result.reminder_message.lower()

    def test_custom_thresholds(self, cooloff_path):
        custom = [
            {"min_amount": 0, "max_amount": 50, "cooloff_hours": 0, "alert_guardian": False, "require_pin": False},
            {"min_amount": 50, "max_amount": float("inf"), "cooloff_hours": 2, "alert_guardian": True, "require_pin": False},
        ]
        result = request_financial_cooloff(
            "oma", 60, thresholds=custom, cooloff_path=cooloff_path
        )
        assert result.cooloff_hours == 2
        assert result.guardian_notified is True


class TestPendingCooloffs:
    def test_pending_returned(self, cooloff_path):
        request_financial_cooloff("oma", 200, cooloff_path=cooloff_path)
        pending = get_pending_cooloffs("oma", cooloff_path=cooloff_path)
        assert len(pending) == 1
        assert pending[0]["amount"] == 200

    def test_different_users_isolated(self, cooloff_path):
        request_financial_cooloff("oma", 200, cooloff_path=cooloff_path)
        request_financial_cooloff("opa", 300, cooloff_path=cooloff_path)
        oma_pending = get_pending_cooloffs("oma", cooloff_path=cooloff_path)
        assert len(oma_pending) == 1
        assert oma_pending[0]["amount"] == 200
