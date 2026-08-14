"""
Tone Adaptation v2 (Step 4.1)
==============================

Extends the existing formal/casual tone system with a "brief" tone option.
Reads the user's profile for preferred tone and applies it to response
templates in all 3 languages (EN/NL/FR).

Supported tones:
- formal   — polished, professional, no contractions
- friendly — warm, conversational, contractions OK (default)
- brief    — minimal, concise, no filler, bullet-point style

Public API:
    adapt_tone(text, tone, language) -> str
        Apply tone transformation to a response text.
    get_tone_for_profile(profile) -> str
        Read the preferred tone from a user profile.
    TONE_TEMPLATES : dict
        Trilingual tone instruction templates for LLM prompts.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Optional

from anora_core.profile.models import UserProfile


# ---------------------------------------------------------------------------
# Tone instruction templates for LLM prompts (trilingual)
# ---------------------------------------------------------------------------

TONE_TEMPLATES: Dict[str, Dict[str, str]] = {
    "formal": {
        "en": (
            "Respond in a formal, professional tone. "
            "Use complete sentences. Avoid contractions and slang. "
            "Address the user respectfully."
        ),
        "nl": (
            "Antwoord in een formele, professionele toon. "
            "Gebruik volledige zinnen. Vermijd afkortingen en straattaal. "
            "Spreek de gebruiker respectvol aan."
        ),
        "fr": (
            "Répondez sur un ton formel et professionnel. "
            "Utilisez des phrases complètes. Évitez les contractions et l'argot. "
            "Adressez-vous à l'utilisateur avec respect."
        ),
    },
    "friendly": {
        "en": (
            "Respond in a warm, friendly tone. "
            "Contractions are fine. Be conversational and approachable. "
            "Like talking to a knowledgeable friend."
        ),
        "nl": (
            "Antwoord op een warme, vriendelijke toon. "
            "Afkortingen zijn prima. Wees informeel en benaderbaar. "
            "Alsof je praat met een slimme vriend."
        ),
        "fr": (
            "Répondez sur un ton chaleureux et amical. "
            "Les contractions sont acceptables. Soyez conversationnel et accessible. "
            "Comme si vous parliez à un ami compétent."
        ),
    },
    "brief": {
        "en": (
            "Be extremely concise. Give only the essential information. "
            "No filler words, no pleasantries. Use short sentences or bullet points. "
            "Get straight to the point."
        ),
        "nl": (
            "Wees extreem beknopt. Geef alleen de essentiële informatie. "
            "Geen opvulwoorden, geen beleefdheden. Gebruik korte zinnen of opsommingen. "
            "Kom direct ter zake."
        ),
        "fr": (
            "Soyez extrêmement concis. Donnez uniquement l'information essentielle. "
            "Pas de mots de remplissage, pas de politesses. Utilisez des phrases courtes ou des puces. "
            "Allez droit au but."
        ),
    },
}

# Mapping from profile tone_preference values to our canonical tones
_TONE_ALIASES: Dict[str, str] = {
    "formal": "formal",
    "formeel": "formal",
    "formel": "formal",
    "casual": "friendly",
    "friendly": "friendly",
    "vriendelijk": "friendly",
    "informeel": "friendly",
    "informel": "friendly",
    "décontracté": "friendly",
    "brief": "brief",
    "beknopt": "brief",
    "concis": "brief",
    "kort": "brief",
    "bref": "brief",
}

# Default tone when nothing is specified
DEFAULT_TONE = "friendly"

# Filler phrases to strip in "brief" mode (EN/NL/FR)
_FILLER_PATTERNS = [
    # English fillers
    re.compile(r"\b(?:well|so|basically|actually|you know|I think|let me|I would say|to be honest|in fact)\b,?\s*", re.I),
    re.compile(r"^(?:Sure!|Of course!|Absolutely!|Great question!|Good question!)\s*", re.I),
    re.compile(r"\s*(?:I hope this helps!?|Let me know if you need anything else!?|Feel free to ask!?)\s*$", re.I),
    # Dutch fillers
    re.compile(r"\b(?:nou|eigenlijk|zeg maar|weet je|ik denk|laat me)\b,?\s*", re.I),
    re.compile(r"^(?:Natuurlijk!|Zeker!|Goed zo!)\s*", re.I),
    re.compile(r"\s*(?:Ik hoop dat dit helpt!?|Laat het me weten!?)\s*$", re.I),
    # French fillers
    re.compile(r"\b(?:bon|alors|en fait|vous savez|je pense|laissez-moi)\b,?\s*", re.I),
    re.compile(r"^(?:Bien sûr!|Absolument!|Bonne question!)\s*", re.I),
    re.compile(r"\s*(?:J'espère que cela vous aide!?|N'hésitez pas!?)\s*$", re.I),
]


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def get_tone_for_profile(profile: Optional[UserProfile] = None) -> str:
    """Read the preferred tone from a user profile.

    Returns one of: ``"formal"``, ``"friendly"``, ``"brief"``.
    Defaults to ``"friendly"`` when no profile or preference is set.
    """
    if profile is None:
        return DEFAULT_TONE

    raw = (profile.tone_preference or "").strip().lower()
    return _TONE_ALIASES.get(raw, DEFAULT_TONE)


def normalize_tone(tone: Optional[str]) -> str:
    """Normalize a tone string to one of the canonical values.

    Returns ``"formal"``, ``"friendly"``, or ``"brief"``.
    """
    if not tone:
        return DEFAULT_TONE
    raw = tone.strip().lower()
    return _TONE_ALIASES.get(raw, DEFAULT_TONE)


def get_tone_instruction(tone: str, language: str = "en") -> str:
    """Get the LLM tone instruction for the given tone and language.

    Parameters
    ----------
    tone : str
        One of ``"formal"``, ``"friendly"``, ``"brief"``.
    language : str
        Language code (``"en"``, ``"nl"``, ``"fr"``).

    Returns
    -------
    str
        The tone instruction string for the LLM prompt.
    """
    canonical = normalize_tone(tone)
    lang_key = _normalize_lang(language)
    templates = TONE_TEMPLATES.get(canonical, TONE_TEMPLATES[DEFAULT_TONE])
    return templates.get(lang_key, templates["en"])


def adapt_tone(text: str, tone: str, language: str = "en") -> str:
    """Apply tone transformation to a response text.

    For ``"brief"`` tone: strips filler phrases and pleasantries.
    For ``"formal"`` tone: expands common contractions.
    For ``"friendly"`` tone: returns text unchanged (already the default style).

    Parameters
    ----------
    text : str
        The response text to adapt.
    tone : str
        Target tone (``"formal"``, ``"friendly"``, ``"brief"``).
    language : str
        Language code for language-specific transformations.

    Returns
    -------
    str
        The tone-adapted text.
    """
    if not text:
        return text

    canonical = normalize_tone(tone)

    if canonical == "brief":
        return _apply_brief(text)
    elif canonical == "formal":
        return _apply_formal(text, language)
    else:
        # friendly — no transformation needed
        return text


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


def _apply_brief(text: str) -> str:
    """Strip filler phrases and pleasantries for brief mode."""
    result = text
    for pattern in _FILLER_PATTERNS:
        result = pattern.sub("", result)

    # Clean up double spaces and leading/trailing whitespace
    result = re.sub(r"  +", " ", result).strip()

    # Remove empty lines
    lines = [line.strip() for line in result.split("\n") if line.strip()]
    return "\n".join(lines)


# English contractions → formal expansions
_CONTRACTIONS = {
    "don't": "do not",
    "doesn't": "does not",
    "didn't": "did not",
    "won't": "will not",
    "wouldn't": "would not",
    "can't": "cannot",
    "couldn't": "could not",
    "shouldn't": "should not",
    "isn't": "is not",
    "aren't": "are not",
    "wasn't": "was not",
    "weren't": "were not",
    "hasn't": "has not",
    "haven't": "have not",
    "hadn't": "had not",
    "I'm": "I am",
    "I'll": "I will",
    "I've": "I have",
    "I'd": "I would",
    "it's": "it is",
    "that's": "that is",
    "there's": "there is",
    "they're": "they are",
    "we're": "we are",
    "you're": "you are",
    "he's": "he is",
    "she's": "she is",
    "let's": "let us",
    "who's": "who is",
    "what's": "what is",
    "here's": "here is",
}


def _apply_formal(text: str, language: str = "en") -> str:
    """Expand contractions for formal mode (English only)."""
    lang = _normalize_lang(language)
    if lang != "en":
        return text

    result = text
    for contraction, expansion in _CONTRACTIONS.items():
        # Case-insensitive replacement preserving sentence position
        pattern = re.compile(re.escape(contraction), re.I)
        result = pattern.sub(expansion, result)

    return result
