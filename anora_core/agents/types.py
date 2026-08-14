"""
Agent data types — request envelope and result models.

These are plain dataclasses with no domain logic so they can be imported
by any module without circular dependencies.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# Agent result status
# ---------------------------------------------------------------------------

class AgentStatus(Enum):
    """Outcome status of an agent invocation."""
    SUCCESS = "success"
    DECLINED = "declined"       # agent chose not to handle this request
    PARTIAL = "partial"         # agent produced a partial/low-confidence answer
    ERROR = "error"             # agent failed


# ---------------------------------------------------------------------------
# Request envelope
# ---------------------------------------------------------------------------

@dataclass
class AgentContext:
    """Immutable-ish request envelope shared between coordinator and agents.

    The coordinator builds this once per user turn and passes it into every
    agent that is asked to participate.

    Attributes
    ----------
    request_id : str
        Unique identifier for this request, generated automatically.
        Used for cross-system correlation and log matching.
    timestamp : str
        ISO-8601 UTC timestamp when this context was created.
    user_text : str
        Raw user input.
    normalized_query : str
        Lowercased / stripped form used for matching and scoring.
    language : str
        Detected or configured response language (e.g. ``"english"``).
    session_id : str
        Opaque identifier for the current session.
    session_turns : list[dict]
        Last N conversation turns (dicts with ``role`` and ``text`` keys).
    profile_snapshot : dict
        Frozen copy of relevant user-profile fields.
    memory_snippets : list[str]
        Top semantic-memory results relevant to this query.
    tool_permissions : dict[str, bool]
        Map of capability flags the coordinator grants for this turn
        (e.g. ``{"web_search": True, "write_memory": False}``).
    trace : AgentTrace
        Mutable trace object for observability (agents append to it).
    extra : dict
        Escape hatch for domain-specific data that doesn't have a
        dedicated field yet.
    """

    user_text: str
    normalized_query: str = ""
    language: str = "english"
    request_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
    )
    session_id: str = ""
    session_turns: List[Dict[str, str]] = field(default_factory=list)
    profile_snapshot: Dict[str, Any] = field(default_factory=dict)
    memory_snippets: List[str] = field(default_factory=list)
    tool_permissions: Dict[str, bool] = field(default_factory=dict)
    trace: "AgentTrace" = field(default_factory=lambda: AgentTrace())
    extra: Dict[str, Any] = field(default_factory=dict)

    # -- validation --------------------------------------------------------

    def validate(self) -> List[str]:
        """Check that the envelope is well-formed.

        Returns a list of error strings.  An empty list means the context
        is valid.  The coordinator should call this before dispatching to
        agents.
        """
        errors: List[str] = []
        if not self.user_text or not self.user_text.strip():
            errors.append("user_text is empty")
        if not self.request_id:
            errors.append("request_id is missing")
        if not self.language:
            errors.append("language is missing")
        if not isinstance(self.tool_permissions, dict):
            errors.append("tool_permissions must be a dict")
        if not isinstance(self.session_turns, list):
            errors.append("session_turns must be a list")
        if not isinstance(self.memory_snippets, list):
            errors.append("memory_snippets must be a list")
        return errors


# ---------------------------------------------------------------------------
# Agent result
# ---------------------------------------------------------------------------

@dataclass
class AgentResult:
    """Structured response returned by an agent to the coordinator.

    Attributes
    ----------
    status : AgentStatus
        Outcome of the agent invocation.
    body : str
        Human-readable response text (may be empty on DECLINED / ERROR).
    confidence : float
        Agent's self-assessed confidence in the result (0.0 – 1.0).
    sources : list[str]
        Tags indicating where information came from
        (e.g. ``["memory"]``, ``["belgium-kb"]``, ``["web"]``).
    data : dict
        Structured payload for downstream agents or the coordinator.
    error_message : str
        Explanation when ``status`` is ERROR.
    agent_name : str
        Name of the agent that produced this result (set automatically
        by AgentContract.execute).
    """

    status: AgentStatus = AgentStatus.SUCCESS
    body: str = ""
    confidence: float = 1.0
    sources: List[str] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)
    error_message: str = ""
    agent_name: str = ""

    # -- convenience constructors ------------------------------------------

    @classmethod
    def success(cls, body: str, *, confidence: float = 1.0,
                sources: Optional[List[str]] = None,
                data: Optional[Dict[str, Any]] = None) -> "AgentResult":
        return cls(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=confidence,
            sources=sources or [],
            data=data or {},
        )

    @classmethod
    def declined(cls, reason: str = "") -> "AgentResult":
        return cls(status=AgentStatus.DECLINED, body=reason)

    @classmethod
    def error(cls, message: str) -> "AgentResult":
        return cls(status=AgentStatus.ERROR, error_message=message)


# ---------------------------------------------------------------------------
# Trace — observability record for a single turn
# ---------------------------------------------------------------------------

@dataclass
class _TraceEntry:
    """Single log line in an agent trace."""
    agent: str
    phase: str          # "can_handle" | "plan" | "execute" | "explain"
    elapsed_ms: float
    detail: str = ""


@dataclass
class AgentTrace:
    """Collects timing and routing decisions for one user turn.

    The coordinator creates one ``AgentTrace`` per turn and attaches it to
    the ``AgentContext``.  Agents append to it via ``record()``.
    """

    turn_id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    entries: List[_TraceEntry] = field(default_factory=list)

    def record(self, agent: str, phase: str, elapsed_ms: float,
               detail: str = "") -> None:
        self.entries.append(_TraceEntry(
            agent=agent, phase=phase,
            elapsed_ms=elapsed_ms, detail=detail,
        ))

    def summary(self) -> List[Dict[str, Any]]:
        """Return a JSON-serialisable list of trace entries."""
        return [
            {"agent": e.agent, "phase": e.phase,
             "elapsed_ms": round(e.elapsed_ms, 2), "detail": e.detail}
            for e in self.entries
        ]

    @property
    def total_elapsed_ms(self) -> float:
        """Sum of all recorded phase durations."""
        return round(sum(e.elapsed_ms for e in self.entries), 2)

    @property
    def agents_invoked(self) -> List[str]:
        """Distinct agent names that appear in the trace (preserving order)."""
        seen: set[str] = set()
        out: List[str] = []
        for e in self.entries:
            if e.agent not in seen:
                seen.add(e.agent)
                out.append(e.agent)
        return out
