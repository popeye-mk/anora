"""Fast-path routing for deterministic regex-matched commands.

Handles all queries that can be answered instantly without LLM
classification: YouTube/Photos open, date/time, name, birthday,
internet status, location, fast chitchat, and lightweight chitchat
shortcut.

Extracted from dispatcher.py (Phase G5.1) to reduce handle_command()
complexity by ~120 lines.
"""

import random
from typing import Any, Callable, Dict, Optional

from anora_core.knowledge.web import CommandResult
from anora_core.runtime.routing_patterns import (
    RE_OPEN_YOUTUBE,
    RE_OPEN_PHOTOS,
    RE_QUERY_DATE,
    RE_QUERY_TIME,
    RE_QUERY_MY_NAME,
    RE_QUERY_YOUR_NAME,
    RE_QUERY_BIRTHDAY,
    RE_QUERY_INTERNET,
    RE_APPROVE_LOCATION,
    RE_QUERY_WHERE,
    RE_SELF_INTRO,
    FAST_CHITCHAT,
    CHITCHAT_SHORTCUT,
)
from anora_core.voice.operations import Speaker
from anora_core.workflow.approval import conversation_add
from languages.response_translations import localize_response_message


def _wrap(result: CommandResult, response_language: str) -> CommandResult:
    """Localize a CommandResult and record it in conversation history."""
    if result.message:
        localized = localize_response_message(result.message, response_language)
        conversation_add("assistant", localized)
        return CommandResult(result.ok, localized, agent_id=result.agent_id, skill_id=result.skill_id)
    return result


def try_fast_path(
    text: str,
    normalized_text: str,
    REG: Any,
    CFG: Dict[str, Any],
    speaker: Speaker,
    response_language: str,
    *,
    try_local_llm_fn: Optional[Callable] = None,
    on_chunk: Optional[Callable[[str], None]] = None,
    expertise_level: str = "intermediate",
    tone_level: Optional[str] = None,
) -> Optional[CommandResult]:
    """Try all deterministic regex fast-paths before LLM classification.

    Returns a ``CommandResult`` if a fast-path matched, or ``None`` to
    signal the dispatcher to continue with the normal routing pipeline.

    Parameters
    ----------
    text:
        Original user text (used for LLM chitchat shortcut).
    normalized_text:
        ``normalize_intent_text(text)`` — used for regex matching.
    REG:
        Skill registry (``REG.skills`` dict).
    CFG:
        Live configuration dict.
    speaker:
        Current ``Speaker`` instance.
    response_language:
        Detected/configured response language code.
    try_local_llm_fn:
        Callback to ``anora.try_local_llm`` for the chitchat shortcut.
    on_chunk:
        Streaming chunk callback (passed through to LLM).
    expertise_level:
        Effective expertise level for this query.
    tone_level:
        Effective tone level for this query.
    """
    skills = REG.skills

    # --- Explicit "open ..." commands (before music intent steals them) ---
    if RE_OPEN_YOUTUBE.search(normalized_text):
        _r = skills["youtube"]("", speaker)
        _r.agent_id = _r.agent_id or "knowledge"
        return _wrap(_r, response_language)

    if RE_OPEN_PHOTOS.search(normalized_text):
        _r = skills["photos"]("", speaker)
        _r.agent_id = _r.agent_id or "knowledge"
        return _wrap(_r, response_language)

    # --- Deterministic date/time ---
    if RE_QUERY_DATE.search(normalized_text):
        _r = skills["date"]("", speaker)
        _r.agent_id = _r.agent_id or "knowledge"
        return _wrap(_r, response_language)

    if RE_QUERY_TIME.search(normalized_text):
        _r = skills["time"]("", speaker)
        _r.agent_id = _r.agent_id or "knowledge"
        return _wrap(_r, response_language)

    # --- Identity queries ---
    if RE_QUERY_MY_NAME.search(normalized_text):
        _r = skills["recall"]("name", speaker)
        _r.agent_id = _r.agent_id or "memory"
        return _wrap(_r, response_language)

    if RE_QUERY_YOUR_NAME.search(normalized_text):
        return _wrap(
            CommandResult(True, f"My name is {CFG.get('assistant_name', 'Anora')}.", agent_id="conversation"),
            response_language,
        )

    if RE_QUERY_BIRTHDAY.search(normalized_text):
        return _wrap(
            CommandResult(True, "I was created as software, so I do not have a birth date.", agent_id="conversation"),
            response_language,
        )

    # --- Internet status ---
    if RE_QUERY_INTERNET.search(normalized_text):
        internet_enabled = bool(CFG.get("internet_fallback_enabled", True))
        return _wrap(
            CommandResult(
                True,
                "I can access online information when needed."
                if internet_enabled
                else "Internet lookup is currently disabled.",
                agent_id="knowledge",
            ),
            response_language,
        )

    # --- Location ---
    if RE_APPROVE_LOCATION.search(normalized_text):
        loc_fn = skills.get("location")
        if loc_fn:
            _r = loc_fn("on", speaker)
            _r.agent_id = _r.agent_id or "knowledge"
            return _wrap(_r, response_language)

    if RE_QUERY_WHERE.search(normalized_text):
        where_fn = skills.get("whereami")
        if where_fn:
            _r = where_fn("", speaker)
            _r.agent_id = _r.agent_id or "knowledge"
            return _wrap(_r, response_language)

    # --- Self-introduction → fact-learning fast-path --------------------
    if RE_SELF_INTRO.search(normalized_text):
        from anora_core.memory.fact_extraction import (
            propose_facts_from_text,
            describe_learning_outcomes,
        )
        _outcomes = propose_facts_from_text(text)
        _msg = describe_learning_outcomes(_outcomes or [])
        return _wrap(
            CommandResult(
                True,
                _msg or "Understood. I extracted learnable details. Say 'pending' to review them or 'autolearn on' to save automatically.",
                agent_id="memory",
            ),
            response_language,
        )

    # --- Fast chitchat (instant template responses) -----------------------
    lower_norm = normalized_text.lower().strip()
    for fc_pattern, fc_replies in FAST_CHITCHAT:
        if fc_pattern.match(lower_norm):
            fast_reply = random.choice(fc_replies)
            localized_fast = localize_response_message(fast_reply, response_language)
            conversation_add("assistant", localized_fast)
            return CommandResult(True, localized_fast, agent_id="conversation")

    # --- Lightweight chitchat shortcut (skip LLM classification) ----------
    if CHITCHAT_SHORTCUT.search(lower_norm) and try_local_llm_fn is not None:
        chat_reply = try_local_llm_fn(
            text,
            response_language=response_language,
            fast_mode=True,
            on_chunk=on_chunk,
            web_context=None,
            llm_sub_intent="chitchat",
            expertise_level=expertise_level,
            tone_level=tone_level,
        )
        if chat_reply:
            localized_chat = localize_response_message(chat_reply, response_language)
            conversation_add("assistant", localized_chat)
            return CommandResult(True, localized_chat, agent_id="conversation")
        # LLM unavailable — fall back to a template.
        chitchat_fb = "I'm here! What would you like to talk about?"
        localized_fb = localize_response_message(chitchat_fb, response_language)
        conversation_add("assistant", localized_fb)
        return CommandResult(True, localized_fb, agent_id="conversation")

    return None
