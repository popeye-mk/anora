"""Factory for building ``AgentContext`` from runtime objects.

The coordinator calls ``build_agent_context()`` once per user turn to
assemble the shared request envelope that all domain agents receive.

This module bridges the gap between Anora's existing runtime objects
(``SessionMemory``, ``UserProfile``, memory search results) and the
agent-framework data model.
"""

from __future__ import annotations

import logging
from dataclasses import asdict
from typing import Any, Callable, Dict, List, Optional, Sequence

from anora_core.agents.types import AgentContext, AgentTrace

_log = logging.getLogger(__name__)

# Maximum conversation turns to include in the envelope by default.
_DEFAULT_MAX_TURNS = 5

# Maximum memory snippets to include by default.
_DEFAULT_MAX_SNIPPETS = 5


def build_agent_context(
    user_text: str,
    *,
    normalized_query: str = "",
    language: str = "english",
    session_id: str = "",
    session_memory: Any = None,
    user_profile: Any = None,
    memory_snippets: Optional[List[str]] = None,
    memory_search_fn: Optional[Callable[[str], List[str]]] = None,
    tool_permissions: Optional[Dict[str, bool]] = None,
    max_turns: int = _DEFAULT_MAX_TURNS,
    max_snippets: int = _DEFAULT_MAX_SNIPPETS,
    extra: Optional[Dict[str, Any]] = None,
) -> AgentContext:
    """Build an ``AgentContext`` from runtime objects.

    Parameters
    ----------
    user_text:
        Raw user input for this turn.
    normalized_query:
        Pre-normalized form.  If empty, the builder lowercases/strips
        ``user_text`` as a fallback.
    language:
        Detected or configured response language.
    session_id:
        Opaque session identifier.
    session_memory:
        A ``SessionMemory`` instance (or any object with a ``.turns``
        list of ``ConversationTurn`` and a ``.user_id`` attribute).
        Used to populate ``session_turns`` and, if *session_id* is not
        provided, ``session_id``.
    user_profile:
        A ``UserProfile`` instance (or any object convertible via
        ``dataclasses.asdict``).  Snapshotted into ``profile_snapshot``.
    memory_snippets:
        Pre-fetched semantic memory results.  If provided,
        *memory_search_fn* is ignored.
    memory_search_fn:
        Callable that takes the query string and returns a list of
        memory snippet strings.  Called only when *memory_snippets* is
        ``None``.
    tool_permissions:
        Capability flags for this turn.
    max_turns:
        Maximum number of recent session turns to include.
    max_snippets:
        Maximum number of memory snippets to include.
    extra:
        Arbitrary extra data for the envelope.

    Returns
    -------
    AgentContext
        A validated context ready for agent dispatch.
    """
    # -- normalize query fallback ------------------------------------------
    nq = normalized_query or user_text.strip().lower()

    # -- session turns -----------------------------------------------------
    turns: List[Dict[str, str]] = []
    sid = session_id
    if session_memory is not None:
        try:
            raw_turns = getattr(session_memory, "turns", [])
            recent = raw_turns[-max_turns:] if len(raw_turns) > max_turns else raw_turns
            for t in recent:
                turns.append({
                    "role": "user",
                    "text": getattr(t, "user_text", ""),
                })
                turns.append({
                    "role": "assistant",
                    "text": getattr(t, "bot_response", ""),
                })
        except Exception:
            _log.debug("Failed to extract session turns", exc_info=True)
        if not sid:
            sid = getattr(session_memory, "user_id", "")

    # -- profile snapshot --------------------------------------------------
    profile: Dict[str, Any] = {}
    if user_profile is not None:
        try:
            profile = asdict(user_profile)
        except Exception:
            _log.debug("Failed to snapshot user profile", exc_info=True)

    # -- memory snippets ---------------------------------------------------
    snippets: List[str] = []
    if memory_snippets is not None:
        snippets = list(memory_snippets[:max_snippets])
    elif memory_search_fn is not None:
        try:
            raw = memory_search_fn(nq)
            snippets = list(raw[:max_snippets]) if raw else []
        except Exception:
            _log.debug("memory_search_fn failed", exc_info=True)

    # -- assemble ----------------------------------------------------------
    ctx = AgentContext(
        user_text=user_text,
        normalized_query=nq,
        language=language,
        session_id=sid,
        session_turns=turns,
        profile_snapshot=profile,
        memory_snippets=snippets,
        tool_permissions=tool_permissions or {},
        extra=extra or {},
    )

    errors = ctx.validate()
    if errors:
        _log.warning("AgentContext validation warnings: %s", errors)

    return ctx
