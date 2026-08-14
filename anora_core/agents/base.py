"""
Agent contract — the shared interface every domain agent implements.

This module defines:

- ``AgentCapability``: declarative metadata describing what an agent handles.
- ``AgentContract``: abstract base class with the four lifecycle methods
  required by the coordinator (``can_handle``, ``plan``, ``execute``,
  ``explain``).

Design principles
-----------------
* **Lightweight** — no framework magic, just a well-typed ABC.
* **Coordinator-driven** — agents never call each other; the coordinator
  decides who runs and in what order.
* **Observable** — every lifecycle phase is automatically timed and recorded
  in the ``AgentTrace`` attached to the context.
* **Fail-safe** — ``execute()`` catches unhandled exceptions and returns an
  ``AgentResult`` with status ``ERROR`` instead of propagating.
"""

from __future__ import annotations

import abc
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from anora_core.agents.types import (
    AgentContext,
    AgentResult,
    AgentStatus,
)

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Agent capability descriptor
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class AgentCapability:
    """Declarative metadata about a domain agent's scope.

    The coordinator may use these fields for fast pre-filtering before
    calling ``can_handle()``.

    Attributes
    ----------
    domains : tuple[str, ...]
        Logical domain labels this agent covers
        (e.g. ``("knowledge",)``, ``("memory", "learning")``).
    priority : int
        Tie-breaking hint when multiple agents can handle a request.
        Lower is higher priority (0 = highest).
    """

    domains: tuple[str, ...] = ()
    priority: int = 100


# ---------------------------------------------------------------------------
# Agent contract (abstract base class)
# ---------------------------------------------------------------------------

class AgentContract(abc.ABC):
    """Base class for internal domain agents.

    Subclasses must implement:
    - ``can_handle(ctx)`` — fast gating check.
    - ``plan(ctx)``       — optional planning / decomposition step.
    - ``execute(ctx)``    — main work: produce a result.
    - ``explain(result)`` — human-readable summary of what happened.

    The built-in ``run()`` method orchestrates the full lifecycle and
    records trace entries for each phase.
    """

    # -- metadata ----------------------------------------------------------

    @property
    @abc.abstractmethod
    def name(self) -> str:
        """Unique agent name used in traces and logs."""

    @property
    def capability(self) -> AgentCapability:
        """Override to declare domains and priority."""
        return AgentCapability()

    # -- lifecycle methods -------------------------------------------------

    @abc.abstractmethod
    def can_handle(self, ctx: AgentContext) -> bool:
        """Return ``True`` if this agent wants to handle the request.

        Must be fast and side-effect-free. The coordinator calls this on
        every candidate agent to decide which ones participate.
        """

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Optional: decompose the request into sub-steps or parameters.

        Returns a plan dict that ``execute()`` can use, or ``None`` if no
        planning is needed. The default implementation returns ``None``.
        """
        return None

    @abc.abstractmethod
    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Perform the agent's main work and return a result.

        Parameters
        ----------
        ctx : AgentContext
            The shared request envelope.
        plan : dict | None
            Output of ``plan()`` if it was called, otherwise ``None``.
        """

    def explain(self, result: AgentResult) -> str:
        """Return a short human-readable explanation of the result.

        The default implementation returns the result body or error message.
        Override for richer explanations (e.g. source attribution).
        """
        if result.status == AgentStatus.ERROR:
            return f"[{self.name}] error: {result.error_message}"
        if result.status == AgentStatus.DECLINED:
            return f"[{self.name}] declined"
        return result.body

    # -- orchestration helper ----------------------------------------------

    def run(self, ctx: AgentContext) -> AgentResult:
        """Full lifecycle: can_handle → plan → execute → trace.

        The coordinator typically calls ``can_handle()`` first and then
        ``run()`` only on agents that returned ``True``.  If called
        directly, ``run()`` re-checks ``can_handle()`` and returns a
        DECLINED result if the agent opts out.

        Unhandled exceptions in ``execute()`` are caught, logged, and
        wrapped in an ERROR result so the coordinator never sees a raw
        exception from an agent.
        """
        trace = ctx.trace

        # -- gate ----------------------------------------------------------
        t0 = time.perf_counter()
        handles = self.can_handle(ctx)
        trace.record(self.name, "can_handle",
                     (time.perf_counter() - t0) * 1000,
                     detail=str(handles))
        if not handles:
            return AgentResult.declined(f"{self.name} declined")

        # -- plan ----------------------------------------------------------
        t0 = time.perf_counter()
        plan = self.plan(ctx)
        trace.record(self.name, "plan",
                     (time.perf_counter() - t0) * 1000,
                     detail=str(plan) if plan else "")

        # -- execute -------------------------------------------------------
        t0 = time.perf_counter()
        try:
            result = self.execute(ctx, plan)
        except Exception as exc:                       # noqa: BLE001
            elapsed = (time.perf_counter() - t0) * 1000
            _log.exception("%s.execute failed", self.name)
            trace.record(self.name, "execute", elapsed,
                         detail=f"error: {exc}")
            result = AgentResult.error(str(exc))
        else:
            elapsed = (time.perf_counter() - t0) * 1000
            trace.record(self.name, "execute", elapsed,
                         detail=f"status={result.status.value}")

        result.agent_name = self.name
        return result
