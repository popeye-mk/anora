"""
Long-term Memory Integration (Step 4.1)
=========================================

Integrates relevant long-term memory facts into conversation responses
naturally.  Uses the memory relevance scoring from Step 1.5 to decide
which facts to include.

When a relevant long-term memory fact exists for the current topic, it is
woven into the response naturally (e.g. "As you mentioned before, you
prefer...").

Public API:
    integrate_memory(query, answer, memory_results, cfg, language) -> MemoryIntegrationResult
        Check for relevant memory facts and weave them into the answer.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class MemoryIntegrationResult:
    """Result of memory integration into a response.

    Attributes
    ----------
    enriched_answer : str
        The answer with memory facts woven in (or original if none relevant).
    facts_used : list[str]
        The memory facts that were integrated.
    was_enriched : bool
        True if any memory facts were woven into the answer.
    """
    enriched_answer: str = ""
    facts_used: List[str] = field(default_factory=list)
    was_enriched: bool = False


# ---------------------------------------------------------------------------
# Trilingual memory integration phrases
# ---------------------------------------------------------------------------

_MEMORY_INTRO_PHRASES: Dict[str, List[str]] = {
    "en": [
        "As you mentioned before, {fact}.",
        "Based on what I know about you, {fact}.",
        "I remember that {fact}.",
        "Since {fact},",
    ],
    "nl": [
        "Zoals je eerder vermeldde, {fact}.",
        "Op basis van wat ik over je weet, {fact}.",
        "Ik herinner me dat {fact}.",
        "Aangezien {fact},",
    ],
    "fr": [
        "Comme vous l'avez mentionné, {fact}.",
        "D'après ce que je sais de vous, {fact}.",
        "Je me souviens que {fact}.",
        "Puisque {fact},",
    ],
}

# Phrases for when memory provides useful context
_MEMORY_CONTEXT_PHRASES: Dict[str, List[str]] = {
    "en": [
        "Given your preference for {fact}, ",
        "Knowing that {fact}, ",
        "Since you {fact}, ",
    ],
    "nl": [
        "Gezien je voorkeur voor {fact}, ",
        "Wetende dat {fact}, ",
        "Aangezien je {fact}, ",
    ],
    "fr": [
        "Étant donné votre préférence pour {fact}, ",
        "Sachant que {fact}, ",
        "Puisque vous {fact}, ",
    ],
}


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _normalize_lang(language: str) -> str:
    """Normalize language to 2-letter code."""
    lang = (language or "en").strip().lower()
    if lang in ("dutch", "nl", "ned", "nederlands"):
        return "nl"
    if lang in ("french", "fr", "fra", "français"):
        return "fr"
    return "en"


def _is_fact_already_in_answer(fact_value: str, answer: str) -> bool:
    """Check if the fact content is already present in the answer."""
    if not fact_value or not answer:
        return False
    # Normalize for comparison
    fact_lower = fact_value.lower().strip()
    answer_lower = answer.lower()

    # Direct substring match
    if fact_lower in answer_lower:
        return True

    # Check if key words from the fact are in the answer
    fact_words = set(re.findall(r'\b\w{4,}\b', fact_lower))
    if not fact_words:
        return False
    answer_words = set(re.findall(r'\b\w{4,}\b', answer_lower))
    overlap = fact_words & answer_words
    # If more than 70% of fact words are in the answer, consider it present
    if len(fact_words) > 0 and len(overlap) / len(fact_words) > 0.7:
        return True

    return False


def _format_fact_for_integration(key: str, value: str) -> str:
    """Format a memory fact for natural integration into a sentence.

    Converts "favorite_color: blue" → "your favorite color is blue".
    """
    key_clean = key.replace("_", " ").strip().lower()
    value_clean = value.strip()

    # Common patterns for natural phrasing
    if key_clean.startswith("my ") or key_clean.startswith("your "):
        return f"{key_clean} is {value_clean}"
    if key_clean.startswith("favorite") or key_clean.startswith("preferred"):
        return f"your {key_clean} is {value_clean}"
    if any(key_clean.startswith(p) for p in ("likes", "dislikes", "prefers")):
        return f"you {key_clean} {value_clean}"

    # Default: "your X is Y"
    return f"your {key_clean} is {value_clean}"


def _select_phrase(
    phrases: List[str],
    fact: str,
    index: int = 0,
) -> str:
    """Select a phrase template and fill in the fact."""
    template = phrases[index % len(phrases)]
    return template.format(fact=fact)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# Common words that should NOT count as topical overlap
_STOP_WORDS = frozenset({
    "what", "that", "this", "with", "from", "have", "been", "were",
    "will", "would", "could", "should", "about", "your", "they",
    "them", "their", "there", "here", "when", "where", "which",
    "does", "done", "make", "made", "like", "just", "also", "some",
    "more", "most", "very", "much", "many", "each", "every", "into",
    "over", "than", "then", "only", "know", "tell", "said", "says",
    "want", "need", "take", "give", "come", "came", "goes", "went",
    "back", "well", "good", "best", "last", "next", "same", "such",
    "even", "still", "keep", "kept", "find", "found", "show", "seen",
    "look", "help", "sure", "used", "using", "being", "other",
    "anora", "memory", "recall", "stored", "store", "remember",
})


def _query_relates_to_fact(query: str, key: str, value: str) -> bool:
    """Check if the query is topically related to the memory fact.

    Prevents injecting unrelated memory facts into answers.  Requires
    at least one significant non-stop word from the query to appear in
    the fact key or value (or vice versa).
    """
    if not query or (not key and not value):
        return False

    # Normalize: replace underscores with spaces so "favorite_color" → "favorite color"
    fact_text = f"{key} {value}".replace("_", " ").lower()
    query_text = query.replace("_", " ").lower()

    # Extract significant words (4+ chars), excluding stop words
    query_words = set(re.findall(r'\b[a-z]{4,}\b', query_text)) - _STOP_WORDS
    fact_words = set(re.findall(r'\b[a-z]{4,}\b', fact_text)) - _STOP_WORDS

    if not query_words or not fact_words:
        return False

    # At least one word must overlap
    return bool(query_words & fact_words)


def integrate_memory(
    query: str,
    answer: str,
    memory_results: List[Dict[str, Any]],
    cfg: Dict[str, Any],
    language: str = "en",
    *,
    max_facts: int = 2,
) -> MemoryIntegrationResult:
    """Check for relevant memory facts and weave them into the answer.

    Uses the memory relevance scoring from Step 1.5 to filter facts.
    Only facts above the relevance threshold AND topically related to
    the query are considered.

    Parameters
    ----------
    query : str
        The user's current query.
    answer : str
        The generated answer before memory integration.
    memory_results : list[dict]
        Raw results from ``memory_semantic_search`` — each dict should have
        ``"key"``, ``"value"``, and ``"score"`` fields.
    cfg : dict
        Anora configuration dict.
    language : str
        Response language code.
    max_facts : int
        Maximum number of memory facts to integrate (default 2).

    Returns
    -------
    MemoryIntegrationResult
        Contains the enriched answer and metadata about which facts were used.
    """
    result = MemoryIntegrationResult(enriched_answer=answer)

    if not answer or not memory_results:
        return result

    # Filter by relevance threshold (Step 1.5)
    try:
        from anora_core.memory.relevance import filter_by_relevance
        relevant = filter_by_relevance(memory_results, cfg)
    except ImportError:
        # Fallback: use all results with score >= 0.7
        threshold = float(cfg.get("memory_relevance_threshold", 0.7))
        relevant = [
            r for r in memory_results
            if float(r.get("score", 0.0)) >= threshold
        ]
        relevant.sort(key=lambda r: float(r.get("score", 0.0)), reverse=True)

    if not relevant:
        return result

    # Additional topical relevance check: only integrate facts that
    # share at least one significant word with the query.
    relevant = [
        r for r in relevant
        if _query_relates_to_fact(
            query,
            str(r.get("key", "")),
            str(r.get("value", "")),
        )
    ]

    if not relevant:
        return result

    lang_key = _normalize_lang(language)
    intro_phrases = _MEMORY_INTRO_PHRASES.get(lang_key, _MEMORY_INTRO_PHRASES["en"])
    context_phrases = _MEMORY_CONTEXT_PHRASES.get(lang_key, _MEMORY_CONTEXT_PHRASES["en"])

    facts_used: List[str] = []
    enriched = answer

    for i, mem in enumerate(relevant[:max_facts]):
        key = str(mem.get("key", "")).strip()
        value = str(mem.get("value", "")).strip()

        if not key or not value:
            continue

        # Skip if the fact is already in the answer
        if _is_fact_already_in_answer(value, enriched):
            continue

        # Format the fact for natural integration
        formatted_fact = _format_fact_for_integration(key, value)

        # Choose integration style based on position
        if i == 0 and len(enriched) > 50:
            # First fact: prepend as context
            context = _select_phrase(context_phrases, formatted_fact, i)
            # Lowercase the first letter of the answer if we're prepending
            if enriched and enriched[0].isupper():
                first_lower = enriched[0].lower() + enriched[1:]
                enriched = f"{context}{first_lower}"
            else:
                enriched = f"{context}{enriched}"
        else:
            # Additional facts or short answers: append as a note
            note = _select_phrase(intro_phrases, formatted_fact, i)
            enriched = f"{enriched} {note}"

        facts_used.append(f"{key}: {value}")

    if facts_used:
        result.enriched_answer = enriched
        result.facts_used = facts_used
        result.was_enriched = True
    else:
        result.enriched_answer = answer

    return result
