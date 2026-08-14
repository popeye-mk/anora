"""Tests for anora_core/care/family_hub.py — chore management.

Covers C4.3:
    • test assign persists
    • test complete marks done for today
    • test get_pending returns due items
    • test schedule parsing: daily, weekly, specific day
    • test chore resets next period
    • test get_chore_status shows last completion
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta

import pytest

from anora_core.care.family_hub import FamilyHub, parse_schedule


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def hub(tmp_path):
    """Create a FamilyHub with temp file paths."""
    return FamilyHub(
        messages_path=str(tmp_path / "messages.json"),
        lists_path=str(tmp_path / "lists.json"),
        chores_path=str(tmp_path / "chores.json"),
    )


# ===========================================================================
# Schedule parsing
# ===========================================================================


class TestScheduleParsing:
    """C4.3: schedule_str parsing for daily, weekly, specific day."""

    def test_parse_daily(self):
        """'daily' parses to all 7 days."""
        result = parse_schedule("daily")
        assert result["type"] == "daily"
        assert result["days"] == list(range(7))

    def test_parse_every_day(self):
        """'every day' parses to all 7 days."""
        result = parse_schedule("every day")
        assert result["type"] == "daily"
        assert result["days"] == list(range(7))

    def test_parse_every_thursday(self):
        """'every thursday' parses to Thursday (weekday 3)."""
        result = parse_schedule("every thursday")
        assert result["type"] == "weekly"
        assert result["days"] == [3]

    def test_parse_every_monday(self):
        """'every monday' parses to Monday (weekday 0)."""
        result = parse_schedule("every monday")
        assert result["type"] == "weekly"
        assert result["days"] == [0]

    def test_parse_dutch_elke_dag(self):
        """Dutch 'elke dag' parses to daily."""
        result = parse_schedule("elke dag")
        assert result["type"] == "daily"
        assert result["days"] == list(range(7))

    def test_parse_dutch_donderdag(self):
        """Dutch 'donderdag' parses to Thursday."""
        result = parse_schedule("elke donderdag")
        assert result["type"] == "weekly"
        assert result["days"] == [3]

    def test_parse_french_tous_les_jours(self):
        """French 'tous les jours' parses to daily."""
        result = parse_schedule("tous les jours")
        assert result["type"] == "daily"
        assert result["days"] == list(range(7))

    def test_parse_french_jeudi(self):
        """French 'jeudi' parses to Thursday."""
        result = parse_schedule("chaque jeudi")
        assert result["type"] == "weekly"
        assert result["days"] == [3]

    def test_parse_multiple_days(self):
        """Multiple day names parse to multiple days."""
        result = parse_schedule("every monday and friday")
        assert result["type"] == "weekly"
        assert 0 in result["days"]  # Monday
        assert 4 in result["days"]  # Friday

    def test_parse_fallback_to_daily(self):
        """Unknown schedule string falls back to daily."""
        result = parse_schedule("whenever")
        assert result["type"] == "daily"
        assert result["days"] == list(range(7))


# ===========================================================================
# Chore assignment
# ===========================================================================


class TestAssignChore:
    """C4.3: assign_chore persists."""

    def test_assign_persists(self, hub, tmp_path):
        """assign_chore writes to the chores JSON file."""
        assignment = hub.assign_chore(
            "take out trash", "lucas", "every thursday", "papa"
        )

        assert assignment["chore_name"] == "take out trash"
        assert assignment["person"] == "lucas"
        assert assignment["assigned_by"] == "papa"
        assert assignment["schedule"]["type"] == "weekly"
        assert 3 in assignment["schedule"]["days"]
        assert "id" in assignment

        # Verify file was written
        path = str(tmp_path / "chores.json")
        assert os.path.exists(path)
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert len(data["assignments"]) == 1

    def test_assign_multiple_chores(self, hub):
        """Multiple chores can be assigned."""
        hub.assign_chore("trash", "lucas", "every thursday", "papa")
        hub.assign_chore("dishes", "emma", "daily", "mama")

        lucas_chores = hub.get_chores("lucas")
        emma_chores = hub.get_chores("emma")

        assert len(lucas_chores) == 1
        assert len(emma_chores) == 1
        assert lucas_chores[0]["chore_name"] == "trash"
        assert emma_chores[0]["chore_name"] == "dishes"

    def test_assign_normalizes_names(self, hub):
        """Person and chore names are lowercased and stripped."""
        assignment = hub.assign_chore("  TRASH  ", "  Lucas  ", "daily", "Papa")
        assert assignment["chore_name"] == "trash"
        assert assignment["person"] == "lucas"
        assert assignment["assigned_by"] == "papa"


# ===========================================================================
# Chore completion
# ===========================================================================


class TestCompleteChore:
    """C4.3: complete_chore marks done for today."""

    def test_complete_marks_done_for_today(self, hub):
        """complete_chore records a completion for today."""
        now = datetime(2026, 4, 8, 18, 0, 0)  # Wednesday
        hub.assign_chore("dishes", "lucas", "daily", "mama")

        completion = hub.complete_chore("dishes", "lucas", now)
        assert completion["chore_name"] == "dishes"
        assert completion["person"] == "lucas"
        assert "timestamp" in completion

        # Should no longer be pending
        pending = hub.get_pending_chores("lucas", now)
        assert len(pending) == 0

    def test_complete_default_timestamp(self, hub):
        """complete_chore uses current time when no timestamp given."""
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        completion = hub.complete_chore("dishes", "lucas")
        assert "timestamp" in completion
        datetime.fromisoformat(completion["timestamp"])

    def test_complete_persists(self, hub, tmp_path):
        """complete_chore persists to disk."""
        now = datetime(2026, 4, 8, 18, 0, 0)
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.complete_chore("dishes", "lucas", now)

        path = str(tmp_path / "chores.json")
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert len(data["completions"]) == 1


# ===========================================================================
# Pending chores
# ===========================================================================


class TestGetPendingChores:
    """C4.3: get_pending_chores returns due items."""

    def test_get_pending_returns_due_items(self, hub):
        """get_pending_chores returns chores due today that aren't done."""
        # Wednesday = weekday 2
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("dishes", "lucas", "daily", "mama")

        pending = hub.get_pending_chores("lucas", wednesday)
        assert len(pending) == 1
        assert pending[0]["chore_name"] == "dishes"

    def test_get_pending_excludes_completed(self, hub):
        """get_pending_chores excludes chores completed today."""
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.complete_chore("dishes", "lucas", wednesday)

        pending = hub.get_pending_chores("lucas", wednesday)
        assert len(pending) == 0

    def test_get_pending_only_scheduled_day(self, hub):
        """get_pending_chores only returns chores scheduled for today."""
        # Thursday = weekday 3
        thursday = datetime(2026, 4, 9, 10, 0, 0)
        # Assign trash for Thursday only
        hub.assign_chore("trash", "lucas", "every thursday", "papa")
        # Assign dishes for Monday only
        hub.assign_chore("dishes", "lucas", "every monday", "mama")

        pending = hub.get_pending_chores("lucas", thursday)
        assert len(pending) == 1
        assert pending[0]["chore_name"] == "trash"

    def test_get_pending_empty_when_not_scheduled(self, hub):
        """get_pending_chores returns empty when no chores scheduled today."""
        # Wednesday = weekday 2
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("trash", "lucas", "every thursday", "papa")

        pending = hub.get_pending_chores("lucas", wednesday)
        assert len(pending) == 0

    def test_get_pending_for_different_users(self, hub):
        """get_pending_chores is isolated per user."""
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.assign_chore("vacuum", "emma", "daily", "mama")

        lucas_pending = hub.get_pending_chores("lucas", wednesday)
        emma_pending = hub.get_pending_chores("emma", wednesday)

        assert len(lucas_pending) == 1
        assert lucas_pending[0]["chore_name"] == "dishes"
        assert len(emma_pending) == 1
        assert emma_pending[0]["chore_name"] == "vacuum"


class TestChoreResetsNextPeriod:
    """C4.3: chore resets next period (completion only counts for today)."""

    def test_chore_resets_next_day(self, hub):
        """A daily chore completed today is pending again tomorrow."""
        today = datetime(2026, 4, 8, 18, 0, 0)  # Wednesday
        tomorrow = datetime(2026, 4, 9, 10, 0, 0)  # Thursday

        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.complete_chore("dishes", "lucas", today)

        # Today: not pending
        assert len(hub.get_pending_chores("lucas", today)) == 0

        # Tomorrow: pending again
        pending = hub.get_pending_chores("lucas", tomorrow)
        assert len(pending) == 1
        assert pending[0]["chore_name"] == "dishes"

    def test_weekly_chore_resets_next_week(self, hub):
        """A weekly chore completed this week is pending again next week."""
        this_thursday = datetime(2026, 4, 9, 18, 0, 0)  # Thursday
        next_thursday = datetime(2026, 4, 16, 10, 0, 0)  # Next Thursday

        hub.assign_chore("trash", "lucas", "every thursday", "papa")
        hub.complete_chore("trash", "lucas", this_thursday)

        # This Thursday: not pending
        assert len(hub.get_pending_chores("lucas", this_thursday)) == 0

        # Next Thursday: pending again
        pending = hub.get_pending_chores("lucas", next_thursday)
        assert len(pending) == 1
        assert pending[0]["chore_name"] == "trash"


# ===========================================================================
# Chore status
# ===========================================================================


class TestGetChoreStatus:
    """C4.3: get_chore_status shows last completion."""

    def test_get_chore_status_shows_last_completion(self, hub):
        """get_chore_status returns who is assigned and when last done."""
        hub.assign_chore("trash", "lucas", "every thursday", "papa")

        ts1 = datetime(2026, 4, 2, 18, 0, 0)
        ts2 = datetime(2026, 4, 9, 18, 0, 0)
        hub.complete_chore("trash", "lucas", ts1)
        hub.complete_chore("trash", "lucas", ts2)

        status = hub.get_chore_status("trash")
        assert status["chore_name"] == "trash"
        assert "lucas" in status["assigned_to"]
        assert status["last_completion"] is not None
        assert status["last_completion"]["timestamp"] == ts2.isoformat()

    def test_get_chore_status_no_completions(self, hub):
        """get_chore_status returns None for last_completion when never done."""
        hub.assign_chore("trash", "lucas", "every thursday", "papa")

        status = hub.get_chore_status("trash")
        assert status["chore_name"] == "trash"
        assert "lucas" in status["assigned_to"]
        assert status["last_completion"] is None

    def test_get_chore_status_unknown_chore(self, hub):
        """get_chore_status returns empty for unknown chore."""
        status = hub.get_chore_status("nonexistent")
        assert status["assigned_to"] == []
        assert status["last_completion"] is None


# ===========================================================================
# All pending today (household overview)
# ===========================================================================


class TestGetAllPendingToday:
    """C4.3: get_all_pending_today aggregates for all members."""

    def test_get_all_pending_today(self, hub):
        """get_all_pending_today returns pending chores for all members."""
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("dishes", "lucas", "daily", "mama")
        hub.assign_chore("vacuum", "emma", "daily", "mama")
        hub.assign_chore("trash", "lucas", "every thursday", "papa")

        all_pending = hub.get_all_pending_today(wednesday)
        assert "lucas" in all_pending
        assert "emma" in all_pending
        assert len(all_pending["lucas"]) == 1  # dishes (trash is Thursday)
        assert len(all_pending["emma"]) == 1

    def test_get_all_pending_today_empty(self, hub):
        """get_all_pending_today returns empty when nothing is due."""
        wednesday = datetime(2026, 4, 8, 10, 0, 0)
        hub.assign_chore("trash", "lucas", "every thursday", "papa")

        all_pending = hub.get_all_pending_today(wednesday)
        assert all_pending == {}
