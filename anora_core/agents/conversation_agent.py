"""
Conversation domain agent — wraps ``anora_core.conversation`` for the coordinator.

Responsibilities:
- Follow-up resolution (pronoun handling, conjunctive follow-ups)
- Topic carryover across turns
- Session summary decisions (threshold-based and forced)
- Multi-action detection and chaining

The agent does **not** own skill execution or LLM answer generation —
it enriches the request context so downstream agents (knowledge, memory)
see a fully resolved query.  It also decides when to summarize a session.

All heavy lifting delegates to existing conversation-domain functions —
this class is a thin orchestration wrapper, not a reimplementation.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — avoid startup import-chain weight
# ---------------------------------------------------------------------------

_conversation_loaded = False


def _ensure_conversation():
    """Import conversation-domain helpers on first use."""
    global _conversation_loaded
    if _conversation_loaded:
        return
    import anora_core.conversation  # noqa: F401
    _conversation_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_FOLLOWUP = "followup"           # query was resolved via follow-up logic
_PLAN_TOPIC = "topic"                 # detected / inherited topic
_PLAN_SUMMARY = "summary"             # session summary should be produced
_PLAN_MULTI_ACTION = "multi_action"   # query contains chained actions


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

# Prefixes that belong to other domains — conversation should not grab them.
_REJECT_PREFIXES = (
    "play ", "set timer", "set alarm",
    "open ", "launch ", "run ", "start ",
    "search the web", "google ",
    "turn on", "turn off",
    "navigate to",
)


class ConversationAgent(AgentContract):
    """Domain agent wrapping the conversation context subsystem.

    Constructor parameters are callback / config objects injected once at
    registration time so individual ``run()`` calls stay dependency-free.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    session_memory : SessionMemory | None
        Current session memory instance.  When ``None`` the agent still
        works but topic tracking and summary features are disabled.
    conversation_get_fn : callable, optional
        ``() -> list[dict]`` returning recent conversation turns for
        reference resolution.  Falls back to building the list from
        ``session_memory`` if not provided.
    summarize_fn : callable, optional
        Override for ``maybe_summarize_session()`` (used in tests).
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        session_memory: Any = None,
        conversation_get_fn: Optional[Callable] = None,
        summarize_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._session_memory = session_memory
        self._conversation_get_fn = conversation_get_fn
        self._summarize_fn = summarize_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "conversation"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("conversation",), priority=1)

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        """Accept any query that may benefit from conversation processing.

        The conversation agent is intentionally broad — it enriches the
        query context for downstream agents rather than producing final
        answers.  It declines only empty inputs and queries that obviously
        belong to other domains (voice commands, app launchers, etc.).
        """
        text = ctx.user_text.strip()
        if not text:
            return False

        lower = text.lower()
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        return True

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        """Determine which conversation processing steps are needed.

        Returns a plan dict consumed by ``execute()``.
        """
        _ensure_conversation()
        text = ctx.user_text.strip()
        plan: Dict[str, Any] = {}

        # 1. Follow-up / reference resolution
        conversation = self._get_conversation(ctx)
        if conversation:
            from anora_core.conversation.references import resolve_references
            resolved = resolve_references(text, conversation)
            if resolved != text:
                plan[_PLAN_FOLLOWUP] = resolved

        # 2. Topic detection / carryover
        from anora_core.conversation.session_store import detect_topic
        detected = detect_topic(text)
        if detected:
            plan[_PLAN_TOPIC] = detected
        elif self._session_memory and self._session_memory.current_topic:
            plan[_PLAN_TOPIC] = self._session_memory.current_topic

        # 3. Session summary decision
        if self._session_memory:
            from anora_core.conversation.summaries import SUMMARY_TURN_THRESHOLD
            turn_count = len(self._session_memory.turns)
            last_summarized = getattr(
                self._session_memory, "_last_summarized_turn_count", 0,
            )
            if turn_count >= SUMMARY_TURN_THRESHOLD and turn_count != last_summarized:
                plan[_PLAN_SUMMARY] = True

        # 4. Multi-action detection
        from anora_core.conversation.chaining import detect_multi_action
        actions = detect_multi_action(text)
        if len(actions) > 1:
            plan[_PLAN_MULTI_ACTION] = actions

        return plan

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        """Run conversation processing and return enriched context.

        Strategy:
        1. If a follow-up was resolved, report the resolved query.
        2. Report the active topic (detected or inherited).
        3. If summary is due, trigger it (fire-and-forget).
        4. If multi-action is detected, report the split actions.

        The result ``data`` dict carries structured fields that the
        coordinator or downstream agents can consume:
        - ``resolved_query``: the query after follow-up resolution
        - ``topic``: active conversation topic
        - ``summary_triggered``: whether a session summary was initiated
        - ``actions``: list of split actions (if multi-action detected)
        """
        _ensure_conversation()
        plan = plan or {}
        sources: List[str] = []
        data: Dict[str, Any] = {}
        body_parts: List[str] = []

        original_query = ctx.user_text.strip()

        # -- Follow-up resolution ----------------------------------------
        resolved_query = plan.get(_PLAN_FOLLOWUP)
        if resolved_query:
            sources.append("followup-resolution")
            data["resolved_query"] = resolved_query
            body_parts.append(
                f"Resolved follow-up: \"{original_query}\" → \"{resolved_query}\""
            )
        else:
            data["resolved_query"] = original_query

        # -- Topic tracking -----------------------------------------------
        topic = plan.get(_PLAN_TOPIC)
        if topic:
            sources.append("topic-tracking")
            data["topic"] = topic
            body_parts.append(f"Active topic: {topic}")

        # -- Session summary -----------------------------------------------
        summary_triggered = False
        if plan.get(_PLAN_SUMMARY) and self._session_memory:
            summary_triggered = self._trigger_summary()
            data["summary_triggered"] = summary_triggered
            if summary_triggered:
                sources.append("session-summary")
                body_parts.append("Session summary triggered.")

        # -- Multi-action detection ----------------------------------------
        multi_actions = plan.get(_PLAN_MULTI_ACTION)
        if multi_actions:
            sources.append("multi-action")
            data["actions"] = multi_actions
            body_parts.append(
                f"Detected {len(multi_actions)} chained actions."
            )

        # -- Result -------------------------------------------------------
        if not body_parts:
            # No conversation processing was needed — still a valid result
            return AgentResult.success(
                "",
                confidence=0.5,
                sources=sources,
                data=data,
            )

        body = "\n".join(body_parts)
        confidence = min(0.95, 0.4 + 0.15 * len(sources))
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
        parts = []
        if result.data.get("resolved_query") != result.data.get("original_query", ""):
            parts.append("follow-up resolved")
        if result.data.get("topic"):
            parts.append(f"topic={result.data['topic']}")
        if result.data.get("summary_triggered"):
            parts.append("summary triggered")
        if result.data.get("actions"):
            parts.append(f"{len(result.data['actions'])} actions")
        detail = ", ".join(parts) if parts else "no enrichment needed"
        return f"[{self.name}] {detail}"

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _get_conversation(self, ctx: AgentContext) -> List[Dict[str, Any]]:
        """Get recent conversation turns for reference resolution."""
        # Prefer injected callback
        if self._conversation_get_fn is not None:
            return self._conversation_get_fn()

        # Fall back to session turns from context
        if ctx.session_turns:
            return ctx.session_turns

        # Fall back to session memory object
        if self._session_memory and self._session_memory.turns:
            turns: List[Dict[str, Any]] = []
            for t in self._session_memory.turns:
                turns.append({"role": "user", "text": t.user_text})
                turns.append({"role": "assistant", "text": t.bot_response})
            return turns

        return []

    def _trigger_summary(self) -> bool:
        """Trigger a session summary (fire-and-forget).

        Returns ``True`` if a summary was actually produced or initiated.
        """
        if self._summarize_fn is not None:
            try:
                result = self._summarize_fn(
                    self._session_memory, self._cfg,
                )
                return result is not None
            except Exception as exc:
                _log.warning("Custom summarize_fn failed: %s", exc)
                return False

        try:
            from anora_core.conversation.summaries import maybe_summarize_session
            result = maybe_summarize_session(
                self._session_memory,
                self._cfg,
                audit_cb=self._audit_fn,
            )
            return result is not None
        except Exception as exc:
            _log.warning("Session summary failed: %s", exc)
            return False
