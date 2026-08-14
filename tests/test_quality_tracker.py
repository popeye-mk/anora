"""Tests for anora_core.self_evolving.quality_tracker.

Validates that QualityTracker correctly:
- Records responses and persists them
- Identifies weak agents below threshold
- Returns worst queries ordered by faith score
- Generates actionable issues for DiagnosisEngine
- Computes weekly trends
- Prunes log at max entries
- Can be disabled by config
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone, timedelta

import pytest

from anora_core.self_evolving.quality_tracker import (
    AgentQuality,
    QualityTracker,
    QualityTrend,
    QueryRecord,
    ResponseRecord,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def tracker(tmp_path):
    """QualityTracker with temp log file."""
    log_path = str(tmp_path / "quality_log.json")
    return QualityTracker(log_path=log_path, enabled=True)


@pytest.fixture
def populated_tracker(tracker):
    """Tracker with some pre-populated data."""
    # Good agent
    for i in range(5):
        tracker.record_response(
            query=f"Good question {i}",
            agent_id="knowledge",
            answer=f"Good answer {i}",
            context=["context"],
            faith_score=0.85,
            rel_score=0.90,
        )
    # Weak agent
    for i in range(5):
        tracker.record_response(
            query=f"Weak question {i}",
            agent_id="memory",
            answer=f"Weak answer {i}",
            context=["context"],
            faith_score=0.15,
            rel_score=0.20,
        )
    # Medium agent
    for i in range(3):
        tracker.record_response(
            query=f"Medium question {i}",
            agent_id="workflow",
            answer=f"Medium answer {i}",
            context=["context"],
            faith_score=0.40,
            rel_score=0.50,
        )
    return tracker


# ---------------------------------------------------------------------------
# ResponseRecord tests
# ---------------------------------------------------------------------------


class TestResponseRecord:
    """Tests for the ResponseRecord dataclass."""

    def test_auto_timestamp(self):
        record = ResponseRecord(query="test")
        assert record.timestamp

    def test_to_dict(self):
        record = ResponseRecord(
            query="test",
            agent_id="knowledge",
            faith_score=0.85,
        )
        d = record.to_dict()
        assert d["query"] == "test"
        assert d["faith_score"] == 0.85

    def test_from_dict(self):
        d = {
            "query": "test",
            "agent_id": "knowledge",
            "faith_score": 0.85,
            "timestamp": "2026-04-25T10:00:00",
        }
        record = ResponseRecord.from_dict(d)
        assert record.query == "test"
        assert record.faith_score == 0.85


# ---------------------------------------------------------------------------
# Recording tests
# ---------------------------------------------------------------------------


class TestRecording:
    """Tests for recording responses."""

    def test_record_response_persists(self, tracker):
        tracker.record_response(
            query="What is Belgium?",
            agent_id="knowledge",
            answer="Belgium is a country.",
            context=["Belgium is in Europe."],
            faith_score=0.9,
            rel_score=0.85,
        )
        # Clear cache and reload
        tracker.clear_cache()
        records = tracker._load_records()
        assert len(records) == 1
        assert records[0].query == "What is Belgium?"

    def test_multiple_records(self, tracker):
        for i in range(5):
            tracker.record_response(
                query=f"Q{i}",
                agent_id="test",
                answer=f"A{i}",
                faith_score=float(i) / 10,
                rel_score=float(i) / 10,
            )
        tracker.clear_cache()
        records = tracker._load_records()
        assert len(records) == 5

    def test_disabled_by_config_no_logging(self, tmp_path):
        log_path = str(tmp_path / "should_not_exist.json")
        tracker = QualityTracker(log_path=log_path, enabled=False)
        tracker.record_response(
            query="test",
            agent_id="test",
            answer="test",
            faith_score=0.5,
            rel_score=0.5,
        )
        assert not os.path.exists(log_path)

    def test_log_pruned_at_max_entries(self, tmp_path):
        log_path = str(tmp_path / "quality_log.json")
        tracker = QualityTracker(log_path=log_path, max_entries=10)
        for i in range(15):
            tracker.record_response(
                query=f"Q{i}",
                agent_id="test",
                answer=f"A{i}",
                faith_score=0.5,
                rel_score=0.5,
            )
        tracker.clear_cache()
        records = tracker._load_records()
        assert len(records) == 10


# ---------------------------------------------------------------------------
# Analysis tests
# ---------------------------------------------------------------------------


class TestAnalysis:
    """Tests for quality analysis methods."""

    def test_get_weak_agents_below_threshold(self, populated_tracker):
        weak = populated_tracker.get_weak_agents(threshold=0.30)
        assert len(weak) >= 1
        agent_ids = [a.agent_id for a in weak]
        assert "memory" in agent_ids

    def test_get_weak_agents_excludes_good(self, populated_tracker):
        weak = populated_tracker.get_weak_agents(threshold=0.30)
        agent_ids = [a.agent_id for a in weak]
        assert "knowledge" not in agent_ids

    def test_get_worst_queries_ordered(self, populated_tracker):
        worst = populated_tracker.get_worst_queries(n=5)
        assert len(worst) >= 1
        # Should be ordered by faith_score ascending
        for i in range(len(worst) - 1):
            assert worst[i].faith_score <= worst[i + 1].faith_score

    def test_get_summary(self, populated_tracker):
        summary = populated_tracker.get_summary()
        assert summary["total_responses"] == 13  # 5 + 5 + 3
        assert summary["mean_faith"] > 0
        assert summary["weak_agents"] >= 1


# ---------------------------------------------------------------------------
# Issue generation tests
# ---------------------------------------------------------------------------


class TestIssueGeneration:
    """Tests for generating actionable issues."""

    def test_generate_issues_for_weak_agent(self, populated_tracker):
        issues = populated_tracker.generate_issues()
        # Should have at least one issue for the weak "memory" agent
        weak_issues = [i for i in issues if "memory" in i.summary.lower()]
        assert len(weak_issues) >= 1

    def test_generate_issues_for_routing_errors(self, tracker):
        # Record responses with routing errors
        for i in range(10):
            tracker.record_response(
                query=f"Q{i}",
                agent_id="test",
                answer=f"A{i}",
                faith_score=0.5,
                rel_score=0.5,
                routing_correct=(i < 3),  # 70% misroute rate
            )
        issues = tracker.generate_issues()
        routing_issues = [i for i in issues if "routing" in i.summary.lower() or "misroute" in i.summary.lower()]
        assert len(routing_issues) >= 1

    def test_no_issues_when_all_healthy(self, tracker):
        for i in range(5):
            tracker.record_response(
                query=f"Q{i}",
                agent_id="knowledge",
                answer=f"A{i}",
                faith_score=0.9,
                rel_score=0.9,
                routing_correct=True,
            )
        issues = tracker.generate_issues()
        # Should have no weak agent issues
        weak_issues = [i for i in issues if i.category == "weak_score"]
        assert len(weak_issues) == 0


# ---------------------------------------------------------------------------
# Trend tests
# ---------------------------------------------------------------------------


class TestTrend:
    """Tests for weekly trend computation."""

    def test_weekly_trend_shows_improvement(self, tracker):
        now = datetime.now(timezone.utc)
        # Record improving scores over the week
        for day_offset in range(7):
            day = now - timedelta(days=6 - day_offset)
            record = ResponseRecord(
                timestamp=day.isoformat(),
                query=f"Q{day_offset}",
                agent_id="test",
                faith_score=0.3 + day_offset * 0.05,
                rel_score=0.3 + day_offset * 0.05,
            )
            records = tracker._load_records()
            records.append(record)
            tracker._records = records
        tracker.save()

        trend = tracker.get_weekly_trend()
        assert isinstance(trend, QualityTrend)
        assert len(trend.daily_dates) == 7

    def test_trend_direction_stable(self):
        direction = QualityTracker._compute_trend_direction([0.5, 0.5, 0.5, 0.5])
        assert direction == "stable"

    def test_trend_direction_improving(self):
        direction = QualityTracker._compute_trend_direction([0.2, 0.3, 0.5, 0.7])
        assert direction == "improving"

    def test_trend_direction_declining(self):
        direction = QualityTracker._compute_trend_direction([0.7, 0.5, 0.3, 0.2])
        assert direction == "declining"


# ---------------------------------------------------------------------------
# Configuration tests
# ---------------------------------------------------------------------------


class TestConfiguration:
    """Tests for QualityTracker configuration."""

    def test_from_config(self):
        config = {
            "quality_tracker_enabled": True,
            "quality_tracker_faith_threshold": 0.40,
            "quality_tracker_max_log_entries": 5000,
        }
        tracker = QualityTracker.from_config(config)
        assert tracker.enabled
        assert tracker._faith_threshold == 0.40
        assert tracker._max_entries == 5000

    def test_from_config_defaults(self):
        tracker = QualityTracker.from_config({})
        assert tracker.enabled
        assert tracker._faith_threshold == 0.30
        assert tracker._max_entries == 10000
