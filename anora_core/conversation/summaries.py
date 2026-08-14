"""Session summary generation and persistence.

Generates a single-sentence session summary via Ollama when a session
ends or reaches a configurable turn threshold, and stores it in
episodic memory (Milestone A4).
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional, TYPE_CHECKING

import requests

from anora_core.prompts import SESSION_SUMMARY_SYSTEM, SESSION_SUMMARY_USER_TEMPLATE
from anora_core.resilience import ollama_breaker

if TYPE_CHECKING:
    from anora_core.conversation.session_store import SessionMemory

_log = logging.getLogger(__name__)

# Default: generate a summary after this many turns.
SUMMARY_TURN_THRESHOLD = 10


# ------------------------------------------------------------------
# LLM summary generation
# ------------------------------------------------------------------

def _build_conversation_block(session: "SessionMemory") -> str:
    """Format session turns into a plain text block for the LLM."""
    lines: List[str] = []
    for t in session.turns:
        lines.append(f"User: {t.user_text}")
        lines.append(f"Assistant: {t.bot_response}")
    return "\n".join(lines)


def generate_session_summary(
    session: "SessionMemory",
    cfg: Dict[str, Any],
) -> Optional[str]:
    """Ask Ollama for a 1-sentence session summary.

    Returns the summary string or ``None`` when the LLM is unavailable
    or the call fails.
    """
    if not session.turns:
        return None

    if not cfg.get("local_llm_enabled", False):
        return None

    if not ollama_breaker.allow_request():
        return None

    conversation_block = _build_conversation_block(session)
    url = cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat")
    model = (
        cfg.get("intent_classifier_model")
        or (cfg.get("ollama_fallback_models") or [None])[0]
        or cfg.get("ollama_model", "llama3.2:3b")
    )
    # This runs in a background thread that queues behind the user's
    # real LLM call, so it needs enough headroom to wait.
    timeout = int(cfg.get("ollama_summary_timeout_seconds", 60))

    try:
        resp = requests.post(
            url,
            json={
                "model": str(model),
                "messages": [
                    {"role": "system", "content": SESSION_SUMMARY_SYSTEM},
                    {
                        "role": "user",
                        "content": SESSION_SUMMARY_USER_TEMPLATE.format(
                            conversation=conversation_block,
                        ),
                    },
                ],
                "stream": False,
                "keep_alive": cfg.get("ollama_keep_alive", "5m"),
                "options": {
                    "temperature": 0.0,
                    "num_ctx": 1024,
                    "num_predict": 80,
                },
            },
            timeout=timeout,
        )
        if resp.status_code != 200:
            _log.warning("Session summary LLM returned %s", resp.status_code)
            return None

        summary = (resp.json().get("message", {}).get("content", "") or "").strip()
        ollama_breaker.record_success()
        return summary or None

    except Exception as exc:
        # Do NOT record_failure() here — this is a low-priority
        # background task.  Letting it poison the shared ollama_breaker
        # causes the user's real questions to get fast-failed.
        _log.warning("Session summary LLM call failed (not tripping breaker): %s", exc)
        return None


# ------------------------------------------------------------------
# Fallback: extract summary without LLM
# ------------------------------------------------------------------

def _fallback_summary(session: "SessionMemory") -> str:
    """Build a basic summary from detected topics (no LLM needed)."""
    topics = set()
    for t in session.turns:
        from anora_core.conversation.session_store import detect_topic
        topic = detect_topic(t.user_text)
        if topic:
            topics.add(topic)

    if topics:
        topic_list = ", ".join(sorted(topics))
        return f"Discussed {topic_list}."
    return "General conversation."


# ------------------------------------------------------------------
# Public API: summarize + store
# ------------------------------------------------------------------

def maybe_summarize_session(
    session: "SessionMemory",
    cfg: Dict[str, Any],
    *,
    force: bool = False,
    audit_cb: Optional[Callable[[dict], None]] = None,
) -> Optional[str]:
    """Generate and persist a session summary if the threshold is met.

    Called when a session ends (``force=True``) or after every turn to
    check whether the turn count has crossed ``SUMMARY_TURN_THRESHOLD``.

    The summary is stored in episodic memory via ``episodic_add``.
    Returns the summary string or ``None`` if no summary was produced.
    """
    turn_count = len(session.turns)

    if not force and turn_count < SUMMARY_TURN_THRESHOLD:
        return None

    # Avoid duplicate summaries: skip if the turn count hasn't changed
    # since the last summary.
    last_summarized: int = getattr(session, "_last_summarized_turn_count", 0)
    if turn_count == last_summarized:
        return None

    summary = generate_session_summary(session, cfg)
    if not summary:
        summary = _fallback_summary(session)

    # Persist to episodic memory (fire-and-forget)
    try:
        from anora_core.memory import episodic_add

        topics = set()
        for t in session.turns:
            from anora_core.conversation.session_store import detect_topic
            topic = detect_topic(t.user_text)
            if topic:
                topics.add(topic)

        episodic_add(
            "session",
            summary,
            details={
                "user_id": session.user_id,
                "turn_count": turn_count,
                "topics": sorted(topics),
            },
            tags=["session_summary"] + sorted(topics),
            triggered_by="session_summary",
        )
    except Exception as exc:
        _log.warning("Failed to store session summary in episodic memory: %s", exc)

    if audit_cb:
        audit_cb({
            "type": "session_summary",
            "turn_count": turn_count,
            "summary_length": len(summary),
        })

    # Mark so we don't re-summarize the same turn count.
    session._last_summarized_turn_count = turn_count  # type: ignore[attr-defined]
    return summary


def summarize_session_async(
    session: "SessionMemory",
    cfg: Dict[str, Any],
    *,
    force: bool = False,
    audit_cb: Optional[Callable[[dict], None]] = None,
) -> None:
    """Non-blocking wrapper — runs ``maybe_summarize_session`` in a daemon thread."""
    threading.Thread(
        target=maybe_summarize_session,
        args=(session, cfg),
        kwargs={"force": force, "audit_cb": audit_cb},
        daemon=True,
    ).start()
