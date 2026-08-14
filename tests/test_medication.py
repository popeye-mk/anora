"""Tests for anora_core.care.medication — MedicationManager.

Covers:
    • test_add_schedule_persists
    • test_remove_schedule_deletes
    • test_list_schedules_returns_for_user
    • test_get_due_now_returns_within_window
    • test_get_due_now_empty_outside_window
    • test_acknowledge_marks_taken
    • test_critical_flag_stored
    • test_multiple_users_independent
    • test_get_missed_returns_unacked_past_due
    • test_get_missed_empty_when_all_acked
    • test_get_compliance_calculates_percentage
    • test_compliance_over_multiple_days
    • test_compliance_per_medication_independent
"""

import json
import os
import tempfile
from datetime import datetime

import pytest

from anora_core.care.medication import MedicationManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def med_file(tmp_path):
    """Return a temporary JSON filepath for medication state."""
    return str(tmp_path / "medications.json")


@pytest.fixture()
def mgr(med_file):
    """Return a fresh MedicationManager backed by a temp file."""
    return MedicationManager(filepath=med_file)


ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestAddSchedule:
    """test_add_schedule_persists — schedule is written to disk."""

    def test_add_schedule_persists(self, mgr, med_file):
        mgr.add_schedule("oma", "metformin", times=["08:00", "20:00"], days=ALL_DAYS)

        # Verify the file was created and contains the schedule
        assert os.path.exists(med_file)
        with open(med_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        assert "oma" in data["schedules"]
        assert "metformin" in data["schedules"]["oma"]
        sched = data["schedules"]["oma"]["metformin"]
        assert sched["med_name"] == "metformin"
        assert sched["times"] == ["08:00", "20:00"]
        assert set(sched["days"]) == set(ALL_DAYS)


class TestRemoveSchedule:
    """test_remove_schedule_deletes — schedule is removed from disk."""

    def test_remove_schedule_deletes(self, mgr, med_file):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        assert mgr.remove_schedule("oma", "metformin") is True

        with open(med_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        # User entry should be cleaned up entirely when last med removed
        assert "oma" not in data["schedules"]

    def test_remove_nonexistent_returns_false(self, mgr):
        assert mgr.remove_schedule("oma", "aspirin") is False


class TestListSchedules:
    """test_list_schedules_returns_for_user — returns all meds for a user."""

    def test_list_schedules_returns_for_user(self, mgr):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("oma", "aspirin", times=["12:00"], days=["mon", "wed", "fri"])

        result = mgr.list_schedules("oma")
        names = {s["med_name"] for s in result}
        assert names == {"metformin", "aspirin"}
        assert len(result) == 2

    def test_list_schedules_empty_user(self, mgr):
        result = mgr.list_schedules("nobody")
        assert result == []


class TestGetDueNow:
    """test_get_due_now — within and outside the 15-min window."""

    def test_get_due_now_returns_within_window(self, mgr):
        # Schedule metformin at 08:00 every day
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Simulate "now" = Monday 08:10 (within 15-min window)
        now = datetime(2026, 4, 6, 8, 10, 0)  # Monday
        due = mgr.get_due_now("oma", now)

        assert len(due) == 1
        assert due[0]["med_name"] == "metformin"
        assert due[0]["scheduled_time"] == "08:00"

    def test_get_due_now_empty_outside_window(self, mgr):
        # Schedule metformin at 08:00 every day
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Simulate "now" = Monday 09:00 (outside 15-min window)
        now = datetime(2026, 4, 6, 9, 0, 0)  # Monday
        due = mgr.get_due_now("oma", now)

        assert len(due) == 0

    def test_get_due_now_respects_day_filter(self, mgr):
        # Schedule only on Monday
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=["mon"])

        # Tuesday 08:05 — should NOT be due
        now_tue = datetime(2026, 4, 7, 8, 5, 0)  # Tuesday
        assert mgr.get_due_now("oma", now_tue) == []

        # Monday 08:05 — should be due
        now_mon = datetime(2026, 4, 6, 8, 5, 0)  # Monday
        assert len(mgr.get_due_now("oma", now_mon)) == 1

    def test_get_due_now_excludes_acknowledged(self, mgr):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday
        assert len(mgr.get_due_now("oma", now)) == 1

        # Acknowledge it
        mgr.acknowledge("oma", "metformin", now)

        # Should no longer be due
        assert len(mgr.get_due_now("oma", now)) == 0


class TestAcknowledge:
    """test_acknowledge_marks_taken — dose is recorded in acks."""

    def test_acknowledge_marks_taken(self, mgr, med_file):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday, within window
        result = mgr.acknowledge("oma", "metformin", now)
        assert result is True

        # Verify persisted
        with open(med_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        assert len(data["acks"]) == 1
        ack = list(data["acks"].values())[0]
        assert ack["user"] == "oma"
        assert ack["med_name"] == "metformin"
        assert ack["scheduled_time"] == "08:00"

    def test_acknowledge_nonexistent_med_returns_false(self, mgr):
        result = mgr.acknowledge("oma", "aspirin", datetime(2026, 4, 6, 8, 0))
        assert result is False


class TestCriticalFlag:
    """test_critical_flag_stored — critical attribute persists."""

    def test_critical_flag_stored(self, mgr, med_file):
        mgr.add_schedule(
            "oma", "warfarin",
            times=["09:00"], days=ALL_DAYS, critical=True,
        )

        with open(med_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        sched = data["schedules"]["oma"]["warfarin"]
        assert sched["critical"] is True

    def test_critical_flag_default_false(self, mgr, med_file):
        mgr.add_schedule("oma", "vitamin_d", times=["09:00"], days=ALL_DAYS)

        with open(med_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)

        sched = data["schedules"]["oma"]["vitamin_d"]
        assert sched["critical"] is False

    def test_critical_flag_in_due_list(self, mgr):
        mgr.add_schedule(
            "oma", "warfarin",
            times=["09:00"], days=ALL_DAYS, critical=True,
        )
        now = datetime(2026, 4, 6, 9, 5, 0)  # Monday
        due = mgr.get_due_now("oma", now)
        assert len(due) == 1
        assert due[0]["critical"] is True


class TestMultipleUsersIndependent:
    """test_multiple_users_independent — users don't interfere."""

    def test_multiple_users_independent(self, mgr):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("opa", "aspirin", times=["12:00"], days=ALL_DAYS)

        oma_meds = mgr.list_schedules("oma")
        opa_meds = mgr.list_schedules("opa")

        assert len(oma_meds) == 1
        assert oma_meds[0]["med_name"] == "metformin"

        assert len(opa_meds) == 1
        assert opa_meds[0]["med_name"] == "aspirin"

    def test_remove_one_user_does_not_affect_other(self, mgr):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("opa", "aspirin", times=["12:00"], days=ALL_DAYS)

        mgr.remove_schedule("oma", "metformin")

        assert mgr.list_schedules("oma") == []
        assert len(mgr.list_schedules("opa")) == 1

    def test_acknowledge_one_user_does_not_affect_other(self, mgr):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("opa", "metformin", times=["08:00"], days=ALL_DAYS)

        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday
        mgr.acknowledge("oma", "metformin", now)

        # Oma's dose is acked, opa's is still due
        assert mgr.get_due_now("oma", now) == []
        assert len(mgr.get_due_now("opa", now)) == 1


# ---------------------------------------------------------------------------
# Missed-dose tracking tests (C2.1b)
# ---------------------------------------------------------------------------

class TestGetMissed:
    """Tests for get_missed — unacknowledged past-due doses."""

    def test_get_missed_returns_unacked_past_due(self, mgr):
        """Unacknowledged dose past the due window appears in missed list."""
        # Schedule metformin at 08:00 every day
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # "now" is Monday 10:00 — well past the 08:00 + 15-min window
        now = datetime(2026, 4, 6, 10, 0, 0)  # Monday
        missed = mgr.get_missed("oma", now)

        assert len(missed) == 1
        assert missed[0]["med_name"] == "metformin"
        assert missed[0]["scheduled_time"] == "08:00"
        assert missed[0]["date"] == "2026-04-06"

    def test_get_missed_empty_when_all_acked(self, mgr):
        """No missed doses when every past-due dose has been acknowledged."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Acknowledge the 08:00 dose at 08:05
        ack_time = datetime(2026, 4, 6, 8, 5, 0)  # Monday, within window
        mgr.acknowledge("oma", "metformin", ack_time)

        # Check at 10:00 — dose was acked, so missed list should be empty
        now = datetime(2026, 4, 6, 10, 0, 0)  # Monday
        missed = mgr.get_missed("oma", now)

        assert missed == []

    def test_get_missed_multiple_times_partial_ack(self, mgr):
        """Only the unacknowledged time slot shows as missed."""
        mgr.add_schedule(
            "oma", "metformin",
            times=["08:00", "12:00"],
            days=ALL_DAYS,
        )

        # Acknowledge only the 08:00 dose
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        # At 14:00 both slots are past due, but 08:00 was acked
        now = datetime(2026, 4, 6, 14, 0, 0)  # Monday
        missed = mgr.get_missed("oma", now)

        assert len(missed) == 1
        assert missed[0]["scheduled_time"] == "12:00"

    def test_get_missed_respects_day_filter(self, mgr):
        """Dose scheduled for a different day is not reported as missed."""
        # Only scheduled on Wednesdays
        mgr.add_schedule("oma", "aspirin", times=["08:00"], days=["wed"])

        # Monday 10:00 — aspirin is not scheduled today
        now = datetime(2026, 4, 6, 10, 0, 0)  # Monday
        missed = mgr.get_missed("oma", now)

        assert missed == []

    def test_get_missed_critical_flag_propagated(self, mgr):
        """Critical flag is included in missed-dose entries."""
        mgr.add_schedule(
            "oma", "warfarin",
            times=["09:00"], days=ALL_DAYS, critical=True,
        )

        now = datetime(2026, 4, 6, 11, 0, 0)  # Monday, past due
        missed = mgr.get_missed("oma", now)

        assert len(missed) == 1
        assert missed[0]["critical"] is True


# ---------------------------------------------------------------------------
# Compliance reporting tests (C2.1b)
# ---------------------------------------------------------------------------

class TestGetCompliance:
    """Tests for get_compliance — percentage-based compliance reporting."""

    def test_get_compliance_calculates_percentage(self, mgr):
        """Compliance percentage is correctly computed for a single med."""
        # Schedule metformin at 08:00 every day
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Anchor "now" to Monday 2026-04-06 20:00
        now = datetime(2026, 4, 6, 20, 0, 0)

        # Look back 1 day (just today).  Acknowledge the dose.
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        report = mgr.get_compliance("oma", days=1, now=now)

        assert "metformin" in report
        assert report["metformin"]["taken"] == 1
        assert report["metformin"]["missed"] == 0
        assert report["metformin"]["pct"] == 100.0

    def test_compliance_over_multiple_days(self, mgr):
        """Compliance spans multiple days and counts correctly."""
        # Schedule metformin at 08:00 every day
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Anchor: Wednesday 2026-04-08 20:00, look back 3 days
        # That covers Wed 04-08, Tue 04-07, Mon 04-06 → 3 scheduled doses
        now = datetime(2026, 4, 8, 20, 0, 0)

        # Acknowledge only Mon and Wed (2 of 3)
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 8, 8, 5, 0))

        report = mgr.get_compliance("oma", days=3, now=now)

        assert report["metformin"]["taken"] == 2
        assert report["metformin"]["missed"] == 1
        assert report["metformin"]["pct"] == round((2 / 3) * 100, 2)

    def test_compliance_per_medication_independent(self, mgr):
        """Each medication has its own independent compliance stats."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("oma", "aspirin", times=["12:00"], days=ALL_DAYS)

        now = datetime(2026, 4, 6, 20, 0, 0)  # Monday

        # Acknowledge only metformin (1 day window)
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        report = mgr.get_compliance("oma", days=1, now=now)

        # Metformin: 1 taken, 0 missed → 100%
        assert report["metformin"]["taken"] == 1
        assert report["metformin"]["missed"] == 0
        assert report["metformin"]["pct"] == 100.0

        # Aspirin: 0 taken, 1 missed → 0%
        assert report["aspirin"]["taken"] == 0
        assert report["aspirin"]["missed"] == 1
        assert report["aspirin"]["pct"] == 0.0

    def test_compliance_respects_day_schedule(self, mgr):
        """Days when the med is not scheduled are excluded from counts."""
        # Only Mon/Wed/Fri
        mgr.add_schedule(
            "oma", "aspirin",
            times=["12:00"],
            days=["mon", "wed", "fri"],
        )

        # Look back 7 days from Sunday 2026-04-12
        # Sun 04-12, Sat 04-11, Fri 04-10, Thu 04-09,
        # Wed 04-08, Tue 04-07, Mon 04-06
        # Scheduled days in range: Mon 04-06, Wed 04-08, Fri 04-10 → 3 doses
        now = datetime(2026, 4, 12, 20, 0, 0)

        # Acknowledge all three
        mgr.acknowledge("oma", "aspirin", datetime(2026, 4, 6, 12, 5, 0))
        mgr.acknowledge("oma", "aspirin", datetime(2026, 4, 8, 12, 5, 0))
        mgr.acknowledge("oma", "aspirin", datetime(2026, 4, 10, 12, 5, 0))

        report = mgr.get_compliance("oma", days=7, now=now)

        assert report["aspirin"]["taken"] == 3
        assert report["aspirin"]["missed"] == 0
        assert report["aspirin"]["pct"] == 100.0

    def test_compliance_no_schedules_returns_empty(self, mgr):
        """User with no schedules gets an empty compliance report."""
        now = datetime(2026, 4, 6, 20, 0, 0)
        report = mgr.get_compliance("nobody", days=7, now=now)
        assert report == {}
