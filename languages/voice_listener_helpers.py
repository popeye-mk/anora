from typing import Sequence

from .parser import normalize_command_text


END_CONVERSATION_PHRASES = {
    # English
    "goodbye",
    "bye",
    "stop listening",
    "that's all",
    "thats all",
    # Dutch
    "tot ziens",
    "doei",
    "dag",
    "stop met luisteren",
    "dat is alles",
    "dat's alles",
    "genoeg",
    # French
    "au revoir",
    "salut",
    "arrête d'écouter",
    "arrete d'écouter",
    "arrête d'ecouter",
    "arrete d'ecouter",
    "c'est tout",
    "cest tout",
    "assez",
}

# Pre-normalized for accent/apostrophe/case-insensitive matching at call time.
_NORMALIZED_END_PHRASES = frozenset(
    normalize_command_text(p) for p in END_CONVERSATION_PHRASES
)


def has_conversation_expired(
    in_conversation: bool,
    conversation_expires: float,
    now: float,
) -> bool:
    return bool(in_conversation and now > conversation_expires)


def detect_wake_word(heard: str, wake_words: Sequence[str]) -> bool:
    heard_lower = str(heard or "").strip().lower()
    return any(heard_lower.startswith(word) for word in wake_words)


def is_addressable_utterance(
    heard: str,
    wake_words: Sequence[str],
    active_listen: bool,
    in_conversation: bool,
) -> bool:
    if active_listen or in_conversation:
        return True
    return detect_wake_word(heard, wake_words)


def should_emit_wake_hint(
    active_listen: bool,
    looks_like_question: bool,
    last_wake_hint: float,
    now: float,
    cooldown_seconds: float = 20.0,
) -> bool:
    if active_listen:
        return False
    if not looks_like_question:
        return False
    return (now - last_wake_hint) > float(cooldown_seconds)


def should_end_conversation(heard: str) -> bool:
    return normalize_command_text(heard) in _NORMALIZED_END_PHRASES