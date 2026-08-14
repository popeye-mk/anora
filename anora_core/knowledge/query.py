"""
Anora Query Processing Module
==============================

Query normalization and variant expansion.

Public API:
- looks_like_question(text)
- normalize_query_text(text)
- normalize_cache_key(text)
- normalize_intent_text(text)
- tokenize_query_text(text)
- extract_subject_from_prompt(text)
- build_query_variants(question)
- detect_ambiguity(text, context)

Translation helpers are re-exported from ``translation``.

Constants:
- QUESTION_PREFIXES
- TECH_TERM_EXPANSIONS
- COMMAND_LIKE_PREFIXES
- _CACHE_KEY_STOPWORDS
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from languages.parser import (
    normalize_command_text as _parser_normalize_command_text,
    strip_accents as _parser_strip_accents,
)

from anora_core.knowledge.translation import (  # noqa: F401  — public re-exports
    TRANSLATION_LANGUAGE_CODES,
    resolve_language_name,
    translate_text,
    should_machine_translate_message,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

QUESTION_PREFIXES: Tuple[str, ...] = (
    "what ", "whats ", "what's ", "who ", "where ", "when ", "why ", "how ",
    "can ", "could ", "would ", "should ", "do ", "does ", "did ", "is ", "are ",
    "wat ", "wie ", "waar ", "wanneer ", "waarom ", "hoe ", "kan ", "kun ",
    "que ", "quoi ", "qui ", "ou ", "où ", "quand ", "pourquoi ", "comment ",
    "est ce que ", "peux ", "pouvez ",
)

TECH_TERM_EXPANSIONS: Dict[str, str] = {
    "ai": "artificial intelligence",
    "api": "application programming interface",
    "cpu": "central processing unit",
    "dns": "domain name system",
    "gpu": "graphics processing unit",
    "ip": "internet protocol",
    "os": "operating system",
    "ram": "random access memory",
    "ssd": "solid state drive",
    "url": "uniform resource locator",
    "usb": "universal serial bus",
    "vpn": "virtual private network",
    "wifi": "wireless internet",
    "2fa": "two factor authentication",
}

# ---------------------------------------------------------------------------
# Query normalization
# ---------------------------------------------------------------------------


def looks_like_question(text: str) -> bool:
    cleaned = (text or "").strip().lower()
    if not cleaned:
        return False
    if cleaned.endswith("?"):
        return True
    if any(cleaned.startswith(prefix) for prefix in QUESTION_PREFIXES):
        return len(cleaned.split()) >= 2
    return False


def normalize_query_text(text: str) -> str:
    lowered = _parser_strip_accents((text or "").strip().lower())
    lowered = re.sub(r"\s+", " ", lowered)
    # Keep letters, numbers, spaces, and hyphens.
    lowered = re.sub(r"[^a-z0-9\s\-]", "", lowered)
    return lowered.strip()


# Stop words stripped from cache keys so paraphrases of the same topic
# converge to the same (or very similar) key, enabling higher exact-hit rates.
_CACHE_KEY_STOPWORDS: frozenset = frozenset({
    # English question / auxiliary / discourse words
    "what", "whats", "who", "where", "when", "why", "how",
    "can", "could", "will", "would", "should", "shall",
    "is", "are", "was", "were", "be", "been", "being",
    "do", "does", "did", "have", "has", "had",
    "a", "an", "the",
    "in", "on", "at", "of", "to", "for", "with", "about", "from", "by", "as",
    "i", "me", "my", "we", "you", "your", "it", "its",
    "this", "that", "these", "those",
    "and", "or", "but", "not", "no", "so",
    "tell", "explain", "describe", "give", "show", "say",
    "please", "help", "need", "like",
    # Dutch question / auxiliary / discourse words (accent-stripped)
    "wat", "wie", "waar", "wanneer", "waarom", "hoe", "kan",
    "een", "de", "het", "zijn", "waren",
    "ik", "mij", "mijn", "wij", "jij", "jouw",
    "dit", "dat", "deze", "die",
    "en", "maar", "niet", "nee",
    "vertel", "uitleg",
    # French question / auxiliary / discourse words (accent-stripped)
    "qu", "qui", "ou", "quand", "pourquoi", "comment", "quel", "quelle",
    "un", "une", "le", "la", "les", "du", "des",
    "est", "sont",
    "je", "moi", "mon", "ma", "nous", "vous",
    "ce", "cet", "cette", "ces",
    "et", "mais", "non", "pas",
    "dis", "expliquer",
})


def normalize_cache_key(text: str) -> str:
    """Normalize text for knowledge cache key lookup.

    Extends normalize_query_text() by stripping common stop words
    (question words, articles, prepositions, discourse markers) so
    paraphrases like "Belgian taxes" and "tell me about Belgian taxes"
    converge to the same cache key.

    Returns the base normalize_query_text() result if stop-word
    stripping would leave the key empty (e.g. very short queries).
    """
    base = normalize_query_text(text)
    tokens = [tok for tok in base.split() if tok not in _CACHE_KEY_STOPWORDS]
    return " ".join(tokens) if tokens else base


def normalize_intent_text(text: str) -> str:
    """Normalize text for intent matching and smooth common STT glitches."""
    normalized = _parser_normalize_command_text(text)
    if not normalized:
        return ""
    # Collapse repeated starting letters in a token: "wwhen" -> "when",
    # "ttell" -> "tell" (STT glitch pattern).
    # Two rules:
    #   1. Any letter repeated 3+ times at word start collapses.
    #   2. A doubled CONSONANT at word start collapses — no common
    #      EN/NL/FR word starts with a doubled consonant, but Dutch has
    #      many words starting with doubled VOWELS ("aan", "eend",
    #      "ook", "uur", "Aalst"), so vowels are preserved.
    normalized = re.sub(r"\b([a-z])\1{2,}([a-z]{2,})\b", r"\1\2", normalized)
    normalized = re.sub(
        r"\b([bcdfghjklmnpqrstvwxz])\1([a-z]{2,})\b", r"\1\2", normalized
    )
    return normalized


def tokenize_query_text(text: str) -> List[str]:
    normalized = normalize_query_text(text)
    if not normalized:
        return []
    return [tok for tok in normalized.split(" ") if tok]


# ---------------------------------------------------------------------------
# Subject extraction
# ---------------------------------------------------------------------------


def extract_subject_from_prompt(text: str) -> str:
    cleaned = normalize_query_text(text)
    prefixes = [
        "explain to me ",
        "can you explain ",
        "please explain ",
        "explain ",
        "what is the meaning of ",
        "what is the definition of ",
        "what does ",
        "what is ",
        "what are ",
        "whats ",
        "define ",
        "tell me about ",
        "tell me more about ",
        "describe ",
        "i want to know about ",
        "can you tell me about ",
        "how does ",
        "how do ",
        "who is ",
        "who was ",
        "where is ",
        "when did ",
        "when was ",
        "do you know ",
        "leg uit ",
        "vertel me ",
        "wat is ",
        "hoe werkt ",
        "hoe kan ik ",
        "waar kan ik ",
        "beschrijf ",
        "explique ",
        "dites moi ",
        "quest ce que ",
        "qu est ce que ",
        "comment faire ",
        "comment ",
        "ou puis je ",
        "decris ",
    ]
    for prefix in prefixes:
        if cleaned.startswith(prefix):
            return cleaned[len(prefix):].strip()
    return cleaned


# ---------------------------------------------------------------------------
# Query variant expansion
# ---------------------------------------------------------------------------

COMMAND_LIKE_PREFIXES: Tuple[str, ...] = (
    "open ", "launch ", "start ", "run ", "play ", "set ", "change ", "switch ", "turn ",
    "stop ", "enable ", "disable ", "create ", "delete ", "remove ", "remember ", "forget ",
    "note ", "task ", "remind ", "timer ",
)


def build_query_variants(question: str) -> List[str]:
    base = normalize_query_text(question)
    if not base:
        return []

    variants: List[str] = [base]
    subject = extract_subject_from_prompt(base)
    if subject and subject != base:
        variants.append(subject)
        variants.append(f"what is {subject}")

    if subject in TECH_TERM_EXPANSIONS:
        expanded = TECH_TERM_EXPANSIONS[subject]
        variants.append(expanded)
        variants.append(f"what is {expanded}")

    # Common STT miss for short acronyms: "dn" -> "dns".
    if subject.isalpha() and len(subject) == 2:
        plural_guess = subject + "s"
        variants.append(plural_guess)
        variants.append(f"what is {plural_guess}")

    if subject.isalpha() and 2 <= len(subject) <= 6:
        variants.append(f"{subject} acronym")

    deduped: List[str] = []
    seen: set = set()
    for item in variants:
        key = normalize_query_text(item)
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(item.strip())
    return deduped


# ---------------------------------------------------------------------------
# Query reformulation  (Milestone 3A.2)
# ---------------------------------------------------------------------------

# Patterns indicating a vague query that benefits from reformulation
_VAGUE_PRONOUNS = re.compile(
    r"\b("
    r"it|that|this|those|these|the thing|that thing|this thing"
    r"|het|dat|dit|deze|die|dat ding|dit ding"
    r"|ça|cela|ceci|ce truc"
    r")\b",
    re.I,
)

_VAGUE_PHRASES = re.compile(
    r"("
    r"what('|\u2019)?s that|what is that|what was that"
    r"|tell me more|go on|continue|explain more|more details"
    r"|wat is dat|vertel meer|ga verder|leg meer uit"
    r"|c'est quoi|dis m'en plus|continue"
    r")",
    re.I,
)


def _is_vague(text: str) -> bool:
    """Return True when the query is too vague to answer without context."""
    stripped = text.strip()
    words = stripped.split()
    if len(words) <= 3 and _VAGUE_PRONOUNS.search(stripped):
        return True
    if _VAGUE_PHRASES.search(stripped):
        return True
    # Very short queries with a question mark are often vague
    if len(words) <= 2 and stripped.endswith("?"):
        return True
    return False


def _recent_topics(
    conversation_history: List[Dict[str, Any]],
    max_turns: int = 6,
) -> List[str]:
    """Extract topic phrases from the most recent conversation turns."""
    topics: List[str] = []
    count = 0
    for entry in reversed(conversation_history or []):
        if count >= max_turns:
            break
        role = entry.get("role", "")
        text = (entry.get("text") or entry.get("content", "")).strip()
        if not text:
            continue
        count += 1
        if role == "user":
            subj = extract_subject_from_prompt(text)
            if subj and len(subj) >= 3:
                topics.append(subj)
        elif role == "assistant":
            # Grab first sentence core subject from bot reply
            first = re.split(r"[.!?\n]", text, maxsplit=1)[0].strip()
            m = re.match(
                r"^([A-Za-z0-9][A-Za-z0-9\-/\s]{1,60}?)\s+"
                r"(?:is|are|was|were|means|uses|refers\s+to|provides|involves)\b",
                first,
                re.I,
            )
            if m:
                candidate = m.group(1).strip(" ,:;-")
                if len(candidate) >= 3:
                    topics.append(candidate)
    return topics


def _memory_phrases(memory_snippets: List[Dict[str, Any]]) -> List[str]:
    """Extract value phrases from memory snippets."""
    phrases: List[str] = []
    for snip in memory_snippets or []:
        val = snip.get("value")
        if isinstance(val, str) and len(val.strip()) >= 3:
            phrases.append(val.strip())
        key = snip.get("key", "")
        if isinstance(key, str) and len(key) >= 3:
            phrases.append(key.replace("_", " "))
    return phrases


def _score_reformulation(
    candidate: str,
    original: str,
    conversation_history: List[Dict[str, Any]],
    memory_snippets: List[Dict[str, Any]],
) -> float:
    """Score a candidate reformulation: higher is better.

    Criteria:
    - Length gain over original (more specific is better, up to a point)
    - Token overlap with recent conversation topics
    - Token overlap with memory snippets
    - Penalise if still contains vague pronouns
    """
    norm_candidate = normalize_query_text(candidate)
    norm_original = normalize_query_text(original)
    cand_tokens = set(norm_candidate.split())
    orig_tokens = set(norm_original.split())

    # Length gain: reward moderate expansion (2-15 extra tokens ideal)
    added = len(cand_tokens - orig_tokens)
    length_score = min(added, 10) * 0.15

    # Conversation overlap
    topic_tokens: set = set()
    for t in _recent_topics(conversation_history):
        topic_tokens.update(normalize_query_text(t).split())
    conv_overlap = len(cand_tokens & topic_tokens) * 0.3

    # Memory overlap
    mem_tokens: set = set()
    for p in _memory_phrases(memory_snippets):
        mem_tokens.update(normalize_query_text(p).split())
    mem_overlap = len(cand_tokens & mem_tokens) * 0.2

    # Vagueness penalty
    vague_penalty = -0.5 if _VAGUE_PRONOUNS.search(candidate) else 0.0

    # Looks-like-question bonus
    question_bonus = 0.2 if looks_like_question(candidate) else 0.0

    return length_score + conv_overlap + mem_overlap + vague_penalty + question_bonus


def reformulate_query(
    text: str,
    conversation_history: List[Dict[str, Any]],
    memory_snippets: Optional[List[Dict[str, Any]]] = None,
) -> List[str]:
    """Build scored reformulations of a vague query using context and memory.

    If the query is already specific enough, returns a single-element list
    with the original text.

    Parameters
    ----------
    text:
        The raw user query.
    conversation_history:
        Recent conversation turns, each ``{"role": "user"|"assistant",
        "text": "..."}`` (or ``"content"`` key).
    memory_snippets:
        Relevant memory entries, each ``{"key": "...", "value": "..."}``.

    Returns
    -------
    list[str]
        Up to 3 candidate reformulations sorted best-first.  The original
        text is always included as a fallback.
    """
    stripped = (text or "").strip()
    if not stripped:
        return []

    if memory_snippets is None:
        memory_snippets = []

    # If the query is already specific, return as-is
    if not _is_vague(stripped):
        return [stripped]

    topics = _recent_topics(conversation_history)
    mem_phrases = _memory_phrases(memory_snippets)

    candidates: List[str] = []

    # --- Strategy 1: Replace vague pronoun with most recent topic ----------
    if topics:
        best_topic = topics[0]
        replaced = _VAGUE_PRONOUNS.sub(best_topic, stripped, count=1)
        replaced = replaced.strip()
        if replaced.lower() != stripped.lower():
            candidates.append(replaced)

    # --- Strategy 2: Build explicit question from topic + query intent -----
    if topics:
        best_topic = topics[0]
        # Determine question frame from original text
        lower = stripped.lower()
        if "more" in lower or "continue" in lower or "go on" in lower:
            candidates.append(f"tell me more about {best_topic}")
        elif lower.endswith("?") or any(
            lower.startswith(p) for p in ("what", "wat", "qu", "how", "hoe", "comment")
        ):
            candidates.append(f"what is {best_topic}")
        else:
            candidates.append(f"explain {best_topic}")

    # --- Strategy 3: Enrich with memory context ---------------------------
    if topics and mem_phrases:
        best_topic = topics[0]
        # Find a memory phrase related to the topic
        topic_norm = normalize_query_text(best_topic)
        topic_tokens = set(topic_norm.split())
        best_mem = None
        best_overlap = 0
        for mp in mem_phrases:
            mp_tokens = set(normalize_query_text(mp).split())
            overlap = len(mp_tokens & topic_tokens)
            if overlap > best_overlap:
                best_overlap = overlap
                best_mem = mp
        if best_mem:
            candidates.append(f"what is {best_topic} ({best_mem})")
        elif mem_phrases:
            candidates.append(f"what is {best_topic} regarding {mem_phrases[0]}")

    # Always include the original as last-resort fallback
    candidates.append(stripped)

    # Deduplicate preserving order
    seen: set = set()
    unique: List[str] = []
    for c in candidates:
        key = normalize_query_text(c)
        if key not in seen:
            seen.add(key)
            unique.append(c)

    # Score and sort (best first), keep top 3
    scored = sorted(
        unique,
        key=lambda c: _score_reformulation(
            c, stripped, conversation_history, memory_snippets,
        ),
        reverse=True,
    )
    return scored[:3]


# ---------------------------------------------------------------------------
# Disambiguation detection  (Milestone 3A.3)
# ---------------------------------------------------------------------------

@dataclass
class ClarificationQuestion:
    """A clarification question to present to the user."""

    term: str
    """The ambiguous term detected."""

    interpretations: List[str]
    """Possible meanings / referents."""

    question: str
    """The human-readable clarification question."""

    resolved: bool = False
    """True when context was sufficient to auto-resolve."""

    chosen: Optional[str] = None
    """The auto-resolved interpretation, if any."""


# Known ambiguous terms and their possible interpretations.
# Each key is a lowercase canonical form; values list the meanings.
_AMBIGUOUS_TERMS: Dict[str, List[str]] = {
    "paris":      ["Paris, France", "Paris, Texas"],
    "apple":      ["Apple (the technology company)", "apple (the fruit)"],
    "java":       ["Java (programming language)", "Java (Indonesian island)", "java (coffee)"],
    "mercury":    ["Mercury (planet)", "Mercury (element)", "Mercury (Roman god)"],
    "mars":       ["Mars (planet)", "Mars (Roman god)", "Mars (chocolate bar)"],
    "python":     ["Python (programming language)", "python (snake)"],
    "ruby":       ["Ruby (programming language)", "ruby (gemstone)"],
    "shell":      ["shell (command-line interface)", "shell (seashell)"],
    "swift":      ["Swift (programming language)", "swift (bird)", "Swift (Taylor Swift)"],
    "go":         ["Go (programming language)", "go (the board game)"],
    "rust":       ["Rust (programming language)", "rust (oxidation)"],
    "saturn":     ["Saturn (planet)", "Saturn (Roman god)", "Saturn (car brand)"],
    "jaguar":     ["Jaguar (car brand)", "jaguar (animal)"],
    "amazon":     ["Amazon (the company)", "Amazon (river/rainforest)"],
    "oracle":     ["Oracle (software company)", "oracle (prophecy/seer)"],
    "phoenix":    ["Phoenix, Arizona", "phoenix (mythological bird)"],
    "cambridge":  ["Cambridge, England", "Cambridge, Massachusetts"],
    "jordan":     ["Jordan (country)", "Michael Jordan", "Jordan (river)"],
    "tesla":      ["Tesla (car company)", "Nikola Tesla", "tesla (unit)"],
    "corona":     ["corona (virus/COVID)", "corona (beer)", "corona (solar phenomenon)"],
    "bergen":     ["Bergen, Norway", "Bergen (Mons), Belgium", "Bergen op Zoom, Netherlands"],
    "liege":      ["Liège, Belgium", "liege (feudal lord)"],
    "gent":       ["Ghent, Belgium", "gent (gentleman)"],
    "brugge":     ["Bruges, Belgium"],
    "brussels":   ["Brussels, Belgium"],
    "antwerp":    ["Antwerp, Belgium"],
    "antwerpen":  ["Antwerp, Belgium"],
    "mons":       ["Mons, Belgium", "Mons (other)"],
    "chad":       ["Chad (country)", "Chad (name)"],
    "turkey":     ["Turkey (country)", "turkey (bird)"],
    "georgia":    ["Georgia (country)", "Georgia (US state)"],
    "spring":     ["Spring (season)", "Spring (Java framework)", "spring (water source)"],
    "windows":    ["Windows (operating system)", "windows (glass panes)"],
    "bat":        ["bat (animal)", ".bat (batch file)", "bat (cricket/baseball)"],
    "eclipse":    ["Eclipse (IDE)", "eclipse (astronomical event)"],
    "docker":     ["Docker (containerisation platform)", "docker (dockworker)"],
    "flask":      ["Flask (Python framework)", "flask (container)"],
    "atom":       ["Atom (text editor)", "atom (physics)"],
    "volt":       ["volt (unit)", "Chevrolet Volt"],
    "spark":      ["Apache Spark", "spark (ignition)"],
    "tableau":    ["Tableau (data visualisation)", "tableau (French: painting/table)"],
}

# Context keywords that hint towards a specific interpretation.
# Maps (term, keyword) -> preferred interpretation.
_CONTEXT_HINTS: Dict[str, Dict[str, str]] = {
    "paris": {
        "france": "Paris, France",
        "french": "Paris, France",
        "europe": "Paris, France",
        "eiffel": "Paris, France",
        "belgium": "Paris, France",
        "texas": "Paris, Texas",
        "tx": "Paris, Texas",
        "usa": "Paris, Texas",
        "cowboys": "Paris, Texas",
    },
    "apple": {
        "iphone": "Apple (the technology company)",
        "mac": "Apple (the technology company)",
        "ios": "Apple (the technology company)",
        "macbook": "Apple (the technology company)",
        "silicon": "Apple (the technology company)",
        "steve jobs": "Apple (the technology company)",
        "tech": "Apple (the technology company)",
        "computer": "Apple (the technology company)",
        "software": "Apple (the technology company)",
        "fruit": "apple (the fruit)",
        "eat": "apple (the fruit)",
        "recipe": "apple (the fruit)",
        "pie": "apple (the fruit)",
        "tree": "apple (the fruit)",
        "orchard": "apple (the fruit)",
    },
    "java": {
        "programming": "Java (programming language)",
        "code": "Java (programming language)",
        "jdk": "Java (programming language)",
        "jvm": "Java (programming language)",
        "spring": "Java (programming language)",
        "class": "Java (programming language)",
        "island": "Java (Indonesian island)",
        "indonesia": "Java (Indonesian island)",
        "coffee": "java (coffee)",
        "brew": "java (coffee)",
        "beans": "java (coffee)",
    },
    "python": {
        "programming": "Python (programming language)",
        "code": "Python (programming language)",
        "pip": "Python (programming language)",
        "django": "Python (programming language)",
        "flask": "Python (programming language)",
        "script": "Python (programming language)",
        "import": "Python (programming language)",
        "snake": "python (snake)",
        "reptile": "python (snake)",
        "animal": "python (snake)",
    },
    "turkey": {
        "country": "Turkey (country)",
        "istanbul": "Turkey (country)",
        "ankara": "Turkey (country)",
        "turkish": "Turkey (country)",
        "bird": "turkey (bird)",
        "thanksgiving": "turkey (bird)",
        "meat": "turkey (bird)",
        "cook": "turkey (bird)",
        "recipe": "turkey (bird)",
    },
    "mercury": {
        "planet": "Mercury (planet)",
        "solar system": "Mercury (planet)",
        "orbit": "Mercury (planet)",
        "element": "Mercury (element)",
        "chemical": "Mercury (element)",
        "liquid metal": "Mercury (element)",
        "hg": "Mercury (element)",
        "thermometer": "Mercury (element)",
        "god": "Mercury (Roman god)",
        "roman": "Mercury (Roman god)",
        "mythology": "Mercury (Roman god)",
    },
    "mars": {
        "planet": "Mars (planet)",
        "nasa": "Mars (planet)",
        "rover": "Mars (planet)",
        "space": "Mars (planet)",
        "solar system": "Mars (planet)",
        "god": "Mars (Roman god)",
        "roman": "Mars (Roman god)",
        "war": "Mars (Roman god)",
        "chocolate": "Mars (chocolate bar)",
        "candy": "Mars (chocolate bar)",
        "bar": "Mars (chocolate bar)",
        "snack": "Mars (chocolate bar)",
    },
    "georgia": {
        "country": "Georgia (country)",
        "tbilisi": "Georgia (country)",
        "caucasus": "Georgia (country)",
        "state": "Georgia (US state)",
        "atlanta": "Georgia (US state)",
        "usa": "Georgia (US state)",
        "american": "Georgia (US state)",
    },
    "spring": {
        "season": "Spring (season)",
        "weather": "Spring (season)",
        "flowers": "Spring (season)",
        "java": "Spring (Java framework)",
        "boot": "Spring (Java framework)",
        "framework": "Spring (Java framework)",
        "bean": "Spring (Java framework)",
        "water": "spring (water source)",
        "mineral": "spring (water source)",
    },
    "windows": {
        "operating system": "Windows (operating system)",
        "microsoft": "Windows (operating system)",
        "os": "Windows (operating system)",
        "install": "Windows (operating system)",
        "update": "Windows (operating system)",
        "pc": "Windows (operating system)",
        "computer": "Windows (operating system)",
        "glass": "windows (glass panes)",
        "house": "windows (glass panes)",
        "clean": "windows (glass panes)",
        "curtain": "windows (glass panes)",
    },
}

# Regions that strongly imply proximity to certain place interpretations.
_REGION_PLACE_BIAS: Dict[str, Dict[str, str]] = {
    "paris": {
        "belgium": "Paris, France",
        "flanders": "Paris, France",
        "wallonia": "Paris, France",
        "brussels": "Paris, France",
        "france": "Paris, France",
        "europe": "Paris, France",
    },
    "cambridge": {
        "uk": "Cambridge, England",
        "england": "Cambridge, England",
        "europe": "Cambridge, England",
        "us": "Cambridge, Massachusetts",
        "usa": "Cambridge, Massachusetts",
        "massachusetts": "Cambridge, Massachusetts",
        "boston": "Cambridge, Massachusetts",
    },
    "georgia": {
        "europe": "Georgia (country)",
        "usa": "Georgia (US state)",
        "us": "Georgia (US state)",
    },
    "bergen": {
        "belgium": "Bergen (Mons), Belgium",
        "wallonia": "Bergen (Mons), Belgium",
        "norway": "Bergen, Norway",
        "europe": "Bergen, Norway",
        "netherlands": "Bergen op Zoom, Netherlands",
    },
    "phoenix": {
        "arizona": "Phoenix, Arizona",
        "usa": "Phoenix, Arizona",
        "us": "Phoenix, Arizona",
    },
}


def _build_context_blob(context: Dict[str, Any]) -> str:
    """Flatten context fields into a single lowercase string for searching."""
    parts: List[str] = []

    for turn in context.get("session_turns", []):
        text = turn.get("text") or turn.get("content", "")
        if text:
            parts.append(text)

    for snip in context.get("memory_snippets", []):
        if isinstance(snip, dict):
            for key in ("key", "value"):
                val = snip.get(key)
                if isinstance(val, str):
                    parts.append(val)
        elif isinstance(snip, str):
            parts.append(snip)

    profile = context.get("profile_snapshot", {})
    if isinstance(profile, dict):
        for val in profile.values():
            if isinstance(val, str):
                parts.append(val)
            elif isinstance(val, list):
                parts.extend(str(v) for v in val)

    return " ".join(parts).lower()


def _resolve_from_context(
    term: str,
    interpretations: List[str],
    context_blob: str,
    profile: Dict[str, Any],
) -> Optional[str]:
    """Try to auto-resolve an ambiguous term using available context.

    Returns the chosen interpretation, or ``None`` if context is
    insufficient to decide.
    """
    # 1. Check explicit context keyword hints
    hints = _CONTEXT_HINTS.get(term, {})
    for keyword, interp in hints.items():
        if keyword in context_blob:
            return interp

    # 2. Check region / geographic bias from user profile
    region = (profile.get("region") or "").lower()
    region_hints = _REGION_PLACE_BIAS.get(term, {})
    for region_key, interp in region_hints.items():
        if region_key in region or region_key in context_blob:
            return interp

    # 3. If only one interpretation is non-trivially unique → auto-pick
    if len(interpretations) == 1:
        return interpretations[0]

    return None


def _extract_candidate_terms(text: str) -> List[str]:
    """Extract words/bigrams from *text* that might be ambiguous.

    Returns lowercase candidate terms present in ``_AMBIGUOUS_TERMS``.
    """
    lower = text.lower()
    # Strip punctuation for matching but keep spaces
    cleaned = re.sub(r"[^a-z0-9\s]", "", lower).strip()
    tokens = cleaned.split()

    found: List[str] = []
    i = 0
    while i < len(tokens):
        # Try bigram first
        if i + 1 < len(tokens):
            bigram = f"{tokens[i]} {tokens[i + 1]}"
            if bigram in _AMBIGUOUS_TERMS:
                found.append(bigram)
                i += 2
                continue
        if tokens[i] in _AMBIGUOUS_TERMS:
            found.append(tokens[i])
        i += 1
    return found


def _build_question_text(
    term: str,
    interpretations: List[str],
) -> str:
    """Build a human-readable clarification question."""
    opts = " or ".join(interpretations[:4])
    return f"When you say \"{term}\", do you mean {opts}?"


def detect_ambiguity(
    text: str,
    context: Optional[Dict[str, Any]] = None,
) -> Optional[ClarificationQuestion]:
    """Detect ambiguous terms in *text* and try to auto-resolve via context.

    Parameters
    ----------
    text:
        The raw user query.
    context:
        A dict that may include ``session_turns``, ``memory_snippets``,
        and ``profile_snapshot`` (matching :class:`AgentContext` fields).

    Returns
    -------
    ClarificationQuestion | None
        A question to ask the user when the term is ambiguous and context
        does not resolve it.  Returns a *resolved* ``ClarificationQuestion``
        (with ``resolved=True`` and ``chosen`` set) when context suffices.
        Returns ``None`` when no ambiguity is detected.
    """
    if not text or not text.strip():
        return None

    if context is None:
        context = {}

    candidates = _extract_candidate_terms(text)
    if not candidates:
        return None

    context_blob = _build_context_blob(context)
    profile = context.get("profile_snapshot", {})
    if not isinstance(profile, dict):
        profile = {}

    # Process only the first ambiguous term found (avoid cascading questions)
    term = candidates[0]
    interpretations = _AMBIGUOUS_TERMS[term]

    resolved = _resolve_from_context(term, interpretations, context_blob, profile)
    if resolved:
        return ClarificationQuestion(
            term=term,
            interpretations=interpretations,
            question=_build_question_text(term, interpretations),
            resolved=True,
            chosen=resolved,
        )

    return ClarificationQuestion(
        term=term,
        interpretations=interpretations,
        question=_build_question_text(term, interpretations),
    )
