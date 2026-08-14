"""Tests for anora_core.health.vitals — VitalsTracker.

Covers:
    • test log + retrieve blood pressure
    • test log + retrieve weight
    • test get_history returns last N days
    • test get_latest returns most recent
    • test multiple users isolated
"""

import json
import os
from datetime import datetime, timedelta

import pytest

from anora_core.health.vitals import VitalsTracker, VALID_VITAL_TYPES, parse_vital_value


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def vitals_file(tmp_path):
    """Return a temporary JSON filepath for vitals state."""
    return str(tmp_path / "vitals.json")


@pytest.fixture()
def tracker(vitals_file):
    """Return a fresh VitalsTracker backed by a temp file."""
    return VitalsTracker(filepath=vitals_file)


# ---------------------------------------------------------------------------
# Tests — log + retrieve blood pressure
# ---------------------------------------------------------------------------

class TestLogBloodPressure:
    """Log and retrieve a blood-pressure measurement."""

    def test_log_blood_pressure_persists(self, tracker, vitals_file):
        ts = datetime(2026, 4, 9, 8, 0, 0)
        result = tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 130, "diastolic": 85},
            timestamp=ts,
        )
        assert result is True

        # Verify on-disk
        with open(vitals_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["entries"]) == 1
        entry = data["entries"][0]
        assert entry["user"] == "oma"
        assert entry["vital_type"] == "blood_pressure"
        assert entry["values"]["systolic"] == 130
        assert entry["values"]["diastolic"] == 85

    def test_retrieve_blood_pressure(self, tracker):
        ts = datetime(2026, 4, 9, 8, 0, 0)
        tracker.log_vital(
            "oma", "blood_pressure",
            {"systolic": 130, "diastolic": 85},
            timestamp=ts,
        )
        latest = tracker.get_latest("oma", "blood_pressure")
        assert latest is not None
        assert latest["values"]["systolic"] == 130
        assert latest["values"]["diastolic"] == 85


# ---------------------------------------------------------------------------
# Tests — log + retrieve weight
# ---------------------------------------------------------------------------

class TestLogWeight:
    """Log and retrieve a weight measurement."""

    def test_log_weight_persists(self, tracker, vitals_file):
        ts = datetime(2026, 4, 9, 7, 30, 0)
        tracker.log_vital("jan", "weight", {"kg": 78.5}, timestamp=ts)

        with open(vitals_file, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["entries"]) == 1
        assert data["entries"][0]["values"]["kg"] == 78.5

    def test_retrieve_weight(self, tracker):
        tracker.log_vital("jan", "weight", {"kg": 78.5},
                          timestamp=datetime(2026, 4, 9, 7, 30, 0))
        latest = tracker.get_latest("jan", "weight")
        assert latest is not None
        assert latest["values"]["kg"] == 78.5


# ---------------------------------------------------------------------------
# Tests — get_history returns last N days
# ---------------------------------------------------------------------------

class TestGetHistory:
    """get_history filters by date window."""

    def test_history_returns_within_window(self, tracker):
        now = datetime.now()
        # Entry 10 days ago — within default 30-day window
        tracker.log_vital("oma", "weight", {"kg": 77.0},
                          timestamp=now - timedelta(days=10))
        # Entry 2 days ago — within window
        tracker.log_vital("oma", "weight", {"kg": 78.0},
                          timestamp=now - timedelta(days=2))

        history = tracker.get_history("oma", "weight", days=30)
        assert len(history) == 2

    def test_history_excludes_old_entries(self, tracker):
        now = datetime.now()
        # Entry 60 days ago — outside 30-day window
        tracker.log_vital("oma", "weight", {"kg": 76.0},
                          timestamp=now - timedelta(days=60))
        # Entry 5 days ago — within window
        tracker.log_vital("oma", "weight", {"kg": 78.0},
                          timestamp=now - timedelta(days=5))

        history = tracker.get_history("oma", "weight", days=30)
        assert len(history) == 1
        assert history[0]["values"]["kg"] == 78.0

    def test_history_chronological_order(self, tracker):
        now = datetime.now()
        tracker.log_vital("oma", "heart_rate", {"bpm": 72},
                          timestamp=now - timedelta(days=3))
        tracker.log_vital("oma", "heart_rate", {"bpm": 68},
                          timestamp=now - timedelta(days=7))
        tracker.log_vital("oma", "heart_rate", {"bpm": 75},
                          timestamp=now - timedelta(days=1))

        history = tracker.get_history("oma", "heart_rate", days=30)
        assert len(history) == 3
        # Oldest first
        assert history[0]["values"]["bpm"] == 68
        assert history[1]["values"]["bpm"] == 72
        assert history[2]["values"]["bpm"] == 75

    def test_history_filters_by_vital_type(self, tracker):
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 78.0},
                          timestamp=now - timedelta(days=1))
        tracker.log_vital("oma", "heart_rate", {"bpm": 72},
                          timestamp=now - timedelta(days=1))

        history = tracker.get_history("oma", "weight", days=30)
        assert len(history) == 1
        assert history[0]["vital_type"] == "weight"


# ---------------------------------------------------------------------------
# Tests — get_latest returns most recent
# ---------------------------------------------------------------------------

class TestGetLatest:
    """get_latest returns the most recent entry."""

    def test_latest_returns_most_recent(self, tracker):
        tracker.log_vital("oma", "blood_pressure",
                          {"systolic": 125, "diastolic": 80},
                          timestamp=datetime(2026, 4, 7, 8, 0, 0))
        tracker.log_vital("oma", "blood_pressure",
                          {"systolic": 135, "diastolic": 88},
                          timestamp=datetime(2026, 4, 9, 8, 0, 0))
        tracker.log_vital("oma", "blood_pressure",
                          {"systolic": 128, "diastolic": 82},
                          timestamp=datetime(2026, 4, 8, 8, 0, 0))

        latest = tracker.get_latest("oma", "blood_pressure")
        assert latest is not None
        # April 9 entry is most recent
        assert latest["values"]["systolic"] == 135
        assert latest["values"]["diastolic"] == 88

    def test_latest_returns_none_when_empty(self, tracker):
        assert tracker.get_latest("oma", "weight") is None

    def test_latest_filters_by_type(self, tracker):
        tracker.log_vital("oma", "weight", {"kg": 78.0},
                          timestamp=datetime(2026, 4, 9, 8, 0, 0))
        tracker.log_vital("oma", "heart_rate", {"bpm": 72},
                          timestamp=datetime(2026, 4, 9, 9, 0, 0))

        latest = tracker.get_latest("oma", "weight")
        assert latest is not None
        assert latest["vital_type"] == "weight"
        assert latest["values"]["kg"] == 78.0


# ---------------------------------------------------------------------------
# Tests — multiple users isolated
# ---------------------------------------------------------------------------

class TestMultipleUsersIsolated:
    """Each user's entries are independent."""

    def test_users_dont_see_each_others_data(self, tracker):
        ts = datetime(2026, 4, 9, 8, 0, 0)
        tracker.log_vital("oma", "blood_pressure",
                          {"systolic": 130, "diastolic": 85},
                          timestamp=ts)
        tracker.log_vital("jan", "blood_pressure",
                          {"systolic": 120, "diastolic": 78},
                          timestamp=ts)

        oma_latest = tracker.get_latest("oma", "blood_pressure")
        jan_latest = tracker.get_latest("jan", "blood_pressure")

        assert oma_latest["values"]["systolic"] == 130
        assert jan_latest["values"]["systolic"] == 120

    def test_history_scoped_to_user(self, tracker):
        now = datetime.now()
        tracker.log_vital("oma", "weight", {"kg": 68.0},
                          timestamp=now - timedelta(days=1))
        tracker.log_vital("jan", "weight", {"kg": 78.0},
                          timestamp=now - timedelta(days=1))
        tracker.log_vital("jan", "weight", {"kg": 78.5},
                          timestamp=now - timedelta(days=2))

        oma_history = tracker.get_history("oma", "weight", days=30)
        jan_history = tracker.get_history("jan", "weight", days=30)

        assert len(oma_history) == 1
        assert len(jan_history) == 2

    def test_latest_scoped_to_user(self, tracker):
        tracker.log_vital("oma", "glucose", {"mg_dl": 110},
                          timestamp=datetime(2026, 4, 9, 8, 0, 0))
        tracker.log_vital("jan", "glucose", {"mg_dl": 95},
                          timestamp=datetime(2026, 4, 9, 8, 0, 0))

        assert tracker.get_latest("oma", "glucose")["values"]["mg_dl"] == 110
        assert tracker.get_latest("jan", "glucose")["values"]["mg_dl"] == 95


# ---------------------------------------------------------------------------
# Tests — validation
# ---------------------------------------------------------------------------

class TestValidation:
    """Invalid inputs are rejected."""

    def test_invalid_vital_type_raises(self, tracker):
        with pytest.raises(ValueError, match="Unknown vital type"):
            tracker.log_vital("oma", "invalid_type", {"x": 1})

    def test_empty_value_dict_raises(self, tracker):
        with pytest.raises(ValueError, match="must not be empty"):
            tracker.log_vital("oma", "weight", {})

    def test_valid_vital_types_constant(self):
        expected = {"blood_pressure", "weight", "heart_rate",
                    "temperature", "glucose"}
        assert VALID_VITAL_TYPES == expected


# ---------------------------------------------------------------------------
# Tests — parse_vital_value (E2.1b)
# ---------------------------------------------------------------------------

class TestParseBloodPressure:
    """Parse blood pressure from natural language."""

    def test_parse_slash_format(self):
        vtype, vals = parse_vital_value("130/85")
        assert vtype == "blood_pressure"
        assert vals == {"systolic": 130, "diastolic": 85}

    def test_parse_slash_with_spaces(self):
        vtype, vals = parse_vital_value("130 / 85")
        assert vtype == "blood_pressure"
        assert vals == {"systolic": 130, "diastolic": 85}

    def test_parse_over_format(self):
        vtype, vals = parse_vital_value("130 over 85")
        assert vtype == "blood_pressure"
        assert vals == {"systolic": 130, "diastolic": 85}

    def test_parse_over_case_insensitive(self):
        vtype, vals = parse_vital_value("130 Over 85")
        assert vtype == "blood_pressure"
        assert vals == {"systolic": 130, "diastolic": 85}

    def test_parse_bp_embedded(self):
        vtype, vals = parse_vital_value("my blood pressure is 140/90")
        assert vtype == "blood_pressure"
        assert vals == {"systolic": 140, "diastolic": 90}


class TestParseWeight:
    """Parse weight from natural language."""

    def test_parse_kg(self):
        vtype, vals = parse_vital_value("78 kg")
        assert vtype == "weight"
        assert vals == {"kg": 78.0}

    def test_parse_kilos(self):
        vtype, vals = parse_vital_value("78 kilos")
        assert vtype == "weight"
        assert vals == {"kg": 78.0}

    def test_parse_kg_decimal(self):
        vtype, vals = parse_vital_value("78.5kg")
        assert vtype == "weight"
        assert vals == {"kg": 78.5}

    def test_parse_lbs_converts(self):
        vtype, vals = parse_vital_value("172 lbs")
        assert vtype == "weight"
        assert vals == {"kg": round(172 * 0.45359237, 2)}

    def test_parse_pounds(self):
        vtype, vals = parse_vital_value("172 pounds")
        assert vtype == "weight"
        assert vals == {"kg": round(172 * 0.45359237, 2)}


class TestParseHeartRate:
    """Parse heart rate from natural language."""

    def test_parse_bpm(self):
        vtype, vals = parse_vital_value("72 bpm")
        assert vtype == "heart_rate"
        assert vals == {"bpm": 72}

    def test_parse_bpm_no_space(self):
        vtype, vals = parse_vital_value("72bpm")
        assert vtype == "heart_rate"
        assert vals == {"bpm": 72}


class TestParseTemperature:
    """Parse temperature from natural language."""

    def test_parse_bare_decimal(self):
        vtype, vals = parse_vital_value("37.5")
        assert vtype == "temperature"
        assert vals == {"celsius": 37.5}

    def test_parse_celsius_symbol(self):
        vtype, vals = parse_vital_value("38.2 °C")
        assert vtype == "temperature"
        assert vals == {"celsius": 38.2}

    def test_parse_celsius_word(self):
        vtype, vals = parse_vital_value("36.6 celsius")
        assert vtype == "temperature"
        assert vals == {"celsius": 36.6}


class TestParseGlucose:
    """Parse glucose from natural language."""

    def test_parse_mg_dl(self):
        vtype, vals = parse_vital_value("120 mg/dl")
        assert vtype == "glucose"
        assert vals == {"mg_dl": 120.0}

    def test_parse_mg_dl_no_space(self):
        vtype, vals = parse_vital_value("120mg/dl")
        assert vtype == "glucose"
        assert vals == {"mg_dl": 120.0}


class TestParseInvalid:
    """Invalid or unrecognisable text raises ValueError."""

    def test_empty_string(self):
        with pytest.raises(ValueError, match="Empty"):
            parse_vital_value("")

    def test_random_text(self):
        with pytest.raises(ValueError, match="Could not parse"):
            parse_vital_value("hello world")

    def test_out_of_range_temperature(self):
        # 99.0 without °C/celsius could be ambiguous — outside 30-45 range
        with pytest.raises(ValueError, match="Could not parse"):
            parse_vital_value("99.0")
