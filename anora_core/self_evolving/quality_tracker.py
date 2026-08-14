"""Quality Tracker — tracks Anora's response quality over time.

Monitors faithfulness, relevancy, routing accuracy, confidence failures,
and skill errors. Feeds failures into DiagnosisEngine as actionable issues
so the nightly evolution cycle can automatically target weak areas.

Example::

    tracker = QualityTracker()
    tracker.record_response(
        query="What is the capital of Belgium?",
        agent_id="knowledge",
        answer="Brussels",
        context=["Brussels is the capital of Belgium."],
        faith_score=0.95,
        rel_score=0.90,
    )

    weak = tracker.get_weak_agents(threshold=0.30)
    issues = tracker.generate_issues()
    trend = tracker.get_weekly_trend()

Config keys (anora_config.json):
    quality_tracker_enabled           – bool, default True
    quality_tracker_faith_threshold   – float, default 0.30
    quality_tracker_max_log_entries   – int, default 10000
"""

from __future__ import annotations

import json
import logging
import os
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ResponseRecord:
    """A single logged response with quality scores."""

    timestamp: str = ""
    query: str = ""
    agent_id: str = ""
    answer: str = ""
    context_count: int = 0
    faith_score: float = 0.0
    rel_score: float = 0.0
    routing_correct: Optional[bool] = None
    confidence_failure: bool = False
    skill_error: bool = False

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "ResponseRecord":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class AgentQuality:
    """Quality summary for a single agent."""

    agent_id: str = ""
    total_responses: int = 0
    mean_faith: float = 0.0
    mean_rel: float = 0.0
    confidence_failures: int = 0
    skill_errors: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QueryRecord:
    """A query with its quality scores for worst-query analysis."""

    query: str = ""
    agent_id: str = ""
    faith_score: float = 0.0
    rel_score: float = 0.0
    timestamp: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class QualityTrend:
    """Quality trend over a time period."""

    period_days: int = 7
    daily_faith: List[float] = field(default_factory=list)
    daily_rel: List[float] = field(default_factory=list)
    daily_dates: List[str] = field(default_factory=list)
    overall_faith_trend: str = ""  # "improving", "declining", "stable"
    overall_rel_trend: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# QualityTracker
# ---------------------------------------------------------------------------


class QualityTracker:
    """Tracks Anora's response quality over time and feeds failures
    into DiagnosisEngine as actionable issues.

    Quality dimensions:
    - Faithfulness: answer grounded in retrieved context?
    - Relevancy: answer actually answers the question?
    - Routing accuracy: did the right agent handle it?
    - Confidence failures: how many 'I don't know' responses?
    - Skill errors: how many skill crashes / empty responses?

    Args:
        log_path: Path to the quality log JSON file.
        enabled: Whether tracking is active.
        faith_threshold: Threshold below which an agent is "weak".
        max_entries: Maximum log entries before pruning.
    """

    def __init__(
        self,
        log_path: str = "data/self_evolving/quality_log.json",
        enabled: bool = True,
        faith_threshold: float = 0.30,
        max_entries: int = 10000,
    ):
        self._log_path = log_path
        self._enabled = enabled
        self._faith_threshold = faith_threshold
        self._max_entries = max_entries
        self._records: Optional[List[ResponseRecord]] = None

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    @classmethod
    def from_config(cls, config: Dict[str, Any], **overrides) -> "QualityTracker":
        """Create from anora_config.json settings."""
        return cls(
            enabled=overrides.get(
                "enabled",
                config.get("quality_tracker_enabled", True),
            ),
            faith_threshold=overrides.get(
                "faith_threshold",
                config.get("quality_tracker_faith_threshold", 0.30),
            ),
            max_entries=overrides.get(
                "max_entries",
                config.get("quality_tracker_max_log_entries", 10000),
            ),
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    # ------------------------------------------------------------------
    # Recording
    # ------------------------------------------------------------------

    def record_response(
        self,
        query: str,
        agent_id: str,
        answer: str,
        context: Optional[List[str]] = None,
        faith_score: float = 0.0,
        rel_score: float = 0.0,
        routing_correct: Optional[bool] = None,
        confidence_failure: bool = False,
        skill_error: bool = False,
    ) -> None:
        """Log a response with its quality scores."""
        if not self._enabled:
            return

        record = ResponseRecord(
            query=query[:500],
            agent_id=agent_id,
            answer=answer[:1000],
            context_count=len(context) if context else 0,
            faith_score=faith_score,
            rel_score=rel_score,
            routing_correct=routing_correct,
            confidence_failure=confidence_failure,
            skill_error=skill_error,
        )

        records = self._load_records()
        records.append(record)

        # Prune if over limit
        if len(records) > self._max_entries:
            records = records[-self._max_entries:]

        self._records = records
        self._save_records(records)

    # ------------------------------------------------------------------
    # Analysis
    # ------------------------------------------------------------------

    def get_weak_agents(self, threshold: Optional[float] = None) -> List[AgentQuality]:
        """Return agents with faith score below threshold."""
        threshold = threshold or self._faith_threshold
        agent_stats = self._compute_agent_stats()

        weak = [
            aq for aq in agent_stats.values()
            if aq.mean_faith < threshold and aq.total_responses >= 3
        ]
        return sorted(weak, key=lambda a: a.mean_faith)

    def get_worst_queries(self, n: int = 10) -> List[QueryRecord]:
        """Return the n lowest-faith queries."""
        records = self._load_records()
        scored = [
            QueryRecord(
                query=r.query,
                agent_id=r.agent_id,
                faith_score=r.faith_score,
                rel_score=r.rel_score,
                timestamp=r.timestamp,
            )
            for r in records
            if r.faith_score >= 0
        ]
        scored.sort(key=lambda q: q.faith_score)
        return scored[:n]

    def generate_issues(self) -> List:
        """Convert quality data into actionable Issues for DiagnosisEngine.

        Returns a list of Issue-like objects (dicts with issue fields) that
        can be processed by RepairEngine.
        """
        from anora_core.self_evolving.diagnosis import Issue

        issues: List[Issue] = []
        agent_stats = self._compute_agent_stats()

        # Weak agent issues
        for agent_id, aq in agent_stats.items():
            if aq.total_responses < 3:
                continue
            if aq.mean_faith < self._faith_threshold:
                issues.append(Issue(
                    issue_id=f"quality_faith_{agent_id}",
                    category="weak_score",
                    severity="warning",
                    summary=(
                        f"{agent_id} agent faith={aq.mean_faith:.3f}: "
                        f"below threshold {self._faith_threshold}"
                    ),
                    details=(
                        f"Agent '{agent_id}' has mean faithfulness score "
                        f"{aq.mean_faith:.3f} over {aq.total_responses} responses. "
                        f"This is below the threshold of {self._faith_threshold}. "
                        f"FAISS seeding or retrieval may need improvement."
                    ),
                    module_name=agent_id,
                    suggested_action=(
                        f"Check FAISS seeds for {agent_id} agent. "
                        f"Add more knowledge seeds or improve retrieval."
                    ),
                ))

        # Routing error issues
        records = self._load_records()
        routing_errors = [r for r in records if r.routing_correct is False]
        total_routed = [r for r in records if r.routing_correct is not None]
        if total_routed and len(routing_errors) / len(total_routed) > 0.20:
            misroute_pct = len(routing_errors) / len(total_routed) * 100
            issues.append(Issue(
                issue_id="quality_routing_errors",
                category="routing_error",
                severity="warning",
                summary=f"routing: {misroute_pct:.0f}% misroute rate",
                details=(
                    f"{len(routing_errors)} out of {len(total_routed)} "
                    f"responses were misrouted ({misroute_pct:.1f}%). "
                    f"NL/FR aliases may be missing or intent classification "
                    f"may need tuning."
                ),
                suggested_action="Add missing NL/FR aliases to skills.",
            ))

        # Confidence failure issues
        conf_failures = [r for r in records if r.confidence_failure]
        if len(conf_failures) > 10:
            issues.append(Issue(
                issue_id="quality_confidence_failures",
                category="confidence_failure",
                severity="info",
                summary=f"{len(conf_failures)} confidence failures logged",
                details=(
                    f"Anora said 'I don't know' {len(conf_failures)} times. "
                    f"This may indicate missing knowledge seeds or weak retrieval."
                ),
                suggested_action="Review confidence failure log and add knowledge seeds.",
            ))

        return issues

    def get_weekly_trend(self) -> QualityTrend:
        """Return faith/relevancy trend over last 7 days."""
        records = self._load_records()
        now = datetime.now(timezone.utc)
        trend = QualityTrend(period_days=7)

        for day_offset in range(6, -1, -1):
            day = now - timedelta(days=day_offset)
            day_str = day.strftime("%Y-%m-%d")
            trend.daily_dates.append(day_str)

            day_records = [
                r for r in records
                if r.timestamp.startswith(day_str)
            ]

            if day_records:
                faith_scores = [r.faith_score for r in day_records]
                rel_scores = [r.rel_score for r in day_records]
                trend.daily_faith.append(
                    sum(faith_scores) / len(faith_scores)
                )
                trend.daily_rel.append(
                    sum(rel_scores) / len(rel_scores)
                )
            else:
                trend.daily_faith.append(0.0)
                trend.daily_rel.append(0.0)

        # Determine trend direction
        trend.overall_faith_trend = self._compute_trend_direction(trend.daily_faith)
        trend.overall_rel_trend = self._compute_trend_direction(trend.daily_rel)

        return trend

    def get_summary(self) -> Dict[str, Any]:
        """Get overall quality summary."""
        records = self._load_records()
        if not records:
            return {
                "total_responses": 0,
                "mean_faith": 0.0,
                "mean_rel": 0.0,
                "confidence_failures": 0,
                "skill_errors": 0,
                "weak_agents": 0,
            }

        faith_scores = [r.faith_score for r in records]
        rel_scores = [r.rel_score for r in records]

        return {
            "total_responses": len(records),
            "mean_faith": sum(faith_scores) / len(faith_scores),
            "mean_rel": sum(rel_scores) / len(rel_scores),
            "confidence_failures": sum(1 for r in records if r.confidence_failure),
            "skill_errors": sum(1 for r in records if r.skill_error),
            "weak_agents": len(self.get_weak_agents()),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _compute_agent_stats(self) -> Dict[str, AgentQuality]:
        """Compute per-agent quality statistics."""
        records = self._load_records()
        by_agent: Dict[str, List[ResponseRecord]] = defaultdict(list)
        for r in records:
            if r.agent_id:
                by_agent[r.agent_id].append(r)

        stats: Dict[str, AgentQuality] = {}
        for agent_id, agent_records in by_agent.items():
            faith_scores = [r.faith_score for r in agent_records]
            rel_scores = [r.rel_score for r in agent_records]
            stats[agent_id] = AgentQuality(
                agent_id=agent_id,
                total_responses=len(agent_records),
                mean_faith=(
                    sum(faith_scores) / len(faith_scores) if faith_scores else 0.0
                ),
                mean_rel=(
                    sum(rel_scores) / len(rel_scores) if rel_scores else 0.0
                ),
                confidence_failures=sum(
                    1 for r in agent_records if r.confidence_failure
                ),
                skill_errors=sum(
                    1 for r in agent_records if r.skill_error
                ),
            )
        return stats

    @staticmethod
    def _compute_trend_direction(values: List[float]) -> str:
        """Determine if a series of values is improving, declining, or stable."""
        non_zero = [v for v in values if v > 0]
        if len(non_zero) < 2:
            return "stable"

        first_half = non_zero[: len(non_zero) // 2]
        second_half = non_zero[len(non_zero) // 2:]

        avg_first = sum(first_half) / len(first_half)
        avg_second = sum(second_half) / len(second_half)

        diff = avg_second - avg_first
        if diff > 0.05:
            return "improving"
        elif diff < -0.05:
            return "declining"
        return "stable"

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load_records(self) -> List[ResponseRecord]:
        """Load records from disk (cached)."""
        if self._records is not None:
            return self._records

        try:
            if os.path.isfile(self._log_path):
                with open(self._log_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, list):
                    self._records = [ResponseRecord.from_dict(d) for d in data]
                    return self._records
        except Exception as exc:
            _log.warning("Failed to load quality log: %s", exc)

        self._records = []
        return self._records

    def _save_records(self, records: List[ResponseRecord]) -> None:
        """Persist records to disk."""
        try:
            os.makedirs(os.path.dirname(self._log_path), exist_ok=True)
            with open(self._log_path, "w", encoding="utf-8") as f:
                json.dump(
                    [r.to_dict() for r in records],
                    f,
                    indent=2,
                    ensure_ascii=False,
                )
        except Exception as exc:
            _log.warning("Failed to save quality log: %s", exc)

    def save(self) -> None:
        """Explicitly persist current records to disk."""
        records = self._load_records()
        self._save_records(records)

    def clear_cache(self) -> None:
        """Clear the in-memory cache, forcing reload from disk."""
        self._records = None
