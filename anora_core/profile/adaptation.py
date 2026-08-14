"""Tone, expertise, and language adaptation rules.

Milestone D features: language tracking and adaptation.
"""

from __future__ import annotations

import re
from typing import Optional

from anora_core.profile.models import UserProfile
from anora_core.profile.store import UserProfileStore

# After this many total queries the dominant language can override the config.
LANGUAGE_DOMINANCE_THRESHOLD = 50

# The dominant language must have at least this share of total queries.
LANGUAGE_DOMINANCE_RATIO = 0.6


def record_language_usage(
    profile_store: UserProfileStore,
    user_id: str,
    detected_language: str,
) -> Optional[str]:
    """Increment the counter for *detected_language* and return the new
    dominant language when the threshold is reached, or ``None``.

    Returns the dominant language string only when the profile's
    ``preferred_language`` actually changes (i.e. auto-switch happened).
    """
    profile = profile_store.get_or_create(user_id)
    lang = detected_language.lower()
    profile.language_usage_counts[lang] = profile.language_usage_counts.get(lang, 0) + 1

    total = sum(profile.language_usage_counts.values())
    switched: Optional[str] = None

    if total >= LANGUAGE_DOMINANCE_THRESHOLD:
        dominant = max(profile.language_usage_counts, key=profile.language_usage_counts.get)  # type: ignore[arg-type]
        dominant_count = profile.language_usage_counts[dominant]
        if dominant_count / total >= LANGUAGE_DOMINANCE_RATIO:
            if profile.preferred_language != dominant:
                profile.preferred_language = dominant
                switched = dominant

    profile_store.save_profile(profile)
    return switched


def get_dominant_language(profile: UserProfile) -> Optional[str]:
    """Return the dominant language if the threshold has been met, else None."""
    total = sum(profile.language_usage_counts.values())
    if total < LANGUAGE_DOMINANCE_THRESHOLD:
        return None
    dominant = max(profile.language_usage_counts, key=profile.language_usage_counts.get)  # type: ignore[arg-type]
    dominant_count = profile.language_usage_counts[dominant]
    if dominant_count / total >= LANGUAGE_DOMINANCE_RATIO:
        return dominant
    return None


# ---------------------------------------------------------------------------
# D3: Per-query expertise override detection
# ---------------------------------------------------------------------------

# Patterns that signal the user wants a simpler explanation (→ beginner).
_SIMPLIFY_PATTERNS = re.compile(
    r"\b("
    r"explain\s+simply|explain\s+like\s+i.m\s+(?:a\s+)?(?:5|five|beginner|child|kid|new)"
    r"|keep\s+it\s+simple|in\s+simple\s+terms|for\s+(?:a\s+)?beginner"
    r"|eli5|layman.s?\s+terms|dumb\s+it\s+down"
    # Dutch
    r"|leg\s+(?:het\s+)?eenvoudig\s+uit|voor\s+een\s+beginner|in\s+eenvoudige\s+woorden"
    # French
    r"|explique\s+simplement|pour\s+un\s+d[eé]butant|en\s+termes\s+simples"
    r")\b",
    re.IGNORECASE,
)

# Patterns that signal the user wants more depth (→ expert).
_DETAIL_PATTERNS = re.compile(
    r"\b("
    r"give\s+me\s+details|in\s+detail|be\s+technical|expert\s+mode"
    r"|go\s+(?:into\s+)?deep(?:er)?|full\s+detail|don.t\s+simplify|more\s+detail"
    r"|advanced\s+explanation|technical\s+explanation"
    # Dutch
    r"|geef\s+(?:me\s+)?details|in\s+detail|technisch\s+uitleggen"
    # French
    r"|donne(?:-moi)?\s+(?:les\s+)?d[eé]tails|en\s+d[eé]tail|explication\s+technique"
    r")\b",
    re.IGNORECASE,
)


def detect_expertise_override(text: str) -> Optional[str]:
    """Detect a per-query expertise override from the user's message.

    Returns ``"beginner"``, ``"expert"``, or ``None`` (no override detected).
    When ``None``, callers should fall back to the profile's stored
    ``expertise_level``.
    """
    if _SIMPLIFY_PATTERNS.search(text):
        return "beginner"
    if _DETAIL_PATTERNS.search(text):
        return "expert"
    return None


# ---------------------------------------------------------------------------
# D4: Tone adaptation — detect formal vs casual from user messages
# ---------------------------------------------------------------------------

# Signals that the user is writing formally.
_FORMAL_SIGNALS = re.compile(
    r"\b("
    r"could\s+you\s+(?:please|kindly)|would\s+you\s+(?:please|kindly|mind)"
    r"|i\s+would\s+(?:like|appreciate|prefer)"
    r"|please\s+(?:advise|provide|inform|clarify|explain|elaborate)"
    r"|may\s+i\s+(?:ask|request|inquire)"
    r"|kindly\s+\w+|with\s+regards?\s+to|i\s+appreciate"
    r"|thank\s+you\s+(?:very\s+much|in\s+advance|kindly)"
    r"|respectfully|sincerely|furthermore|nevertheless"
    # Dutch formal markers
    r"|zou\s+u\s+(?:alstublieft|alsjeblieft|zo\s+vriendelijk)"
    r"|gelieve\s+\w+|met\s+vriendelijke\s+groet|bij\s+voorbaat\s+dank"
    r"|graag\s+(?:zou\s+ik|ontvang\s+ik|had\s+ik)"
    r"|kunt\s+u\s+(?:mij|ons)"
    # French formal markers
    r"|pourriez[_-]vous|veuillez|je\s+vous\s+(?:prie|remercie|serais\s+reconnaissant)"
    r"|auriez[_-]vous\s+l.amabilit[eé]|cordialement|bien\s+[àa]\s+vous"
    r"|je\s+souhaiterais|merci\s+(?:beaucoup|infiniment|d.avance)"
    r")\b",
    re.IGNORECASE,
)

# Signals that the user is writing casually.
_CASUAL_SIGNALS = re.compile(
    r"(?:"
    r"\b(?:hey|heya|hiya|yo|sup|dude|bro|bruh|mate|lol|lmao|haha|omg"
    r"|gonna|wanna|gotta|kinda|sorta|nah|yeah|yep|yup|nope|idk|btw|tbh|imo"
    r"|thx|thanx|thnx|pls|plz|cuz|coz|dunno|lemme|gimme"
    # Dutch casual markers
    r"|hoi|hé|ey|joh|gast|maat|makker|tof|okee|oke|goh|zeg"
    r"|ff|effe|efkes|da.?s|ist|hoor|gewoon"
    # French casual markers
    r"|salut|coucou|bof|mdr|ptdr|ouais|mouais|nan|bah|tkt|stp|svp"
    r"|mec|gars|meuf|t.inqui[eè]te|tranquille"
    r")\b"
    r"|[!]{2,}"  # multiple exclamation marks
    r"|[?!]{3,}"  # heavy punctuation
    r"|(?:^|\s)[xX][dD]+(?:\s|$)"  # xD / XD
    r")",
    re.IGNORECASE,
)

# Rolling window size for tone scoring (last N messages).
_TONE_WINDOW = 10

# Minimum messages before the stored preference can auto-update.
_TONE_UPDATE_MIN_MESSAGES = 5

# Fraction of messages that must lean one way to update the stored preference.
_TONE_UPDATE_RATIO = 0.7


def detect_tone(text: str) -> Optional[str]:
    """Detect tone from a single message.

    Returns ``"formal"``, ``"casual"``, or ``None`` (ambiguous / neutral).
    """
    formal_match = bool(_FORMAL_SIGNALS.search(text))
    casual_match = bool(_CASUAL_SIGNALS.search(text))

    if formal_match and not casual_match:
        return "formal"
    if casual_match and not formal_match:
        return "casual"
    # Both or neither — ambiguous.
    return None


def detect_tone_override(text: str) -> Optional[str]:
    """Detect a per-query explicit tone override.

    Returns ``"formal"``, ``"casual"``, or ``"brief"`` when the user
    explicitly requests a tone change, or ``None`` when no override
    was detected.
    """
    # Explicit override phrases — the user is telling the assistant *how* to talk.
    _formal_override = re.search(
        r"\b("
        r"be\s+(?:more\s+)?formal|speak\s+formally|formal\s+(?:mode|tone|style)"
        r"|wees\s+(?:meer\s+)?formeel|formele\s+toon"
        r"|sois\s+(?:plus\s+)?formel|ton\s+formel|mode\s+formel"
        r")\b",
        text,
        re.IGNORECASE,
    )
    if _formal_override:
        return "formal"

    # Brief mode detection (Step 4.1)
    _brief_override = re.search(
        r"\b("
        r"be\s+(?:more\s+)?brief|brief\s+(?:mode|tone|style)|keep\s+it\s+(?:short|brief)"
        r"|(?:short|concise)\s+(?:answers?|replies?|responses?)"
        r"|just\s+the\s+(?:facts?|essentials?|basics?)"
        r"|wees\s+(?:meer\s+)?beknopt|beknopte?\s+(?:toon|modus)|kort\s+en\s+bondig"
        r"|sois\s+(?:plus\s+)?(?:bref|concis)|(?:mode|ton)\s+(?:bref|concis)"
        r"|r[eé]ponses?\s+(?:courtes?|br[eè]ves?)"
        r")\b",
        text,
        re.IGNORECASE,
    )
    if _brief_override:
        return "brief"

    _casual_override = re.search(
        r"\b("
        r"be\s+(?:more\s+)?casual|speak\s+casually|casual\s+(?:mode|tone|style)"
        r"|(?:talk|speak)\s+(?:to\s+me\s+)?(?:like\s+a\s+friend|normally|relaxed)"
        r"|be\s+(?:more\s+)?friendly|friendly\s+(?:mode|tone|style)"
        r"|wees\s+(?:meer\s+)?informeel|informele\s+toon|gewoon\s+praten"
        r"|wees\s+(?:meer\s+)?vriendelijk|vriendelijke\s+toon"
        r"|sois\s+(?:plus\s+)?d[eé]contract[eé]|ton\s+(?:d[eé]contract[eé]|informel)"
        r"|sois\s+(?:plus\s+)?amical|ton\s+amical"
        r")\b",
        text,
        re.IGNORECASE,
    )
    if _casual_override:
        return "casual"

    return None


def record_tone_signal(
    profile_store: UserProfileStore,
    user_id: str,
    detected_tone: str,
) -> Optional[str]:
    """Record a tone signal and update the stored preference when a trend emerges.

    Maintains a small rolling window of recent tone detections on the profile.
    When the window contains enough consistent signals the profile's
    ``tone_preference`` is updated.

    Returns the new tone string when the preference changed, else ``None``.
    """
    if detected_tone not in ("formal", "casual", "friendly", "brief"):
        return None

    profile = profile_store.get_or_create(user_id)

    # Use a private list on the profile to keep the rolling window.
    # ``_tone_signals`` is not persisted by dataclasses.asdict but we
    # store the final ``tone_preference`` which *is* persisted.
    if not hasattr(profile, "_tone_signals"):
        object.__setattr__(profile, "_tone_signals", [])
    signals: list = profile._tone_signals  # type: ignore[attr-defined]
    signals.append(detected_tone)
    if len(signals) > _TONE_WINDOW:
        signals[:] = signals[-_TONE_WINDOW:]

    switched: Optional[str] = None

    if len(signals) >= _TONE_UPDATE_MIN_MESSAGES:
        formal_count = signals.count("formal")
        casual_count = signals.count("casual")
        total = len(signals)
        if formal_count / total >= _TONE_UPDATE_RATIO and profile.tone_preference != "formal":
            profile.tone_preference = "formal"
            switched = "formal"
        elif casual_count / total >= _TONE_UPDATE_RATIO and profile.tone_preference != "casual":
            profile.tone_preference = "casual"
            switched = "casual"

    profile_store.save_profile(profile)
    return switched
