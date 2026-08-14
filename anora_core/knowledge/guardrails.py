"""
Knowledge Guardrails (Step 3.2)
================================

Enforces guardrail behavior for KnowledgeAgent answers:

1. **Prompt hardening** — prompts explicitly require KB-only answers
   (handled in ``anora_core/prompts.py`` INTENT_INSTRUCTIONS).
2. **Source confidence scoring** — each KB result is scored using
   ``match_score × recency_weight × source_reliability``.
3. **Fallback logic** — no KB match → web search (if enabled) →
   "I don't know"; stale KB result → append staleness note.

Public API:
    apply_knowledge_guardrails(answer, query, cfg, *, kb_results, ...) -> GuardrailResult
    build_kb_fallback_answer(query, cfg, language, web_search_fn) -> str
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from anora_core.knowledge.source_scoring import (
    SourceConfidence,
    compute_source_confidence,
    is_stale_result,
    NO_KB_MATCH_MESSAGES,
    STALE_NOTES,
)

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class KBResult:
    """A single knowledge base result with metadata."""

    text: str
    """The KB entry text / answer content."""

    match_score: float = 0.0
    """How well this result matched the query (0.0–1.0)."""

    updated_at: Optional[str] = None
    """ISO 8601 timestamp of when this entry was last updated."""

    source_url: Optional[str] = None
    """URL of the source (for reliability scoring)."""

    source_label: str = ""
    """Human-readable source label (e.g. 'belgium-kb', 'web')."""


@dataclass
class GuardrailResult:
    """Result of applying knowledge guardrails to an answer."""

    original_answer: str
    """The raw answer before guardrails."""

    final_answer: str
    """The answer after guardrails (may be modified or replaced)."""

    action: str = "pass"
    """Action taken: 'pass' | 'stale_note' | 'no_kb_fallback' | 'web_fallback' | 'no_answer'."""

    was_modified: bool = False
    """True if the answer was changed by guardrails."""

    source_scores: List[SourceConfidence] = field(default_factory=list)
    """Source confidence scores for each KB result."""

    best_score: float = 0.0
    """Highest composite source confidence score."""

    details: str = ""
    """Human-readable explanation of what happened."""


# ---------------------------------------------------------------------------
# Language resolution
# ---------------------------------------------------------------------------

def _resolve_language(language: str) -> str:
    """Normalise a language string to 'english', 'dutch', or 'french'."""
    if not language:
        return "english"
    lang = language.lower().strip()
    if lang in ("nl", "dutch", "nederlands"):
        return "dutch"
    if lang in ("fr", "french", "français", "francais"):
        return "french"
    return "english"


# ---------------------------------------------------------------------------
# Fallback answer builder
# ---------------------------------------------------------------------------

def build_kb_fallback_answer(
    query: str,
    cfg: Dict[str, Any],
    language: str = "english",
    web_search_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> str:
    """Build a fallback answer when no KB match is found.

    Fallback chain:
    1. Web search (if enabled and ``web_search_fn`` provided)
    2. "I don't know" message

    Parameters
    ----------
    query : str
        The user's original question.
    cfg : dict
        Application configuration.
    language : str
        Response language.
    web_search_fn : callable or None
        ``(query) -> Optional[str]`` — performs a web search and returns
        a summary, or None if no results.

    Returns
    -------
    str
        The fallback answer text.
    """
    lang = _resolve_language(language)

    # Step 1: Try web search if enabled
    if (
        web_search_fn is not None
        and cfg.get("internet_fallback_enabled", True)
    ):
        try:
            web_answer = web_search_fn(query)
            if web_answer and web_answer.strip() and len(web_answer.strip()) >= 20:
                _log.info("KB fallback: web search provided answer for: %s", query[:80])
                return web_answer.strip()
        except Exception as exc:
            _log.debug("KB fallback: web search failed: %s", exc)

    # Step 2: "I don't know" — use language-specific message
    return NO_KB_MATCH_MESSAGES.get(lang, NO_KB_MATCH_MESSAGES["english"])


# ---------------------------------------------------------------------------
# Main guardrail entry point
# ---------------------------------------------------------------------------

def apply_knowledge_guardrails(
    answer: str,
    query: str,
    cfg: Dict[str, Any],
    *,
    kb_results: Optional[List[KBResult]] = None,
    language: str = "english",
    web_search_fn: Optional[Callable[[str], Optional[str]]] = None,
) -> GuardrailResult:
    """Apply knowledge guardrails to a generated answer.

    This function enforces three guardrail behaviors:

    1. **No KB match** — if ``kb_results`` is empty or all scores are
       below threshold, fall back to web search → "I don't know".
    2. **Stale result** — if the best KB result is older than 1 year,
       append a staleness note to the answer.
    3. **Source confidence** — score each KB result and use the best
       composite score to decide whether to trust the answer.

    Parameters
    ----------
    answer : str
        The generated answer to check.
    query : str
        The user's original question.
    cfg : dict
        Application configuration.
    kb_results : list[KBResult] or None
        KB results with metadata for scoring.
    language : str
        Response language (english/dutch/french or code).
    web_search_fn : callable or None
        ``(query) -> Optional[str]`` — web search fallback function.

    Returns
    -------
    GuardrailResult
        The guardrail result with the final answer.
    """
    lang = _resolve_language(language)
    kb_results = kb_results or []

    # --- CASE 1: No KB results at all → fallback chain ---
    if not kb_results:
        fallback = build_kb_fallback_answer(query, cfg, language, web_search_fn)
        # Determine if the fallback is a "no answer" or a web result
        no_answer_msg = NO_KB_MATCH_MESSAGES.get(lang, NO_KB_MATCH_MESSAGES["english"])
        is_no_answer = (fallback == no_answer_msg)
        action = "no_answer" if is_no_answer else "web_fallback"

        return GuardrailResult(
            original_answer=answer,
            final_answer=fallback,
            action=action,
            was_modified=True,
            details="no KB results found — used fallback chain",
        )

    # --- Score each KB result ---
    source_scores: List[SourceConfidence] = []
    for kb in kb_results:
        sc = compute_source_confidence(
            match_score=kb.match_score,
            updated_at=kb.updated_at,
            source_url=kb.source_url,
            cfg=cfg,
            language=language,
        )
        source_scores.append(sc)

    # Find best score
    best_score = max(sc.composite_score for sc in source_scores) if source_scores else 0.0

    # --- CASE 2: All scores below minimum threshold → fallback ---
    min_threshold = float(cfg.get("kb_min_source_confidence", 0.15))
    if best_score < min_threshold:
        fallback = build_kb_fallback_answer(query, cfg, language, web_search_fn)
        no_answer_msg = NO_KB_MATCH_MESSAGES.get(lang, NO_KB_MATCH_MESSAGES["english"])
        action = "no_answer" if fallback in (no_answer_msg, cfg.get("no_answer_phrase", "")) else "web_fallback"

        return GuardrailResult(
            original_answer=answer,
            final_answer=fallback,
            action=action,
            was_modified=True,
            source_scores=source_scores,
            best_score=best_score,
            details=f"all KB scores below threshold ({best_score:.3f} < {min_threshold})",
        )

    # --- CASE 3: Best result is stale → append note ---
    best_idx = max(range(len(source_scores)), key=lambda i: source_scores[i].composite_score)
    best_sc = source_scores[best_idx]

    if best_sc.is_stale and best_sc.stale_note:
        modified_answer = f"{answer.rstrip()} {best_sc.stale_note}"
        return GuardrailResult(
            original_answer=answer,
            final_answer=modified_answer,
            action="stale_note",
            was_modified=True,
            source_scores=source_scores,
            best_score=best_score,
            details=f"best KB result is stale — appended note (score={best_score:.3f})",
        )

    # --- CASE 4: All checks passed → answer is acceptable ---
    return GuardrailResult(
        original_answer=answer,
        final_answer=answer,
        action="pass",
        was_modified=False,
        source_scores=source_scores,
        best_score=best_score,
        details=f"all guardrail checks passed (best_score={best_score:.3f})",
    )
