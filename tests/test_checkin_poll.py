"""Tests for check-in poll loop wiring (C1.2).

Verifies that:
• check_in_poll() calls speak_cb for escalation levels 1–3
• check_in_poll() calls send_alert_cb for escalation level 4
• try_checkin_response() marks a check-in done on trigger phrase
• check_in_poll() does nothing when all users have responded
"""

from datetime import datetime
from typing import Any, Dict, List

import pytest

from anora_core.care.checkin import (
    CheckInManager,
    MissedCheckIn,
    RESPONSE_TRIGGER_PHRASES,
    check_in_poll,
    try_checkin_response,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_manager(tmp_path) -> CheckInManager:
    """Create a CheckInManager backed by a temp directory."""
    state_file = str(tmp_path / "checkin_state.json")
    contacts_file = str(tmp_path / "emergency_contacts.json")
    return CheckInManager(state_path=state_file, contacts_path=contacts_file)


class _Recorder:
    """Simple callback recorder for speak_cb / send_alert_cb / audit_cb."""

    def __init__(self) -> None:
        self.calls: List[Any] = []

    def __call__(self, arg: Any) -> None:
        self.calls.append(arg)


# ---------------------------------------------------------------------------
# 1. test poll calls speak for level 1-3
# ---------------------------------------------------------------------------

def test_poll_calls_speak_for_level_1_to_3(tmp_path):
    """check_in_poll() invokes speak_cb for missed check-ins at levels 1–3."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule(
        "oma", "09:00",
        "Good morning Oma, how are you?",
        "en",
        ["jan@example.com"],
    )

    speak = _Recorder()
    alert = _Recorder()
    audit = _Recorder()

    # Level 1 — 15 minutes overdue
    now_l1 = datetime(2026, 4, 8, 9, 15, 0)
    missed = check_in_poll(mgr, speak_cb=speak, send_alert_cb=alert, audit_cb=audit, now=now_l1)

    assert len(missed) == 1
    assert missed[0].escalation_level == 1
    assert len(speak.calls) == 1
    # Level 1 message is the greeting itself
    assert "Good morning Oma" in speak.calls[0]
    # No email alert at level 1
    assert len(alert.calls) == 0
    # Audit was called
    assert any(e.get("type") == "checkin_escalation" for e in audit.calls)

    # Reset recorders
    speak.calls.clear()
    alert.calls.clear()
    audit.calls.clear()

    # Level 2 — 45 minutes overdue
    now_l2 = datetime(2026, 4, 8, 9, 45, 0)
    missed = check_in_poll(mgr, speak_cb=speak, send_alert_cb=alert, audit_cb=audit, now=now_l2)

    assert len(missed) == 1
    assert missed[0].escalation_level == 2
    assert len(speak.calls) == 1
    assert "please respond" in speak.calls[0].lower()
    assert len(alert.calls) == 0

    # Reset recorders
    speak.calls.clear()
    alert.calls.clear()

    # Level 3 — 75 minutes overdue
    now_l3 = datetime(2026, 4, 8, 10, 15, 0)
    missed = check_in_poll(mgr, speak_cb=speak, send_alert_cb=alert, audit_cb=audit, now=now_l3)

    assert len(missed) == 1
    assert missed[0].escalation_level == 3
    assert len(speak.calls) == 1
    assert "alert your family" in speak.calls[0].lower()
    assert len(alert.calls) == 0


# ---------------------------------------------------------------------------
# 2. test poll sends email for level 4
# ---------------------------------------------------------------------------

def test_poll_sends_email_for_level_4(tmp_path):
    """check_in_poll() invokes send_alert_cb (not speak_cb) at level 4."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule(
        "oma", "09:00",
        "Good morning Oma, how are you?",
        "en",
        ["jan@example.com", "piet@example.com"],
    )

    speak = _Recorder()
    alert = _Recorder()
    audit = _Recorder()

    # Level 4 — 120 minutes overdue
    now_l4 = datetime(2026, 4, 8, 11, 0, 0)
    missed = check_in_poll(mgr, speak_cb=speak, send_alert_cb=alert, audit_cb=audit, now=now_l4)

    assert len(missed) == 1
    assert missed[0].escalation_level == 4

    # speak_cb should NOT be called for level 4
    assert len(speak.calls) == 0

    # send_alert_cb should be called with the event
    assert len(alert.calls) == 1
    event = alert.calls[0]
    assert event["type"] == "checkin_missed_level4"
    assert event["user"] == "oma"
    assert event["escalation_contacts"] == ["jan@example.com", "piet@example.com"]
    assert event["minutes_overdue"] == 120

    # Audit was called for level 4
    assert any(
        e.get("type") == "checkin_escalation" and e.get("level") == 4
        for e in audit.calls
    )


# ---------------------------------------------------------------------------
# 3. test response phrase marks check-in done
# ---------------------------------------------------------------------------

def test_response_phrase_marks_checkin_done(tmp_path):
    """try_checkin_response() records a response when a trigger phrase is detected."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])

    audit = _Recorder()
    now = datetime(2026, 4, 8, 9, 20, 0)

    # Each trigger phrase should work
    for phrase in RESPONSE_TRIGGER_PHRASES:
        # Reset: remove any existing response for today
        state = mgr._load_state()
        state["responses"].pop("oma", None)
        mgr._save_state(state)

        result = try_checkin_response(mgr, "oma", phrase, audit_cb=audit, now=now)
        assert result is True, f"Trigger phrase {phrase!r} should have been matched"

        # Verify response was recorded
        resp = mgr.get_response("oma", "2026-04-08")
        assert resp is not None, f"Response should be recorded for phrase {phrase!r}"

    # Verify audit was called
    assert any(e.get("type") == "checkin_response_recorded" for e in audit.calls)

    # Phrase embedded in a sentence should also match
    state = mgr._load_state()
    state["responses"].pop("oma", None)
    mgr._save_state(state)

    result = try_checkin_response(mgr, "oma", "Yes, I'm fine thank you", audit_cb=audit, now=now)
    assert result is True

    # Non-trigger phrase should NOT match
    state = mgr._load_state()
    state["responses"].pop("oma", None)
    mgr._save_state(state)

    result = try_checkin_response(mgr, "oma", "What is the weather?", audit_cb=audit, now=now)
    assert result is False

    # Already responded — should return False even with trigger phrase
    mgr.record_response("oma", "2026-04-08T09:10:00")
    result = try_checkin_response(mgr, "oma", "I'm fine", audit_cb=audit, now=now)
    assert result is False


# ---------------------------------------------------------------------------
# 4. test poll does nothing when all responded
# ---------------------------------------------------------------------------

def test_poll_does_nothing_when_all_responded(tmp_path):
    """check_in_poll() returns empty list and calls no callbacks when everyone responded."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])
    mgr.add_schedule("opa", "09:00", "Good morning Opa", "nl", ["piet@example.com"])

    # Both users respond
    mgr.record_response("oma", "2026-04-08T09:05:00")
    mgr.record_response("opa", "2026-04-08T09:07:00")

    speak = _Recorder()
    alert = _Recorder()
    audit = _Recorder()

    # Poll at 10:00 — both have responded, so nothing should happen
    now = datetime(2026, 4, 8, 10, 0, 0)
    missed = check_in_poll(mgr, speak_cb=speak, send_alert_cb=alert, audit_cb=audit, now=now)

    assert missed == []
    assert len(speak.calls) == 0
    assert len(alert.calls) == 0
    assert len(audit.calls) == 0
