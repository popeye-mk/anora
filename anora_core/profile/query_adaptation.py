"""Per-query profile adaptation setup (G5.3).

Consolidates the per-query tone detection, expertise override, language
tracking, and reasoning-chain confirm/discard logic that previously lived
at the top of ``handle_command()`` in the dispatcher.

Public API:
    QueryAdaptation       — result dataclass
    adapt_for_query()     — run all per-query adaptation in one call
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anora_core.knowledge.reasoning import (
    confirm_pending_reasoning_chain,
    discard_pending_reasoning_chain,
    has_pending_reasoning_chain,
    is_correction as _is_reasoning_correction,
)
from anora_core.profile.adaptation import (
    detect_expertise_override,
    detect_tone,
    detect_tone_override,
    record_language_usage,
    record_tone_signal,
)
from anora_core.profile.store import UserProfileStore


@dataclass
class QueryAdaptation:
    """Result of per-query profile adaptation."""

    effective_tone: Optional[str] = None
    effective_expertise: str = "intermediate"
    response_language: str = "english"


def adapt_for_query(
    text: str,
    response_language: str,
    profile_store: UserProfileStore,
    audit_fn: Callable[[Dict[str, Any]], None],
    cfg: Dict[str, Any],
    *,
    typed_input: bool = False,
    user_id: str = "default",
) -> QueryAdaptation:
    """Run all per-query adaptation logic and return the result.

    This replaces the inline D2/D3/D4/B5 blocks that used to sit at the
    top of ``handle_command()`` in the dispatcher.

    Parameters
    ----------
    text:
        The raw user query (after stripping).
    response_language:
        Language detected for this query.
    profile_store:
        Persistent user-profile store.
    audit_fn:
        Audit logger callback.
    cfg:
        Live config dict (mutated for language auto-switch).
    typed_input:
        Whether the query came from typed (vs. spoken) input.
    user_id:
        Profile key (default ``"default"``).
    """
    result = QueryAdaptation(response_language=response_language)

    # D2: Track language usage per query and auto-switch when dominant.
    try:
        switched = record_language_usage(profile_store, user_id, response_language)
        if switched:
            lang_key = "typed_language" if typed_input else "speech_language"
            cfg[lang_key] = switched
            audit_fn({"type": "language_auto_switch", "new_default": switched, "config_key": lang_key})
    except Exception:
        pass  # Language tracking must never block the response.

    # D3: Determine effective expertise level for this query.
    try:
        override = detect_expertise_override(text or "")
        if override:
            result.effective_expertise = override
        else:
            profile = profile_store.get_or_create(user_id)
            result.effective_expertise = profile.expertise_level or "intermediate"
    except Exception:
        pass  # Expertise detection must never block the response.

    # D4: Determine effective tone for this query.
    try:
        tone_override = detect_tone_override(text or "")
        if tone_override:
            result.effective_tone = tone_override
            record_tone_signal(profile_store, user_id, tone_override)
        else:
            tone_signal = detect_tone(text or "")
            if tone_signal:
                switched_tone = record_tone_signal(profile_store, user_id, tone_signal)
                if switched_tone:
                    audit_fn({"type": "tone_auto_switch", "new_tone": switched_tone})
            profile_for_tone = profile_store.get_or_create(user_id)
            result.effective_tone = profile_for_tone.tone_preference or None
    except Exception:
        pass  # Tone detection must never block the response.

    # B5: Confirm or discard pending reasoning chains based on
    # whether the user corrected the previous multi-step answer.
    try:
        if has_pending_reasoning_chain():
            if _is_reasoning_correction(text):
                discard_pending_reasoning_chain()
                audit_fn({"type": "reasoning_chain_discarded", "reason": "user_correction"})
            else:
                threading.Thread(target=confirm_pending_reasoning_chain, daemon=True).start()
    except Exception:
        pass  # Reasoning chain management must never block the response.

    return result
