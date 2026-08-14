"""Tests for medication escalation logic (C2.2).

Covers:
    • test level 1 speaks at due time
    • test level 2 speaks louder at +15
    • test level 3 warns at +30
    • test level 4 emails at +60
    • test critical medication escalates faster
    • test acknowledge at any level stops escalation
    • test no escalation if already taken
    • test multiple meds tracked independently
"""

from datetime import datetime
from typing import Any, List

import pytest

from anora_core.care.medication import MedicationManager
from anora_core.care.medication_escalation import (
    ACK_PHRASES,
    DEFAULT_CRITICAL_CHAIN,
    DEFAULT_NORMAL_CHAIN,
    MedicationEscalationEvent,
    MedicationEscalationTracker,
    medication_poll,
    try_medication_ack,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class _Recorder:
    """Simple callback recorder for speak_cb / alert_cb."""

    def __init__(self) -> None:
        self.calls: List[Any] = []

    def __call__(self, arg: Any) -> None:
        self.calls.append(arg)


@pytest.fixture()
def med_file(tmp_path):
    """Return a temporary JSON filepath for medication state."""
    return str(tmp_path / "medications.json")


@pytest.fixture()
def mgr(med_file):
    """Return a fresh MedicationManager backed by a temp file."""
    return MedicationManager(filepath=med_file)


@pytest.fixture()
def tracker():
    """Return a fresh MedicationEscalationTracker."""
    return MedicationEscalationTracker()


# ---------------------------------------------------------------------------
# 1. test level 1 speaks at due time
# ---------------------------------------------------------------------------

class TestLevel1SpeaksAtDueTime:
    """Level 1 (+0 min): voice reminder 'Time to take your {med}'."""

    def test_level_1_speaks_at_due_time(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Exactly at due time
        now = datetime(2026, 4, 6, 8, 0, 0)  # Monday
        events = medication_poll(
            mgr, "oma", now,
            speak_cb=speak, alert_cb=alert,
            tracker=tracker,
        )

        assert len(events) == 1
        assert events[0].level == 1
        assert events[0].med_name == "metformin"
        assert events[0].minutes_overdue == 0

        # speak_cb was called with level 1 message
        assert len(speak.calls) == 1
        assert "Time to take your metformin" in speak.calls[0]

        # No alert at level 1
        assert len(alert.calls) == 0

    def test_level_1_speaks_a_few_minutes_after_due(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()

        # 5 minutes after due time — still level 1
        now = datetime(2026, 4, 6, 8, 5, 0)  # Monday
        events = medication_poll(
            mgr, "oma", now,
            speak_cb=speak,
            tracker=tracker,
        )

        assert len(events) == 1
        assert events[0].level == 1
        assert events[0].minutes_overdue == 5
        assert len(speak.calls) == 1


# ---------------------------------------------------------------------------
# 2. test level 2 speaks louder at +15
# ---------------------------------------------------------------------------

class TestLevel2SpeaksLouderAt15:
    """Level 2 (+15 min): 'You haven't taken your {med} yet'."""

    def test_level_2_speaks_louder_at_plus_15(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # First poll at +0 to establish level 1
        now_l1 = datetime(2026, 4, 6, 8, 0, 0)
        medication_poll(
            mgr, "oma", now_l1,
            speak_cb=speak, alert_cb=alert,
            tracker=tracker,
        )
        assert len(speak.calls) == 1  # level 1 fired

        speak.calls.clear()

        # Second poll at +15 — should escalate to level 2
        now_l2 = datetime(2026, 4, 6, 8, 15, 0)
        events = medication_poll(
            mgr, "oma", now_l2,
            speak_cb=speak, alert_cb=alert,
            tracker=tracker,
        )

        assert len(events) == 1
        assert events[0].level == 2
        assert events[0].minutes_overdue == 15

        assert len(speak.calls) == 1
        assert "haven't taken your metformin" in speak.calls[0].lower()

        # No alert at level 2
        assert len(alert.calls) == 0


# ---------------------------------------------------------------------------
# 3. test level 3 warns at +30
# ---------------------------------------------------------------------------

class TestLevel3WarnsAt30:
    """Level 3 (+30 min): 'Please take your {med}. I'll alert your family...'."""

    def test_level_3_warns_at_plus_30(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Escalate through levels 1 and 2
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )

        speak.calls.clear()
        alert.calls.clear()

        # Level 3 at +30
        now_l3 = datetime(2026, 4, 6, 8, 30, 0)
        events = medication_poll(
            mgr, "oma", now_l3,
            speak_cb=speak, alert_cb=alert,
            tracker=tracker,
        )

        assert len(events) == 1
        assert events[0].level == 3
        assert events[0].minutes_overdue == 30

        assert len(speak.calls) == 1
        msg = speak.calls[0].lower()
        assert "please take your metformin" in msg
        assert "alert your family" in msg

        # Still no email alert at level 3
        assert len(alert.calls) == 0


# ---------------------------------------------------------------------------
# 4. test level 4 emails at +60
# ---------------------------------------------------------------------------

class TestLevel4EmailsAt60:
    """Level 4 (+60 min): email family member via alert_cb."""

    def test_level_4_emails_at_plus_60(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Escalate through levels 1-3
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 30, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )

        speak.calls.clear()
        alert.calls.clear()

        # Level 4 at +60
        now_l4 = datetime(2026, 4, 6, 9, 0, 0)
        events = medication_poll(
            mgr, "oma", now_l4,
            speak_cb=speak, alert_cb=alert,
            tracker=tracker,
        )

        assert len(events) == 1
        assert events[0].level == 4
        assert events[0].minutes_overdue == 60
        assert events[0].alert_sent is True

        # speak_cb should NOT be called for level 4
        assert len(speak.calls) == 0

        # alert_cb should be called with the event
        assert len(alert.calls) == 1
        evt = alert.calls[0]
        assert evt["type"] == "medication_missed_level4"
        assert evt["user"] == "oma"
        assert evt["med_name"] == "metformin"
        assert evt["minutes_overdue"] == 60


# ---------------------------------------------------------------------------
# 5. test critical medication escalates faster
# ---------------------------------------------------------------------------

class TestCriticalMedicationEscalatesFaster:
    """Critical medications use the 2x faster chain: +0, +7, +15, +30."""

    def test_critical_escalation_chain(self, mgr, tracker):
        mgr.add_schedule(
            "oma", "warfarin",
            times=["09:00"], days=ALL_DAYS, critical=True,
        )

        speak = _Recorder()
        alert = _Recorder()

        # Level 1 at +0
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 1
        assert events[0].critical is True

        # Level 2 at +7 (not +15 like normal)
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 7, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 2
        assert events[0].minutes_overdue == 7

        # Level 3 at +15 (not +30 like normal)
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 3
        assert events[0].minutes_overdue == 15

        # Level 4 at +30 (not +60 like normal)
        speak.calls.clear()
        alert.calls.clear()
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 30, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 4
        assert events[0].minutes_overdue == 30
        assert events[0].alert_sent is True

        # No speak at level 4, alert was sent
        assert len(speak.calls) == 0
        assert len(alert.calls) == 1

    def test_critical_no_escalation_at_normal_thresholds(self, mgr, tracker):
        """At +10 min, a normal med would still be level 1, but a critical
        med should already be at level 2 (threshold is +7)."""
        mgr.add_schedule(
            "oma", "warfarin",
            times=["09:00"], days=ALL_DAYS, critical=True,
        )

        speak = _Recorder()

        # First poll at +0 -> level 1
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 0, 0),
            speak_cb=speak, tracker=tracker,
        )

        speak.calls.clear()

        # At +10 -> should be level 2 for critical (threshold +7)
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 10, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 2


# ---------------------------------------------------------------------------
# 6. test acknowledge at any level stops escalation
# ---------------------------------------------------------------------------

class TestAcknowledgeStopsEscalation:
    """Acknowledging at any level stops further escalation."""

    def test_ack_at_level_1_stops_escalation(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Level 1 fires
        now_l1 = datetime(2026, 4, 6, 8, 0, 0)
        events = medication_poll(
            mgr, "oma", now_l1,
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].level == 1

        # User acknowledges via phrase
        ack_result = try_medication_ack(
            mgr, "oma", "I took my pills",
            now=datetime(2026, 4, 6, 8, 5, 0),
            tracker=tracker,
        )
        assert ack_result is True

        speak.calls.clear()
        alert.calls.clear()

        # Poll at +15 — should NOT escalate (already acked)
        now_l2 = datetime(2026, 4, 6, 8, 15, 0)
        events = medication_poll(
            mgr, "oma", now_l2,
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0
        assert len(alert.calls) == 0

    def test_ack_at_level_2_stops_escalation(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Escalate to level 2
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )

        # Acknowledge
        ack_result = try_medication_ack(
            mgr, "oma", "done",
            now=datetime(2026, 4, 6, 8, 16, 0),
            tracker=tracker,
        )
        assert ack_result is True

        speak.calls.clear()
        alert.calls.clear()

        # Poll at +30 — should NOT escalate
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 30, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert events == []

    def test_ack_at_level_3_stops_escalation(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Escalate to level 3
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 30, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )

        # Acknowledge with Dutch phrase
        ack_result = try_medication_ack(
            mgr, "oma", "genomen",
            now=datetime(2026, 4, 6, 8, 35, 0),
            tracker=tracker,
        )
        assert ack_result is True

        speak.calls.clear()
        alert.calls.clear()

        # Poll at +60 — should NOT escalate to level 4
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 9, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert events == []
        assert len(alert.calls) == 0

    def test_ack_with_french_phrase(self, mgr, tracker):
        """French ack phrase 'pris mes medicaments' works."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, tracker=tracker,
        )

        ack_result = try_medication_ack(
            mgr, "oma", "j'ai pris mes m\u00e9dicaments",
            now=datetime(2026, 4, 6, 8, 5, 0),
            tracker=tracker,
        )
        assert ack_result is True

    def test_ack_phrases_are_case_insensitive(self, mgr, tracker):
        """Ack phrases match regardless of case."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, tracker=tracker,
        )

        ack_result = try_medication_ack(
            mgr, "oma", "I TOOK MY PILLS",
            now=datetime(2026, 4, 6, 8, 5, 0),
            tracker=tracker,
        )
        assert ack_result is True


# ---------------------------------------------------------------------------
# 7. test no escalation if already taken
# ---------------------------------------------------------------------------

class TestNoEscalationIfAlreadyTaken:
    """No escalation fires if the medication was already acknowledged."""

    def test_no_escalation_if_already_taken(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        # Acknowledge the dose before the poll runs
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 2, 0))

        speak = _Recorder()
        alert = _Recorder()

        # Poll at +5 — should not fire anything
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 5, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0
        assert len(alert.calls) == 0

    def test_no_escalation_if_taken_between_polls(self, mgr, tracker):
        """If user takes med between poll cycles, escalation stops."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Level 1 fires
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(speak.calls) == 1

        # User takes the medication (acknowledged via MedicationManager)
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 10, 0))

        speak.calls.clear()

        # Poll at +15 — should NOT escalate because dose is acked
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0

    def test_no_escalation_before_due_time(self, mgr, tracker):
        """No escalation fires before the scheduled time."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()

        # 5 minutes before due time
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 7, 55, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0


# ---------------------------------------------------------------------------
# 8. test multiple meds tracked independently
# ---------------------------------------------------------------------------

class TestMultipleMedsTrackedIndependently:
    """Multiple medications are tracked independently."""

    def test_two_meds_escalate_independently(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("oma", "aspirin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Both fire level 1 at +0
        now = datetime(2026, 4, 6, 8, 0, 0)
        events = medication_poll(
            mgr, "oma", now,
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 2
        med_names = {e.med_name for e in events}
        assert med_names == {"metformin", "aspirin"}
        assert all(e.level == 1 for e in events)

    def test_ack_one_med_does_not_affect_other(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("oma", "aspirin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()
        alert = _Recorder()

        # Both fire level 1
        medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )

        # Acknowledge only metformin directly via manager
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))
        # Clear metformin escalation state
        tracker.acknowledge("oma", "metformin", "08:00", "2026-04-06")

        speak.calls.clear()

        # Poll at +15 — only aspirin should escalate to level 2
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, alert_cb=alert, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].med_name == "aspirin"
        assert events[0].level == 2

    def test_different_times_tracked_independently(self, mgr, tracker):
        """Same med at different times escalates independently."""
        mgr.add_schedule(
            "oma", "metformin",
            times=["08:00", "20:00"], days=ALL_DAYS,
        )

        speak = _Recorder()

        # Morning dose fires level 1
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].scheduled_time == "08:00"

        # Acknowledge morning dose
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        speak.calls.clear()

        # Evening dose fires level 1 independently
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 20, 0, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert len(events) == 1
        assert events[0].scheduled_time == "20:00"
        assert events[0].level == 1

    def test_different_users_tracked_independently(self, mgr, tracker):
        """Different users' medications escalate independently."""
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)
        mgr.add_schedule("opa", "aspirin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()

        # Both fire level 1
        events_oma = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, tracker=tracker,
        )
        events_opa = medication_poll(
            mgr, "opa", datetime(2026, 4, 6, 8, 0, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert len(events_oma) == 1
        assert len(events_opa) == 1

        # Acknowledge oma's med
        mgr.acknowledge("oma", "metformin", datetime(2026, 4, 6, 8, 5, 0))

        speak.calls.clear()

        # At +15, only opa should escalate
        events_oma = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, tracker=tracker,
        )
        events_opa = medication_poll(
            mgr, "opa", datetime(2026, 4, 6, 8, 15, 0),
            speak_cb=speak, tracker=tracker,
        )
        assert events_oma == []
        assert len(events_opa) == 1
        assert events_opa[0].level == 2


# ---------------------------------------------------------------------------
# Additional edge-case tests
# ---------------------------------------------------------------------------

class TestEscalationTrackerUnit:
    """Unit tests for MedicationEscalationTracker internals."""

    def test_current_level_normal_chain(self, tracker):
        """Verify level calculation for normal chain thresholds."""
        # +0 -> level 1
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 0, False,
        ) == 1
        # +14 -> still level 1
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 14, False,
        ) == 1
        # +15 -> level 2
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 15, False,
        ) == 2
        # +29 -> still level 2
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 29, False,
        ) == 2
        # +30 -> level 3
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 30, False,
        ) == 3
        # +59 -> still level 3
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 59, False,
        ) == 3
        # +60 -> level 4
        assert tracker.current_level(
            "oma", "met", "08:00", "2026-04-06", 60, False,
        ) == 4

    def test_current_level_critical_chain(self, tracker):
        """Verify level calculation for critical chain thresholds."""
        # +0 -> level 1
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 0, True,
        ) == 1
        # +6 -> still level 1
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 6, True,
        ) == 1
        # +7 -> level 2
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 7, True,
        ) == 2
        # +14 -> still level 2
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 14, True,
        ) == 2
        # +15 -> level 3
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 15, True,
        ) == 3
        # +29 -> still level 3
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 29, True,
        ) == 3
        # +30 -> level 4
        assert tracker.current_level(
            "oma", "war", "09:00", "2026-04-06", 30, True,
        ) == 4

    def test_should_escalate_does_not_repeat_same_level(self, tracker):
        """should_escalate() returns None when the level hasn't changed."""
        # First call -> level 1
        result = tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 5, False,
        )
        assert result == 1

        # Same level again -> None (already handled)
        result = tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 10, False,
        )
        assert result is None

    def test_should_escalate_advances_on_new_level(self, tracker):
        """should_escalate() returns the new level when threshold crossed."""
        # Level 1
        tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 0, False,
        )
        # Level 2 at +15
        result = tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 15, False,
        )
        assert result == 2

    def test_acknowledge_clears_state(self, tracker):
        """acknowledge() removes the escalation state for a dose."""
        tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 0, False,
        )
        assert tracker.is_active("oma", "met", "08:00", "2026-04-06") is True

        tracker.acknowledge("oma", "met", "08:00", "2026-04-06")
        assert tracker.is_active("oma", "met", "08:00", "2026-04-06") is False

    def test_clear_date_removes_all_for_date(self, tracker):
        """clear_date() removes all escalation states for a given date."""
        tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-06", 0, False,
        )
        tracker.should_escalate(
            "opa", "asp", "09:00", "2026-04-06", 0, False,
        )
        tracker.should_escalate(
            "oma", "met", "08:00", "2026-04-07", 0, False,
        )

        cleared = tracker.clear_date("2026-04-06")
        assert cleared == 2

        # 2026-04-07 entry should still be active
        assert tracker.is_active("oma", "met", "08:00", "2026-04-07") is True
        assert tracker.is_active("oma", "met", "08:00", "2026-04-06") is False


class TestNoRepeatOnSamePollCycle:
    """Repeated polls at the same time don't re-fire the same level."""

    def test_repeated_poll_same_time_no_duplicate(self, mgr, tracker):
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=ALL_DAYS)

        speak = _Recorder()

        # First poll at +0 -> level 1 fires
        now = datetime(2026, 4, 6, 8, 0, 0)
        events = medication_poll(
            mgr, "oma", now,
            speak_cb=speak, tracker=tracker,
        )
        assert len(events) == 1

        speak.calls.clear()

        # Second poll at same time -> nothing fires
        events = medication_poll(
            mgr, "oma", now,
            speak_cb=speak, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0


class TestDayFiltering:
    """Medications not scheduled today are skipped."""

    def test_no_escalation_on_wrong_day(self, mgr, tracker):
        # Only scheduled on Wednesday
        mgr.add_schedule("oma", "metformin", times=["08:00"], days=["wed"])

        speak = _Recorder()

        # Monday -> should not fire
        events = medication_poll(
            mgr, "oma", datetime(2026, 4, 6, 8, 0, 0),  # Monday
            speak_cb=speak, tracker=tracker,
        )
        assert events == []
        assert len(speak.calls) == 0