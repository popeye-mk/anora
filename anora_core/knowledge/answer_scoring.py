"""
Answer Scoring & Refinement
============================

Extracted from ``dispatcher._handle_question_intent()`` (G5.2).

Handles confidence thresholding, automatic web-retry for low-confidence
answers, clarification question generation, "I don't know" honesty
gating, and uncertainty hedging.

Public API:
- score_and_refine_answer(...)  -> CommandResult
"""

import concurrent.futures
from typing import Any, Callable, Dict, Optional, Tuple

from anora_core.knowledge.confidence import (
    clamp_confidence,
    generate_clarification_question,
)
from anora_core.knowledge.web import CommandResult
from anora_core.prompts import CONFIDENCE_MEDIUM_DISCLAIMERS

# ---------------------------------------------------------------------------
# "I don't know" honesty messages  (Milestone 3B.4)
# ---------------------------------------------------------------------------

HONESTY_MESSAGES: Dict[str, str] = {
    "english": "I don't have enough information to answer that reliably.",
    "dutch": "Ik heb niet genoeg informatie om dat betrouwbaar te beantwoorden.",
    "french": "Je n'ai pas assez d'informations pour répondre de manière fiable.",
}

# Confidence below which the honesty gate fires (when no sources contribute).
_HONESTY_CONFIDENCE_THRESHOLD = 0.3


def score_and_refine_answer(
    text: str,
    llm_answer: str,
    CFG: Dict[str, Any],
    response_language: str,
    had_web_context: bool,
    gather_web_fn: Callable[[str, str], Tuple[Optional[str], Optional[str]]],
    llm_fn: Callable[..., Optional[str]],
    score_fn: Callable[..., float],
    audit_fn: Callable[[dict], None],
    resolve_language_name_fn: Callable[..., Optional[str]],
    current_response_language_fn: Callable[..., str],
    belgium_kb_ctx: Optional[str] = None,
    expertise_level: Optional[str] = None,
    tone_level: Optional[str] = None,
    gui_fast: bool = False,
    on_chunk: Optional[Callable[[str], None]] = None,
    llm_sub_intent: str = "",
    should_try_online_fn: Optional[Callable[[str], bool]] = None,
    has_source_evidence: bool = True,
) -> str:
    """Score an LLM answer and refine it when confidence is low.

    Performs, in order:
    1. Confidence scoring of the initial ``llm_answer``.
    2. Automatic web-retry when confidence is below the low threshold and
       no web context was used on the first attempt.
    3. Clarification question generation when confidence stays below the
       low threshold.
    4. Medium-confidence hedging (disclaimer prefix).

    Parameters
    ----------
    text : str
        Original user query.
    llm_answer : str
        The initial LLM-generated reply to refine.
    CFG : dict
        Active configuration dictionary.
    response_language : str
        Language code for the response (e.g. ``"en"``).
    had_web_context : bool
        Whether the first LLM call already used web context.
    gather_web_fn : callable
        ``(text, lang) -> (quick_answer, web_ctx)`` — gathers web context.
    llm_fn : callable
        Re-invokes the LLM with new context.  Expected signature matches
        ``try_local_llm(text, response_language=..., ...)``.
    score_fn : callable
        ``(question, answer, response_language=..., had_web_context=...) -> float``
        — scores answer confidence.
    audit_fn : callable
        ``(event_dict) -> None`` — emits an audit event.
    resolve_language_name_fn : callable
        Maps a language code to a full language name.
    current_response_language_fn : callable
        Returns the current response language code.
    belgium_kb_ctx : str or None
        Belgium KB context snippet, if any.
    expertise_level : str or None
        User expertise level override.
    tone_level : str or None
        User tone level override.
    gui_fast : bool
        Whether the request is in GUI fast mode.
    on_chunk : callable or None
        Streaming chunk callback.
    llm_sub_intent : str
        LLM sub-intent tag.
    should_try_online_fn : callable or None
        ``(text) -> bool`` — decides if a web retry is worth attempting.
    has_source_evidence : bool
        Whether any external source (web, memory, KB) contributed context
        to the LLM prompt.  When ``False`` **and** confidence is below
        ``_HONESTY_CONFIDENCE_THRESHOLD``, the answer is replaced with an
        honest "I don't have enough information" message.

    Returns
    -------
    str
        The (possibly refined) answer text.  The caller is responsible for
        wrapping this in a ``CommandResult`` and caching it.
    """
    low_conf_threshold = clamp_confidence(
        CFG.get("answer_confidence_low_threshold", 0.45),
        default=0.45,
    )

    # ------------------------------------------------------------------
    # Parallel: score confidence + speculatively prefetch web context.
    # If confidence turns out to be high, the prefetched web is discarded.
    # If low, the web results are already available — saving 1-2s.
    # ------------------------------------------------------------------
    # E+7.0b: skip web retry entirely during eval runs
    try:
        from anora_core.knowledge.web import _is_eval_mode
        _eval_active = _is_eval_mode()
    except Exception:
        _eval_active = False

    _may_need_web = (
        not _eval_active
        and CFG.get("answer_confidence_auto_web_search", True)
        and not had_web_context
        and (should_try_online_fn is None or should_try_online_fn(text))
    )

    prefetched_web: Optional[tuple] = None

    if _may_need_web:
        # Run confidence scoring and web prefetch concurrently.
        with concurrent.futures.ThreadPoolExecutor(
            max_workers=2, thread_name_prefix="anora-score",
        ) as executor:
            score_fut = executor.submit(
                score_fn, text, llm_answer,
                response_language=response_language,
                had_web_context=had_web_context,
            )
            web_fut = executor.submit(gather_web_fn, text, response_language)
            answer_confidence = score_fut.result()
            try:
                prefetched_web = web_fut.result()
            except Exception:
                prefetched_web = None
    else:
        answer_confidence = score_fn(
            text,
            llm_answer,
            response_language=response_language,
            had_web_context=had_web_context,
        )

    audit_fn({
        "type": "answer_confidence_score",
        "confidence": round(float(answer_confidence), 3),
        "threshold": round(float(low_conf_threshold), 3),
        "had_web_context": had_web_context,
        "query": text[:200],
    })

    # ------------------------------------------------------------------
    # Low confidence: try a web-grounded retry using prefetched context.
    # ------------------------------------------------------------------
    can_web_retry = (
        _may_need_web
        and answer_confidence < low_conf_threshold
    )

    if can_web_retry:
        retry_online, retry_web_ctx = prefetched_web or (None, None)
        retry_ctx = retry_web_ctx or (
            f"Web search results:\n[1] Quick answer: {retry_online}"
            if retry_online
            else None
        )
        if retry_ctx:
            retry_answer = llm_fn(
                text,
                response_language=response_language,
                fast_mode=gui_fast,
                on_chunk=on_chunk,
                web_context=retry_ctx,
                llm_sub_intent=llm_sub_intent,
                belgium_kb_context=belgium_kb_ctx,
                expertise_level=expertise_level,
                tone_level=tone_level,
            )
            if retry_answer:
                retry_confidence = score_fn(
                    text,
                    retry_answer,
                    response_language=response_language,
                    had_web_context=True,
                )
                if retry_confidence >= answer_confidence:
                    llm_answer = retry_answer
                    answer_confidence = retry_confidence
                    audit_fn({
                        "type": "answer_confidence_web_retry_used",
                        "confidence": round(float(answer_confidence), 3),
                        "query": text[:200],
                    })

    # ------------------------------------------------------------------
    # Honesty gate: "I don't know" when confidence is very low AND no
    # source evidence backs the answer.  (Milestone 3B.4)
    # ------------------------------------------------------------------
    _honesty_threshold = clamp_confidence(
        CFG.get("answer_honesty_threshold", _HONESTY_CONFIDENCE_THRESHOLD),
        default=_HONESTY_CONFIDENCE_THRESHOLD,
    )
    if (
        answer_confidence < _honesty_threshold
        and not has_source_evidence
        and not had_web_context
        and CFG.get("answer_honesty_enabled", True)
    ):
        lang_name = (
            resolve_language_name_fn(
                response_language or current_response_language_fn()
            )
            or "english"
        )
        honesty_msg = HONESTY_MESSAGES.get(lang_name, HONESTY_MESSAGES["english"])
        audit_fn({
            "type": "answer_honesty_gate",
            "confidence": round(float(answer_confidence), 3),
            "threshold": round(float(_honesty_threshold), 3),
            "has_source_evidence": False,
            "query": text[:200],
        })
        return honesty_msg

    # ------------------------------------------------------------------
    # Still low confidence: ask a clarifying question or hedge.
    # ------------------------------------------------------------------
    med_conf_threshold = clamp_confidence(
        CFG.get("answer_confidence_medium_threshold", 0.8),
        default=0.8,
    )

    if answer_confidence < low_conf_threshold:
        # Very low confidence — try to ask a clarification question.
        if CFG.get("answer_confidence_clarification_enabled", True):
            clarification = generate_clarification_question(
                text,
                llm_answer,
                CFG,
            )
            if clarification:
                audit_fn({
                    "type": "answer_confidence_clarification",
                    "confidence": round(float(answer_confidence), 3),
                    "query": text[:200],
                })
                # Return the clarification as a special marker so the caller
                # knows to return it directly (not cache the original answer).
                return _CLARIFICATION_PREFIX + clarification

        # Clarification unavailable — fall back to "I'm not sure" prefix.
        if CFG.get("answer_confidence_append_uncertainty", True):
            if not llm_answer.lower().startswith("i'm not sure"):
                llm_answer = f"I'm not sure. {llm_answer}"

    elif answer_confidence < med_conf_threshold:
        # Medium confidence — answer but add a disclaimer.
        lang_name = (
            resolve_language_name_fn(
                response_language or current_response_language_fn()
            )
            or "english"
        )
        disclaimer = CONFIDENCE_MEDIUM_DISCLAIMERS.get(
            lang_name, CONFIDENCE_MEDIUM_DISCLAIMERS["english"]
        )
        if disclaimer.lower() not in llm_answer.lower():
            llm_answer = f"{disclaimer} {llm_answer}"

    return llm_answer


# Sentinel prefix used to signal that a clarification question was generated
# instead of a refined answer.  The caller checks for this prefix to decide
# whether to return the clarification directly.
_CLARIFICATION_PREFIX = "\x00__CLARIFICATION__\x00"


def is_clarification(answer: str) -> bool:
    """Return True if *answer* is a clarification question from scoring."""
    return answer.startswith(_CLARIFICATION_PREFIX)


def unwrap_clarification(answer: str) -> str:
    """Strip the clarification sentinel and return the question text."""
    return answer[len(_CLARIFICATION_PREFIX):]
