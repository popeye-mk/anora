"""Tests for anora_core.health.appointments — AppointmentManager.

Covers:
    • test add persists
    • test get_upcoming within window
    • test prep notes returned
    • test remove deletes
    • test past appointments excluded
"""

import json
import os
from datetime import datetime, timedelta

import pytest

from anora_core.health.appointments import AppointmentManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def apt_file(tmp_path):
    """Return a temporary JSON filepath for appointments state."""
    return str(tmp_path / "appointments.json")


@pytest.fixture()
def mgr(apt_file):
    """Return a fresh AppointmentManager backed by a temp file."""
    return AppointmentManager(filepath=apt_file)


# ---------------------------------------------------------------------------
# Tests — add persists
# ---------------------------------------------------------------------------

class TestAddPersists:
    """Adding an appointment persists it to disk."""

    def test_add_returns_id(self, mgr):
        apt_id = mgr.add("oma", "Doctor visit", datetime(2026, 4, 15, 10, 0))
        assert isinstance(apt_id, str)
        assert len(apt_id) == 12

    def test_add_persists_to_file(self, mgr, apt_file):
        mgr.add(
            "oma", "Doctor visit",
            datetime(2026, 4, 15, 10, 0),
            prep_notes="Bring blood test results",
        )
        with open(apt_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["appointments"]) == 1
        entry = data["appointments"][0]
        assert entry["user"] == "oma"
        assert entry["description"] == "Doctor visit"
        assert entry["date"] == "2026-04-15T10:00:00"
        assert entry["prep_notes"] == "Bring blood test results"

    def test_add_multiple_appointments(self, mgr, apt_file):
        mgr.add("oma", "Doctor visit", datetime(2026, 4, 15, 10, 0))
        mgr.add("oma", "Dentist", datetime(2026, 4, 20, 14, 0))
        mgr.add("papa", "Eye exam", datetime(2026, 4, 18, 9, 0))
        with open(apt_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["appointments"]) == 3

    def test_add_empty_user_raises(self, mgr):
        with pytest.raises(ValueError, match="user must not be empty"):
            mgr.add("", "Doctor visit", datetime(2026, 4, 15, 10, 0))

    def test_add_empty_description_raises(self, mgr):
        with pytest.raises(ValueError, match="description must not be empty"):
            mgr.add("oma", "", datetime(2026, 4, 15, 10, 0))

    def test_add_default_prep_notes_empty(self, mgr):
        apt_id = mgr.add("oma", "Checkup", datetime(2026, 4, 15, 10, 0))
        prep = mgr.get_prep(apt_id)
        assert prep == ""


# ---------------------------------------------------------------------------
# Tests — get_upcoming within window
# ---------------------------------------------------------------------------

class TestGetUpcoming:
    """get_upcoming returns appointments within the requested window."""

    def test_returns_within_window(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Soon", datetime(2026, 4, 12, 10, 0))
        mgr.add("oma", "Later", datetime(2026, 4, 22, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=7, now=now)
        assert len(upcoming) == 1
        assert upcoming[0]["description"] == "Soon"

    def test_returns_sorted_by_date(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Second", datetime(2026, 4, 15, 10, 0))
        mgr.add("oma", "First", datetime(2026, 4, 12, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert len(upcoming) == 2
        assert upcoming[0]["description"] == "First"
        assert upcoming[1]["description"] == "Second"

    def test_filters_by_user(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Oma doc", datetime(2026, 4, 12, 10, 0))
        mgr.add("papa", "Papa doc", datetime(2026, 4, 12, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert len(upcoming) == 1
        assert upcoming[0]["description"] == "Oma doc"

    def test_empty_when_nothing_scheduled(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert upcoming == []

    def test_boundary_exactly_at_horizon(self, mgr):
        now = datetime(2026, 4, 10, 0, 0, 0)
        mgr.add("oma", "Edge", datetime(2026, 4, 24, 0, 0, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert len(upcoming) == 1

    def test_beyond_horizon_excluded(self, mgr):
        now = datetime(2026, 4, 10, 0, 0, 0)
        mgr.add("oma", "TooFar", datetime(2026, 5, 1, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert upcoming == []


# ---------------------------------------------------------------------------
# Tests — prep notes returned
# ---------------------------------------------------------------------------

class TestGetPrep:
    """get_prep returns preparation notes for a specific appointment."""

    def test_prep_notes_returned(self, mgr):
        apt_id = mgr.add(
            "oma", "Doctor visit",
            datetime(2026, 4, 15, 10, 0),
            prep_notes="Bring blood test results",
        )
        prep = mgr.get_prep(apt_id)
        assert prep == "Bring blood test results"

    def test_prep_notes_empty_when_not_set(self, mgr):
        apt_id = mgr.add("oma", "Checkup", datetime(2026, 4, 15, 10, 0))
        prep = mgr.get_prep(apt_id)
        assert prep == ""

    def test_prep_returns_none_for_unknown_id(self, mgr):
        prep = mgr.get_prep("nonexistent_id")
        assert prep is None

    def test_prep_per_appointment_independent(self, mgr):
        id1 = mgr.add(
            "oma", "Doctor", datetime(2026, 4, 15, 10, 0),
            prep_notes="Fast overnight",
        )
        id2 = mgr.add(
            "oma", "Dentist", datetime(2026, 4, 20, 14, 0),
            prep_notes="Bring X-ray",
        )
        assert mgr.get_prep(id1) == "Fast overnight"
        assert mgr.get_prep(id2) == "Bring X-ray"


# ---------------------------------------------------------------------------
# Tests — remove deletes
# ---------------------------------------------------------------------------

class TestRemove:
    """remove() deletes an appointment and persists."""

    def test_remove_returns_true(self, mgr):
        apt_id = mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        assert mgr.remove(apt_id) is True

    def test_remove_deletes_from_disk(self, mgr, apt_file):
        apt_id = mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        mgr.remove(apt_id)
        with open(apt_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["appointments"]) == 0

    def test_remove_unknown_returns_false(self, mgr):
        assert mgr.remove("nonexistent_id") is False

    def test_remove_only_target(self, mgr, apt_file):
        id1 = mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        id2 = mgr.add("oma", "Dentist", datetime(2026, 4, 20, 14, 0))
        mgr.remove(id1)
        with open(apt_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["appointments"]) == 1
        assert data["appointments"][0]["id"] == id2

    def test_remove_then_get_prep_returns_none(self, mgr):
        apt_id = mgr.add(
            "oma", "Doctor", datetime(2026, 4, 15, 10, 0),
            prep_notes="Notes",
        )
        mgr.remove(apt_id)
        assert mgr.get_prep(apt_id) is None


# ---------------------------------------------------------------------------
# Tests — past appointments excluded
# ---------------------------------------------------------------------------

class TestPastExcluded:
    """get_upcoming excludes appointments that are already past."""

    def test_past_appointments_excluded(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Past", datetime(2026, 4, 8, 10, 0))
        mgr.add("oma", "Future", datetime(2026, 4, 12, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert len(upcoming) == 1
        assert upcoming[0]["description"] == "Future"

    def test_all_past_returns_empty(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Past1", datetime(2026, 4, 5, 10, 0))
        mgr.add("oma", "Past2", datetime(2026, 4, 1, 10, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert upcoming == []

    def test_exactly_now_included(self, mgr):
        now = datetime(2026, 4, 10, 12, 0)
        mgr.add("oma", "Now", datetime(2026, 4, 10, 12, 0))
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        assert len(upcoming) == 1


# ---------------------------------------------------------------------------
# Tests — proactive reminders
# ---------------------------------------------------------------------------

class TestReminders:
    """get_reminders returns appointments needing proactive notification."""

    def test_day_before_reminder(self, mgr):
        # Appointment on the 15th, check at 18:30 on the 14th
        mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        now = datetime(2026, 4, 14, 18, 30)
        reminders = mgr.get_reminders(now=now)
        assert len(reminders) == 1
        assert reminders[0]["reminder_type"] == "day_before"

    def test_morning_of_reminder(self, mgr):
        # Appointment on the 15th, check at 07:15 on the 15th
        mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        now = datetime(2026, 4, 15, 7, 15)
        reminders = mgr.get_reminders(now=now)
        assert len(reminders) == 1
        assert reminders[0]["reminder_type"] == "morning_of"

    def test_no_reminder_outside_windows(self, mgr):
        mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        now = datetime(2026, 4, 13, 12, 0)
        reminders = mgr.get_reminders(now=now)
        assert reminders == []

    def test_past_appointment_no_reminder(self, mgr):
        mgr.add("oma", "Doctor", datetime(2026, 4, 8, 10, 0))
        now = datetime(2026, 4, 10, 7, 30)
        reminders = mgr.get_reminders(now=now)
        assert reminders == []

    def test_multiple_reminders(self, mgr):
        mgr.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))
        mgr.add("papa", "Dentist", datetime(2026, 4, 15, 14, 0))
        now = datetime(2026, 4, 14, 18, 0)
        reminders = mgr.get_reminders(now=now)
        assert len(reminders) == 2

    def test_reminder_includes_appointment_fields(self, mgr):
        mgr.add(
            "oma", "Doctor", datetime(2026, 4, 15, 10, 0),
            prep_notes="Bring blood test results",
        )
        now = datetime(2026, 4, 14, 18, 30)
        reminders = mgr.get_reminders(now=now)
        assert reminders[0]["description"] == "Doctor"
        assert reminders[0]["prep_notes"] == "Bring blood test results"
        assert reminders[0]["user"] == "oma"


# ---------------------------------------------------------------------------
# Tests — reload from disk (new instance)
# ---------------------------------------------------------------------------

class TestReloadFromDisk:
    """A new AppointmentManager instance reads persisted state."""

    def test_new_instance_reads_existing(self, apt_file):
        mgr1 = AppointmentManager(filepath=apt_file)
        apt_id = mgr1.add("oma", "Doctor", datetime(2026, 4, 15, 10, 0))

        mgr2 = AppointmentManager(filepath=apt_file)
        prep = mgr2.get_prep(apt_id)
        assert prep is not None
