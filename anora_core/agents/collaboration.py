"""Bounded collaboration — explicit agent-to-agent cooperation policy.

Agents never call each other directly.  When an agent needs another
agent's output, it requests collaboration **through the coordinator**
using a callback injected into ``ctx.extra["collaborate_fn"]``.

This module defines:

- ``ALLOWED_FLOWS`` — whitelist of ``(source, target)`` pairs.
- ``MAX_COLLABORATION_DEPTH`` — hard ceiling on chain length.
- ``CollaborationPolicy`` — validates flows and tracks recursion.
- ``inject_collaborate_fn`` / ``collaborate`` — coordinator-side helpers.

Only these flows are permitted at launch:

    conversation  →  knowledge
    profile       →  knowledge
    memory        →  knowledge
    workflow      →  memory
    smart_home    →  memory
    network       →  knowledge
    network       →  safety     (DDoS / threat detected → alert)
    safety        →  smart_home (gas leak → turn off heating)
    safety        →  network
    care          →  safety     (fall detected → trigger emergency)
    care          →  memory
    privacy       →  memory     (vault store → memory tag)
    health        →  care       (missed vitals → check-in escalation)

No other agent-to-agent calls are allowed.  No recursive calling.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, FrozenSet, Optional, Tuple

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Policy constants
# ---------------------------------------------------------------------------

ALLOWED_FLOWS: FrozenSet[Tuple[str, str]] = frozenset({
    ("conversation", "knowledge"),
    ("profile", "knowledge"),
    ("memory", "knowledge"),
    ("workflow", "memory"),
    ("smart_home", "memory"),
    ("network", "knowledge"),
    ("network", "safety"),
    ("safety", "smart_home"),
    ("safety", "network"),
    ("care", "safety"),
    ("care", "memory"),
    ("privacy", "memory"),
    ("health", "care"),
    ("automation", "smart_home"),
    ("automation", "network"),
})

MAX_COLLABORATION_DEPTH = 2
"""Maximum number of chained collaboration hops (A→B→C = depth 2)."""

COLLABORATE_FN_KEY = "_collaborate_fn"
"""Key in ``ctx.extra`` where the collaborate callback is stored."""

_DEPTH_KEY = "_collaboration_depth"
_CHAIN_KEY = "_collaboration_chain"


# ---------------------------------------------------------------------------
# Collaboration policy
# ---------------------------------------------------------------------------

class CollaborationPolicy:
    """Validates agent-to-agent collaboration requests.

    Parameters
    ----------
    allowed_flows : frozenset[tuple[str, str]], optional
        Set of ``(source_agent_name, target_agent_name)`` pairs.
        Defaults to ``ALLOWED_FLOWS``.
    max_depth : int, optional
        Maximum collaboration chain depth.  Defaults to
        ``MAX_COLLABORATION_DEPTH``.
    """

    def __init__(
        self,
        allowed_flows: Optional[FrozenSet[Tuple[str, str]]] = None,
        max_depth: int = MAX_COLLABORATION_DEPTH,
    ) -> None:
        self._allowed = allowed_flows if allowed_flows is not None else ALLOWED_FLOWS
        self._max_depth = max_depth

    # -- queries -----------------------------------------------------------

    def is_allowed(self, source: str, target: str) -> bool:
        """Return True if *source* may collaborate with *target*."""
        return (source, target) in self._allowed

    @property
    def max_depth(self) -> int:
        return self._max_depth

    @property
    def allowed_flows(self) -> FrozenSet[Tuple[str, str]]:  # noqa: D401
        """The complete set of permitted flows."""
        return self._allowed

    # -- validation --------------------------------------------------------

    def validate(
        self,
        source: str,
        target: str,
        ctx: AgentContext,
    ) -> Optional[str]:
        """Check whether a collaboration request is valid.

        Returns ``None`` when the request is valid, or a human-readable
        rejection reason if it must be denied.
        """
        if not self.is_allowed(source, target):
            return (
                f"collaboration {source!r} → {target!r} is not "
                f"in the allowed flows whitelist"
            )

        depth = ctx.extra.get(_DEPTH_KEY, 0)
        if depth >= self._max_depth:
            return (
                f"collaboration depth {depth} would exceed "
                f"max_depth={self._max_depth}"
            )

        chain: list = ctx.extra.get(_CHAIN_KEY, [])
        if target in chain:
            return (
                f"recursive collaboration detected: {target!r} is "
                f"already in the chain {chain}"
            )

        return None


# ---------------------------------------------------------------------------
# Coordinator integration
# ---------------------------------------------------------------------------

def collaborate(
    source_agent: str,
    target_agent_name: str,
    ctx: AgentContext,
    registry_get_fn: Callable[[str], Any],
    policy: CollaborationPolicy,
    *,
    sub_query: Optional[str] = None,
) -> AgentResult:
    """Execute a bounded collaboration request (coordinator-side).

    This is the *coordinator* helper — not called by agents directly.
    Agents call the callback stored in ``ctx.extra[COLLABORATE_FN_KEY]``.

    Parameters
    ----------
    source_agent : str
        Name of the requesting agent.
    target_agent_name : str
        Name of the agent to invoke.
    ctx : AgentContext
        The current request context.
    registry_get_fn : callable
        ``AgentRegistry.get``-like lookup.
    policy : CollaborationPolicy
        The active collaboration policy.
    sub_query : str, optional
        If provided, overrides ``ctx.user_text`` for the target agent.

    Returns
    -------
    AgentResult
        The target agent's result, or an ERROR/DECLINED result if the
        request is rejected or the target agent fails.
    """
    # 1. Validate the request
    rejection = policy.validate(source_agent, target_agent_name, ctx)
    if rejection is not None:
        _log.warning("Collaboration denied: %s", rejection)
        ctx.trace.record(
            "collaboration", "denied", 0,
            detail=f"denied {source_agent}\u2192{target_agent_name}: {rejection}",
        )
        return AgentResult.declined(f"collaboration denied: {rejection}")

    # 2. Resolve the target agent
    target = registry_get_fn(target_agent_name)
    if target is None:
        _log.warning(
            "Collaboration target %r not registered", target_agent_name
        )
        return AgentResult.declined(
            f"agent {target_agent_name!r} not registered"
        )

    # 3. Build a sub-context with depth tracking
    from dataclasses import replace as dc_replace

    chain: list = list(ctx.extra.get(_CHAIN_KEY, []))
    chain.append(source_agent)

    sub_extra = dict(ctx.extra)
    sub_extra[_DEPTH_KEY] = ctx.extra.get(_DEPTH_KEY, 0) + 1
    sub_extra[_CHAIN_KEY] = chain
    # Carry the collaborate callback forward
    # (so the target agent could in theory collaborate further,
    #  subject to depth and whitelist checks)

    if sub_query is not None:
        sub_ctx = dc_replace(
            ctx,
            user_text=sub_query,
            normalized_query=sub_query.lower().strip(),
            extra=sub_extra,
        )
    else:
        sub_ctx = dc_replace(ctx, extra=sub_extra)

    # 4. Run the target agent
    t0 = time.perf_counter()
    try:
        result = target.run(sub_ctx)
    except Exception:
        _log.exception(
            "Collaboration target %s raised an exception",
            target_agent_name,
        )
        result = AgentResult.error(
            f"collaboration target {target_agent_name!r} failed"
        )
    elapsed_ms = (time.perf_counter() - t0) * 1000

    ctx.trace.record(
        "collaboration", "execute", elapsed_ms,
        detail=(
            f"{source_agent}→{target_agent_name}: "
            f"status={result.status.value} conf={result.confidence:.2f}"
        ),
    )
    _log.debug(
        "Collaboration %s→%s: %s (%.1fms)",
        source_agent, target_agent_name,
        result.status.value, elapsed_ms,
    )
    return result


def inject_collaborate_fn(
    ctx: AgentContext,
    source_agent: str,
    registry_get_fn: Callable[[str], Any],
    policy: CollaborationPolicy,
) -> None:
    """Inject a ``collaborate_fn`` callback into the context.

    After calling this, agents can request collaboration via::

        collaborate_fn = ctx.extra.get("_collaborate_fn")
        if collaborate_fn:
            result = collaborate_fn("knowledge", sub_query="...")

    The callback is pre-bound to the *source_agent*, *registry*, and
    *policy* so agents only need to specify the target and optional
    sub-query.
    """

    def _callback(
        target_agent_name: str,
        *,
        sub_query: Optional[str] = None,
    ) -> AgentResult:
        return collaborate(
            source_agent=source_agent,
            target_agent_name=target_agent_name,
            ctx=ctx,
            registry_get_fn=registry_get_fn,
            policy=policy,
            sub_query=sub_query,
        )

    ctx.extra[COLLABORATE_FN_KEY] = _callback
