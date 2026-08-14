"""
Strict Factual Mode Enforcement (Step 3.1)
============================================

When ``strict_factual_mode`` is ``True`` in ``anora_config.json``, this module
enforces three rules across **all** agents:

1. **Unsure** — If the answer lacks source backing or confidence is low,
   output a trilingual "I don't know" message instead of guessing.
2. **Ambiguous** — If the intent or query is ambiguous, ask the user to
   clarify before answering.
3. **Conflicting** — If two or more sources disagree, present both sides
   and recommend the user verify.

The module never guesses or extrapolates beyond what is in KB or memory.

Config keys (anora_config.json):
    strict_factual_mode  – bool, default True

Public API:
    enforce_strict_factual(answer, query, cfg, *, sources, language, ...)
        -> StrictFactualResult
    is_strict_factual_enabled(cfg) -> bool
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Trilingual response templates
# ---------------------------------------------------------------------------

# "I'm not sure" — used when the answer has no source backing
UNSURE_RESPONSES: Dict[str, str] = {
    "english": "I'm not sure about that. Can you help me with more details?",
    "dutch": "Ik ben daar niet zeker van. Kun je me meer details geven?",
    "french": "Je ne suis pas sûr(e) de cela. Pouvez-vous m'aider avec plus de détails ?",
}

# Clarification request — used when intent is ambiguous
AMBIGUOUS_RESPONSES: Dict[str, str] = {
    "english": "I'm not sure what you're asking about. Could you please clarify your question?",
    "dutch": "Ik weet niet precies wat je bedoelt. Kun je je vraag verduidelijken?",
    "french": "Je ne suis pas sûr(e) de comprendre votre question. Pourriez-vous la préciser ?",
}

# Conflicting sources — used when two sources disagree
CONFLICTING_RESPONSES: Dict[str, str] = {
    "english": "Source A says: {side_a} However, Source B says: {side_b} I'd recommend verifying this.",
    "dutch": "Bron A zegt: {side_a} Echter, bron B zegt: {side_b} Ik raad aan dit zelf te verifiëren.",
    "french": "La source A dit : {side_a} Cependant, la source B dit : {side_b} Je vous recommande de vérifier par vous-même.",
}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class StrictFactualResult:
    """Result of strict factual mode enforcement."""

    original_answer: str
    """The raw answer before enforcement."""

    final_answer: str
    """The answer after enforcement (may be replaced with unsure/clarification)."""

    action: str = "pass"
    """Action taken: 'pass' | 'unsure' | 'ambiguous' | 'conflicting'."""

    was_modified: bool = False
    """True if the answer was changed by enforcement."""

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
# Detection heuristics
# ---------------------------------------------------------------------------

# Markers that indicate the answer is uncertain / hedging
_UNCERTAINTY_MARKERS = (
    # English
    "i'm not sure", "i am not sure", "not sure", "i think",
    "maybe", "might", "possibly", "uncertain", "cannot confirm",
    "can't confirm", "i don't know", "i do not know",
    "i'm not certain", "i am not certain",
    "i don't have", "i do not have",
    "i'm unable to", "i am unable to",
    # Dutch
    "ik weet het niet", "ik ben niet zeker", "misschien",
    "mogelijk", "ik denk", "ik kan niet bevestigen",
    "ik heb geen", "ik ben niet in staat",
    # French
    "je ne sais pas", "je ne suis pas sûr", "peut-être",
    "possiblement", "je pense", "je ne peux pas confirmer",
    "je n'ai pas", "je ne suis pas en mesure",
)

# Markers that indicate the answer is speculative / extrapolating
_SPECULATION_MARKERS = (
    # English
    "probably", "likely", "it seems", "it appears",
    "i believe", "i assume", "i guess", "i suppose",
    "it could be", "it might be", "it may be",
    "based on my understanding", "from what i know",
    "generally speaking", "typically",
    # Dutch
    "waarschijnlijk", "het lijkt", "ik geloof",
    "ik neem aan", "ik vermoed", "het zou kunnen",
    "over het algemeen",
    # French
    "probablement", "il semble", "je crois",
    "je suppose", "il se pourrait", "il pourrait",
    "en général", "généralement",
)

# Negation markers for contradiction detection
_NEGATION_MARKERS: frozenset = frozenset({
    "not", "no", "never", "neither", "nor", "isn't", "aren't",
    "wasn't", "weren't", "won't", "don't", "doesn't", "didn't",
    "can't", "cannot", "shouldn't", "wouldn't", "couldn't",
    "false", "incorrect", "wrong", "untrue",
    "niet", "geen", "nooit",  # Dutch
    "ne", "pas", "jamais", "aucun",  # French
})


def _has_uncertainty(answer: str) -> bool:
    """Return True if the answer contains uncertainty markers."""
    lower = answer.lower()
    return any(marker in lower for marker in _UNCERTAINTY_MARKERS)


def _has_speculation(answer: str) -> bool:
    """Return True if the answer contains speculation markers."""
    lower = answer.lower()
    return any(marker in lower for marker in _SPECULATION_MARKERS)


def _is_unsourced(sources: List[str]) -> bool:
    """Return True if the answer has no meaningful source backing."""
    if not sources:
        return True
    # Filter out generic/empty sources
    meaningful = [s for s in sources if s and s.strip() and s.strip() != "llm"]
    return len(meaningful) == 0


def _detect_source_conflict(
    source_dicts: List[Dict[str, Any]],
) -> tuple[bool, str, str]:
    """Detect whether sources contain contradictory information.

    Uses keyword overlap + negation asymmetry (same approach as
    ``anora_core.knowledge.confidence.detect_source_contradiction``).

    Returns (has_conflict, side_a_text, side_b_text).
    """
    if len(source_dicts) < 2:
        return False, "", ""

    texts: List[str] = []
    for src in source_dicts:
        if isinstance(src, str):
            texts.append(src)
            continue
        for key in ("text", "content", "value", "snippet", "answer"):
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                texts.append(val.strip())
                break

    if len(texts) < 2:
        return False, "", ""

    for i in range(len(texts)):
        words_i = set(texts[i].lower().split())
        for j in range(i + 1, len(texts)):
            words_j = set(texts[j].lower().split())
            # Check topic overlap (at least 3 shared content words)
            shared = words_i & words_j
            content_shared = {w for w in shared if len(w) > 3}
            if len(content_shared) < 3:
                continue
            # Check if one has negation markers the other doesn't
            neg_i = words_i & _NEGATION_MARKERS
            neg_j = words_j & _NEGATION_MARKERS
            if neg_i != neg_j and (neg_i or neg_j):
                return True, texts[i], texts[j]

    return False, "", ""


def _is_ambiguous_query(query: str) -> bool:
    """Return True if the query is too vague or ambiguous to answer.

    Heuristic: queries with zero content words (only pronouns/determiners)
    are ambiguous.  A single clear content word (e.g. "status",
    "photosynthesis") is sufficient to form a valid query.
    """
    if not query or not query.strip():
        return True

    # Tokenize and filter stop words
    _STOP_WORDS = frozenset({
        "a", "an", "the", "is", "are", "was", "were", "be", "been",
        "do", "does", "did", "will", "would", "could", "should",
        "can", "to", "of", "in", "for", "on", "with", "at", "by",
        "it", "its", "this", "that", "these", "those", "i", "me",
        "my", "we", "our", "you", "your", "he", "him", "she", "her",
        "they", "them", "their", "what", "which", "who", "whom",
        "how", "where", "when", "why",
        "de", "het", "een", "en", "van", "ik", "te", "dat", "die",
        "op", "hij", "zij", "ze", "er", "maar", "niet", "ook", "met",
        "le", "la", "les", "un", "une", "des", "du", "et", "est",
        "que", "qui", "dans", "ce", "il", "ne", "sur", "se", "pas",
    })

    words = re.findall(r"[a-zA-ZÀ-ÿ0-9]+", query.lower())
    content_words = [w for w in words if w not in _STOP_WORDS and len(w) > 1]

    # Only flag as ambiguous if there are ZERO content words
    # (e.g. "it", "that", "what is" with no subject).
    # A single content word like "status" or "photosynthesis" is enough.
    if len(content_words) < 1:
        return True

    return False


# ---------------------------------------------------------------------------
# Main enforcement entry point
# ---------------------------------------------------------------------------

def is_strict_factual_enabled(cfg: Dict[str, Any]) -> bool:
    """Return True if strict factual mode is enabled in config."""
    return bool(cfg.get("strict_factual_mode", True))


def enforce_strict_factual(
    answer: str,
    query: str,
    cfg: Dict[str, Any],
    *,
    sources: Optional[List[str]] = None,
    source_dicts: Optional[List[Dict[str, Any]]] = None,
    language: str = "english",
    confidence: Optional[float] = None,
    is_definitive_skill: bool = False,
) -> StrictFactualResult:
    """Enforce strict factual mode on a generated answer.

    This is the main entry point called from ``post_dispatch.finalize_response()``
    when ``strict_factual_mode`` is enabled.

    Parameters
    ----------
    answer : str
        The generated answer to check.
    query : str
        The user's original question.
    cfg : dict
        Application configuration.
    sources : list[str], optional
        Source tags (e.g. ``["belgium-kb", "llm"]``).
    source_dicts : list[dict], optional
        Source dicts with text content for conflict detection.
    language : str
        Response language (english/dutch/french or code).
    confidence : float, optional
        Composite confidence score (0.0–1.0). If provided and low,
        triggers unsure behavior.
    is_definitive_skill : bool
        If True, the answer is from a deterministic skill and should
        not be modified by strict factual mode.

    Returns
    -------
    StrictFactualResult
        The enforcement result with the final answer.
    """
    if not is_strict_factual_enabled(cfg):
        return StrictFactualResult(
            original_answer=answer,
            final_answer=answer,
            action="pass",
            details="strict factual mode disabled",
        )

    # Definitive skill answers bypass strict factual mode
    if is_definitive_skill:
        return StrictFactualResult(
            original_answer=answer,
            final_answer=answer,
            action="pass",
            details="definitive skill answer — bypassed",
        )

    lang = _resolve_language(language)
    sources = sources or []
    source_dicts = source_dicts or []

    # --- CHECK 1: Conflicting sources → show both sides ---
    has_conflict, side_a, side_b = _detect_source_conflict(source_dicts)
    if has_conflict and side_a and side_b:
        template = CONFLICTING_RESPONSES.get(lang, CONFLICTING_RESPONSES["english"])
        conflict_answer = template.format(side_a=side_a, side_b=side_b)
        return StrictFactualResult(
            original_answer=answer,
            final_answer=conflict_answer,
            action="conflicting",
            was_modified=True,
            details=f"conflicting sources detected: '{side_a[:60]}' vs '{side_b[:60]}'",
        )

    # --- CHECK 2: Ambiguous query → ask for clarification ---
    if _is_ambiguous_query(query):
        clarification = AMBIGUOUS_RESPONSES.get(lang, AMBIGUOUS_RESPONSES["english"])
        return StrictFactualResult(
            original_answer=answer,
            final_answer=clarification,
            action="ambiguous",
            was_modified=True,
            details=f"query too ambiguous: '{query[:80]}'",
        )

    # --- CHECK 3: Unsure / no sources / speculation → "I don't know" ---
    # Trigger unsure if:
    #   a) No meaningful sources AND answer contains uncertainty/speculation
    #   b) Confidence is explicitly low (< 0.4)
    #   c) Answer contains speculation markers AND no source backing
    low_confidence = confidence is not None and confidence < 0.4
    unsourced = _is_unsourced(sources)
    has_uncertainty = _has_uncertainty(answer)
    has_speculation = _has_speculation(answer)

    if low_confidence or (unsourced and (has_uncertainty or has_speculation)):
        unsure_msg = UNSURE_RESPONSES.get(lang, UNSURE_RESPONSES["english"])
        reason_parts = []
        if low_confidence:
            reason_parts.append(f"low confidence ({confidence:.2f})")
        if unsourced:
            reason_parts.append("no source backing")
        if has_uncertainty:
            reason_parts.append("uncertainty markers detected")
        if has_speculation:
            reason_parts.append("speculation markers detected")

        return StrictFactualResult(
            original_answer=answer,
            final_answer=unsure_msg,
            action="unsure",
            was_modified=True,
            details="; ".join(reason_parts),
        )

    # --- All checks passed → answer is acceptable ---
    return StrictFactualResult(
        original_answer=answer,
        final_answer=answer,
        action="pass",
        details="all strict factual checks passed",
    )
