"""Coordinator — central routing logic for domain agents.

The coordinator owns all routing decisions.  Agents never call each
other directly; the coordinator decides:

1. *Which* agents handle a request.
2. In *what order* they run.
3. How their results are *combined* into a final response.

Routing strategies (initial set)
--------------------------------
``route``
    Single-agent dispatch — pick the highest-priority willing agent and
    run it.  This is the default path for most requests.

``route_sequential``
    Ordered multi-agent dispatch — run a named sequence of agents, where
    each agent's result is available to the next via ``ctx.extra``.

``route_multi``
    Fan-out dispatch — run all willing agents, collect results, and let
    the caller (or a future synthesiser) merge them.

Design principles
-----------------
* **Coordinator-driven** — agents never negotiate among themselves.
* **Observable** — every routing decision is recorded in the
  ``AgentTrace`` attached to the context.
* **Fail-safe** — individual agent failures are isolated; the
  coordinator returns partial results or falls back gracefully.
"""

from __future__ import annotations

import logging
import time
from typing import Dict, List, Optional, Sequence

from anora_core.agents.base import AgentContract
from anora_core.agents.collaboration import (
    CollaborationPolicy,
    inject_collaborate_fn,
)
from anora_core.agents.observability import emit_trace
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import (
    AgentContext,
    AgentResult,
    AgentStatus,
)

_log = logging.getLogger(__name__)


class Coordinator:
    """Central routing coordinator for domain agents.

    Usage::

        coordinator = Coordinator(registry)
        result = coordinator.route(ctx)

    Parameters
    ----------
    registry : AgentRegistry
        The registry of available domain agents.
    fallback_fn : callable, optional
        If no agent can handle a request, the coordinator calls
        ``fallback_fn(ctx)`` and wraps the return value in an
        ``AgentResult``.  If not provided, a DECLINED result is returned.
    """

    def __init__(
        self,
        registry: AgentRegistry,
        *,
        fallback_fn=None,
        collaboration_policy: Optional[CollaborationPolicy] = None,
    ) -> None:
        self._registry = registry
        self._fallback_fn = fallback_fn
        self._collab_policy = collaboration_policy or CollaborationPolicy()

    @property
    def registry(self) -> AgentRegistry:
        return self._registry

    # ------------------------------------------------------------------
    # Single-agent routing (default path)
    # ------------------------------------------------------------------

    def route(self, ctx: AgentContext) -> AgentResult:
        """Pick the best willing agent and run it.

        Selection order:
        1. Call ``registry.candidates(ctx)`` — returns agents whose
           ``can_handle()`` returned True, sorted by priority.
        2. Run the first (highest-priority) agent via ``agent.run(ctx)``.
        3. If the agent returns DECLINED or ERROR, try the next candidate.
        4. If no agent produces a usable result, call ``fallback_fn`` or
           return DECLINED.

        The routing decision is recorded in the trace.
        """
        t0 = time.perf_counter()
        candidates = self._registry.candidates(ctx)
        elapsed_ms = (time.perf_counter() - t0) * 1000
        ctx.trace.record(
            "coordinator", "select_candidates", elapsed_ms,
            detail=f"found {len(candidates)}: "
                   f"{[a.name for a in candidates]}",
        )

        if not candidates:
            return self._handle_no_candidates(ctx)

        for agent in candidates:
            inject_collaborate_fn(
                ctx, agent.name,
                self._registry.get, self._collab_policy,
            )
            result = agent.run(ctx)
            if result.status in (AgentStatus.SUCCESS, AgentStatus.PARTIAL):
                ctx.trace.record(
                    "coordinator", "route", 0,
                    detail=f"accepted from {agent.name}",
                )
                emit_trace(ctx, result, routing_strategy="route")
                return result
            # Agent declined or errored — try the next one.
            _log.debug("Agent %s returned %s, trying next",
                       agent.name, result.status.value)

        # All candidates failed or declined.
        return self._handle_no_candidates(ctx)

    # ------------------------------------------------------------------
    # Sequential multi-agent routing
    # ------------------------------------------------------------------

    def route_sequential(
        self,
        ctx: AgentContext,
        agent_names: Sequence[str],
    ) -> List[AgentResult]:
        """Run a named sequence of agents in order.

        Each agent receives the same ``ctx``, but intermediate results
        are stored in ``ctx.extra["prior_results"]`` so subsequent
        agents can access earlier output.

        Returns a list of results aligned with *agent_names*.  If an
        agent is not registered or declines, its slot contains a DECLINED
        result.

        This method is intended for explicit coordinator-defined flows
        like ``conversation_agent → knowledge_agent``.
        """
        results: List[AgentResult] = []
        prior: List[Dict] = []

        for name in agent_names:
            agent = self._registry.get(name)
            if agent is None:
                _log.warning("Sequential route: agent %r not registered", name)
                results.append(
                    AgentResult.declined(f"agent {name!r} not registered")
                )
                continue

            # Inject prior results so the next agent can see them.
            ctx.extra["prior_results"] = list(prior)

            inject_collaborate_fn(
                ctx, name,
                self._registry.get, self._collab_policy,
            )
            result = agent.run(ctx)
            results.append(result)

            # Accumulate a lightweight summary for the next agent.
            prior.append({
                "agent": name,
                "status": result.status.value,
                "body": result.body,
                "confidence": result.confidence,
                "sources": result.sources,
            })

        ctx.trace.record(
            "coordinator", "route_sequential", 0,
            detail=f"agents={list(agent_names)} "
                   f"statuses={[r.status.value for r in results]}",
        )
        emit_trace(ctx, results, routing_strategy="route_sequential")
        return results

    # ------------------------------------------------------------------
    # Fan-out multi-agent routing
    # ------------------------------------------------------------------

    def route_multi(self, ctx: AgentContext) -> List[AgentResult]:
        """Run all willing agents and collect their results.

        Returns results sorted by confidence (highest first).  Useful
        when the coordinator wants to merge multiple perspectives
        (e.g., memory + knowledge + web).
        """
        candidates = self._registry.candidates(ctx)
        ctx.trace.record(
            "coordinator", "route_multi_candidates", 0,
            detail=f"found {len(candidates)}: "
                   f"{[a.name for a in candidates]}",
        )

        results: List[AgentResult] = []
        for agent in candidates:
            inject_collaborate_fn(
                ctx, agent.name,
                self._registry.get, self._collab_policy,
            )
            result = agent.run(ctx)
            if result.status in (AgentStatus.SUCCESS, AgentStatus.PARTIAL):
                results.append(result)

        results.sort(key=lambda r: r.confidence, reverse=True)

        ctx.trace.record(
            "coordinator", "route_multi", 0,
            detail=f"collected {len(results)} results from "
                   f"{[r.agent_name for r in results]}",
        )
        emit_trace(ctx, results, routing_strategy="route_multi")
        return results

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _handle_no_candidates(self, ctx: AgentContext) -> AgentResult:
        """Return a fallback result when no agent accepted the request."""
        if self._fallback_fn is not None:
            try:
                t0 = time.perf_counter()
                fb = self._fallback_fn(ctx)
                elapsed_ms = (time.perf_counter() - t0) * 1000
                ctx.trace.record(
                    "coordinator", "fallback", elapsed_ms,
                    detail="fallback_fn invoked",
                )
                result = fb if isinstance(fb, AgentResult) else (
                    AgentResult.success(str(fb), sources=["fallback"])
                )
                emit_trace(ctx, result, routing_strategy="route")
                return result
            except Exception:
                _log.exception("Coordinator fallback_fn failed")
                result = AgentResult.error("fallback_fn raised an exception")
                emit_trace(ctx, result, routing_strategy="route")
                return result

        ctx.trace.record(
            "coordinator", "route", 0,
            detail="no agent accepted; no fallback",
        )
        result = AgentResult.declined("no agent could handle this request")
        emit_trace(ctx, result, routing_strategy="route")
        return result
