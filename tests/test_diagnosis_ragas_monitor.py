"""Tests for anora_core.self_evolving.ragas_monitor.

Validates that RAGASMonitor correctly:
- Loads eval scores from JSON and CSV
- Computes summaries from per-case scores
- Detects regressions between runs
- Finds weak spots by agent/skill/subdomain/language
- Tracks score trends over time
- Handles missing/empty data gracefully
"""

import csv
import json
import os

import pytest

from anora_core.self_evolving.ragas_monitor import (
    EvalScore,
    EvalSummary,
    RAGASMonitor,
    ScoreRegression,
    WeakSpot,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_results_json(path, scores, summary=None, timestamp="2026-04-24T17:00:00Z"):
    """Create a results.json file with given scores and summary."""
    results = []
    for s in scores:
        results.append({
            "test_id": s.get("test_id", "test_001"),
            "language": s.get("language", "en"),
            "agent_id": s.get("agent_id", ""),
            "skill_id": s.get("skill_id", ""),
            "subdomain": s.get("subdomain", ""),
            "latency_ms": s.get("latency_ms", 1000.0),
            "retrieval_hit": s.get("retrieval_hit", 0),
            "faithfulness": s.get("faithfulness", 0.5),
            "relevancy": s.get("relevancy", 0.7),
            "tps": s.get("tps", 10.0),
        })

    if summary is None:
        n = len(results)
        faith = sum(r["faithfulness"] for r in results) / n if n else 0
        rel = sum(r["relevancy"] for r in results) / n if n else 0
        summary = {
            "mean_faithfulness": round(faith, 4),
            "mean_relevancy": round(rel, 4),
            "ragas_combined": round((faith + rel) / 2, 4),
            "mrr": 0.5,
            "routing_accuracy": f"{n}/{n}",
            "mean_latency_ms": 1000.0,
            "mean_tps": 10.0,
            "retrieval_hit_rate_pct": 50.0,
            "total_cases": n,
            "passed": (faith + rel) / 2 > 0.8,
        }

    data = {
        "metadata": {
            "run_timestamp": timestamp,
            "summary": summary,
        },
        "results": results,
    }

    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f)


def _make_results_csv(path, scores):
    """Create a results CSV file."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fieldnames = [
        "test_id", "language", "agent_id", "skill_id", "subdomain",
        "latency_ms", "retrieval_hit", "faithfulness", "relevancy", "tps",
    ]
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for s in scores:
            writer.writerow({
                "test_id": s.get("test_id", "test_001"),
                "language": s.get("language", "en"),
                "agent_id": s.get("agent_id", ""),
                "skill_id": s.get("skill_id", ""),
                "subdomain": s.get("subdomain", ""),
                "latency_ms": s.get("latency_ms", 1000.0),
                "retrieval_hit": s.get("retrieval_hit", 0),
                "faithfulness": s.get("faithfulness", 0.5),
                "relevancy": s.get("relevancy", 0.7),
                "tps": s.get("tps", 10.0),
            })


@pytest.fixture
def eval_dir(tmp_path):
    """Create a temporary eval directory with sample data."""
    eval_path = tmp_path / "data" / "eval"
    eval_path.mkdir(parents=True)
    return eval_path


@pytest.fixture
def sample_scores():
    """Sample eval scores for testing."""
    return [
        {"test_id": "en_safety_001", "language": "en", "agent_id": "safety",
         "skill_id": "emergency_medical", "subdomain": "emergency",
         "faithfulness": 0.8, "relevancy": 0.9, "latency_ms": 5000},
        {"test_id": "en_safety_002", "language": "en", "agent_id": "safety",
         "skill_id": "emergency_gas", "subdomain": "emergency",
         "faithfulness": 1.0, "relevancy": 0.8, "latency_ms": 5500},
        {"test_id": "en_knowledge_001", "language": "en", "agent_id": "knowledge",
         "skill_id": "ask", "subdomain": "knowledge",
         "faithfulness": 0.6, "relevancy": 0.8, "latency_ms": 20000},
        {"test_id": "nl_safety_001", "language": "nl", "agent_id": "safety",
         "skill_id": "emergency_medical", "subdomain": "emergency",
         "faithfulness": 0.7, "relevancy": 0.8, "latency_ms": 6000},
        {"test_id": "nl_knowledge_001", "language": "nl", "agent_id": "knowledge",
         "skill_id": "ask", "subdomain": "knowledge",
         "faithfulness": 0.5, "relevancy": 0.7, "latency_ms": 25000},
        {"test_id": "fr_safety_001", "language": "fr", "agent_id": "safety",
         "skill_id": "emergency_medical", "subdomain": "emergency",
         "faithfulness": 0.0, "relevancy": 0.6, "latency_ms": 7000},
        {"test_id": "en_workflow_001", "language": "en", "agent_id": "workflow",
         "skill_id": "taskadd", "subdomain": "workflow",
         "faithfulness": 0.0, "relevancy": 0.5, "latency_ms": 35000},
        {"test_id": "en_workflow_002", "language": "en", "agent_id": "workflow",
         "skill_id": "taskshow", "subdomain": "workflow",
         "faithfulness": 0.1, "relevancy": 0.4, "latency_ms": 40000},
    ]


@pytest.fixture
def monitor_with_data(tmp_path, eval_dir, sample_scores):
    """Create a RAGASMonitor with sample data loaded."""
    results_json = str(eval_dir / "results.json")
    _make_results_json(results_json, sample_scores)
    return RAGASMonitor(str(tmp_path), eval_dir="data/eval")


# ---------------------------------------------------------------------------
# Loading tests
# ---------------------------------------------------------------------------

class TestLoadScores:
    """Tests for loading eval scores."""

    def test_load_from_json(self, monitor_with_data):
        scores = monitor_with_data.get_current_scores()
        assert len(scores) == 8
        assert all(isinstance(s, EvalScore) for s in scores)

    def test_load_from_csv_fallback(self, tmp_path, eval_dir, sample_scores):
        # Only create CSV, no JSON
        csv_path = str(eval_dir / "results.csv")
        _make_results_csv(csv_path, sample_scores)
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        scores = monitor.get_current_scores()
        assert len(scores) == 8

    def test_load_no_data(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        scores = monitor.get_current_scores()
        assert scores == []

    def test_score_fields_populated(self, monitor_with_data):
        scores = monitor_with_data.get_current_scores()
        s = scores[0]
        assert s.test_id == "en_safety_001"
        assert s.language == "en"
        assert s.agent_id == "safety"
        assert s.faithfulness == 0.8
        assert s.relevancy == 0.9

    def test_score_to_dict(self, monitor_with_data):
        scores = monitor_with_data.get_current_scores()
        d = scores[0].to_dict()
        assert "test_id" in d
        assert "faithfulness" in d
        assert "relevancy" in d


# ---------------------------------------------------------------------------
# Summary tests
# ---------------------------------------------------------------------------

class TestSummary:
    """Tests for eval summary computation."""

    def test_get_current_summary(self, monitor_with_data):
        summary = monitor_with_data.get_current_summary()
        assert summary is not None
        assert isinstance(summary, EvalSummary)
        assert summary.total_cases == 8

    def test_summary_from_json_metadata(self, monitor_with_data):
        summary = monitor_with_data.get_current_summary()
        assert summary.run_timestamp == "2026-04-24T17:00:00Z"

    def test_summary_no_data(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        summary = monitor.get_current_summary()
        assert summary is None

    def test_summary_to_dict(self, monitor_with_data):
        summary = monitor_with_data.get_current_summary()
        d = summary.to_dict()
        assert "mean_faithfulness" in d
        assert "mean_relevancy" in d
        assert "ragas_combined" in d
        assert "total_cases" in d

    def test_computed_summary_from_csv(self, tmp_path, eval_dir, sample_scores):
        csv_path = str(eval_dir / "results.csv")
        _make_results_csv(csv_path, sample_scores)
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        summary = monitor.get_current_summary()
        assert summary is not None
        assert summary.total_cases == 8
        assert summary.mean_faithfulness > 0


# ---------------------------------------------------------------------------
# History tests
# ---------------------------------------------------------------------------

class TestHistory:
    """Tests for historical data loading."""

    def test_get_history_empty(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        history = monitor.get_history()
        assert history == []

    def test_get_history_with_files(self, tmp_path, eval_dir, sample_scores):
        # Create history directory with CSV files
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            sample_scores,
        )
        _make_results_csv(
            str(history_dir / "results_20260420_150000.csv"),
            sample_scores,
        )
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        history = monitor.get_history()
        assert len(history) == 2
        assert all(isinstance(s, EvalSummary) for s in history)

    def test_history_sorted_by_timestamp(self, tmp_path, eval_dir, sample_scores):
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        _make_results_csv(
            str(history_dir / "results_20260420_150000.csv"),
            sample_scores,
        )
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            sample_scores,
        )
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        history = monitor.get_history()
        assert len(history) == 2
        # Should be sorted by filename (which is chronological)
        # Timestamps are formatted as "2026-04-10T12:00:00"
        assert "2026-04-10" in history[0].run_timestamp
        assert "2026-04-20" in history[1].run_timestamp

    def test_get_previous_summary(self, tmp_path, eval_dir, sample_scores):
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            sample_scores,
        )
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        prev = monitor.get_previous_summary()
        assert prev is not None
        assert isinstance(prev, EvalSummary)

    def test_get_previous_summary_none(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        prev = monitor.get_previous_summary()
        assert prev is None


# ---------------------------------------------------------------------------
# Regression detection tests
# ---------------------------------------------------------------------------

class TestRegressionDetection:
    """Tests for regression detection between runs."""

    def test_no_regressions_when_no_history(self, monitor_with_data):
        regressions = monitor_with_data.detect_regressions()
        assert regressions == []

    def test_detect_faithfulness_regression(self, tmp_path, eval_dir):
        # Current: low faithfulness
        current_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.3, "relevancy": 0.7}
            for i in range(10)
        ]
        _make_results_json(str(eval_dir / "results.json"), current_scores)

        # History: high faithfulness
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        history_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.8, "relevancy": 0.7}
            for i in range(10)
        ]
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            history_scores,
        )

        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        regressions = monitor.detect_regressions()
        assert len(regressions) >= 1
        faith_reg = [r for r in regressions if r.metric == "mean_faithfulness"]
        assert len(faith_reg) == 1
        assert faith_reg[0].delta < 0
        assert faith_reg[0].severity in ("warning", "critical")

    def test_no_regression_when_improved(self, tmp_path, eval_dir):
        # Current: high scores
        current_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.9, "relevancy": 0.9}
            for i in range(10)
        ]
        _make_results_json(str(eval_dir / "results.json"), current_scores)

        # History: lower scores
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        history_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.7, "relevancy": 0.7}
            for i in range(10)
        ]
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            history_scores,
        )

        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        regressions = monitor.detect_regressions()
        # No regressions since scores improved
        assert len(regressions) == 0

    def test_critical_regression_severity(self, tmp_path, eval_dir):
        # Current: very low
        current_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.2, "relevancy": 0.3}
            for i in range(10)
        ]
        _make_results_json(str(eval_dir / "results.json"), current_scores)

        # History: much higher
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        history_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.8, "relevancy": 0.8}
            for i in range(10)
        ]
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            history_scores,
        )

        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        regressions = monitor.detect_regressions()
        critical = [r for r in regressions if r.severity == "critical"]
        assert len(critical) >= 1

    def test_regression_to_dict(self):
        reg = ScoreRegression(
            metric="faithfulness",
            previous_value=0.8,
            current_value=0.5,
            delta=-0.3,
            delta_pct=-37.5,
            severity="critical",
        )
        d = reg.to_dict()
        assert d["metric"] == "faithfulness"
        assert d["delta"] == -0.3

    def test_latency_regression_detected(self, tmp_path, eval_dir):
        # Current: high latency
        current_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.8, "relevancy": 0.8,
             "latency_ms": 50000}
            for i in range(10)
        ]
        _make_results_json(str(eval_dir / "results.json"), current_scores,
                           summary={
                               "mean_faithfulness": 0.8, "mean_relevancy": 0.8,
                               "ragas_combined": 0.8, "mrr": 0.5,
                               "mean_latency_ms": 50000, "mean_tps": 5.0,
                               "retrieval_hit_rate_pct": 50.0, "total_cases": 10,
                               "passed": True, "routing_accuracy": "10/10",
                           })

        # History: low latency
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        history_scores = [
            {"test_id": f"test_{i}", "faithfulness": 0.8, "relevancy": 0.8,
             "latency_ms": 10000}
            for i in range(10)
        ]
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            history_scores,
        )

        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        regressions = monitor.detect_regressions()
        lat_reg = [r for r in regressions if r.metric == "mean_latency_ms"]
        assert len(lat_reg) >= 1


# ---------------------------------------------------------------------------
# Weak spot tests
# ---------------------------------------------------------------------------

class TestWeakSpots:
    """Tests for weak spot detection."""

    def test_find_weak_spots(self, monitor_with_data):
        weak = monitor_with_data.find_weak_spots()
        assert isinstance(weak, list)
        assert all(isinstance(w, WeakSpot) for w in weak)

    def test_weak_agent_detected(self, monitor_with_data):
        weak = monitor_with_data.find_weak_spots()
        # workflow agent has low faithfulness (0.0 and 0.1)
        workflow_weak = [w for w in weak if w.name == "workflow" and w.metric == "faithfulness"]
        assert len(workflow_weak) >= 1

    def test_weak_spot_severity(self, monitor_with_data):
        weak = monitor_with_data.find_weak_spots()
        for w in weak:
            assert w.severity in ("warning", "critical")

    def test_weak_spot_to_dict(self):
        ws = WeakSpot(
            category="agent",
            name="workflow",
            metric="faithfulness",
            value=0.05,
            threshold=0.3,
            case_count=5,
            severity="critical",
        )
        d = ws.to_dict()
        assert d["category"] == "agent"
        assert d["value"] == 0.05

    def test_no_weak_spots_when_all_good(self, tmp_path, eval_dir):
        scores = [
            {"test_id": f"test_{i}", "language": "en", "agent_id": "safety",
             "skill_id": "emergency", "subdomain": "emergency",
             "faithfulness": 0.9, "relevancy": 0.9, "latency_ms": 5000}
            for i in range(10)
        ]
        _make_results_json(str(eval_dir / "results.json"), scores)
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        weak = monitor.find_weak_spots()
        # Should have no group-level weak spots (overall might still flag)
        group_weak = [w for w in weak if w.category != "overall"]
        assert len(group_weak) == 0

    def test_find_zero_score_cases(self, monitor_with_data):
        zeros = monitor_with_data.find_zero_score_cases()
        assert len(zeros) >= 2  # fr_safety_001 and en_workflow_001 have faith=0.0
        assert all(s.faithfulness == 0.0 for s in zeros)

    def test_high_latency_weak_spot(self, monitor_with_data):
        weak = monitor_with_data.find_weak_spots()
        lat_weak = [w for w in weak if w.metric == "latency"]
        # workflow has latency > 30000ms
        workflow_lat = [w for w in lat_weak if w.name == "workflow"]
        assert len(workflow_lat) >= 1


# ---------------------------------------------------------------------------
# Trend tests
# ---------------------------------------------------------------------------

class TestTrend:
    """Tests for score trend tracking."""

    def test_get_score_trend_empty(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        trend = monitor.get_score_trend()
        assert trend == []

    def test_get_score_trend_with_history(self, tmp_path, eval_dir, sample_scores):
        # Create current results
        _make_results_json(str(eval_dir / "results.json"), sample_scores)

        # Create history
        history_dir = eval_dir / "history"
        history_dir.mkdir()
        _make_results_csv(
            str(history_dir / "results_20260410_120000.csv"),
            sample_scores,
        )

        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        trend = monitor.get_score_trend()
        assert len(trend) >= 2  # history + current
        for point in trend:
            assert "faithfulness" in point
            assert "relevancy" in point
            assert "ragas_combined" in point


# ---------------------------------------------------------------------------
# Full report tests
# ---------------------------------------------------------------------------

class TestReport:
    """Tests for the comprehensive RAGAS report."""

    def test_get_report_with_data(self, monitor_with_data):
        report = monitor_with_data.get_report()
        assert report["has_data"] is True
        assert report["current_summary"] is not None
        assert "regressions" in report
        assert "weak_spots" in report
        assert "zero_score_cases" in report

    def test_get_report_no_data(self, tmp_path, eval_dir):
        monitor = RAGASMonitor(str(tmp_path), eval_dir="data/eval")
        report = monitor.get_report()
        assert report["has_data"] is False
        assert report["current_summary"] is None

    def test_report_zero_score_count(self, monitor_with_data):
        report = monitor_with_data.get_report()
        assert report["zero_score_cases"] >= 2
        assert len(report["zero_score_test_ids"]) >= 2
