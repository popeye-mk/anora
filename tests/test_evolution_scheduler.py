"""Tests for anora_core.self_evolving.scheduler.

Validates that EvolutionScheduler correctly:
- Starts and stops background thread
- Runs cycles on demand
- Respects config (enabled/disabled)
- Saves and loads reports
- Respects max issues and Claude budget limits
- Checks if it should run tonight
- Includes quality issues in nightly cycle
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from datetime import datetime
from unittest.mock import MagicMock, patch, PropertyMock

import pytest

from anora_core.self_evolving.scheduler import (
    EvolutionReport,
    EvolutionScheduler,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tmp_dir(tmp_path):
    """Temp directory for config and reports."""
    return str(tmp_path)


@pytest.fixture
def config_path(tmp_dir):
    """Create a temp config file."""
    path = os.path.join(tmp_dir, "anora_config.json")
    config = {
        "evolution_scheduler_enabled": True,
        "evolution_schedule_hour": 3,
        "evolution_schedule_minute": 0,
        "evolution_max_issues_per_night": 10,
        "evolution_claude_budget_per_night": 5,
    }
    with open(path, "w") as f:
        json.dump(config, f)
    return path


@pytest.fixture
def disabled_config_path(tmp_dir):
    """Config with scheduler disabled."""
    path = os.path.join(tmp_dir, "anora_config_disabled.json")
    config = {"evolution_scheduler_enabled": False}
    with open(path, "w") as f:
        json.dump(config, f)
    return path


@pytest.fixture
def mock_coordinator():
    return MagicMock()


@pytest.fixture
def mock_diagnosis():
    """Mock DiagnosisEngine that returns some issues."""
    engine = MagicMock()
    report = MagicMock()
    report.issues = []
    report.healthy = True
    engine.run_full_check.return_value = report
    return engine


@pytest.fixture
def mock_repair():
    """Mock RepairEngine."""
    engine = MagicMock()
    result = MagicMock()
    result.success = True
    result.model_used = "llama3.2:3b"
    engine.repair_issue.return_value = result
    return engine


@pytest.fixture
def mock_quality_tracker():
    """Mock QualityTracker that returns no quality issues."""
    tracker = MagicMock()
    tracker.generate_issues.return_value = []
    return tracker


@pytest.fixture
def scheduler(config_path, mock_coordinator, mock_diagnosis, mock_repair,
              mock_quality_tracker, tmp_dir):
    """Scheduler with mocked dependencies."""
    s = EvolutionScheduler(
        coordinator=mock_coordinator,
        config_path=config_path,
        diagnosis_engine=mock_diagnosis,
        repair_engine=mock_repair,
        quality_tracker=mock_quality_tracker,
    )
    s._reports_dir = os.path.join(tmp_dir, "reports")
    return s


# ---------------------------------------------------------------------------
# EvolutionReport tests
# ---------------------------------------------------------------------------


class TestEvolutionReport:
    """Tests for the EvolutionReport dataclass."""

    def test_default_date(self):
        report = EvolutionReport()
        assert report.date  # should auto-set to today

    def test_to_dict(self):
        report = EvolutionReport(
            issues_found=5,
            issues_fixed_by_anora=3,
            issues_fixed_by_claude=1,
            issues_unresolved=1,
        )
        d = report.to_dict()
        assert d["issues_found"] == 5
        assert d["issues_fixed_by_anora"] == 3

    def test_from_dict(self):
        d = {
            "date": "2026-04-25",
            "issues_found": 3,
            "issues_fixed_by_anora": 2,
            "issues_fixed_by_claude": 0,
            "issues_unresolved": 1,
            "duration_seconds": 45.2,
        }
        report = EvolutionReport.from_dict(d)
        assert report.date == "2026-04-25"
        assert report.issues_found == 3

    def test_summary_text_en(self):
        report = EvolutionReport(
            issues_found=3,
            issues_fixed_by_anora=2,
            issues_unresolved=1,
            tests_before=100,
            tests_after=102,
            duration_seconds=30.5,
        )
        text = report.summary_text("en")
        assert "3" in text
        assert "2" in text

    def test_summary_text_nl(self):
        report = EvolutionReport(issues_found=0)
        text = report.summary_text("nl")
        assert "geen problemen" in text.lower() or "alles werkt" in text.lower()

    def test_summary_text_fr(self):
        report = EvolutionReport(issues_found=0)
        text = report.summary_text("fr")
        assert "aucun problème" in text.lower() or "tout fonctionne" in text.lower()

    def test_summary_skipped(self):
        report = EvolutionReport(cycle_skipped=True, skip_reason="test")
        text = report.summary_text()
        assert "skipped" in text.lower()

    def test_report_has_correct_counts(self):
        report = EvolutionReport(
            issues_found=5,
            issues_fixed_by_anora=3,
            issues_fixed_by_claude=1,
            issues_unresolved=1,
        )
        total_fixed = report.issues_fixed_by_anora + report.issues_fixed_by_claude
        assert total_fixed + report.issues_unresolved == report.issues_found


# ---------------------------------------------------------------------------
# Scheduler lifecycle tests
# ---------------------------------------------------------------------------


class TestSchedulerLifecycle:
    """Tests for scheduler start/stop."""

    def test_scheduler_starts_background_thread(self, scheduler):
        scheduler.start()
        assert scheduler.is_running
        assert scheduler._thread is not None
        assert scheduler._thread.is_alive()
        scheduler.stop()

    def test_scheduler_stops_cleanly(self, scheduler):
        scheduler.start()
        assert scheduler.is_running
        scheduler.stop()
        assert not scheduler.is_running
        assert scheduler._thread is None

    def test_double_start_is_safe(self, scheduler):
        scheduler.start()
        scheduler.start()  # should not crash
        assert scheduler.is_running
        scheduler.stop()

    def test_double_stop_is_safe(self, scheduler):
        scheduler.start()
        scheduler.stop()
        scheduler.stop()  # should not crash

    def test_config_disabled_prevents_run(self, disabled_config_path, mock_coordinator):
        scheduler = EvolutionScheduler(
            coordinator=mock_coordinator,
            config_path=disabled_config_path,
        )
        scheduler.start()
        assert not scheduler.is_running  # should not start


# ---------------------------------------------------------------------------
# Run cycle tests
# ---------------------------------------------------------------------------


class TestRunCycle:
    """Tests for the evolution cycle."""

    def test_run_now_returns_report(self, scheduler):
        report = scheduler.run_now()
        assert isinstance(report, EvolutionReport)

    def test_cycle_calls_diagnosis_engine(self, scheduler, mock_diagnosis):
        scheduler.run_now()
        mock_diagnosis.run_full_check.assert_called_once()

    def test_cycle_calls_repair_engine_for_each_issue(
        self, scheduler, mock_diagnosis, mock_repair
    ):
        # Set up 3 issues
        from anora_core.self_evolving.diagnosis import Issue
        issues = [
            Issue(issue_id=f"test_{i}", category="test", severity="warning",
                  summary=f"Issue {i}", details="")
            for i in range(3)
        ]
        mock_diagnosis.run_full_check.return_value.issues = issues
        mock_diagnosis.run_full_check.return_value.healthy = False

        report = scheduler.run_now()
        assert mock_repair.repair_issue.call_count == 3

    def test_cycle_saves_report_to_disk(self, scheduler):
        report = scheduler.run_now()
        # Check report was saved
        files = os.listdir(scheduler._reports_dir)
        assert any(f.endswith(".json") for f in files)

    def test_max_issues_limit_respected(
        self, scheduler, mock_diagnosis, mock_repair
    ):
        from anora_core.self_evolving.diagnosis import Issue
        # Create 20 issues but limit is 10
        issues = [
            Issue(issue_id=f"test_{i}", category="test", severity="warning",
                  summary=f"Issue {i}", details="")
            for i in range(20)
        ]
        mock_diagnosis.run_full_check.return_value.issues = issues

        report = scheduler.run_now()
        # Should only process max_issues (10)
        assert mock_repair.repair_issue.call_count <= 10


# ---------------------------------------------------------------------------
# Should run tonight tests
# ---------------------------------------------------------------------------


class TestShouldRunTonight:
    """Tests for _should_run_tonight logic."""

    def test_should_run_tonight_false_if_already_ran_today(self, scheduler):
        # Simulate a report from today
        today = datetime.now().strftime("%Y-%m-%d")
        scheduler._last_report = EvolutionReport(date=today)
        assert not scheduler._should_run_tonight()

    def test_should_run_tonight_true_if_not_ran_today(self, scheduler):
        # No last report, and we mock the time to be at schedule hour
        scheduler._last_report = None
        with patch("anora_core.self_evolving.scheduler.datetime") as mock_dt:
            mock_now = MagicMock()
            mock_now.hour = 3
            mock_now.minute = 0
            mock_now.strftime.return_value = "2026-04-26"
            mock_dt.now.return_value = mock_now
            assert scheduler._should_run_tonight()


# ---------------------------------------------------------------------------
# Report persistence tests
# ---------------------------------------------------------------------------


class TestReportPersistence:
    """Tests for saving and loading reports."""

    def test_save_and_load_report(self, scheduler):
        report = EvolutionReport(
            date="2026-04-25",
            issues_found=5,
            issues_fixed_by_anora=3,
        )
        scheduler._save_report(report)

        loaded = scheduler.get_last_report()
        assert loaded is not None
        assert loaded.date == "2026-04-25"
        assert loaded.issues_found == 5

    def test_get_last_report_none_when_empty(self, tmp_dir):
        scheduler = EvolutionScheduler(config_path="nonexistent.json")
        scheduler._reports_dir = os.path.join(tmp_dir, "empty_reports")
        scheduler._last_report = None
        report = scheduler.get_last_report()
        assert report is None

    def test_get_all_reports(self, scheduler):
        for i in range(3):
            report = EvolutionReport(date=f"2026-04-{20+i:02d}", issues_found=i)
            scheduler._save_report(report)
        scheduler._last_report = None  # clear cache

        reports = scheduler.get_all_reports()
        assert len(reports) == 3


# ---------------------------------------------------------------------------
# Quality tracker integration tests
# ---------------------------------------------------------------------------


class TestQualityIntegration:
    """Tests for quality tracker integration in nightly cycle."""

    def test_quality_issues_included_in_nightly_cycle(
        self, scheduler, mock_diagnosis
    ):
        mock_qt = MagicMock()
        from anora_core.self_evolving.diagnosis import Issue
        mock_qt.generate_issues.return_value = [
            Issue(issue_id="q1", category="weak_score", severity="warning",
                  summary="test quality issue", details="")
        ]
        scheduler._quality_tracker = mock_qt
        mock_diagnosis.run_full_check.return_value.issues = []

        report = scheduler.run_now()
        assert report.quality_issues_found == 1
