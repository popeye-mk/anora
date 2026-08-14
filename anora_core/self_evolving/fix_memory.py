"""Fix Memory — persistent memory of all fixes Anora has made, with outcomes.

Every self-repair action is recorded here so Anora can:
- Learn from past fixes (what worked, what didn't)
- Avoid repeating failed approaches
- Search for similar past problems and their solutions
- Track success rates by category and model
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class FixOutcome:
    """Result of validating a fix after it was applied."""

    success: bool
    tests_before: int = 0
    tests_after: int = 0
    tests_broken: int = 0
    validation_method: str = "pytest"  # pytest, ragas, manual
    notes: str = ""
    timestamp: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FixOutcome":
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class FixRecord:
    """A single fix attempt with its context and outcome."""

    fix_id: str = ""
    timestamp: str = ""
    category: str = ""  # test_fix, skill_fix, agent_fix, config_fix, new_skill
    description: str = ""
    file_path: str = ""
    diff_summary: str = ""
    model_used: str = ""  # llama3.2:3b, qwen2.5-coder:7b, claude
    triggered_by: str = ""  # auto_diagnosis, user_request, test_failure
    outcome: Optional[FixOutcome] = None

    def __post_init__(self):
        if not self.fix_id:
            self.fix_id = str(uuid.uuid4())[:12]
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        # outcome is already a dict from asdict, but may be None
        return d

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "FixRecord":
        outcome_data = d.pop("outcome", None)
        record = cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})
        if outcome_data and isinstance(outcome_data, dict):
            record.outcome = FixOutcome.from_dict(outcome_data)
        return record

    @property
    def succeeded(self) -> bool:
        """Whether this fix was validated as successful."""
        return self.outcome is not None and self.outcome.success

    @property
    def embedding_text(self) -> str:
        """Text used for semantic search over fix history."""
        parts = [
            f"[{self.category}]",
            self.description,
            f"in {self.file_path}" if self.file_path else "",
            self.diff_summary,
        ]
        return " ".join(p for p in parts if p)


# ---------------------------------------------------------------------------
# FixMemory
# ---------------------------------------------------------------------------


class FixMemory:
    """Persistent memory of all fixes Anora has made, with outcomes.

    Usage::

        fm = FixMemory("data/self_evolving/fix_history.json")
        fix_id = fm.record_fix(FixRecord(
            category="test_fix",
            description="Fixed import error in test_skill_care.py",
            file_path="tests/test_skill_care.py",
            diff_summary="Changed 'from anora import X' to 'from anora_core import X'",
            model_used="qwen2.5-coder:7b",
            triggered_by="auto_diagnosis",
        ))
        fm.update_outcome(fix_id, FixOutcome(
            success=True,
            tests_before=4789,
            tests_after=4790,
            tests_broken=0,
        ))
    """

    def __init__(self, history_path: str = "data/self_evolving/fix_history.json"):
        self._path = history_path
        self._records: Optional[List[FixRecord]] = None

    # ------------------------------------------------------------------
    # CRUD operations
    # ------------------------------------------------------------------

    def record_fix(self, fix: FixRecord) -> str:
        """Record a new fix attempt. Returns the fix_id."""
        records = self._load()
        # Ensure unique ID
        if not fix.fix_id:
            fix.fix_id = str(uuid.uuid4())[:12]
        records.append(fix)
        self._save(records)
        _log.info("Recorded fix %s: %s", fix.fix_id, fix.description[:80])
        return fix.fix_id

    def update_outcome(self, fix_id: str, outcome: FixOutcome) -> bool:
        """Update a fix with its test/validation outcome.

        Returns True if the fix was found and updated.
        """
        records = self._load()
        for record in records:
            if record.fix_id == fix_id:
                record.outcome = outcome
                self._save(records)
                _log.info(
                    "Updated outcome for fix %s: success=%s",
                    fix_id, outcome.success,
                )
                return True
        _log.warning("Fix %s not found for outcome update", fix_id)
        return False

    def get_fix(self, fix_id: str) -> Optional[FixRecord]:
        """Retrieve a specific fix by ID."""
        records = self._load()
        for record in records:
            if record.fix_id == fix_id:
                return record
        return None

    def get_recent(self, limit: int = 20) -> List[FixRecord]:
        """Get most recent fixes, ordered newest first."""
        records = self._load()
        # Sort by timestamp descending
        sorted_records = sorted(
            records,
            key=lambda r: r.timestamp,
            reverse=True,
        )
        return sorted_records[:limit]

    def get_all(self) -> List[FixRecord]:
        """Return all fix records."""
        return list(self._load())

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search_similar_fixes(
        self,
        description: str,
        top_k: int = 5,
    ) -> List[FixRecord]:
        """Find past fixes similar to a described problem.

        Uses token overlap scoring (fast, no ML model needed).
        Phase 2+ can upgrade this to use FAISS embeddings.
        """
        if not description or not description.strip():
            return []

        records = self._load()
        if not records:
            return []

        query_tokens = set(description.lower().split())
        scored: List[tuple] = []

        for record in records:
            target_tokens = set(record.embedding_text.lower().split())
            if not target_tokens:
                continue
            overlap = len(query_tokens & target_tokens)
            if overlap == 0:
                continue
            # Jaccard-like score
            score = overlap / len(query_tokens | target_tokens)
            scored.append((score, record))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [r for _, r in scored[:top_k]]

    # ------------------------------------------------------------------
    # Statistics
    # ------------------------------------------------------------------

    def get_success_rate(self) -> Dict[str, float]:
        """Return success rates by category.

        Returns dict like: {"test_fix": 0.85, "skill_fix": 0.60, ...}
        """
        records = self._load()
        category_counts: Dict[str, Dict[str, int]] = {}

        for record in records:
            cat = record.category or "unknown"
            if cat not in category_counts:
                category_counts[cat] = {"total": 0, "success": 0}
            if record.outcome is not None:
                category_counts[cat]["total"] += 1
                if record.outcome.success:
                    category_counts[cat]["success"] += 1

        rates: Dict[str, float] = {}
        for cat, counts in category_counts.items():
            total = counts["total"]
            if total > 0:
                rates[cat] = counts["success"] / total
            else:
                rates[cat] = 0.0

        return rates

    def get_stats(self) -> Dict[str, Any]:
        """Overall fix statistics."""
        records = self._load()
        total = len(records)
        with_outcome = [r for r in records if r.outcome is not None]
        successful = [r for r in with_outcome if r.outcome.success]
        failed = [r for r in with_outcome if not r.outcome.success]
        pending = total - len(with_outcome)

        # Model usage
        model_counts: Dict[str, int] = {}
        for r in records:
            model = r.model_used or "unknown"
            model_counts[model] = model_counts.get(model, 0) + 1

        # Category counts
        category_counts: Dict[str, int] = {}
        for r in records:
            cat = r.category or "unknown"
            category_counts[cat] = category_counts.get(cat, 0) + 1

        return {
            "total_fixes": total,
            "successful": len(successful),
            "failed": len(failed),
            "pending_validation": pending,
            "success_rate": len(successful) / max(1, len(with_outcome)),
            "by_model": model_counts,
            "by_category": category_counts,
            "success_rates": self.get_success_rate(),
        }

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self) -> List[FixRecord]:
        """Load fix records from disk."""
        if self._records is not None:
            return self._records

        if not os.path.exists(self._path):
            self._records = []
            return self._records

        try:
            with open(self._path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._records = [FixRecord.from_dict(d) for d in data]
            else:
                self._records = []
        except Exception as exc:
            _log.warning("Failed to load fix history: %s", exc)
            self._records = []

        return self._records

    def _save(self, records: List[FixRecord]) -> bool:
        """Save fix records to disk."""
        self._records = records
        try:
            os.makedirs(os.path.dirname(self._path) or ".", exist_ok=True)
            data = [r.to_dict() for r in records]
            with open(self._path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            return True
        except Exception as exc:
            _log.error("Failed to save fix history: %s", exc)
            return False

    def clear(self) -> None:
        """Clear all fix records (for testing)."""
        self._records = []
        self._save([])
