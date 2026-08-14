"""Tests for anora_core.health.trends — trend analysis.

Covers:
    • test rising trend detected
    • test stable trend detected
    • test falling trend detected
    • test BP warning triggered
    • test weight change warning
    • test insufficient data handled (< 2 entries)
"""

from datetime import datetime, timedelta

import pytest

from anora_core.health.trends import analyze_trend, TrendReport, DEFAULT_THRESHOLDS


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _bp_entry(systolic: int, diastolic: int, ts: datetime) -> dict:
    return {
        "user": "oma",
        "vital_type": "blood_pressure",
        "values": {"systolic": systolic, "diastolic": diastolic},
        "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _weight_entry(kg: float, ts: datetime) -> dict:
    return {
        "user": "oma",
        "vital_type": "weight",
        "values": {"kg": kg},
        "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _hr_entry(bpm: int, ts: datetime) -> dict:
    return {
        "user": "oma",
        "vital_type": "heart_rate",
        "values": {"bpm": bpm},
        "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _glucose_entry(mg_dl: float, ts: datetime) -> dict:
    return {
        "user": "oma",
        "vital_type": "glucose",
        "values": {"mg_dl": mg_dl},
        "timestamp": ts.strftime("%Y-%m-%dT%H:%M:%S"),
    }


# ---------------------------------------------------------------------------
# Tests — rising trend detected
# ---------------------------------------------------------------------------

class TestRisingTrend:
    """Entries that increase over time should report 'rising'."""

    def test_rising_blood_pressure(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(110, 70, now - timedelta(days=20)),
            _bp_entry(115, 72, now - timedelta(days=15)),
            _bp_entry(120, 75, now - timedelta(days=10)),
            _bp_entry(130, 80, now - timedelta(days=5)),
            _bp_entry(135, 85, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "rising"
        assert report.change_pct > 0

    def test_rising_weight(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(70.0, now - timedelta(days=20)),
            _weight_entry(72.0, now - timedelta(days=10)),
            _weight_entry(75.0, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "rising"

    def test_rising_heart_rate(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _hr_entry(60, now - timedelta(days=10)),
            _hr_entry(70, now - timedelta(days=5)),
            _hr_entry(80, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "rising"
        assert report.change_pct > 0


# ---------------------------------------------------------------------------
# Tests — stable trend detected
# ---------------------------------------------------------------------------

class TestStableTrend:
    """Entries that stay roughly constant should report 'stable'."""

    def test_stable_blood_pressure(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(120, 80, now - timedelta(days=20)),
            _bp_entry(121, 79, now - timedelta(days=15)),
            _bp_entry(119, 80, now - timedelta(days=10)),
            _bp_entry(120, 81, now - timedelta(days=5)),
            _bp_entry(120, 80, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "stable"

    def test_stable_weight(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(75.0, now - timedelta(days=20)),
            _weight_entry(75.1, now - timedelta(days=10)),
            _weight_entry(75.0, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "stable"

    def test_stable_values_near_zero_change(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _hr_entry(72, now - timedelta(days=10)),
            _hr_entry(73, now - timedelta(days=5)),
            _hr_entry(72, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "stable"
        assert abs(report.change_pct) <= 3.0


# ---------------------------------------------------------------------------
# Tests — falling trend detected
# ---------------------------------------------------------------------------

class TestFallingTrend:
    """Entries that decrease over time should report 'falling'."""

    def test_falling_blood_pressure(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(140, 90, now - timedelta(days=20)),
            _bp_entry(135, 87, now - timedelta(days=15)),
            _bp_entry(128, 82, now - timedelta(days=10)),
            _bp_entry(120, 78, now - timedelta(days=5)),
            _bp_entry(115, 75, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "falling"
        assert report.change_pct < 0

    def test_falling_weight(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(85.0, now - timedelta(days=20)),
            _weight_entry(82.0, now - timedelta(days=10)),
            _weight_entry(78.0, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "falling"

    def test_falling_glucose(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _glucose_entry(160.0, now - timedelta(days=10)),
            _glucose_entry(140.0, now - timedelta(days=5)),
            _glucose_entry(120.0, now),
        ]
        report = analyze_trend(entries)
        assert report.direction == "falling"


# ---------------------------------------------------------------------------
# Tests — BP warning triggered
# ---------------------------------------------------------------------------

class TestBPWarning:
    """Blood-pressure warnings for elevated and low readings."""

    def test_elevated_bp_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(130, 85, now - timedelta(days=5)),
            _bp_entry(145, 92, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "elevated BP"

    def test_low_bp_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(100, 65, now - timedelta(days=5)),
            _bp_entry(88, 58, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "low BP"

    def test_normal_bp_no_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(120, 80, now - timedelta(days=5)),
            _bp_entry(125, 82, now),
        ]
        report = analyze_trend(entries)
        assert report.warning is None

    def test_elevated_heart_rate_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _hr_entry(90, now - timedelta(days=5)),
            _hr_entry(105, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "elevated heart rate"

    def test_low_heart_rate_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _hr_entry(55, now - timedelta(days=5)),
            _hr_entry(48, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "low heart rate"

    def test_high_glucose_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _glucose_entry(150.0, now - timedelta(days=5)),
            _glucose_entry(190.0, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "high glucose"


# ---------------------------------------------------------------------------
# Tests — weight change warning
# ---------------------------------------------------------------------------

class TestWeightChangeWarning:
    """Warn when weight changes > 3 kg in 7 days."""

    def test_rapid_weight_gain_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(70.0, now - timedelta(days=6)),
            _weight_entry(71.5, now - timedelta(days=3)),
            _weight_entry(74.0, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "significant weight change"

    def test_rapid_weight_loss_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(80.0, now - timedelta(days=5)),
            _weight_entry(78.0, now - timedelta(days=3)),
            _weight_entry(76.0, now),
        ]
        report = analyze_trend(entries)
        assert report.warning == "significant weight change"

    def test_gradual_weight_change_no_warning(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(75.0, now - timedelta(days=6)),
            _weight_entry(75.5, now - timedelta(days=3)),
            _weight_entry(76.0, now),
        ]
        report = analyze_trend(entries)
        assert report.warning is None


# ---------------------------------------------------------------------------
# Tests — insufficient data handled (< 2 entries)
# ---------------------------------------------------------------------------

class TestInsufficientData:
    """Must raise ValueError when fewer than 2 usable entries."""

    def test_empty_entries_raises(self):
        with pytest.raises(ValueError, match="Insufficient data"):
            analyze_trend([])

    def test_single_entry_raises(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [_bp_entry(120, 80, now)]
        with pytest.raises(ValueError, match="Insufficient data"):
            analyze_trend(entries)

    def test_two_entries_succeeds(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _bp_entry(120, 80, now - timedelta(days=1)),
            _bp_entry(122, 81, now),
        ]
        report = analyze_trend(entries)
        assert isinstance(report, TrendReport)

    def test_entries_with_bad_timestamps_raises(self):
        entries = [
            {"vital_type": "weight", "values": {"kg": 70}, "timestamp": "bad"},
            {"vital_type": "weight", "values": {"kg": 72}, "timestamp": "also_bad"},
        ]
        with pytest.raises(ValueError, match="Insufficient data"):
            analyze_trend(entries)


# ---------------------------------------------------------------------------
# Tests — TrendReport fields
# ---------------------------------------------------------------------------

class TestTrendReportFields:
    """Verify that min, max, average and change_pct are computed correctly."""

    def test_statistics_correct(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(70.0, now - timedelta(days=20)),
            _weight_entry(72.0, now - timedelta(days=10)),
            _weight_entry(74.0, now),
        ]
        report = analyze_trend(entries)
        assert report.min == 70.0
        assert report.max == 74.0
        assert report.average == pytest.approx(72.0, abs=0.01)
        expected_pct = ((74.0 - 70.0) / 70.0) * 100.0
        assert report.change_pct == pytest.approx(expected_pct, abs=0.1)

    def test_custom_thresholds(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        # 135/88 would normally NOT trigger elevated BP (threshold 140/90)
        entries = [
            _bp_entry(120, 80, now - timedelta(days=5)),
            _bp_entry(135, 88, now),
        ]
        # With a tighter threshold it should warn
        report = analyze_trend(
            entries, thresholds={"blood_pressure_high_systolic": 130}
        )
        assert report.warning == "elevated BP"

    def test_window_days_filters_old_entries(self):
        now = datetime(2026, 4, 9, 10, 0, 0)
        entries = [
            _weight_entry(60.0, now - timedelta(days=90)),  # outside 30-day window
            _weight_entry(75.0, now - timedelta(days=10)),
            _weight_entry(76.0, now),
        ]
        report = analyze_trend(entries, window_days=30)
        # The 60 kg entry should be excluded — min should be 75.0
        assert report.min == 75.0
