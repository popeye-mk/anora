"""
Memory domain agent — wraps ``anora_core.memory`` for the coordinator.

Responsibilities:
- Semantic recall (vector-based fact retrieval)
- Episodic lookup (timestamped events)
- Procedural lookup (workflows / how-to sequences)
- Memory write recommendations (pending-fact surfacing)

The agent does **not** own user-facing memory commands (``remember``,
``forget``, ``recall``, etc.) — those remain in the skills layer.  This
class is a thin orchestration wrapper that the coordinator can dispatch
to when a query benefits from memory context.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup cost low
# ---------------------------------------------------------------------------

_memory_loaded = False


def _ensure_memory():
    global _memory_loaded
    if _memory_loaded:
        return
    import anora_core.memory  # noqa: F401
    _memory_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_SEMANTIC = "semantic"       # semantic search results
_PLAN_EPISODIC = "episodic"       # episodic search results
_PLAN_PROCEDURAL = "procedural"   # procedural search results
_PLAN_PENDING = "pending"         # pending facts awaiting approval


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_MEMORY_KEYWORDS = (
    "remember", "recall", "memory", "forget", "learned",
    "do you know", "what do you know",
    "have i told", "did i tell", "did i say", "did i mention",
    "what happened", "what was", "what were", "last time",
    "how do i", "how do you", "how to", "workflow", "procedure",
    "episode", "history", "past", "previously",
    "my name", "my age", "my birthday", "my email", "my job",
    "my city", "my country", "my favourite", "my favorite",
    "pending", "approve", "reject",
)

# Prefixes that belong to other domains — memory should not grab them.
_REJECT_PREFIXES = (
    "play ", "set timer", "set alarm", "remind me",
    "open ", "launch ", "run ", "start ",
    "search the web", "google ",
    "turn on", "turn off",
    "navigate to",
)


class MemoryAgent(AgentContract):
    """Domain agent wrapping the three-tier memory subsystem.

    Constructor parameters are callback / config objects injected once at
    registration time so individual ``run()`` calls stay dependency-free.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    memory_semantic_search_fn : callable, optional
        ``(query, top_k) -> list[dict]`` override for semantic recall.
    episodic_search_fn : callable, optional
        ``(query, limit) -> list[dict]`` override for episodic lookup.
    procedural_search_fn : callable, optional
        ``(query, limit) -> list[dict]`` override for procedural lookup.
    list_pending_fn : callable, optional
        ``() -> list[dict]`` override for pending-fact surfacing.
    memory_query_all_fn : callable, optional
        ``(query, top_k) -> dict`` override for unified cross-store query.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        memory_semantic_search_fn: Optional[Callable] = None,
        episodic_search_fn: Optional[Callable] = None,
        procedural_search_fn: Optional[Callable] = None,
        list_pending_fn: Optional[Callable] = None,
        memory_query_all_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._memory_semantic_search_fn = memory_semantic_search_fn
        self._episodic_search_fn = episodic_search_fn
        self._procedural_search_fn = procedural_search_fn
        self._list_pending_fn = list_pending_fn
        self._memory_query_all_fn = memory_query_all_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "memory"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("memory", "learning"), priority=5)

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Accept queries that need memory context.

        Returns ``True`` for explicit memory commands, personal-fact
        questions, procedural / episodic lookups, and pending-fact
        management.
        """
        text = ctx.user_text.strip()
        if not text:
            return False

        lower = text.lower()

        # Fast reject: commands owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Positive match: memory-related keywords
        for kw in _MEMORY_KEYWORDS:
            if kw in lower:
                return True

        # Accept if the coordinator explicitly requested memory via extra
        if ctx.extra.get("require_memory"):
            return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Decide which memory stores to consult.

        Returns a plan dict whose keys tell ``execute()`` which stores
        to query and with what parameters.
        """
        _ensure_memory()
        lower = ctx.normalized_query or ctx.user_text.lower()
        plan: Dict[str, Any] = {}

        # Always include semantic recall for any handled request
        plan[_PLAN_SEMANTIC] = True

        # Episodic: look for event / history language
        if any(kw in lower for kw in (
            "happened", "history", "last time", "episode",
            "previously", "past", "when did",
        )):
            plan[_PLAN_EPISODIC] = True

        # Procedural: look for how-to / workflow language
        if any(kw in lower for kw in (
            "how do", "how to", "workflow", "procedure", "steps",
        )):
            plan[_PLAN_PROCEDURAL] = True

        # Pending facts: look for approval-related language
        if any(kw in lower for kw in (
            "pending", "approve", "reject", "learned",
        )):
            plan[_PLAN_PENDING] = True

        return plan

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Query the requested memory stores and assemble results.

        Strategy:
        1. Semantic recall (always, if planned).
        2. Episodic lookup (if history/event language detected).
        3. Procedural lookup (if how-to language detected).
        4. Pending facts (if approval language detected).
        5. Merge and return structured data + human-readable body.
        """
        _ensure_memory()
        plan = plan or {}
        query = ctx.user_text.strip()
        top_k = self._cfg.get("semantic_memory_top_k", 5)
        sources: List[str] = []
        data: Dict[str, Any] = {}
        body_parts: List[str] = []

        # -- Semantic recall ----------------------------------------------
        if plan.get(_PLAN_SEMANTIC):
            semantic_results = self._semantic_search(query, top_k)
            # Step 1.5: filter by memory relevance threshold — only facts
            # with cosine similarity >= threshold are used.  Low-relevance
            # facts are silently ignored to prevent hallucination.
            if semantic_results:
                from anora_core.memory.relevance import filter_by_relevance
                semantic_results = filter_by_relevance(semantic_results, self._cfg)
            if semantic_results:
                sources.append("semantic-memory")
                data["semantic"] = semantic_results
                body_parts.append(self._format_semantic(semantic_results))

        # -- Episodic lookup ----------------------------------------------
        if plan.get(_PLAN_EPISODIC):
            episodic_results = self._episodic_search(query, top_k)
            if episodic_results:
                sources.append("episodic-memory")
                data["episodic"] = episodic_results
                body_parts.append(self._format_episodic(episodic_results))

        # -- Procedural lookup --------------------------------------------
        if plan.get(_PLAN_PROCEDURAL):
            procedural_results = self._procedural_search(query, top_k)
            if procedural_results:
                sources.append("procedural-memory")
                data["procedural"] = procedural_results
                body_parts.append(self._format_procedural(procedural_results))

        # -- Pending facts ------------------------------------------------
        if plan.get(_PLAN_PENDING):
            pending = self._list_pending()
            if pending:
                sources.append("pending-facts")
                data["pending"] = pending
                body_parts.append(
                    f"{len(pending)} pending fact(s) awaiting review."
                )

        # -- Result -------------------------------------------------------
        if not body_parts:
            return AgentResult(
                status=AgentStatus.PARTIAL,
                body="",
                confidence=0.0,
                sources=sources,
                data=data,
                error_message="No relevant memory found",
            )

        body = "\n\n".join(body_parts)
        confidence = min(0.9, 0.3 + 0.15 * len(sources))
        return AgentResult.success(
            body,
            confidence=confidence,
            sources=sources,
            data=data,
        )

    # ------------------------------------------------------------------
    # Explain
    # ------------------------------------------------------------------

    def explain(self, result: AgentResult) -> str:
        if result.status == AgentStatus.DECLINED:
            return f"[{self.name}] declined"
        if result.status == AgentStatus.ERROR:
            return f"[{self.name}] error: {result.error_message}"
        stores = ", ".join(result.sources) if result.sources else "none"
        return f"[{self.name}] recalled from: {stores}"

    # ------------------------------------------------------------------
    # Private helpers — delegate to injected callables or defaults
    # ------------------------------------------------------------------

    def _semantic_search(self, query: str, top_k: int) -> List[Dict[str, Any]]:
        if self._memory_semantic_search_fn is not None:
            return self._memory_semantic_search_fn(query, top_k)
        from anora_core.memory.store import memory_semantic_search
        return memory_semantic_search(query, top_k=top_k)

    def _episodic_search(self, query: str, limit: int) -> List[Dict[str, Any]]:
        if self._episodic_search_fn is not None:
            return self._episodic_search_fn(query, limit)
        from anora_core.memory.store import episodic_search
        return episodic_search(query, limit=limit)

    def _procedural_search(self, query: str, limit: int) -> List[Dict[str, Any]]:
        if self._procedural_search_fn is not None:
            return self._procedural_search_fn(query, limit)
        from anora_core.memory.store import procedural_search
        return procedural_search(query, limit=limit)

    def _list_pending(self) -> List[Dict[str, Any]]:
        if self._list_pending_fn is not None:
            return self._list_pending_fn()
        from anora_core.memory.learning import list_pending
        return list_pending()

    # ------------------------------------------------------------------
    # Formatting helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _format_semantic(results: List[Dict[str, Any]]) -> str:
        lines = []
        for r in results:
            key = r.get("key", "?")
            value = r.get("value", "")
            score = r.get("score", 0.0)
            lines.append(f"- {key}: {value} (score {score:.2f})")
        return "Semantic memory:\n" + "\n".join(lines)

    @staticmethod
    def _format_episodic(results: List[Dict[str, Any]]) -> str:
        lines = []
        for ep in results:
            ts = ep.get("timestamp", "?")
            summary = ep.get("summary", "")
            lines.append(f"- [{ts}] {summary}")
        return "Episodic memory:\n" + "\n".join(lines)

    @staticmethod
    def _format_procedural(results: List[Dict[str, Any]]) -> str:
        lines = []
        for proc in results:
            name = proc.get("name", "?")
            desc = proc.get("description", "")
            steps = proc.get("steps", [])
            lines.append(f"- {name}: {desc} ({len(steps)} steps)")
        return "Procedural memory:\n" + "\n".join(lines)
