"""Tests for skills/health.py — vitals skills.

Covers E2.4:
    • test log_vital parses BP from natural language
    • test vital_history returns trend summary
    • test log_weight shortcut works
    • test auto_discover finds vitals skills

Covers E2.4b:
    • test add_appointment parses date + prep notes
    • test upcoming_appointments returns list
    • test take_a_break creates recurring reminder
    • test trilingual alias routing
"""

from __future__ import annotations

import importlib
import os
import sys
import types
from datetime import datetime, timedelta
from unittest.mock import patch

import pytest

from anora_core.health.vitals import VitalsTracker


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _FakeResult:
    """Stand-in for anora.CommandResult."""

    def __init__(self, ok: bool, message: str = ""):
        self.ok = ok
        self.message = message

    def __repr__(self) -> str:
        return f"_FakeResult(ok={self.ok!r}, message={self.message!r})"


def _build_anora_stub():
    """Return a fake ``anora`` module with CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = {}
    mod.CommandResult = _FakeResult
    return mod


class _FakeSpeaker:
    """Minimal speaker stub with a user_id attribute."""

    def __init__(self, user_id: str = "testuser"):
        self.user_id = user_id


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def anora_stub():
    stub = _build_anora_stub()
    with patch.dict("sys.modules", {"anora": stub}):
        yield stub


@pytest.fixture()
def tracker(tmp_path):
    """Create a VitalsTracker backed by a temp file."""
    return VitalsTracker(filepath=str(tmp_path / "vitals.json"))


@pytest.fixture()
def appointment_mgr(tmp_path):
    """Create an AppointmentManager backed by a temp file."""
    from anora_core.health.appointments import AppointmentManager
    return AppointmentManager(filepath=str(tmp_path / "appointments.json"))


@pytest.fixture()
def health_skills(anora_stub, tracker):
    """Import health skills with patched anora and tracker."""
    sys.modules.pop("skills.health", None)
    import skills.health as mod

    importlib.reload(mod)
    mod.set_vitals_tracker(tracker)
    return mod


@pytest.fixture()
def health_skills_with_appointments(anora_stub, tracker, appointment_mgr):
    """Import health skills with patched anora, tracker, and appointment manager."""
    sys.modules.pop("skills.health", None)
    import skills.health as mod

    importlib.reload(mod)
    mod.set_vitals_tracker(tracker)
    mod.set_appointment_manager(appointment_mgr)
    return mod


# ===========================================================================
# E2.4 — skill_log_vital
# ===========================================================================


class TestSkillLogVital:
    """E2.4: skill_log_vital parses vitals from natural language."""

    def test_log_bp_slash(self, health_skills, tracker):
        """'my blood pressure is 130/85' → logs BP."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital(
            "my blood pressure is 130/85", speaker
        )

        assert result.ok is True
        assert "blood pressure" in result.message.lower()
        assert "130/85" in result.message

        latest = tracker.get_latest("oma", "blood_pressure")
        assert latest is not None
        assert latest["values"]["systolic"] == 130
        assert latest["values"]["diastolic"] == 85

    def test_log_bp_over(self, health_skills, tracker):
        """'blood pressure 120 over 80' → logs BP."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital(
            "blood pressure 120 over 80", speaker
        )

        assert result.ok is True
        latest = tracker.get_latest("oma", "blood_pressure")
        assert latest is not None
        assert latest["values"]["systolic"] == 120
        assert latest["values"]["diastolic"] == 80

    def test_log_weight_kg(self, health_skills, tracker):
        """'I weigh 78 kilos' → logs weight."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital("I weigh 78 kilos", speaker)

        assert result.ok is True
        assert "weight" in result.message.lower()

        latest = tracker.get_latest("oma", "weight")
        assert latest is not None
        assert latest["values"]["kg"] == 78.0

    def test_log_heart_rate(self, health_skills, tracker):
        """'heart rate 72 bpm' → logs heart rate."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital("heart rate 72 bpm", speaker)

        assert result.ok is True
        assert "heart rate" in result.message.lower()

        latest = tracker.get_latest("oma", "heart_rate")
        assert latest is not None
        assert latest["values"]["bpm"] == 72

    def test_log_glucose(self, health_skills, tracker):
        """'glucose 120 mg/dl' → logs glucose."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital("glucose 120 mg/dl", speaker)

        assert result.ok is True
        latest = tracker.get_latest("oma", "glucose")
        assert latest is not None
        assert latest["values"]["mg_dl"] == 120.0

    def test_log_vital_unparseable(self, health_skills, tracker):
        """Unparseable text returns helpful error."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital("something random", speaker)

        assert result.ok is False
        assert "couldn't understand" in result.message.lower()

    def test_log_vital_includes_trend_context(self, health_skills, tracker):
        """When enough history exists, trend info is appended."""
        now = datetime.now()
        # Seed two entries so trend analysis works
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 125, "diastolic": 80},
            now - timedelta(days=5),
        )
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 128, "diastolic": 82},
            now - timedelta(days=2),
        )

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital(
            "blood pressure 130/85", speaker
        )

        assert result.ok is True
        # Structured template includes trend direction
        msg = result.message.lower()
        assert any(d in msg for d in ("rising", "stable", "falling"))

    def test_log_vital_default_user(self, health_skills, tracker):
        """No speaker → defaults to 'default' user."""
        result = health_skills.skill_log_vital("72 bpm", None)

        assert result.ok is True
        latest = tracker.get_latest("default", "heart_rate")
        assert latest is not None


# ===========================================================================
# E2.4 — skill_vital_history
# ===========================================================================


class TestSkillVitalHistory:
    """E2.4: skill_vital_history returns trend summary."""

    def test_history_with_trend(self, health_skills, tracker):
        """Returns trend summary when enough data exists."""
        now = datetime.now()
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 120, "diastolic": 78},
            now - timedelta(days=10),
        )
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 130, "diastolic": 84},
            now - timedelta(days=5),
        )
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 135, "diastolic": 88},
            now - timedelta(days=1),
        )

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history(
            "what's my blood pressure trend?", speaker
        )

        assert result.ok is True
        msg = result.message.lower()
        assert "blood pressure" in msg
        assert "3 readings" in msg
        # Structured template: value, comparison, trend direction, next step
        assert any(d in msg for d in ("rising", "stable", "falling"))
        assert "last week avg" in msg

    def test_history_no_data(self, health_skills, tracker):
        """No measurements → friendly message."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history(
            "blood pressure trend", speaker
        )

        assert result.ok is True
        assert "no blood pressure measurements" in result.message.lower()

    def test_history_single_reading(self, health_skills, tracker):
        """Single reading → shows latest, no trend."""
        now = datetime.now()
        tracker.log_vital(
            "oma", "weight",
            {"kg": 78.0},
            now - timedelta(days=1),
        )

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history(
            "weight trend", speaker
        )

        assert result.ok is True
        assert "78.0 kg" in result.message
        assert "at least 2" in result.message.lower()

    def test_history_unknown_vital_type(self, health_skills):
        """Unrecognised vital type → prompt user."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history(
            "how is my general health", speaker
        )

        assert result.ok is False
        assert "which vital" in result.message.lower()

    def test_history_dutch(self, health_skills, tracker):
        """Dutch: 'bloeddruk trend' detects blood_pressure."""
        now = datetime.now()
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 125, "diastolic": 80},
            now - timedelta(days=3),
        )
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 128, "diastolic": 82},
            now - timedelta(days=1),
        )

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history("bloeddruk trend", speaker)

        assert result.ok is True
        assert "blood pressure" in result.message.lower()

    def test_history_french(self, health_skills, tracker):
        """French: 'tendance poids' detects weight."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 75.0}, now - timedelta(days=5))
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=1))

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history("tendance poids", speaker)

        assert result.ok is True
        assert "weight" in result.message.lower()

    def test_history_warning_shown(self, health_skills, tracker):
        """Warning is shown when thresholds are exceeded."""
        now = datetime.now()
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 130, "diastolic": 85},
            now - timedelta(days=5),
        )
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 150, "diastolic": 95},
            now - timedelta(days=1),
        )

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history(
            "blood pressure history", speaker
        )

        assert result.ok is True
        # Structured template includes warning text inline
        assert "elevated" in result.message.lower() or "warning" in result.message.lower()


# ===========================================================================
# E2.4 — skill_log_weight
# ===========================================================================


class TestSkillLogWeight:
    """E2.4: skill_log_weight shortcut works."""

    def test_log_weight_kg(self, health_skills, tracker):
        """'78 kg' → logs weight."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("78 kg", speaker)

        assert result.ok is True
        assert "weight" in result.message.lower()
        assert "78" in result.message

        latest = tracker.get_latest("oma", "weight")
        assert latest is not None
        assert latest["values"]["kg"] == 78.0

    def test_log_weight_lbs(self, health_skills, tracker):
        """'172 lbs' → logs weight converted to kg."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("172 lbs", speaker)

        assert result.ok is True
        latest = tracker.get_latest("oma", "weight")
        assert latest is not None
        # 172 * 0.45359237 ≈ 78.02 kg
        assert 77.0 < latest["values"]["kg"] < 79.0

    def test_log_weight_bare_number(self, health_skills, tracker):
        """Bare number '78' → interprets as kg."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("78", speaker)

        assert result.ok is True
        latest = tracker.get_latest("oma", "weight")
        assert latest is not None
        assert latest["values"]["kg"] == 78.0

    def test_log_weight_unparseable(self, health_skills):
        """Unparseable → helpful error."""
        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("no number here", speaker)

        assert result.ok is False
        assert "couldn't understand" in result.message.lower()

    def test_log_weight_trend_appended(self, health_skills, tracker):
        """Trend info appended when enough history."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=5))
        tracker.log_vital("oma", "weight", {"kg": 77.0}, now - timedelta(days=2))

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("78 kg", speaker)

        assert result.ok is True
        # Structured template includes trend direction and comparison
        msg = result.message.lower()
        assert any(d in msg for d in ("rising", "stable", "falling"))


# ===========================================================================
# E2.4 — auto_discover
# ===========================================================================


class TestAutoDiscover:
    """E2.4: auto_discover_skills() finds vitals skills."""

    def test_auto_discover_finds_vitals_skills(self, anora_stub):
        """auto_discover registers log_vital, vital_history, log_weight."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        count = auto_discover_skills(registry, skills_dir)

        assert count > 0
        assert "log_vital" in registry.skills
        assert "vital_history" in registry.skills
        assert "log_weight" in registry.skills

    def test_aliases_registered(self, anora_stub):
        """Key aliases map to the correct skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        # Spot-check a few aliases — resolve returns (name, ...)
        assert registry.resolve("my blood pressure is")[0] == "log_vital"
        assert registry.resolve("blood pressure trend")[0] == "vital_history"
        assert registry.resolve("i weigh")[0] == "log_weight"
        # Dutch
        assert registry.resolve("bloeddruk trend")[0] == "vital_history"
        # French
        assert registry.resolve("je pèse")[0] == "log_weight"


# ===========================================================================
# E2.4b — skill_add_appointment
# ===========================================================================


class TestSkillAddAppointment:
    """E2.4b: skill_add_appointment parses date + prep notes."""

    def test_add_appointment_with_prep(self, health_skills_with_appointments, appointment_mgr):
        """'doctor on March 15, bring blood results' → parses date + prep."""
        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_add_appointment(
            "doctor on March 15, bring blood results", speaker
        )

        assert result.ok is True
        assert "appointment added" in result.message.lower()
        assert "march 15" in result.message.lower()
        assert "bring blood results" in result.message.lower()

        upcoming = appointment_mgr.get_upcoming("oma", days=365)
        assert len(upcoming) == 1
        assert upcoming[0]["prep_notes"] == "bring blood results"

    def test_add_appointment_no_prep(self, health_skills_with_appointments, appointment_mgr):
        """'dentist april 20' → parses date, no prep notes."""
        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_add_appointment(
            "dentist april 20", speaker
        )

        assert result.ok is True
        assert "appointment added" in result.message.lower()

        upcoming = appointment_mgr.get_upcoming("oma", days=365)
        assert len(upcoming) >= 1

    def test_add_appointment_day_first(self, health_skills_with_appointments, appointment_mgr):
        """'15 march' format (day before month) → parses correctly."""
        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_add_appointment(
            "checkup 15 march", speaker
        )

        assert result.ok is True

        upcoming = appointment_mgr.get_upcoming("oma", days=365)
        assert len(upcoming) >= 1

    def test_add_appointment_no_date(self, health_skills_with_appointments):
        """No recognisable date → helpful error."""
        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_add_appointment(
            "see the doctor sometime", speaker
        )

        assert result.ok is False
        assert "date" in result.message.lower()

    def test_add_appointment_default_user(self, health_skills_with_appointments, appointment_mgr):
        """No speaker → defaults to 'default' user."""
        result = health_skills_with_appointments.skill_add_appointment(
            "doctor on June 10", None
        )

        assert result.ok is True
        upcoming = appointment_mgr.get_upcoming("default", days=365)
        assert len(upcoming) == 1


# ===========================================================================
# E2.4b — skill_upcoming_appointments
# ===========================================================================


class TestSkillUpcomingAppointments:
    """E2.4b: skill_upcoming_appointments returns list."""

    def test_upcoming_with_appointments(self, health_skills_with_appointments, appointment_mgr):
        """Returns formatted list when appointments exist."""
        from datetime import timedelta
        now = datetime.now()
        future = now + timedelta(days=5)
        appointment_mgr.add("oma", "Doctor visit", future, "Bring blood results")
        appointment_mgr.add("oma", "Dentist", future + timedelta(days=3), "")

        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_upcoming_appointments(
            "upcoming appointments", speaker
        )

        assert result.ok is True
        assert "2 upcoming" in result.message.lower()
        assert "doctor visit" in result.message.lower()
        assert "dentist" in result.message.lower()
        assert "bring blood results" in result.message.lower()

    def test_upcoming_empty(self, health_skills_with_appointments):
        """No appointments → friendly message."""
        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_upcoming_appointments(
            "when is my next appointment", speaker
        )

        assert result.ok is True
        assert "no upcoming" in result.message.lower()

    def test_upcoming_excludes_other_users(self, health_skills_with_appointments, appointment_mgr):
        """Only returns appointments for the speaking user."""
        from datetime import timedelta
        now = datetime.now()
        appointment_mgr.add("oma", "Oma's doctor", now + timedelta(days=3), "")
        appointment_mgr.add("jan", "Jan's dentist", now + timedelta(days=4), "")

        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_upcoming_appointments(
            "my appointments", speaker
        )

        assert result.ok is True
        assert "oma's doctor" in result.message.lower()
        assert "jan" not in result.message.lower()

    def test_upcoming_shows_prep_notes(self, health_skills_with_appointments, appointment_mgr):
        """Prep notes are included in the output."""
        from datetime import timedelta
        now = datetime.now()
        appointment_mgr.add("oma", "Lab work", now + timedelta(days=2), "Fast for 12 hours")

        speaker = _FakeSpeaker("oma")
        result = health_skills_with_appointments.skill_upcoming_appointments(
            "next appointment", speaker
        )

        assert result.ok is True
        assert "fast for 12 hours" in result.message.lower()


# ===========================================================================
# E2.4b — skill_take_a_break
# ===========================================================================


class TestSkillTakeABreak:
    """E2.4b: skill_take_a_break creates recurring reminders."""

    def test_take_a_break_default_interval(self, health_skills_with_appointments):
        """Default interval is 2 hours."""
        speaker = _FakeSpeaker("oma")
        morning = datetime(2026, 4, 12, 8, 0)
        with patch(
            "anora_core.workflow.task_management.reminder_add", return_value=(True, "Reminder added.")
        ) as mock_add, patch(
            "skills.health.datetime",
            wraps=datetime,
        ) as mock_dt:
            mock_dt.now.return_value = morning
            result = health_skills_with_appointments.skill_take_a_break(
                "remind me to take breaks", speaker
            )

        assert result.ok is True
        assert "reminder" in result.message.lower()
        assert mock_add.call_count >= 1

    def test_take_a_break_custom_hours(self, health_skills_with_appointments):
        """'every 3 hours' → uses 180-minute interval."""
        speaker = _FakeSpeaker("oma")
        morning = datetime(2026, 4, 12, 8, 0)
        with patch(
            "anora_core.workflow.task_management.reminder_add", return_value=(True, "Reminder added.")
        ) as mock_add, patch(
            "skills.health.datetime",
            wraps=datetime,
        ) as mock_dt:
            mock_dt.now.return_value = morning
            result = health_skills_with_appointments.skill_take_a_break(
                "take breaks every 3 hours", speaker
            )

        assert result.ok is True
        assert mock_add.call_count >= 1

    def test_take_a_break_custom_minutes(self, health_skills_with_appointments):
        """'every 45 minutes' → uses 45-minute interval."""
        speaker = _FakeSpeaker("oma")
        morning = datetime(2026, 4, 12, 8, 0)
        with patch(
            "anora_core.workflow.task_management.reminder_add", return_value=(True, "Reminder added.")
        ) as mock_add, patch(
            "skills.health.datetime",
            wraps=datetime,
        ) as mock_dt:
            mock_dt.now.return_value = morning
            result = health_skills_with_appointments.skill_take_a_break(
                "take breaks every 45 minutes", speaker
            )

        assert result.ok is True
        assert mock_add.call_count >= 1

    def test_take_a_break_clamps_minimum(self, health_skills_with_appointments):
        """Interval < 15 minutes → clamped to 15."""
        speaker = _FakeSpeaker("oma")
        morning = datetime(2026, 4, 12, 8, 0)
        with patch(
            "anora_core.workflow.task_management.reminder_add", return_value=(True, "Reminder added.")
        ) as mock_add, patch(
            "skills.health.datetime",
            wraps=datetime,
        ) as mock_dt:
            mock_dt.now.return_value = morning
            result = health_skills_with_appointments.skill_take_a_break(
                "take breaks every 5 minutes", speaker
            )

        assert result.ok is True
        # With 15-min interval from 08:00 to 20:00: many reminders
        assert mock_add.call_count >= 1

    def test_take_a_break_uses_reminder_system(self, health_skills_with_appointments):
        """Verifies reminder_add is called with break text."""
        speaker = _FakeSpeaker("oma")
        with patch(
            "anora_core.workflow.task_management.reminder_add", return_value=(True, "Reminder added.")
        ) as mock_add:
            health_skills_with_appointments.skill_take_a_break(
                "remind me to rest every 2 hours", speaker
            )

        # Check that at least one call has the break message
        for call in mock_add.call_args_list:
            assert "break" in call.args[1].lower() or "break" in str(call).lower()


# ===========================================================================
# E2.4b — trilingual alias routing
# ===========================================================================


class TestAppointmentAliasRouting:
    """E2.4b: trilingual alias routing for appointment + break skills."""

    def test_auto_discover_finds_appointment_skills(self, anora_stub):
        """auto_discover registers add_appointment, upcoming_appointments, take_a_break."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert "add_appointment" in registry.skills
        assert "upcoming_appointments" in registry.skills
        assert "take_a_break" in registry.skills

    def test_english_aliases(self, anora_stub):
        """English aliases route to correct skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert registry.resolve("add appointment")[0] == "add_appointment"
        assert registry.resolve("next appointment")[0] == "upcoming_appointments"
        assert registry.resolve("take a break")[0] == "take_a_break"

    def test_dutch_aliases(self, anora_stub):
        """Dutch aliases route to correct skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert registry.resolve("afspraak toevoegen")[0] == "add_appointment"
        assert registry.resolve("volgende afspraak")[0] == "upcoming_appointments"
        assert registry.resolve("neem een pauze")[0] == "take_a_break"

    def test_french_aliases(self, anora_stub):
        """French aliases route to correct skills."""
        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )

        registry = SkillRegistry()
        auto_discover_skills(registry, skills_dir)

        assert registry.resolve("ajouter rendez-vous")[0] == "add_appointment"
        assert registry.resolve("prochain rendez-vous")[0] == "upcoming_appointments"
        assert registry.resolve("prendre une pause")[0] == "take_a_break"


# ===========================================================================
# E+2.1b — format_health_response structured templates
# ===========================================================================


class TestFormatHealthResponse:
    """E+2.1b: structured health answer templates."""

    # -- blood pressure -----------------------------------------------

    def test_bp_template_includes_comparison(self, health_skills, tracker):
        """BP template includes comparison with previous week's average."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 134, "diastolic": 87}, now - timedelta(days=5))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 134, "diastolic": 87}, now - timedelta(days=3))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 142, "diastolic": 92}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "blood_pressure", days=30)
        msg = health_skills.format_health_response("blood_pressure", {"systolic": 142, "diastolic": 92}, history)

        assert "142/92" in msg
        assert "last week avg" in msg.lower()
        assert "systolic" in msg.lower()

    def test_bp_template_includes_trend(self, health_skills, tracker):
        """BP template includes trend interpretation (rising/stable/falling)."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 120, "diastolic": 78}, now - timedelta(days=7))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 135, "diastolic": 88}, now - timedelta(days=3))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 142, "diastolic": 92}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "blood_pressure", days=30)
        msg = health_skills.format_health_response("blood_pressure", {"systolic": 142, "diastolic": 92}, history)

        # Should contain one of the trend directions
        msg_lower = msg.lower()
        assert any(d in msg_lower for d in ("rising", "stable", "falling"))

    def test_bp_template_includes_next_step(self, health_skills, tracker):
        """BP template includes a next-step suggestion."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 130, "diastolic": 85}, now - timedelta(days=3))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 142, "diastolic": 92}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "blood_pressure", days=30)
        msg = health_skills.format_health_response("blood_pressure", {"systolic": 142, "diastolic": 92}, history)

        # Next step should contain actionable advice
        msg_lower = msg.lower()
        assert any(w in msg_lower for w in ("monitor", "consult", "rest", "recheck", "keep", "progress"))

    def test_bp_elevated_warning_next_step(self, health_skills, tracker):
        """Elevated BP triggers specific next-step about rest/recheck."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 145, "diastolic": 95}, now - timedelta(days=3))
        tracker.log_vital("oma", "blood_pressure", {"systolic": 150, "diastolic": 96}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "blood_pressure", days=30)
        msg = health_skills.format_health_response("blood_pressure", {"systolic": 150, "diastolic": 96}, history)

        assert "elevated" in msg.lower()
        assert "rest" in msg.lower() or "recheck" in msg.lower()

    # -- weight --------------------------------------------------------

    def test_weight_template_includes_comparison(self, health_skills, tracker):
        """Weight template includes comparison with previous."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=5))
        tracker.log_vital("oma", "weight", {"kg": 76.5}, now - timedelta(days=3))
        tracker.log_vital("oma", "weight", {"kg": 78.0}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "weight", days=30)
        msg = health_skills.format_health_response("weight", {"kg": 78.0}, history)

        assert "78.0 kg" in msg
        assert "last week avg" in msg.lower()
        assert "kg" in msg.lower()

    def test_weight_template_includes_trend(self, health_skills, tracker):
        """Weight template includes trend interpretation."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 74.0}, now - timedelta(days=7))
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=3))
        tracker.log_vital("oma", "weight", {"kg": 78.0}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "weight", days=30)
        msg = health_skills.format_health_response("weight", {"kg": 78.0}, history)

        msg_lower = msg.lower()
        assert any(d in msg_lower for d in ("rising", "stable", "falling"))

    def test_weight_template_includes_next_step(self, health_skills, tracker):
        """Weight template includes next-step suggestion."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=3))
        tracker.log_vital("oma", "weight", {"kg": 78.0}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "weight", days=30)
        msg = health_skills.format_health_response("weight", {"kg": 78.0}, history)

        msg_lower = msg.lower()
        assert any(w in msg_lower for w in ("monitor", "diet", "keep", "nutrition", "exercise", "review", "stable"))

    # -- heart rate ----------------------------------------------------

    def test_hr_template_includes_comparison(self, health_skills, tracker):
        """Heart rate template includes comparison with previous."""
        now = datetime.now()
        tracker.log_vital("oma", "heart_rate", {"bpm": 70}, now - timedelta(days=3))
        tracker.log_vital("oma", "heart_rate", {"bpm": 72}, now - timedelta(days=1))
        tracker.log_vital("oma", "heart_rate", {"bpm": 75}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "heart_rate", days=30)
        msg = health_skills.format_health_response("heart_rate", {"bpm": 75}, history)

        assert "75 bpm" in msg
        assert "last week avg" in msg.lower()
        assert "bpm" in msg.lower()

    def test_hr_template_includes_trend(self, health_skills, tracker):
        """Heart rate template includes trend interpretation."""
        now = datetime.now()
        tracker.log_vital("oma", "heart_rate", {"bpm": 65}, now - timedelta(days=5))
        tracker.log_vital("oma", "heart_rate", {"bpm": 70}, now - timedelta(days=2))
        tracker.log_vital("oma", "heart_rate", {"bpm": 75}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "heart_rate", days=30)
        msg = health_skills.format_health_response("heart_rate", {"bpm": 75}, history)

        msg_lower = msg.lower()
        assert any(d in msg_lower for d in ("rising", "stable", "falling"))

    def test_hr_template_includes_next_step(self, health_skills, tracker):
        """Heart rate template includes next-step suggestion."""
        now = datetime.now()
        tracker.log_vital("oma", "heart_rate", {"bpm": 70}, now - timedelta(days=3))
        tracker.log_vital("oma", "heart_rate", {"bpm": 75}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "heart_rate", days=30)
        msg = health_skills.format_health_response("heart_rate", {"bpm": 75}, history)

        msg_lower = msg.lower()
        assert any(w in msg_lower for w in ("monitor", "keep", "rest", "routine", "tracking"))

    # -- glucose -------------------------------------------------------

    def test_glucose_template_includes_comparison(self, health_skills, tracker):
        """Glucose template includes comparison with previous."""
        now = datetime.now()
        tracker.log_vital("oma", "glucose", {"mg_dl": 110}, now - timedelta(days=3))
        tracker.log_vital("oma", "glucose", {"mg_dl": 115}, now - timedelta(days=1))
        tracker.log_vital("oma", "glucose", {"mg_dl": 120}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "glucose", days=30)
        msg = health_skills.format_health_response("glucose", {"mg_dl": 120}, history)

        assert "120" in msg
        assert "last week avg" in msg.lower()
        assert "mg/dl" in msg.lower()

    def test_glucose_template_includes_trend(self, health_skills, tracker):
        """Glucose template includes trend interpretation."""
        now = datetime.now()
        tracker.log_vital("oma", "glucose", {"mg_dl": 100}, now - timedelta(days=7))
        tracker.log_vital("oma", "glucose", {"mg_dl": 110}, now - timedelta(days=3))
        tracker.log_vital("oma", "glucose", {"mg_dl": 120}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "glucose", days=30)
        msg = health_skills.format_health_response("glucose", {"mg_dl": 120}, history)

        msg_lower = msg.lower()
        assert any(d in msg_lower for d in ("rising", "stable", "falling"))

    def test_glucose_template_includes_next_step(self, health_skills, tracker):
        """Glucose template includes next-step suggestion."""
        now = datetime.now()
        tracker.log_vital("oma", "glucose", {"mg_dl": 110}, now - timedelta(days=3))
        tracker.log_vital("oma", "glucose", {"mg_dl": 120}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "glucose", days=30)
        msg = health_skills.format_health_response("glucose", {"mg_dl": 120}, history)

        msg_lower = msg.lower()
        assert any(w in msg_lower for w in ("monitor", "meals", "management", "keep", "diet", "medication", "scheduled"))

    def test_glucose_high_warning_next_step(self, health_skills, tracker):
        """High glucose triggers specific next-step about meals/care."""
        now = datetime.now()
        tracker.log_vital("oma", "glucose", {"mg_dl": 170}, now - timedelta(days=3))
        tracker.log_vital("oma", "glucose", {"mg_dl": 190}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "glucose", days=30)
        msg = health_skills.format_health_response("glucose", {"mg_dl": 190}, history)

        assert "high" in msg.lower()
        assert "meals" in msg.lower() or "consult" in msg.lower() or "care" in msg.lower()

    # -- single reading (no comparison) --------------------------------

    def test_single_reading_no_comparison(self, health_skills, tracker):
        """Single reading: no comparison section, still has value + next step."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 130, "diastolic": 85}, now - timedelta(seconds=5))

        history = tracker.get_history("oma", "blood_pressure", days=30)
        msg = health_skills.format_health_response("blood_pressure", {"systolic": 130, "diastolic": 85}, history)

        assert "130/85" in msg
        # No comparison with only 1 reading
        assert "last week avg" not in msg.lower()
        # Still has the current value
        assert "blood pressure today" in msg.lower()

    # -- wired into skills ---------------------------------------------

    def test_log_vital_uses_structured_template(self, health_skills, tracker):
        """skill_log_vital returns structured template for BP."""
        now = datetime.now()
        tracker.log_vital("oma", "blood_pressure", {"systolic": 130, "diastolic": 84}, now - timedelta(days=3))

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_vital("blood pressure 142/92", speaker)

        assert result.ok is True
        msg = result.message.lower()
        assert "logged" in msg
        assert "blood pressure today" in msg
        assert "last week avg" in msg

    def test_vital_history_uses_structured_template(self, health_skills, tracker):
        """skill_vital_history returns structured template for weight."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 75.0}, now - timedelta(days=5))
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=2))
        tracker.log_vital("oma", "weight", {"kg": 77.0}, now - timedelta(days=1))

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_vital_history("weight trend", speaker)

        assert result.ok is True
        msg = result.message.lower()
        assert "weight today" in msg
        assert "last week avg" in msg

    def test_log_weight_uses_structured_template(self, health_skills, tracker):
        """skill_log_weight returns structured template."""
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 76.0}, now - timedelta(days=3))

        speaker = _FakeSpeaker("oma")
        result = health_skills.skill_log_weight("78 kg", speaker)

        assert result.ok is True
        msg = result.message.lower()
        assert "logged weight" in msg
        assert "weight today" in msg
        assert "last week avg" in msg
