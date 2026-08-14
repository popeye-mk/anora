from typing import List, Optional, Sequence, Tuple

from languages.parser import (
    detect_language_by_markers,
    extract_language_switch_request as _parser_extract_switch,
    normalize_command_text,
    resolve_language_name,
)
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES


# ── Non-English marker word sets for voice-input evidence gating ──────
_NL_EVIDENCE_WORDS = frozenset({
    "het", "dat", "hoe", "waar", "waarom", "wanneer", "welke",
    "wie", "mijn", "jij", "wij", "nee", "ja", "bedankt",
    "graag", "alsjeblieft", "hallo", "goedemorgen",
    "ik", "kan", "een", "niet", "wel", "ook", "voor", "maar",
    "nog", "van", "zijn", "veel", "goed", "dokter", "vinden",
})
_FR_EVIDENCE_WORDS = frozenset({
    "bonjour", "merci", "oui", "non", "comment", "pourquoi",
    "quand", "quel", "quelle", "qui",
    "trouver", "medecin", "belgique", "dans", "les", "des",
    "avec", "pour", "avoir", "faire", "cette", "aussi",
})
_NON_ENGLISH_EVIDENCE = _NL_EVIDENCE_WORDS | _FR_EVIDENCE_WORDS


def detect_response_language(
    text: str,
    typed_input: bool,
    configured_lang: str,
    session_cached_lang: Optional[str],
    active_response_lang: Optional[str],
) -> Tuple[str, Optional[str]]:
    """Detect the response language for *text* and return (language, cache_update).

    Parameters
    ----------
    text : str
        The user's input text.
    typed_input : bool
        True when the text came from the keyboard rather than voice.
    configured_lang : str
        The resolved configured language name from CFG
        (``typed_language`` when *typed_input* else ``speech_language``).
    session_cached_lang : str | None
        The current value of the per-session language cache slot.
    active_response_lang : str | None
        The ``response_language`` field from the active RequestContext.

    Returns
    -------
    (str, str | None)
        ``(detected_language, new_cache_value)`` — when *new_cache_value*
        is not ``None`` the caller must update the session cache slot.
    """
    # 1. Explicit language switch request — always wins.
    explicit = _parser_extract_switch(text, SUPPORTED_SPEECH_LANGUAGES)
    if explicit:
        return explicit, explicit

    # 2. Session cache: honour a previously detected non-English.
    if session_cached_lang and session_cached_lang != "english":
        return session_cached_lang, None

    # 3. Marker-based detection.
    detected = detect_language_by_markers(text)

    if detected != "english" and detected != configured_lang:
        # Marker detection disagrees with configured language.
        if typed_input:
            return detected, detected
        # Voice: require stronger evidence when configured == english.
        if configured_lang == "english":
            normalized = normalize_command_text(text)
            words = normalized.split()
            non_english_count = sum(1 for w in words if w in _NON_ENGLISH_EVIDENCE)
            if non_english_count < 2:
                detected = configured_lang
        else:
            return detected, detected

    if detected != "english":
        return detected, detected

    # 4. Conversational continuity for short voice follow-ups.
    if not typed_input:
        short_words = normalize_command_text(text).split()
        if 0 < len(short_words) <= 6 and active_response_lang:
            locked = resolve_language_name(active_response_lang, SUPPORTED_SPEECH_LANGUAGES)
            if locked and locked == configured_lang:
                return locked, None

    return configured_lang, None


def build_stt_candidates_for_session(
    primary_candidates: Sequence[str],
    fallback_candidates: Sequence[str],
) -> List[str]:
    ordered: List[str] = []
    for code in primary_candidates:
        normalized = str(code or "").strip()
        if normalized and normalized not in ordered:
            ordered.append(normalized)
    for code in fallback_candidates:
        normalized = str(code or "").strip()
        if normalized and normalized not in ordered:
            ordered.append(normalized)
    return ordered


def should_enforce_wake_word(
    wake_word_required: bool,
    typed_input: bool,
    bypass_wake_word: bool,
) -> bool:
    if typed_input:
        return False
    if bypass_wake_word:
        return False
    return bool(wake_word_required)
