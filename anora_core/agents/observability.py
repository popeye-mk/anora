"""Agent observability — structured trace logging for multi-agent routing.

Provides ``emit_trace()`` which writes a single JSON log line after each
coordinator routing decision.  The log records:

* which agents were invoked
* why each was selected or skipped (from trace detail)
* per-phase and total latency
* which sources the final result used
* the outcome status and confidence

Log output
----------
Writes to a rotating file at ``<ANORA_REPORT_DIR>/anora_agents.log``
(default ``V:\\report``).  Lines are JSON objects, one per coordinator
turn, for easy machine parsing and dashboarding.

Usage::

    from anora_core.agents.observability import emit_trace

    result = coordinator.route(ctx)
    emit_trace(ctx, result)          # single-agent
    emit_trace(ctx, results)         # multi-agent (list)
"""

from __future__ import annotations

import json
import logging
import logging.handlers
import os
from typing import Dict, List, Optional, Sequence, Union

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_REPORT_DIR = os.environ.get(
    "ANORA_REPORT_DIR",
    os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "reports"),
)
os.makedirs(_REPORT_DIR, exist_ok=True)

_agent_logger = logging.getLogger("anora.agents")
_agent_logger.setLevel(logging.DEBUG)

# Avoid duplicate handlers when module is reloaded during tests.
if not _agent_logger.handlers:
    _agent_handler = logging.handlers.RotatingFileHandler(
        os.path.join(_REPORT_DIR, "anora_agents.log"),
        maxBytes=2 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8",
    )
    _agent_handler.setFormatter(
        logging.Formatter("%(asctime)s %(message)s", datefmt="%Y-%m-%d %H:%M:%S"),
    )
    _agent_logger.addHandler(_agent_handler)


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def emit_trace(
    ctx: AgentContext,
    result: Union[AgentResult, Sequence[AgentResult]],
    *,
    routing_strategy: str = "route",
) -> Dict:
    """Write a structured trace log entry after a coordinator turn.

    Parameters
    ----------
    ctx : AgentContext
        The request context (carries the ``AgentTrace``).
    result : AgentResult | list[AgentResult]
        The routing outcome — a single result for ``route()`` or a list
        for ``route_sequential()`` / ``route_multi()``.
    routing_strategy : str
        Name of the strategy used (``"route"``, ``"route_sequential"``,
        ``"route_multi"``).  Written into the log for filtering.

    Returns
    -------
    dict
        The log record that was emitted (useful for tests).
    """
    trace = ctx.trace
    results = result if isinstance(result, (list, tuple)) else [result]

    record = _build_record(ctx, results, routing_strategy)
    line = json.dumps(record, ensure_ascii=False, default=str)
    _agent_logger.info(line)
    return record


def format_trace_summary(ctx: AgentContext) -> str:
    """Return a compact human-readable summary of the trace.

    Intended for debug consoles or interactive diagnostics, not for
    machine parsing.  Example output::

        [turn abc123] coordinator→select_candidates(1.2ms) →
        knowledge_agent→can_handle(0.1ms) → knowledge_agent→execute(42.3ms)
        total=43.6ms
    """
    trace = ctx.trace
    parts = []
    for entry in trace.summary():
        tag = f"{entry['agent']}→{entry['phase']}({entry['elapsed_ms']}ms)"
        if entry["detail"]:
            tag += f" [{entry['detail']}]"
        parts.append(tag)
    chain = " → ".join(parts) if parts else "(empty)"
    return f"[turn {trace.turn_id}] {chain} total={trace.total_elapsed_ms}ms"


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------

def _build_record(
    ctx: AgentContext,
    results: Sequence[AgentResult],
    strategy: str,
) -> Dict:
    """Assemble the JSON-serialisable log record."""
    trace = ctx.trace

    # Collect source tags from all results.
    all_sources: List[str] = []
    for r in results:
        all_sources.extend(r.sources)
    # Deduplicate while preserving order.
    seen: set[str] = set()
    unique_sources: List[str] = []
    for s in all_sources:
        if s not in seen:
            seen.add(s)
            unique_sources.append(s)

    # Primary result status (first non-DECLINED, or the only one).
    primary = _primary_result(results)

    return {
        "request_id": ctx.request_id,
        "turn_id": trace.turn_id,
        "strategy": strategy,
        "agents_invoked": trace.agents_invoked,
        "status": primary.status.value if primary else "none",
        "confidence": primary.confidence if primary else 0.0,
        "sources": unique_sources,
        "total_ms": trace.total_elapsed_ms,
        "phases": trace.summary(),
        "language": ctx.language,
        "session_id": ctx.session_id,
    }


def _primary_result(
    results: Sequence[AgentResult],
) -> Optional[AgentResult]:
    """Pick the representative result for top-level logging."""
    for r in results:
        if r.status in (AgentStatus.SUCCESS, AgentStatus.PARTIAL):
            return r
    return results[0] if results else None
