"""Tests for anora_core.care.checkin — CheckInManager.

C1.1  — core schedule management for elderly-care check-ins.
C1.1b — missed check-in escalation + greeting logic.
"""

import json
import os
from datetime import datetime

import pytest

from anora_core.care.checkin import CheckInManager, MissedCheckIn


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_manager(tmp_path):
    """Create a CheckInManager backed by a temp directory."""
    state_file = str(tmp_path / "checkin_state.json")
    contacts_file = str(tmp_path / "emergency_contacts.json")
    return CheckInManager(state_path=state_file, contacts_path=contacts_file)


# ---------------------------------------------------------------------------
# 1. test add_schedule persists
# ---------------------------------------------------------------------------

def test_add_schedule_persists(tmp_path):
    """Adding a schedule writes to disk; a fresh manager reads it back."""
    state_file = str(tmp_path / "checkin_state.json")
    mgr = CheckInManager(state_path=state_file)

    result = mgr.add_schedule(
        user="oma",
        time_str="09:00",
        greeting="Good morning Oma, how are you?",
        language="en",
        escalation_contacts=["jan@example.com"],
    )
    assert result is True

    # Verify persistence: create a NEW manager instance reading the same file
    mgr2 = CheckInManager(state_path=state_file)
    schedules = mgr2.list_schedules()
    assert len(schedules) == 1

    sched = schedules[0]
    assert sched["user"] == "oma"
    assert sched["time"] == "09:00"
    assert sched["greeting"] == "Good morning Oma, how are you?"
    assert sched["language"] == "en"
    assert sched["escalation_contacts"] == ["jan@example.com"]
    assert "created_at" in sched

    # Also verify the raw JSON on disk
    with open(state_file, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert "oma" in raw["schedules"]


def test_add_schedule_validates_time(tmp_path):
    """Invalid time formats are rejected with ValueError."""
    mgr = _make_manager(tmp_path)

    with pytest.raises(ValueError, match="Invalid time format"):
        mgr.add_schedule("oma", "25:00", "Hello", "en")

    with pytest.raises(ValueError, match="Invalid time format"):
        mgr.add_schedule("oma", "9:00", "Hello", "en")  # must be 09:00

    with pytest.raises(ValueError, match="Invalid time format"):
        mgr.add_schedule("oma", "not-a-time", "Hello", "en")


def test_add_schedule_normalises_user(tmp_path):
    """User names are normalised to lowercase."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("OMA", "09:00", "Hello", "en")

    schedules = mgr.list_schedules()
    assert schedules[0]["user"] == "oma"


def test_add_schedule_overwrites_existing(tmp_path):
    """Adding a schedule for the same user overwrites the previous one."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Morning v1", "en")
    mgr.add_schedule("oma", "10:00", "Morning v2", "nl")

    schedules = mgr.list_schedules()
    assert len(schedules) == 1
    assert schedules[0]["time"] == "10:00"
    assert schedules[0]["greeting"] == "Morning v2"
    assert schedules[0]["language"] == "nl"


# ---------------------------------------------------------------------------
# 2. test remove_schedule deletes
# ---------------------------------------------------------------------------

def test_remove_schedule_deletes(tmp_path):
    """Removing a schedule deletes it from state; returns True/False correctly."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Hello", "en")

    # Remove existing
    assert mgr.remove_schedule("oma") is True
    assert mgr.list_schedules() == []

    # Remove non-existent
    assert mgr.remove_schedule("oma") is False
    assert mgr.remove_schedule("nonexistent") is False


def test_remove_schedule_cleans_responses(tmp_path):
    """Removing a schedule also removes the user's response history."""
    state_file = str(tmp_path / "checkin_state.json")
    mgr = CheckInManager(state_path=state_file)

    mgr.add_schedule("oma", "09:00", "Hello", "en")
    mgr.record_response("oma", "2026-04-08T09:12:34")
    mgr.remove_schedule("oma")

    # Verify responses are cleaned up on disk
    with open(state_file, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert "oma" not in raw.get("responses", {})


# ---------------------------------------------------------------------------
# 3. test list_schedules returns all
# ---------------------------------------------------------------------------

def test_list_schedules_returns_all(tmp_path):
    """list_schedules() returns every configured schedule."""
    mgr = _make_manager(tmp_path)

    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])
    mgr.add_schedule("opa", "10:00", "Good morning Opa", "nl", ["piet@example.com"])
    mgr.add_schedule("tante", "11:00", "Bonjour Tante", "fr")

    schedules = mgr.list_schedules()
    assert len(schedules) == 3

    users = {s["user"] for s in schedules}
    assert users == {"oma", "opa", "tante"}


def test_list_schedules_empty(tmp_path):
    """list_schedules() returns empty list when no schedules exist."""
    mgr = _make_manager(tmp_path)
    assert mgr.list_schedules() == []


# ---------------------------------------------------------------------------
# 4. test record_response marks today done
# ---------------------------------------------------------------------------

def test_record_response_marks_today_done(tmp_path):
    """record_response() stores the timestamp keyed by date."""
    state_file = str(tmp_path / "checkin_state.json")
    mgr = CheckInManager(state_path=state_file)

    mgr.add_schedule("oma", "09:00", "Hello", "en")
    result = mgr.record_response("oma", "2026-04-08T09:12:34")
    assert result is True  # user has a schedule

    # Verify via get_response
    assert mgr.get_response("oma", "2026-04-08") == "2026-04-08T09:12:34"

    # Verify on disk
    with open(state_file, "r", encoding="utf-8") as fh:
        raw = json.load(fh)
    assert raw["responses"]["oma"]["2026-04-08"] == "2026-04-08T09:12:34"


def test_record_response_no_schedule(tmp_path):
    """record_response() returns False when user has no schedule, but still records."""
    mgr = _make_manager(tmp_path)

    result = mgr.record_response("unknown_user", "2026-04-08T09:00:00")
    assert result is False

    # Response is still recorded for safety
    assert mgr.get_response("unknown_user", "2026-04-08") == "2026-04-08T09:00:00"


def test_record_response_multiple_days(tmp_path):
    """Responses on different days are tracked independently."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Hello", "en")

    mgr.record_response("oma", "2026-04-07T09:05:00")
    mgr.record_response("oma", "2026-04-08T09:12:34")

    assert mgr.get_response("oma", "2026-04-07") == "2026-04-07T09:05:00"
    assert mgr.get_response("oma", "2026-04-08") == "2026-04-08T09:12:34"


# ---------------------------------------------------------------------------
# 5. test multiple users independent tracking
# ---------------------------------------------------------------------------

def test_multiple_users_independent_tracking(tmp_path):
    """Two users have fully independent schedules and response histories."""
    mgr = _make_manager(tmp_path)

    # Set up two users
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])
    mgr.add_schedule("opa", "10:00", "Good morning Opa", "nl", ["piet@example.com"])

    # Record response for oma only
    mgr.record_response("oma", "2026-04-08T09:12:34")

    # Oma responded, opa did not
    assert mgr.get_response("oma", "2026-04-08") == "2026-04-08T09:12:34"
    assert mgr.get_response("opa", "2026-04-08") is None

    # Remove oma — opa should be unaffected
    mgr.remove_schedule("oma")
    schedules = mgr.list_schedules()
    assert len(schedules) == 1
    assert schedules[0]["user"] == "opa"

    # Record response for opa
    mgr.record_response("opa", "2026-04-08T10:05:00")
    assert mgr.get_response("opa", "2026-04-08") == "2026-04-08T10:05:00"

    # Oma's response history was cleaned up by remove_schedule
    assert mgr.get_response("oma", "2026-04-08") is None


# ===========================================================================
# C1.1b — Missed check-in escalation + greeting logic
# ===========================================================================


# ---------------------------------------------------------------------------
# 6. test check_missed returns correct level at each threshold
# ---------------------------------------------------------------------------

def test_check_missed_returns_correct_level_at_each_threshold(tmp_path):
    """check_missed() returns the right escalation level for each time band.

    Level 1: 0–30 min  (repeat greeting)
    Level 2: 30–60 min (louder + "Please respond")
    Level 3: 60–90 min ("I'm going to alert your family")
    Level 4: 90+ min   (email escalation contact)
    """
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])

    # Level 1 — 15 minutes overdue
    now_l1 = datetime(2026, 4, 8, 9, 15, 0)
    missed = mgr.check_missed(now_l1)
    assert len(missed) == 1
    assert missed[0].escalation_level == 1
    assert missed[0].minutes_overdue == 15
    assert missed[0].user == "oma"
    assert missed[0].scheduled_time == "09:00"

    # Level 2 — 45 minutes overdue
    now_l2 = datetime(2026, 4, 8, 9, 45, 0)
    missed = mgr.check_missed(now_l2)
    assert len(missed) == 1
    assert missed[0].escalation_level == 2
    assert missed[0].minutes_overdue == 45

    # Level 3 — 75 minutes overdue
    now_l3 = datetime(2026, 4, 8, 10, 15, 0)
    missed = mgr.check_missed(now_l3)
    assert len(missed) == 1
    assert missed[0].escalation_level == 3
    assert missed[0].minutes_overdue == 75

    # Level 4 — 120 minutes overdue
    now_l4 = datetime(2026, 4, 8, 11, 0, 0)
    missed = mgr.check_missed(now_l4)
    assert len(missed) == 1
    assert missed[0].escalation_level == 4
    assert missed[0].minutes_overdue == 120


# ---------------------------------------------------------------------------
# 7. test no false alarm before scheduled time
# ---------------------------------------------------------------------------

def test_check_missed_no_false_alarm_before_scheduled_time(tmp_path):
    """check_missed() returns nothing when called before the scheduled time."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])

    # 5 minutes BEFORE scheduled time
    now_before = datetime(2026, 4, 8, 8, 55, 0)
    missed = mgr.check_missed(now_before)
    assert missed == []

    # Exactly at scheduled time — 0 minutes overdue → level 1 (not a false alarm)
    now_exact = datetime(2026, 4, 8, 9, 0, 0)
    missed = mgr.check_missed(now_exact)
    assert len(missed) == 1
    assert missed[0].escalation_level == 1
    assert missed[0].minutes_overdue == 0


# ---------------------------------------------------------------------------
# 8. test level 4 includes contact email
# ---------------------------------------------------------------------------

def test_check_missed_level4_includes_contact_email(tmp_path):
    """At level 4, the MissedCheckIn carries the escalation contact emails."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule(
        "oma", "09:00", "Good morning Oma", "en",
        ["jan@example.com", "piet@example.com"],
    )

    # 100 minutes overdue → level 4
    now = datetime(2026, 4, 8, 10, 40, 0)
    missed = mgr.check_missed(now)
    assert len(missed) == 1
    assert missed[0].escalation_level == 4
    assert missed[0].escalation_contacts == ["jan@example.com", "piet@example.com"]


# ---------------------------------------------------------------------------
# 9. test get_greeting returns at correct time
# ---------------------------------------------------------------------------

def test_get_greeting_returns_at_correct_time(tmp_path):
    """get_greeting() returns the greeting text within the ±5 min window."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma, how are you?", "en")

    # Exactly at scheduled time
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 9, 0, 0)) == \
        "Good morning Oma, how are you?"

    # 3 minutes before — within window
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 8, 57, 0)) == \
        "Good morning Oma, how are you?"

    # 5 minutes after — at the boundary (inclusive)
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 9, 5, 0)) == \
        "Good morning Oma, how are you?"

    # 4 minutes after — within window
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 9, 4, 0)) == \
        "Good morning Oma, how are you?"


# ---------------------------------------------------------------------------
# 10. test get_greeting returns None outside window
# ---------------------------------------------------------------------------

def test_get_greeting_returns_none_outside_window(tmp_path):
    """get_greeting() returns None when outside the ±5 min window."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en")

    # 10 minutes before
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 8, 50, 0)) is None

    # 6 minutes after — just outside window
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 9, 6, 0)) is None

    # Completely different time
    assert mgr.get_greeting("oma", datetime(2026, 4, 8, 14, 0, 0)) is None

    # Non-existent user
    assert mgr.get_greeting("nonexistent", datetime(2026, 4, 8, 9, 0, 0)) is None


# ---------------------------------------------------------------------------
# 11. test check_missed excludes users who responded
# ---------------------------------------------------------------------------

def test_check_missed_excludes_responded_users(tmp_path):
    """Users who already responded today are not flagged as missed."""
    mgr = _make_manager(tmp_path)
    mgr.add_schedule("oma", "09:00", "Good morning Oma", "en", ["jan@example.com"])
    mgr.add_schedule("opa", "09:00", "Good morning Opa", "nl", ["piet@example.com"])

    # Oma responds, Opa does not
    mgr.record_response("oma", "2026-04-08T09:05:00")

    now = datetime(2026, 4, 8, 9, 45, 0)
    missed = mgr.check_missed(now)
    assert len(missed) == 1
    assert missed[0].user == "opa"
