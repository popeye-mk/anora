"""Conversation context tracker – follow-up & pronoun resolution.

Extracted from ``ollama_service.py`` (refactoring 2H-A2).
"""

import re
from typing import Any, Dict, List, Set

from anora_services.query_expansion import _normalize_terms

# ---------------------------------------------------------------------------
# Regex helpers
# ---------------------------------------------------------------------------

# Short / vague queries that signal a follow-up
_FOLLOWUP_SIGNALS = re.compile(
    r"^(tell me more|more|go on|continue|and|also|why|"
    r"what about|how about|explain|elaborate|details|"
    r"en dan|ga verder|meer|waarom|vertel meer|"
    r"et alors|pourquoi|plus de details|continue)"
    r"[?.!,\s]*$",
    re.I,
)

# Pronouns / vague references that need resolution
_PRONOUN_PATTERNS = re.compile(
    r"\b(it|that|this|those|these|the same|"
    r"het|dat|dit|deze|die|"          # Dutch
    r"ça|cela|ceci|celui|celle)\b",   # French
    re.I,
)

# Maximum words for a query to be considered "short" (follow-up candidate)
_SHORT_QUERY_THRESHOLD = 5

# Conjunctive prefixes that signal a follow-up with new modifiers
# e.g. "and tomorrow?", "but what about Ghent?", "or next week?"
_CONTEXTUAL_PREFIX = re.compile(
    r"^(and\b|but\b|or\b|also\b|what about\b|how about\b|"
    r"en\b|maar\b|of\b|ook\b|wat met\b|hoe zit het met\b|"   # Dutch
    r"et\b|mais\b|ou\b|aussi\b)\s*",                           # French
    re.I,
)

# Stop words to exclude when counting content terms in short follow-ups
_CONJUNCTIONS = frozenset({"and", "but", "or", "also", "the",
                           "en", "maar", "of", "ook", "het", "de",
                           "et", "mais", "ou", "aussi", "le", "la", "les"})


# ---------------------------------------------------------------------------
# _ConversationContext
# ---------------------------------------------------------------------------

class _ConversationContext:
    """Lightweight tracker that extracts topic/entity from recent exchanges."""

    __slots__ = ("last_topic", "last_entities", "last_user_query",
                 "last_assistant_reply", "last_doc_sources", "last_reference")

    def __init__(self) -> None:
        self.last_topic: str = ""
        self.last_entities: List[str] = []
        self.last_user_query: str = ""
        self.last_assistant_reply: str = ""
        self.last_doc_sources: List[str] = []
        self.last_reference: str = ""

    def update_from_conversation(self, conversation: List[Dict[str, Any]]) -> None:
        """Extract context from the most recent conversation exchanges."""
        if not conversation:
            return

        # Walk backwards to find last user + assistant pair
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

        self.last_user_query = last_user
        self.last_assistant_reply = last_assistant

        # Extract topic from last user query (longest meaningful terms)
        if last_user:
            self.last_topic = self._extract_topic(last_user)
            self.last_entities = self._extract_entities(last_user)

        # Also pull entities from assistant reply (it often names the subject)
        if last_assistant:
            reply_entities = self._extract_entities(last_assistant[:300])
            for ent in reply_entities:
                if ent not in self.last_entities:
                    self.last_entities.append(ent)

        # Track doc sources mentioned in recent exchanges
        self.last_doc_sources = []
        for entry in conversation[-4:]:
            text = (entry.get("text") or entry.get("content", "")).strip()
            for match in re.finditer(r"doc:([^:]+)", text):
                src = match.group(1).strip()
                if src and src not in self.last_doc_sources:
                    self.last_doc_sources.append(src)

        # Pick the best available reference for vague follow-ups such as
        # "tell me more about that".
        self.last_reference = self._pick_reference()

    def _pick_reference(self) -> str:
        """Return the best referent from recent user/assistant turns."""
        if self.last_entities:
            return self.last_entities[0]

        assistant = (self.last_assistant_reply or "").strip()
        if assistant:
            # Prefer subject-like phrase from definitions: "X is ...", "X are ..."
            first_sentence = re.split(r"[.!?]", assistant, maxsplit=1)[0].strip()
            m = re.match(r"^([A-Za-z0-9][A-Za-z0-9\-/\s]{1,60}?)\s+(?:is|are|means|refers\s+to)\b", first_sentence, re.I)
            if m:
                candidate = m.group(1).strip(" ,:;-")
                if len(candidate) >= 3:
                    return candidate

        if self.last_topic:
            return self.last_topic
        return ""

    @staticmethod
    def _extract_topic(text: str) -> str:
        """Pull the core topic from a query by stripping question scaffolding."""
        # Remove common question prefixes
        cleaned = re.sub(
            r"^(what is|what are|how do i|how to|how can i|tell me about|"
            r"explain|why does|why is|can you|could you|"
            r"wat is|wat zijn|hoe kan ik|vertel me over|waarom|"
            r"qu'est-ce que|comment|pourquoi)\s+",
            "", text, flags=re.I,
        ).strip().rstrip("?!.")
        # Keep up to 8 words of the core topic
        words = cleaned.split()[:8]
        return " ".join(words) if words else text.split()[-3:] and " ".join(text.split()[-3:])

    @staticmethod
    def _extract_entities(text: str) -> List[str]:
        """Extract likely named entities (capitalized multi-word phrases, tech terms)."""
        entities: List[str] = []
        # Capitalized phrases (2+ words): "Active Directory", "Windows Server"
        for match in re.finditer(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+)+)\b", text):
            ent = match.group(1).strip()
            if len(ent) > 3 and ent not in entities:
                entities.append(ent)
        # Known tech terms (all-caps or mixed): VLAN, DNS, DHCP, GPO, NAT, etc.
        for match in re.finditer(r"\b([A-Z]{2,6})\b", text):
            term = match.group(1)
            if term not in ("THE", "AND", "FOR", "BUT", "NOT", "YOU", "ARE", "WAS", "HAS"):
                if term not in entities:
                    entities.append(term)
        return entities[:5]  # Cap at 5


# Module-level singleton
_conv_ctx = _ConversationContext()


def _resolve_followup_query(
    prompt: str,
    conversation: List[Dict[str, Any]],
) -> str:
    """Expand vague follow-up queries using recent conversation context.

    Examples:
        "tell me more"      → "tell me more about VLAN trunking"
        "why?"              → "why? Context: you asked about DNS configuration"
        "what about that?"  → "what about DNS?"
    """
    if not prompt or not conversation:
        return prompt

    # Update context from conversation history
    _conv_ctx.update_from_conversation(conversation)
    followup_reference = _conv_ctx.last_topic or _conv_ctx.last_reference
    pronoun_reference = _conv_ctx.last_reference or _conv_ctx.last_topic

    stripped = prompt.strip()
    word_count = len(stripped.split())

    # Case 1: Pure follow-up signal ("tell me more", "why?", "go on")
    if _FOLLOWUP_SIGNALS.match(stripped):
        if followup_reference:
            return f"{stripped} about {followup_reference}"
        return prompt

    # Case 2: Short query with pronouns ("what is it?", "explain that")
    if word_count <= _SHORT_QUERY_THRESHOLD and _PRONOUN_PATTERNS.search(stripped):
        if pronoun_reference:
            # Replace the pronoun with the actual topic
            resolved = _PRONOUN_PATTERNS.sub(pronoun_reference, stripped, count=1)
            return resolved
        return prompt

    # Case 2b: Short conjunctive follow-up ("and tomorrow?", "but in Ghent?",
    # "or next week?").  These start with a conjunction and carry new modifiers
    # that only make sense in the context of the previous exchange.
    if word_count <= _SHORT_QUERY_THRESHOLD and followup_reference and _CONTEXTUAL_PREFIX.match(stripped):
        return f"{stripped} (context: {followup_reference})"

    # Case 3: Very short query (<=3 words) that isn't self-contained
    # Only inject context when the short query is clearly a continuation,
    # NOT when the user is expressing frustration or making meta-comments
    # like "really", "stop", "yes but", "not like this".
    _META_COMMENT = re.compile(
        r"^(stop|really|no|yes|ok|okay|fine|sure|yeah|nah|nope|wow|please|help|why)"
        r"([?.!,\s].*)?$",
        re.I,
    )
    if word_count <= 3 and followup_reference and not _META_COMMENT.match(stripped):
        # Check if the query has any substantial content words
        content_terms = _normalize_terms(stripped) - _CONJUNCTIONS
        if len(content_terms) <= 1:
            return f"{stripped} (context: {followup_reference})"

    return prompt
