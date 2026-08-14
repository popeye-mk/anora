"""
Context Stitching v2 (Step 4.1)
================================

Upgrades conversation context tracking to remember the topic of the last
5 turns (not just the last 1).  Resolves pronouns ("it", "that", "him/her")
from the last 5 turns before routing.  When a reference is ambiguous across
turns, asks the user to clarify.

Public API:
    stitch_context(query, conversation, max_turns=5) -> StitchResult
        Resolves references, detects ambiguity, returns the resolved query
        or a clarification request.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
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

# Short conjunctive prefixes signalling a follow-up
_CONTEXTUAL_PREFIX = re.compile(
    r"^("
    r"and\b|but\b|or\b|also\b|what about\b|how about\b"
    r"|en\b|maar\b|of\b|ook\b|wat met\b|hoe zit het met\b"
    r"|et\b|mais\b|ou\b|aussi\b|qu'en est-il de\b"
    r")\s*",
    re.I,
)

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
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class StitchResult:
    """Result of context stitching.

    Attributes
    ----------
    resolved_query : str
        The query with pronouns resolved (or original if no resolution needed).
    needs_clarification : bool
        True when the reference is ambiguous and the user should be asked.
    clarification_prompt : str
        The clarification question to ask (empty when not needed).
    topics_last_5 : list[str]
        Topics detected in the last 5 turns.
    referent : str
        The resolved referent (empty if none found).
    was_resolved : bool
        True if a pronoun or follow-up was actually resolved.
    """
    resolved_query: str = ""
    needs_clarification: bool = False
    clarification_prompt: str = ""
    topics_last_5: List[str] = field(default_factory=list)
    referent: str = ""
    was_resolved: bool = False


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
    for m in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", text):
        ent = m.group(1).strip()
        if len(ent) > 3 and ent not in entities:
            entities.append(ent)
    _skip = {"THE", "AND", "FOR", "BUT", "NOT", "YOU", "ARE", "WAS", "HAS"}
    for m in re.finditer(r"\b([A-Z]{2,6})\b", text):
        term = m.group(1)
        if term not in _skip and term not in entities:
            entities.append(term)
    return entities[:5]


def _extract_referent_from_turn(text: str, response: str) -> str:
    """Extract the best referent from a single turn (user text + bot response)."""
    # Try entities from user text first
    entities = _extract_entities(text)
    if entities:
        return entities[0]

    # Try "X is ..." pattern from bot response
    if response:
        first_sentence = re.split(r"[.!?]", response, maxsplit=1)[0].strip()
        m = re.match(
            r"^([A-Za-z0-9][A-Za-z0-9\-/\s]{1,60}?)\s+"
            r"(?:is|are|was|were|means|uses|refers\s+to|provides|involves|allows)\b",
            first_sentence, re.I,
        )
        if m:
            candidate = m.group(1).strip(" ,:;-")
            if len(candidate) >= 3:
                return candidate

    # Fall back to topic extraction
    topic = _extract_topic(text)
    return topic


def _collect_referents(
    conversation: List[Dict[str, Any]],
    max_turns: int = 5,
) -> List[Dict[str, str]]:
    """Walk backward through conversation and collect referents from last N user turns.

    Returns a list of dicts with 'referent', 'user_text', 'turn_index' keys,
    ordered from most recent to oldest.
    """
    referents: List[Dict[str, str]] = []
    user_turns_seen = 0

    # Walk backward through conversation entries
    i = len(conversation) - 1
    last_assistant = ""

    while i >= 0 and user_turns_seen < max_turns:
        entry = conversation[i]
        role = entry.get("role", "")
        text = (entry.get("text") or entry.get("content", "")).strip()

        if role == "assistant":
            last_assistant = text
        elif role == "user" and text:
            ref = _extract_referent_from_turn(text, last_assistant)
            if ref:
                referents.append({
                    "referent": ref,
                    "user_text": text,
                    "turn_index": str(user_turns_seen),
                })
            user_turns_seen += 1
            last_assistant = ""

        i -= 1

    return referents


def _collect_topics(
    conversation: List[Dict[str, Any]],
    max_turns: int = 5,
) -> List[str]:
    """Extract topics from the last N user turns."""
    from anora_core.conversation.session_store import detect_topic

    topics: List[str] = []
    user_turns_seen = 0

    for entry in reversed(conversation):
        if user_turns_seen >= max_turns:
            break
        role = entry.get("role", "")
        text = (entry.get("text") or entry.get("content", "")).strip()
        if role == "user" and text:
            topic = detect_topic(text)
            if topic and topic not in topics:
                topics.append(topic)
            user_turns_seen += 1

    return topics


def _has_pronoun(text: str) -> bool:
    """Check if text contains a pronoun that might need resolution."""
    return bool(_PRONOUNS.search(text))


def _is_short_followup(text: str) -> bool:
    """Check if text is a short follow-up query."""
    words = text.strip().split()
    return len(words) <= _SHORT_THRESHOLD


def _detect_ambiguity(
    referents: List[Dict[str, str]],
) -> bool:
    """Detect if the referent is ambiguous across recent turns.

    Ambiguity occurs when the two most recent turns have different referents
    and neither is clearly dominant.
    """
    if len(referents) < 2:
        return False

    ref_a = referents[0]["referent"].lower().strip()
    ref_b = referents[1]["referent"].lower().strip()

    # If they're the same or one contains the other, not ambiguous
    if ref_a == ref_b:
        return False
    if ref_a in ref_b or ref_b in ref_a:
        return False

    return True


# ---------------------------------------------------------------------------
# Clarification prompt builders (trilingual)
# ---------------------------------------------------------------------------

_CLARIFICATION_TEMPLATES = {
    "en": 'I\'m not sure what you\'re referring to. Did you mean "{option_a}" or "{option_b}"?',
    "nl": 'Ik weet niet zeker waarnaar je verwijst. Bedoel je "{option_a}" of "{option_b}"?',
    "fr": 'Je ne suis pas sûr de ce à quoi vous faites référence. Voulez-vous dire "{option_a}" ou "{option_b}" ?',
}


def _build_clarification(
    referents: List[Dict[str, str]],
    language: str = "en",
) -> str:
    """Build a clarification prompt when the reference is ambiguous."""
    lang = language.lower()
    if lang in ("dutch", "nl", "ned", "nederlands"):
        lang_key = "nl"
    elif lang in ("french", "fr", "fra", "français"):
        lang_key = "fr"
    else:
        lang_key = "en"

    template = _CLARIFICATION_TEMPLATES.get(lang_key, _CLARIFICATION_TEMPLATES["en"])

    option_a = referents[0]["referent"] if referents else "?"
    option_b = referents[1]["referent"] if len(referents) > 1 else "?"

    return template.format(option_a=option_a, option_b=option_b)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def stitch_context(
    query: str,
    conversation: List[Dict[str, Any]],
    *,
    max_turns: int = 5,
    language: str = "en",
) -> StitchResult:
    """Resolve pronouns and short follow-ups using the last N conversation turns.

    This is the v2 context stitching engine that improves on the original
    ``resolve_references()`` by:
    - Looking at the last 5 turns (not just the last 1)
    - Detecting ambiguous references across turns
    - Asking for clarification when the reference is unclear
    - Tracking topics across the last 5 turns

    Parameters
    ----------
    query : str
        The user's current query.
    conversation : list[dict]
        Conversation history (list of ``{"role": ..., "text": ...}`` dicts).
    max_turns : int
        Number of past user turns to consider (default 5).
    language : str
        Response language for clarification prompts.

    Returns
    -------
    StitchResult
        Contains the resolved query, clarification info, and topic tracking.
    """
    result = StitchResult(resolved_query=query)

    if not query or not conversation:
        return result

    stripped = query.strip()
    words = stripped.split()
    word_count = len(words)

    # Collect referents and topics from last N turns
    referents = _collect_referents(conversation, max_turns=max_turns)
    topics = _collect_topics(conversation, max_turns=max_turns)
    result.topics_last_5 = topics

    if not referents:
        return result

    has_pronoun = _has_pronoun(stripped)
    is_short = _is_short_followup(stripped)
    has_prefix = bool(_CONTEXTUAL_PREFIX.match(stripped))

    # Only attempt resolution if the query contains pronouns or is a short follow-up
    if not has_pronoun and not (is_short and has_prefix):
        return result

    # Check for ambiguity when the query has a pronoun
    if has_pronoun and _detect_ambiguity(referents):
        result.needs_clarification = True
        result.clarification_prompt = _build_clarification(referents, language)
        return result

    # Use the most recent referent for resolution
    best_referent = referents[0]["referent"]
    result.referent = best_referent

    # Case 1: Conjunctive follow-up ("and tomorrow?", "what about Ghent?")
    if has_prefix and is_short:
        prefix_match = _CONTEXTUAL_PREFIX.match(stripped)
        if prefix_match:
            modifier = stripped[prefix_match.end():].strip().rstrip("?!.")
            if modifier:
                prev_user = referents[0]["user_text"] if referents else ""
                if prev_user:
                    prev_topic = _extract_topic(prev_user)
                    if prev_topic:
                        result.resolved_query = f"{prev_topic} {modifier}"
                        result.was_resolved = True
                        return result
            # Bare conjunction — append context
            if best_referent:
                result.resolved_query = f"{stripped} (context: {best_referent})"
                result.was_resolved = True
                return result

    # Case 2: Short query with pronouns → replace pronoun with referent
    if is_short and has_pronoun and best_referent:
        resolved = _PRONOUNS.sub(best_referent, stripped, count=1)
        result.resolved_query = resolved
        result.was_resolved = True
        return result

    # Case 3: Longer query with pronouns — still resolve if we have a clear referent
    if has_pronoun and best_referent and not _detect_ambiguity(referents):
        resolved = _PRONOUNS.sub(best_referent, stripped, count=1)
        result.resolved_query = resolved
        result.was_resolved = True
        return result

    return result
