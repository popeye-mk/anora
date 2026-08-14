"""RAGAS Monitor — tracks evaluation scores over time and detects regressions.

Reads eval results from ``data/eval/results.json`` and historical runs
from ``data/eval/history/``, computes trends, and flags regressions
when scores drop below thresholds or degrade significantly between runs.

Example::

    monitor = RAGASMonitor("/path/to/anora")
    report = monitor.get_current_scores()
    regressions = monitor.detect_regressions()
    weak = monitor.find_weak_spots()
"""

from __future__ import annotations

import csv
import json
import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class EvalScore:
    """Scores for a single eval case."""

    test_id: str
    language: str = ""
    agent_id: str = ""
    skill_id: str = ""
    subdomain: str = ""
    latency_ms: float = 0.0
    retrieval_hit: int = 0
    faithfulness: float = 0.0
    relevancy: float = 0.0
    tps: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "test_id": self.test_id,
            "language": self.language,
            "agent_id": self.agent_id,
            "skill_id": self.skill_id,
            "subdomain": self.subdomain,
            "latency_ms": self.latency_ms,
            "retrieval_hit": self.retrieval_hit,
            "faithfulness": self.faithfulness,
            "relevancy": self.relevancy,
            "tps": self.tps,
        }


@dataclass
class EvalSummary:
    """Aggregated evaluation metrics from a single run."""

    run_timestamp: str = ""
    mean_faithfulness: float = 0.0
    mean_relevancy: float = 0.0
    ragas_combined: float = 0.0
    mrr: float = 0.0
    routing_accuracy: str = ""
    mean_latency_ms: float = 0.0
    mean_tps: float = 0.0
    retrieval_hit_rate_pct: float = 0.0
    total_cases: int = 0
    passed: bool = False
    source_file: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "run_timestamp": self.run_timestamp,
            "mean_faithfulness": self.mean_faithfulness,
            "mean_relevancy": self.mean_relevancy,
            "ragas_combined": self.ragas_combined,
            "mrr": self.mrr,
            "routing_accuracy": self.routing_accuracy,
            "mean_latency_ms": round(self.mean_latency_ms, 1),
            "mean_tps": round(self.mean_tps, 1),
            "retrieval_hit_rate_pct": round(self.retrieval_hit_rate_pct, 1),
            "total_cases": self.total_cases,
            "passed": self.passed,
            "source_file": self.source_file,
        }


@dataclass
class WeakSpot:
    """An area where eval scores are consistently poor."""

    category: str  # "agent", "skill", "subdomain", "language"
    name: str  # e.g. "knowledge", "weather", "en"
    metric: str  # "faithfulness", "relevancy", "retrieval_hit", "latency"
    value: float  # Current metric value
    threshold: float  # Expected minimum
    case_count: int = 0  # Number of eval cases in this group
    severity: str = "warning"  # "warning" or "critical"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "category": self.category,
            "name": self.name,
            "metric": self.metric,
            "value": round(self.value, 4),
            "threshold": self.threshold,
            "case_count": self.case_count,
            "severity": self.severity,
        }


@dataclass
class ScoreRegression:
    """A detected regression between two eval runs."""

    metric: str  # "faithfulness", "relevancy", "ragas_combined", etc.
    previous_value: float
    current_value: float
    delta: float  # current - previous (negative = regression)
    delta_pct: float  # percentage change
    severity: str = "warning"  # "warning" or "critical"
    context: str = ""  # Additional context

    def to_dict(self) -> Dict[str, Any]:
        return {
            "metric": self.metric,
            "previous_value": round(self.previous_value, 4),
            "current_value": round(self.current_value, 4),
            "delta": round(self.delta, 4),
            "delta_pct": round(self.delta_pct, 2),
            "severity": self.severity,
            "context": self.context,
        }


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

# Minimum acceptable scores (below = weak spot)
_THRESHOLDS = {
    "faithfulness": 0.5,
    "relevancy": 0.6,
    "ragas_combined": 0.6,
    "retrieval_hit_rate_pct": 20.0,
    "mrr": 0.3,
}

# Regression detection: if a metric drops by more than this fraction
# of its previous value, flag it
_REGRESSION_THRESHOLD_PCT = 10.0  # 10% drop = warning
_REGRESSION_CRITICAL_PCT = 20.0  # 20% drop = critical

# Per-group thresholds (agent/skill/subdomain level)
_GROUP_THRESHOLDS = {
    "faithfulness": 0.3,
    "relevancy": 0.5,
}

# Latency threshold (ms) — above this is a weak spot
_LATENCY_THRESHOLD_MS = 30000.0


# ---------------------------------------------------------------------------
# RAGASMonitor
# ---------------------------------------------------------------------------


class RAGASMonitor:
    """Monitors RAGAS evaluation scores over time and detects regressions.

    Reads from:
    - ``data/eval/results.json`` — latest eval run
    - ``data/eval/results.csv`` — latest eval run (CSV format)
    - ``data/eval/history/*.csv`` — historical runs

    Usage::

        monitor = RAGASMonitor("/path/to/anora")
        scores = monitor.get_current_scores()
        summary = monitor.get_current_summary()
        regressions = monitor.detect_regressions()
        weak = monitor.find_weak_spots()
    """

    def __init__(
        self,
        project_root: str,
        eval_dir: str = "data/eval",
    ):
        self._project_root = str(project_root)
        self._eval_dir = os.path.join(self._project_root, eval_dir)
        self._results_json = os.path.join(self._eval_dir, "results.json")
        self._results_csv = os.path.join(self._eval_dir, "results.csv")
        self._history_dir = os.path.join(self._eval_dir, "history")

    # ------------------------------------------------------------------
    # Current scores
    # ------------------------------------------------------------------

    def get_current_scores(self) -> List[EvalScore]:
        """Load per-case scores from the latest eval run.

        Returns a list of EvalScore objects, one per eval case.
        """
        # Try JSON first (richer data)
        if os.path.exists(self._results_json):
            return self._load_scores_from_json(self._results_json)
        # Fall back to CSV
        if os.path.exists(self._results_csv):
            return self._load_scores_from_csv(self._results_csv)
        _log.warning("No eval results found in %s", self._eval_dir)
        return []

    def get_current_summary(self) -> Optional[EvalSummary]:
        """Load the summary from the latest eval run.

        Returns an EvalSummary or None if no results exist.
        """
        if os.path.exists(self._results_json):
            return self._load_summary_from_json(self._results_json)
        # Compute from CSV if JSON not available
        scores = self.get_current_scores()
        if scores:
            return self._compute_summary(scores, source="results.csv")
        return None

    # ------------------------------------------------------------------
    # Historical data
    # ------------------------------------------------------------------

    def get_history(self) -> List[EvalSummary]:
        """Load summaries from all historical eval runs.

        Returns a list of EvalSummary sorted by timestamp (oldest first).
        """
        summaries: List[EvalSummary] = []

        if not os.path.isdir(self._history_dir):
            return summaries

        for fname in sorted(os.listdir(self._history_dir)):
            fpath = os.path.join(self._history_dir, fname)
            if fname.endswith(".csv"):
                scores = self._load_scores_from_csv(fpath)
                if scores:
                    summary = self._compute_summary(scores, source=fname)
                    # Extract timestamp from filename: results_YYYYMMDD_HHMMSS.csv
                    ts_match = re.search(r"(\d{8}_\d{6})", fname)
                    if ts_match:
                        raw = ts_match.group(1)
                        summary.run_timestamp = (
                            f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}T"
                            f"{raw[9:11]}:{raw[11:13]}:{raw[13:15]}"
                        )
                    summaries.append(summary)

        return summaries

    def get_previous_summary(self) -> Optional[EvalSummary]:
        """Get the most recent historical summary (before current run).

        Returns the latest historical EvalSummary, or None.
        """
        history = self.get_history()
        return history[-1] if history else None

    # ------------------------------------------------------------------
    # Regression detection
    # ------------------------------------------------------------------

    def detect_regressions(self) -> List[ScoreRegression]:
        """Compare current scores against the previous run.

        Returns a list of ScoreRegression objects for any metrics
        that have degraded significantly.
        """
        current = self.get_current_summary()
        previous = self.get_previous_summary()

        if current is None:
            _log.warning("No current eval results — cannot detect regressions")
            return []
        if previous is None:
            _log.info("No historical eval data — skipping regression check")
            return []

        regressions: List[ScoreRegression] = []

        metrics = [
            ("mean_faithfulness", current.mean_faithfulness, previous.mean_faithfulness),
            ("mean_relevancy", current.mean_relevancy, previous.mean_relevancy),
            ("ragas_combined", current.ragas_combined, previous.ragas_combined),
            ("mrr", current.mrr, previous.mrr),
            ("retrieval_hit_rate_pct", current.retrieval_hit_rate_pct, previous.retrieval_hit_rate_pct),
        ]

        for metric_name, curr_val, prev_val in metrics:
            if prev_val == 0:
                continue  # Can't compute % change from zero

            delta = curr_val - prev_val
            delta_pct = (delta / prev_val) * 100

            if delta_pct < -_REGRESSION_CRITICAL_PCT:
                regressions.append(ScoreRegression(
                    metric=metric_name,
                    previous_value=prev_val,
                    current_value=curr_val,
                    delta=delta,
                    delta_pct=delta_pct,
                    severity="critical",
                    context=f"{metric_name} dropped {abs(delta_pct):.1f}% from {prev_val:.4f} to {curr_val:.4f}",
                ))
            elif delta_pct < -_REGRESSION_THRESHOLD_PCT:
                regressions.append(ScoreRegression(
                    metric=metric_name,
                    previous_value=prev_val,
                    current_value=curr_val,
                    delta=delta,
                    delta_pct=delta_pct,
                    severity="warning",
                    context=f"{metric_name} dropped {abs(delta_pct):.1f}% from {prev_val:.4f} to {curr_val:.4f}",
                ))

        # Check latency regression (increase is bad)
        if previous.mean_latency_ms > 0:
            lat_delta = current.mean_latency_ms - previous.mean_latency_ms
            lat_pct = (lat_delta / previous.mean_latency_ms) * 100
            if lat_pct > _REGRESSION_CRITICAL_PCT:
                regressions.append(ScoreRegression(
                    metric="mean_latency_ms",
                    previous_value=previous.mean_latency_ms,
                    current_value=current.mean_latency_ms,
                    delta=lat_delta,
                    delta_pct=lat_pct,
                    severity="critical",
                    context=f"Latency increased {lat_pct:.1f}% from {previous.mean_latency_ms:.0f}ms to {current.mean_latency_ms:.0f}ms",
                ))
            elif lat_pct > _REGRESSION_THRESHOLD_PCT:
                regressions.append(ScoreRegression(
                    metric="mean_latency_ms",
                    previous_value=previous.mean_latency_ms,
                    current_value=current.mean_latency_ms,
                    delta=lat_delta,
                    delta_pct=lat_pct,
                    severity="warning",
                    context=f"Latency increased {lat_pct:.1f}% from {previous.mean_latency_ms:.0f}ms to {current.mean_latency_ms:.0f}ms",
                ))

        return regressions

    # ------------------------------------------------------------------
    # Weak spot analysis
    # ------------------------------------------------------------------

    def find_weak_spots(
        self,
        scores: Optional[List[EvalScore]] = None,
    ) -> List[WeakSpot]:
        """Identify areas where eval scores are consistently poor.

        Analyzes scores grouped by agent, skill, subdomain, and language
        to find groups that fall below acceptable thresholds.

        Args:
            scores: Optional pre-loaded scores. If None, loads current.

        Returns:
            List of WeakSpot objects sorted by severity.
        """
        if scores is None:
            scores = self.get_current_scores()
        if not scores:
            return []

        weak_spots: List[WeakSpot] = []

        # Check overall summary thresholds
        summary = self._compute_summary(scores, source="analysis")
        for metric, threshold in _THRESHOLDS.items():
            value = getattr(summary, metric, None)
            if value is not None and value < threshold:
                severity = "critical" if value < threshold * 0.5 else "warning"
                weak_spots.append(WeakSpot(
                    category="overall",
                    name="all",
                    metric=metric,
                    value=value,
                    threshold=threshold,
                    case_count=len(scores),
                    severity=severity,
                ))

        # Group by agent, skill, subdomain, language
        for group_key in ("agent_id", "skill_id", "subdomain", "language"):
            groups: Dict[str, List[EvalScore]] = {}
            for s in scores:
                key = getattr(s, group_key, "") or "unknown"
                groups.setdefault(key, []).append(s)

            category = group_key.replace("_id", "")
            for name, group_scores in groups.items():
                if not name or name == "unknown":
                    continue
                if len(group_scores) < 2:
                    continue  # Need at least 2 cases for meaningful analysis

                # Check faithfulness
                faith_vals = [s.faithfulness for s in group_scores]
                mean_faith = sum(faith_vals) / len(faith_vals)
                if mean_faith < _GROUP_THRESHOLDS["faithfulness"]:
                    severity = "critical" if mean_faith < 0.1 else "warning"
                    weak_spots.append(WeakSpot(
                        category=category,
                        name=name,
                        metric="faithfulness",
                        value=mean_faith,
                        threshold=_GROUP_THRESHOLDS["faithfulness"],
                        case_count=len(group_scores),
                        severity=severity,
                    ))

                # Check relevancy
                rel_vals = [s.relevancy for s in group_scores]
                mean_rel = sum(rel_vals) / len(rel_vals)
                if mean_rel < _GROUP_THRESHOLDS["relevancy"]:
                    severity = "critical" if mean_rel < 0.2 else "warning"
                    weak_spots.append(WeakSpot(
                        category=category,
                        name=name,
                        metric="relevancy",
                        value=mean_rel,
                        threshold=_GROUP_THRESHOLDS["relevancy"],
                        case_count=len(group_scores),
                        severity=severity,
                    ))

                # Check latency
                lat_vals = [s.latency_ms for s in group_scores]
                mean_lat = sum(lat_vals) / len(lat_vals)
                if mean_lat > _LATENCY_THRESHOLD_MS:
                    severity = "critical" if mean_lat > _LATENCY_THRESHOLD_MS * 2 else "warning"
                    weak_spots.append(WeakSpot(
                        category=category,
                        name=name,
                        metric="latency",
                        value=mean_lat,
                        threshold=_LATENCY_THRESHOLD_MS,
                        case_count=len(group_scores),
                        severity=severity,
                    ))

        # Sort: critical first, then by value (worst first)
        weak_spots.sort(key=lambda w: (0 if w.severity == "critical" else 1, w.value))
        return weak_spots

    def find_zero_score_cases(
        self,
        scores: Optional[List[EvalScore]] = None,
    ) -> List[EvalScore]:
        """Find eval cases with zero faithfulness (complete failures).

        These are the most actionable — they indicate the answer was
        completely wrong or the skill returned an error.
        """
        if scores is None:
            scores = self.get_current_scores()
        return [s for s in scores if s.faithfulness == 0.0]

    # ------------------------------------------------------------------
    # Trend analysis
    # ------------------------------------------------------------------

    def get_score_trend(self) -> List[Dict[str, Any]]:
        """Get the trend of key metrics across all historical runs.

        Returns a list of dicts with timestamp and metric values,
        suitable for plotting or analysis.
        """
        history = self.get_history()
        current = self.get_current_summary()

        trend: List[Dict[str, Any]] = []
        for summary in history:
            trend.append({
                "timestamp": summary.run_timestamp,
                "faithfulness": summary.mean_faithfulness,
                "relevancy": summary.mean_relevancy,
                "ragas_combined": summary.ragas_combined,
                "mrr": summary.mrr,
                "latency_ms": summary.mean_latency_ms,
                "total_cases": summary.total_cases,
                "source": summary.source_file,
            })

        if current:
            trend.append({
                "timestamp": current.run_timestamp,
                "faithfulness": current.mean_faithfulness,
                "relevancy": current.mean_relevancy,
                "ragas_combined": current.ragas_combined,
                "mrr": current.mrr,
                "latency_ms": current.mean_latency_ms,
                "total_cases": current.total_cases,
                "source": "current",
            })

        return trend

    # ------------------------------------------------------------------
    # Full report
    # ------------------------------------------------------------------

    def get_report(self) -> Dict[str, Any]:
        """Generate a comprehensive RAGAS monitoring report.

        Returns a dict with current scores, regressions, weak spots,
        and trend data.
        """
        current = self.get_current_summary()
        scores = self.get_current_scores()
        regressions = self.detect_regressions()
        weak_spots = self.find_weak_spots(scores)
        zero_cases = self.find_zero_score_cases(scores)
        trend = self.get_score_trend()

        return {
            "has_data": current is not None,
            "current_summary": current.to_dict() if current else None,
            "regressions": [r.to_dict() for r in regressions],
            "regression_count": len(regressions),
            "critical_regressions": len([r for r in regressions if r.severity == "critical"]),
            "weak_spots": [w.to_dict() for w in weak_spots],
            "weak_spot_count": len(weak_spots),
            "zero_score_cases": len(zero_cases),
            "zero_score_test_ids": [s.test_id for s in zero_cases[:20]],
            "trend_points": len(trend),
            "trend": trend,
        }

    # ------------------------------------------------------------------
    # Internal: loading
    # ------------------------------------------------------------------

    def _load_scores_from_json(self, path: str) -> List[EvalScore]:
        """Load per-case scores from a results.json file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            _log.warning("Failed to load %s: %s", path, exc)
            return []

        results = data.get("results", [])
        scores: List[EvalScore] = []
        for r in results:
            scores.append(EvalScore(
                test_id=r.get("test_id", ""),
                language=r.get("language", ""),
                agent_id=r.get("agent_id", ""),
                skill_id=r.get("skill_id", ""),
                subdomain=r.get("subdomain", ""),
                latency_ms=float(r.get("latency_ms", 0)),
                retrieval_hit=int(r.get("retrieval_hit", 0)),
                faithfulness=float(r.get("faithfulness", 0)),
                relevancy=float(r.get("relevancy", 0)),
                tps=float(r.get("tps", 0)),
            ))
        return scores

    def _load_summary_from_json(self, path: str) -> Optional[EvalSummary]:
        """Load the summary section from a results.json file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            _log.warning("Failed to load %s: %s", path, exc)
            return None

        meta = data.get("metadata", {})
        summary_data = meta.get("summary", {})
        if not summary_data:
            return None

        return EvalSummary(
            run_timestamp=meta.get("run_timestamp", ""),
            mean_faithfulness=float(summary_data.get("mean_faithfulness", 0)),
            mean_relevancy=float(summary_data.get("mean_relevancy", 0)),
            ragas_combined=float(summary_data.get("ragas_combined", 0)),
            mrr=float(summary_data.get("mrr", 0)),
            routing_accuracy=str(summary_data.get("routing_accuracy", "")),
            mean_latency_ms=float(summary_data.get("mean_latency_ms", 0)),
            mean_tps=float(summary_data.get("mean_tps", 0)),
            retrieval_hit_rate_pct=float(summary_data.get("retrieval_hit_rate_pct", 0)),
            total_cases=int(summary_data.get("total_cases", 0)),
            passed=bool(summary_data.get("passed", False)),
            source_file=os.path.basename(path),
        )

    def _load_scores_from_csv(self, path: str) -> List[EvalScore]:
        """Load per-case scores from a results CSV file."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                scores: List[EvalScore] = []
                for row in reader:
                    scores.append(EvalScore(
                        test_id=row.get("test_id", ""),
                        language=row.get("language", ""),
                        agent_id=row.get("agent_id", ""),
                        skill_id=row.get("skill_id", ""),
                        subdomain=row.get("subdomain", ""),
                        latency_ms=float(row.get("latency_ms", 0)),
                        retrieval_hit=int(row.get("retrieval_hit", 0)),
                        faithfulness=float(row.get("faithfulness", 0)),
                        relevancy=float(row.get("relevancy", 0)),
                        tps=float(row.get("tps", 0)),
                    ))
                return scores
        except Exception as exc:
            _log.warning("Failed to load CSV %s: %s", path, exc)
            return []

    def _compute_summary(
        self,
        scores: List[EvalScore],
        source: str = "",
    ) -> EvalSummary:
        """Compute aggregate summary from a list of EvalScore objects."""
        if not scores:
            return EvalSummary(source_file=source)

        n = len(scores)
        faith_vals = [s.faithfulness for s in scores]
        rel_vals = [s.relevancy for s in scores]
        lat_vals = [s.latency_ms for s in scores]
        tps_vals = [s.tps for s in scores if s.tps > 0]
        hits = [s.retrieval_hit for s in scores]

        mean_faith = sum(faith_vals) / n
        mean_rel = sum(rel_vals) / n
        ragas_combined = (mean_faith + mean_rel) / 2.0

        return EvalSummary(
            mean_faithfulness=round(mean_faith, 4),
            mean_relevancy=round(mean_rel, 4),
            ragas_combined=round(ragas_combined, 4),
            mean_latency_ms=round(sum(lat_vals) / n, 1) if lat_vals else 0.0,
            mean_tps=round(sum(tps_vals) / len(tps_vals), 1) if tps_vals else 0.0,
            retrieval_hit_rate_pct=round(sum(hits) / n * 100, 1) if hits else 0.0,
            total_cases=n,
            passed=ragas_combined > 0.8,
            source_file=source,
        )
