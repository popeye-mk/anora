"""Pronoun and follow-up resolution (Milestone A2).

Regex-based detection of pronouns ("it", "that", "there", "him") and short
follow-ups ("and tomorrow?", "what about Ghent?") with context substitution
from session history.  Called from the dispatcher *before* skill routing or
LLM generation so every downstream consumer sees a resolved query.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Pronoun / vague-reference patterns (EN + NL + FR)
# ---------------------------------------------------------------------------

_PRONOUNS = re.compile(
    r"\b("
    # English
    r"it|that|this|those|these|there|him|her|them|the same"
    r"|"
    # Dutch
    r"het|dat|dit|deze|die|daar|hem|haar|hen"
    r"|"
    # French
    r"ça|cela|ceci|celui|celle|y|là|lui|eux|elles"
    r")\b",
    re.I,
)

# Short conjunctive prefixes that signal a follow-up with new modifiers
# e.g. "and tomorrow?", "but what about Ghent?", "or next week?"
_CONTEXTUAL_PREFIX = re.compile(
    r"^("
    r"and\b|but\b|or\b|also\b|what about\b|how about\b"
    r"|en\b|maar\b|of\b|ook\b|wat met\b|hoe zit het met\b"   # Dutch
    r"|et\b|mais\b|ou\b|aussi\b|qu'en est-il de\b"            # French
    r")\s*",
    re.I,
)

# Stop words excluded when counting "content" terms in a short query
_STOP_WORDS = frozenset({
    "and", "but", "or", "also", "the", "a", "an", "is", "are", "was",
    "en", "maar", "of", "ook", "het", "de", "een", "is",
    "et", "mais", "ou", "aussi", "le", "la", "les", "un", "une", "est",
})

# Maximum word count to qualify as a "short follow-up"
_SHORT_THRESHOLD = 6

# Question scaffolding to strip when extracting a topic
_QUESTION_PREFIX = re.compile(
    r"^("
    r"what is|what are|what was|who is|who are|where is|where are"
    r"|how do i|how to|how can i|tell me about|explain|why does|why is"
    r"|can you|could you|do you know"
    r"|wat is|wat zijn|hoe kan ik|vertel me over|waarom|wie is"
    r"|qu'est-ce que|comment|pourquoi|qui est|où est"
    r")\s+",
    re.I,
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _extract_topic(text: str) -> str:
    """Pull the core topic from a user query by stripping question scaffolding."""
    cleaned = _QUESTION_PREFIX.sub("", text).strip().rstrip("?!.")
    words = cleaned.split()[:8]
    return " ".join(words) if words else ""


def _extract_entities(text: str) -> List[str]:
    """Extract likely named entities (capitalised phrases, tech acronyms)."""
    entities: List[str] = []
    # Multi-word capitalised phrases: "Active Directory", "Windows Server"
    for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", text):
        ent = m.group(1).strip()
        if len(ent) > 3 and ent not in entities:
            entities.append(ent)
    # Tech acronyms (2-6 uppercase letters): VLAN, DNS
    _skip = {"THE", "AND", "FOR", "BUT", "NOT", "YOU", "ARE", "WAS", "HAS"}
    for m in re.finditer(r"\b([A-Z]{2,6})\b", text):
        term = m.group(1)
        if term not in _skip and term not in entities:
            entities.append(term)
    return entities[:5]


def _best_reference(conversation: List[Dict[str, Any]]) -> str:
    """Determine the best referent from recent conversation turns.

    Walks backward through the conversation to find the most recent
    user query and assistant reply, then extracts a concise reference.
    """
    last_user = ""
    last_assistant = ""
    for entry in reversed(conversation):
        role = entry.get("role", "")
        text = (entry.get("text") or entry.get("content", "")).strip()
        if not text:
            continue
        if role == "assistant" and not last_assistant:
            last_assistant = text
        elif role == "user" and not last_user:
            last_user = text
        if last_user and last_assistant:
            break

    # Try entities from the user query first
    if last_user:
        entities = _extract_entities(last_user)
        if entities:
            return entities[0]

    # Try "X is ..." / "X uses ..." pattern from assistant reply
    if last_assistant:
        first_sentence = re.split(r"[.!?]", last_assistant, maxsplit=1)[0].strip()
        m = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9\-/\s]{1,60}?)\s+"
            r"(?:is|are|was|were|means|uses|refers\s+to|provides|involves|allows)\b",
            first_sentence, re.I,
        )
        if m:
            candidate = m.group(1).strip(" ,:;-")
            if len(candidate) >= 3:
                return candidate

    # Fall back to topic extraction from user query
    if last_user:
        topic = _extract_topic(last_user)
        if topic:
            return topic

    return ""


def _last_user_query(conversation: List[Dict[str, Any]]) -> str:
    """Return the text of the most recent user turn."""
    for entry in reversed(conversation):
        if entry.get("role") == "user":
            return (entry.get("text") or entry.get("content", "")).strip()
    return ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def resolve_references(
    query: str,
    conversation: List[Dict[str, Any]],
) -> str:
    """Expand pronouns and short follow-ups using recent conversation context.

    Returns the (possibly rewritten) query.  If no resolution is needed or
    there is no prior context, the original query is returned unchanged.

    Examples
    --------
    >>> resolve_references("and tomorrow?", [
    ...     {"role": "user", "text": "weather in Brussels"},
    ...     {"role": "assistant", "text": "It will be sunny."},
    ... ])
    'weather in Brussels tomorrow'

    >>> resolve_references("what about Ghent?", [
    ...     {"role": "user", "text": "weather in Brussels"},
    ...     {"role": "assistant", "text": "Sunny with 18°C."},
    ... ])
    'weather in Ghent'
    """
    if not query or not conversation:
        return query

    stripped = query.strip()
    words = stripped.split()
    word_count = len(words)

    reference = _best_reference(conversation)
    prev_user = _last_user_query(conversation)

    if not reference and not prev_user:
        return query

    # -----------------------------------------------------------------
    # Case 1: Conjunctive follow-up with a new modifier
    #         "and tomorrow?" → take previous query, swap the modifier
    # -----------------------------------------------------------------
    prefix_match = _CONTEXTUAL_PREFIX.match(stripped)
    if prefix_match and word_count <= _SHORT_THRESHOLD and prev_user:
        modifier = stripped[prefix_match.end():].strip().rstrip("?!.")
        if modifier:
            # Try to substitute location/time modifiers in the previous query
            rewritten = _substitute_modifier(prev_user, modifier)
            if rewritten != prev_user:
                return rewritten
            # If substitution didn't find a slot, append as context
            return f"{_extract_topic(prev_user)} {modifier}"
        # Bare conjunction ("and?") — just append context
        if reference:
            return f"{stripped} (context: {reference})"
        return query

    # -----------------------------------------------------------------
    # Case 2: Short query with pronouns → replace pronoun with referent
    # -----------------------------------------------------------------
    if word_count <= _SHORT_THRESHOLD and _PRONOUNS.search(stripped):
        if reference:
            resolved = _PRONOUNS.sub(reference, stripped, count=1)
            return resolved
        return query

    # -----------------------------------------------------------------
    # Case 3: "what about X?" pattern → reuse previous query structure
    #         with X swapped in for the original subject
    # -----------------------------------------------------------------
    what_about = re.match(
        r"^(?:what about|how about|wat met|hoe zit het met|qu'en est-il de)\s+(.+?)[?!.]*$",
        stripped, re.I,
    )
    if what_about and prev_user:
        new_subject = what_about.group(1).strip()
        rewritten = _substitute_modifier(prev_user, new_subject)
        if rewritten != prev_user:
            return rewritten
        # Rebuild from topic
        topic = _extract_topic(prev_user)
        if topic:
            return f"{topic} {new_subject}"

    return query


# ---------------------------------------------------------------------------
# Modifier substitution
# ---------------------------------------------------------------------------

# Known modifier categories for smarter substitution
_TIME_WORDS = frozenset({
    "today", "tomorrow", "yesterday", "tonight", "morning", "evening",
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "next week", "this week", "last week", "vandaag", "morgen", "gisteren",
    "aujourd'hui", "demain", "hier",
})

_TIME_PATTERN = re.compile(
    r"\b("
    r"today|tomorrow|yesterday|tonight|this morning|this evening|this afternoon"
    r"|monday|tuesday|wednesday|thursday|friday|saturday|sunday"
    r"|next week|this week|last week"
    r"|vandaag|morgen|gisteren|vanavond|overmorgen"
    r"|aujourd'hui|demain|hier|ce soir"
    r")\b",
    re.I,
)


def _substitute_modifier(prev_query: str, modifier: str) -> str:
    """Try to replace a time or location slot in the previous query.

    If *modifier* looks like a time word and the previous query contains a
    time slot, swap it.  If *modifier* looks like a place and the previous
    query contains a place-like word, swap it.  Otherwise return *prev_query*
    unchanged (caller will fall back to appending).
    """
    prev_clean = prev_query.rstrip("?!.")
    mod_lower = modifier.lower()

    # Time-for-time substitution
    if mod_lower in _TIME_WORDS or _TIME_PATTERN.search(modifier):
        if _TIME_PATTERN.search(prev_clean):
            return _TIME_PATTERN.sub(modifier, prev_clean, count=1)
        # No time word in previous query — append the modifier
        return f"{prev_clean} {modifier}"

    # Location-for-location substitution (capitalised word swap)
    # "weather in Brussels" + "Ghent" → "weather in Ghent"
    cap_words_prev = re.findall(r"\b([A-Z][a-z]{2,})\b", prev_clean)
    if cap_words_prev and modifier[0:1].isupper():
        # Replace the last capitalised word (most likely the location)
        target = cap_words_prev[-1]
        idx = prev_clean.rfind(target)
        if idx >= 0:
            return prev_clean[:idx] + modifier + prev_clean[idx + len(target):]

    return prev_query
