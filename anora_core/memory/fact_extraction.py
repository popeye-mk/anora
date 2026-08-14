"""
Fact Extraction & Noise Filtering
==================================

Regex-based extraction of learnable facts from user text and noise
filtering to prevent low-quality data from entering the learning pipeline.

Extracted from ``learning.py`` during Phase 2H-C1 to keep that module
focused on pending-fact CRUD and approval workflows.

Public API
----------
- ``FACT_PATTERNS`` – compiled regex rules mapping user text → fact keys.
- ``SENSITIVE_HINTS`` – tokens that signal sensitive data (block learning).
- ``propose_facts_from_text(text)`` – scan text and queue matching facts.
- ``normalize_learning_value(value)`` – clean a raw value string.
- ``is_learning_value_noisy(key, value)`` – decide if a value is junk.
"""

import re
from typing import List


# ============================================================================
# CONSTANTS - Sensitive Data Tokens
# ============================================================================

SENSITIVE_HINTS: List[str] = [
    "password", "passcode", "2fa", "otp", "bank",
    "credit card", "cvv", "pin", "secret", "ssn",
    "social security", "national insurance", "sort code",
    "account number", "routing number", "private key",
]


# ============================================================================
# CONSTANTS - Fact Extraction Rules
# ============================================================================

FACT_PATTERNS = [
    # Names and identity
    (re.compile(r"\bmy name is\s+(.+)$", re.I), "name"),
    (re.compile(r"\bcall me\s+(.+)$", re.I), "name"),
    # Keep this strict to avoid learning noise from phrases like "I'm tired" or "I'm from ...".
    (re.compile(r"\bi(?:'?m| am)\s+(?!from\b|in\b|at\b|located\b|living\b|a\b|an\b|the\b)([A-Za-z][A-Za-z'\- ]{1,40})$", re.I), "name"),
    (re.compile(r"\byou can call me\s+(.+)$", re.I), "name"),
    (re.compile(r"\bfirst name is\s+(.+)$", re.I), "firstname"),
    (re.compile(r"\blast name is\s+(.+)$", re.I), "lastname"),

    # Age and personal details
    (re.compile(r"\bi am\s+(\d{1,3})\s*years? old\b", re.I), "age"),
    (re.compile(r"\bi'm\s+(\d{1,3})\s*years? old\b", re.I), "age"),
    (re.compile(r"\bi(?:'m| am)\s+(\d{1,3})\b", re.I), "age"),
    (re.compile(r"\bmy age is\s+(\d{1,3})\b", re.I), "age"),
    (re.compile(r"\bi was born in\s+(\d{4})\b", re.I), "birth_year"),

    # GitHub and social media
    (re.compile(r"\bmy github is\s+([A-Za-z0-9-]+)\b", re.I), "github"),
    (re.compile(r"\bmy github(?:\s+(?:username|handle|account))? is\s+([A-Za-z0-9-]+)\b", re.I), "github"),
    (re.compile(r"\bgithub user?name is\s+([A-Za-z0-9-]+)\b", re.I), "github"),
    (re.compile(r"\bfind me on github as\s+([A-Za-z0-9-]+)\b", re.I), "github"),
    (re.compile(r"\bmy twitter is\s+(@?[A-Za-z0-9_]+)\b", re.I), "twitter"),
    (re.compile(r"\bmy instagram is\s+(@?[A-Za-z0-9_.]+)\b", re.I), "instagram"),
    (re.compile(r"\bmy linkedin is\s+(.+)$", re.I), "linkedin"),

    # Email and contact
    (re.compile(r"\bmy email(?:\s+(?:address|is))? is\s+(\S+@\S+)\b", re.I), "email"),
    (re.compile(r"\bemail me at\s+(\S+@\S+)\b", re.I), "email"),
    (re.compile(r"\bmy (?:phone|mobile|cell|number)(?:\s+(?:number|is))? is\s+([\d\s+()-]{7,20})\b", re.I), "phone"),
    (re.compile(r"\bcontact me at\s+([\d\s+()-]{7,20})\b", re.I), "phone"),

    # Location
    (re.compile(r"\bi live in\s+(.+)$", re.I), "city"),
    (re.compile(r"\bi(?:'m| am) from\s+(.+)$", re.I), "city"),
    (re.compile(r"\bi'm located in\s+(.+)$", re.I), "city"),
    (re.compile(r"\bmy (?:home)?\s*(?:city|town|place) is\s+(.+)$", re.I), "city"),
    (re.compile(r"\bi live on\s+(.+)$", re.I), "city"),
    (re.compile(r"\bmy country is\s+(.+)$", re.I), "country"),
    (re.compile(r"\bi'm in\s+(.+)$", re.I), "location"),

    # Education
    (re.compile(r"\bmy school is\s+(.+)$", re.I), "school"),
    (re.compile(r"\bi (?:go to|attend|study at)\s+(.+?)\s+(?:school|college|university|uni|academy)\b", re.I), "school"),
    (re.compile(r"\bi study at\s+(.+)$", re.I), "school"),
    (re.compile(r"\bmy university is\s+(.+)$", re.I), "university"),
    (re.compile(r"\bi'm a student at\s+(.+)$", re.I), "school"),
    (re.compile(r"\bmy major is\s+(.+)$", re.I), "major"),
    (re.compile(r"\bmy degree is\s+(.+)$", re.I), "degree"),
    (re.compile(r"\bi'm studying\s+(.+)$", re.I), "field_of_study"),

    # Work and career
    (re.compile(r"\bmy job is\s+(.+)$", re.I), "job"),
    (re.compile(r"\bi work as\s+(?:a|an)?\s*(.+)$", re.I), "job"),
    (re.compile(r"\bmy profession is\s+(.+)$", re.I), "job"),
    (re.compile(r"\bi work (?:at|for)\s+(.+)$", re.I), "employer"),
    (re.compile(r"\bmy company is\s+(.+)$", re.I), "employer"),
    (re.compile(r"\bi'm employed by\s+(.+)$", re.I), "employer"),
    (re.compile(r"\bmy role is\s+(.+)$", re.I), "job"),
    (re.compile(r"\bmy position is\s+(.+)$", re.I), "job"),

    # Interests and preferences
    (re.compile(r"\bi like\s+(.+)$", re.I), "preference"),
    (re.compile(r"\bi love\s+(.+)$", re.I), "preference"),
    (re.compile(r"\bi enjoy\s+(.+)$", re.I), "preference"),
    (re.compile(r"\bi'm into\s+(.+)$", re.I), "interest"),
    (re.compile(r"\bi'm interested in\s+(.+)$", re.I), "interest"),
    (re.compile(r"\bmy interests are?\s+(.+)$", re.I), "interests"),
    (re.compile(r"\bi hate\s+(.+)$", re.I), "dislike"),
    (re.compile(r"\bi don't like\s+(.+)$", re.I), "dislike"),

    # Favorites
    (re.compile(r"\bmy favourite\s+(.+?)\s+is\s+(.+)$", re.I), "favourite"),
    (re.compile(r"\bmy favorite\s+(.+?)\s+is\s+(.+)$", re.I), "favourite"),
    (re.compile(r"\bmy fave\s+(.+?)\s+is\s+(.+)$", re.I), "favourite"),
    (re.compile(r"\bi prefer\s+(.+)$", re.I), "preference"),

    # Hobbies and activities
    (re.compile(r"\bmy (?:hobby|hobbies) (?:is|are)\s+(.+)$", re.I), "hobbies"),
    (re.compile(r"\bi do\s+(.+)\s+in my spare time\b", re.I), "hobbies"),
    (re.compile(r"\bin my free time i\s+(.+)$", re.I), "hobbies"),
    (re.compile(r"\bi play\s+(.+)$", re.I), "hobby"),

    # Languages and skills
    (re.compile(r"\bi speak\s+(.+)$", re.I), "languages"),
    (re.compile(r"\bmy language is\s+(.+)$", re.I), "languages"),
    (re.compile(r"\bi'm fluent in\s+(.+)$", re.I), "languages"),
    (re.compile(r"\bmy native language is\s+(.+)$", re.I), "native_language"),
    (re.compile(r"\bi can code in\s+(.+)$", re.I), "programming_languages"),
    (re.compile(r"\bi know\s+(.+)$", re.I), "skill"),

    # Vehicles and belongings
    (re.compile(r"\bmy car is\s+(.+)$", re.I), "car"),
    (re.compile(r"\bi drive\s+(?:a|an)?\s*(.+)$", re.I), "car"),
    (re.compile(r"\bi own\s+(?:a|an)?\s*(.+)$", re.I), "possession"),
    (re.compile(r"\bmy bike is\s+(.+)$", re.I), "bike"),

    # Pets and family
    (re.compile(r"\bmy (?:dog|cat|pet)(?:'s name)? is\s+(.+)$", re.I), "pet"),
    (re.compile(r"\bi have a\s+(?:dog|cat|pet)\s+named\s+(.+)$", re.I), "pet"),
    (re.compile(r"\bmy family is\s+(.+)$", re.I), "family"),
    (re.compile(r"\bmy siblings are\s+(.+)$", re.I), "siblings"),
    (re.compile(r"\bmy (?:girlfriend|boyfriend|partner|spouse) is\s+(.+)$", re.I), "relationship"),

    # Personal dates and events
    (re.compile(r"\bmy birthday is\s+(.+)$", re.I), "birthday"),
    (re.compile(r"\bi was born on\s+(.+)$", re.I), "birthday"),
    (re.compile(r"\bmy anniversary is\s+(.+)$", re.I), "anniversary"),

    # Belgian-specific facts
    (re.compile(r"\bmy national (?:register )?number is\s+([\d.\s-]+)$", re.I), "national_register_number"),
    (re.compile(r"\bmy rijksregisternummer is\s+([\d.\s-]+)$", re.I), "national_register_number"),
    (re.compile(r"\bmy mutuality is\s+(.+)$", re.I), "mutuality"),
    (re.compile(r"\bmy mutuelle is\s+(.+)$", re.I), "mutuality"),
    (re.compile(r"\bmy ziekenfonds is\s+(.+)$", re.I), "mutuality"),
    (re.compile(r"\bmy (?:commune|municipality|gemeente) is\s+(.+)$", re.I), "municipality"),
    (re.compile(r"\bi(?:'m| am) registered (?:at|in)\s+(.+)$", re.I), "municipality"),
    (re.compile(r"\bi(?:'m| am) in\s+(flanders|wallonia|brussels|vlaanderen|walloni[eë]|bruxelles)\b", re.I), "region"),
    (re.compile(r"\bmy region is\s+(flanders|wallonia|brussels|vlaanderen|walloni[eë]|bruxelles)\b", re.I), "region"),
    (re.compile(r"\bi(?:'m| am) (?:a )?belgian\b", re.I), "nationality"),

    # Corrections
    (re.compile(r"\b(?:no|actually|wrong|incorrect|that's wrong|not true)[,.]?\s+(?:my\s+)?(\w+) is\s+(.+)$", re.I), "__correction__"),
    (re.compile(r"\b(?:i meant|i meant to say|correction)\s+(.+)$", re.I), "__note__"),
]


# ============================================================================
# NOISE PHRASES
# ============================================================================

_LEARN_NOISE_PHRASES: List[str] = [
    "working on",
    "here to assist",
    "here to help",
    "coming",
    "back",
    "local ai",
    "don't have direct access",
    "do not have direct access",
    "what are you",
    "hear me",
]


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def normalize_learning_value(value: str) -> str:
    """Normalize and clean a learning value string."""
    cleaned = " ".join((value or "").strip().split())
    cleaned = re.sub(r"^[\s,.;:!\-]+|[\s,.;:!\-]+$", "", cleaned)
    return cleaned


def is_learning_value_noisy(key: str, value: str) -> bool:
    """Determine if a learning value is noise and should be filtered."""
    text = (value or "").strip()
    if not text:
        return True

    lowered = text.lower()
    if any(phrase in lowered for phrase in _LEARN_NOISE_PHRASES):
        return True

    # Reject obvious question fragments and assistant-like disclaimers
    if "?" in text or lowered.startswith(("if ", "when ", "because ", "that ")):
        return True

    words = re.findall(r"[a-zA-Z0-9'-]+", text)
    if not words:
        return True

    # Broad defaults by key family
    if key == "name":
        if len(words) > 3:
            return True
        if any(w in lowered for w in ("assist", "working", "friend", "something", "local", "ai")):
            return True
        # Negation-leading values are never names ("I'm not sorry",
        # "ik ben niet boos", "je ne suis pas...") — this is how
        # name='not sorry' got stored once.
        if lowered.startswith(("not ", "niet ", "pas ", "no ", "never ")):
            return True
        # Common non-name statuses that are frequently said after "I'm ...".
        if lowered in {
            "fine", "good", "ok", "okay", "tired", "busy", "here", "back", "ready",
            "happy", "sad", "angry", "hungry", "sick", "new", "online", "offline",
            "sorry", "sure", "done", "lost", "late", "early", "right", "wrong",
            "moe", "ziek", "klaar", "terug", "boos", "blij",
            "fatigue", "malade", "desole", "désolé", "pret", "prêt",
        }:
            return True
    elif key in ("skill", "interest", "interests", "hobby", "hobbies"):
        if len(words) < 1 or len(words) > 6:
            return True
        if any(w in lowered for w in ("what", "hear", "here", "coming", "back")):
            return True
    else:
        if len(words) > 18:
            return True

    return False


# Keep the underscore-prefixed aliases so ``learning.py`` internal callers
# continue working without change after the extraction.
_normalize_learning_value = normalize_learning_value
_is_learning_value_noisy = is_learning_value_noisy


# ============================================================================
# FACT PROPOSAL
# ============================================================================

def propose_facts_from_text(text: str) -> list:
    """
    Scan user text for learnable facts and add them to pending.

    Returns a list of (key, value, status) tuples so callers can tell
    the user honestly what happened — especially conflicts, which used
    to be silent audit-log-only events (user repeated "my name is X"
    five times with zero feedback).

    Args:
        text: User input text to analyze
    """
    # Lazy import to avoid circular dependency (learning → anora)
    from anora_core.memory.learning import add_pending_fact

    try:
        from anora_core.utils import load_json, save_json, now_ts  # noqa: F401
    except ImportError:
        pass

    from anora import audit, CFG as GLOBAL_CFG

    outcomes: list = []

    if not GLOBAL_CFG.get("auto_learn_enabled", True):
        return outcomes

    lowered = (text or "").lower()
    if any(hint in lowered for hint in SENSITIVE_HINTS):
        audit({"type": "sensitive_detected", "text": text})
        return outcomes

    for regex, key in FACT_PATTERNS:
        match = regex.search(text.strip())
        if not match:
            continue

        base_confidence = 0.72
        if key in ("name", "age", "email", "phone", "city", "country", "job", "employer"):
            base_confidence = 0.85
        if key in ("interest", "interests", "skill", "hobby", "hobbies", "preference", "dislike"):
            base_confidence = 0.62

        if key == "__correction__" and GLOBAL_CFG.get("learn_on_correction"):
            # groups: 1=key-word, 2=value
            if match.lastindex and match.lastindex >= 2:
                corr_key = match.group(1).strip().lower()
                corr_val = match.group(2).strip()
                status = add_pending_fact(
                    corr_key,
                    corr_val,
                    source="correction",
                    confidence=0.95,
                    evidence_text=text,
                    rule_id=regex.pattern,
                )
                outcomes.append((corr_key, corr_val, status))
            continue

        if key == "favourite" and match.lastindex and match.lastindex >= 2:
            # groups: 1=category, 2=value  e.g. "my favourite colour is blue"
            fav_cat = match.group(1).strip().lower()
            fav_val = match.group(2).strip()
            status = add_pending_fact(
                f"favourite_{fav_cat}",
                fav_val,
                source="auto",
                confidence=0.88,
                evidence_text=text,
                rule_id=regex.pattern,
            )
            outcomes.append((f"favourite_{fav_cat}", fav_val, status))
            continue

        value = match.group(1).strip()
        status = add_pending_fact(
            key,
            value,
            source="auto",
            confidence=base_confidence,
            evidence_text=text,
            rule_id=regex.pattern,
        )
        outcomes.append((key, value, status))

    return outcomes


def describe_learning_outcomes(outcomes: list) -> str:
    """Build an honest user-facing reply from propose_facts_from_text results.

    Returns "" when there is nothing worth saying (no facts extracted).
    """
    if not outcomes:
        return ""

    from anora_core.memory.store import memory_get

    saved = [(k, v) for k, v, s in outcomes if s == "approved"]
    conflicts = [(k, v) for k, v, s in outcomes if s in ("conflict_with_memory", "auto_conflict_with_memory")]
    pending = [(k, v) for k, v, s in outcomes if s == "pending"]
    duplicates = [(k, v) for k, v, s in outcomes if s in ("already_saved", "duplicate_pending")]

    parts = []
    if saved:
        parts.append("Saved: " + ", ".join(f"{k} = {v}" for k, v in saved) + ".")
    for k, v in conflicts:
        current = memory_get(k)
        parts.append(
            f"I already have {k} = '{current}' stored, so I didn't overwrite it with '{v}'. "
            f"If '{v}' is correct, say: correct {k}={v}"
        )
    if pending:
        parts.append(
            "Pending your approval: " + ", ".join(f"{k} = {v}" for k, v in pending)
            + ". Say 'pending' to review, or 'autolearn on' to save automatically."
        )
    if duplicates and not (saved or conflicts or pending):
        parts.append("I already knew that — nothing new to save.")

    return " ".join(parts)
