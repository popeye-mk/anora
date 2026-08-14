import re
import unicodedata
import logging
from typing import Dict, List, Optional


_DUTCH_MARKERS = [
    # Greetings & common words
    "hallo", "goedemorgen", "goedemiddag", "goedenavond", "dag", "hoi",
    "bedankt", "dank je", "alsjeblieft", "graag", "ja", "nee",
    # Pronouns / determiners (3+ chars so they aren't filtered)
    "mijn", "jij", "wij", "het", "dat",
    # Question words
    "hoe", "waar", "waarom", "wanneer", "welke", "wie",
    # Strong multi-word phrases (+2 each)
    "help mij", "kan ik", "kun je", "kunt u", "ik wil", "ik heb nodig",
    "hoe kan ik", "vertel me", "leg uit", "ik zoek", "wil ik",
    "hoe laat", "wat is", "schakel naar", "zet taal op",
    # Smart home
    "zet aan", "zet uit", "doe aan", "doe uit", "licht aan", "licht uit",
    "thermostaat", "schakelaar",
    # Routines
    "maak routine", "voer routine uit", "draai routine",
    "toon routines", "mijn routines", "verwijder routine",
    # Belgium-specific vocabulary
    "gemeente", "gemeentehuis", "rijksregister", "identiteitskaart", "rijbewijs",
    "belasting", "dokter", "afspraak", "apotheek", "ziekenhuis",
    "huur", "werk", "verblijf", "wonen", "straat", "adres",
    "trein", "bus", "station", "hoeveel", "nederlands",
]

_FRENCH_MARKERS = [
    # Greetings & common words
    "bonjour", "bonsoir", "salut", "merci", "pardon", "voici",
    "oui", "non", "francais",
    # Question words
    "comment", "pourquoi", "quand", "quel", "quelle", "qui",
    # Strong multi-word phrases (+2 each)
    "aide moi", "s il vous plait", "quest ce", "jai besoin", "dites moi",
    "je veux", "je cherche", "je voudrais", "pouvez vous", "est ce que",
    "comment puis je", "qu est ce", "rendez vous", "quelle heure", "passe en",
    # Smart home
    "allume", "eteins", "allumer", "eteindre", "thermostat",
    # Routines
    "lance routine", "cree routine", "creer routine",
    "liste routines", "mes routines", "supprime routine",
    # Belgium-specific vocabulary
    "commune", "maison communale", "registre national", "carte identite",
    "permis conduire", "medecin", "impot", "pharmacie", "hopital",
    "bail", "travail", "sejour", "habiter", "rue", "adresse",
    "train", "gare", "heure", "combien", "pouvez", "peux",
]

_ENGLISH_MARKERS = [
    "hello", "hi", "thanks", "thank you", "please", "how", "where", "why",
    "when", "which", "what", "can i", "can you", "i need", "tell me",
    "explain", "doctor", "tax", "appointment", "municipality", "transport",
    # Smart home
    "turn on", "turn off", "switch on", "switch off", "thermostat", "device status",
    # Routines
    "create routine", "run routine", "list routines",
    "my routines", "delete routine",
]

_ALLOWED_SHORT_MARKERS = {"ja", "oui"}
_LOGGER = logging.getLogger(__name__)
_MISSING_LOCALIZATION_WARNINGS = set()


def strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text or "")
    return "".join(char for char in normalized if not unicodedata.combining(char))


def normalize_command_text(text: str) -> str:
    lowered = strip_accents((text or "").lower())
    lowered = lowered.replace("-", " ")
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def resolve_language_name(raw: str, supported_languages: Dict[str, dict]) -> Optional[str]:
    candidate = normalize_command_text(raw)
    if not candidate:
        return None

    for language_name, profile in supported_languages.items():
        aliases = [
            language_name,
            profile["display"],
            profile["default_stt"],
            *profile.get("stt_candidates", []),
            *profile.get("aliases", []),
        ]
        normalized_aliases = {normalize_command_text(alias) for alias in aliases if alias}
        if candidate in normalized_aliases:
            return language_name

        # Also accept aliases that appear as standalone words/phrases inside longer text
        # (e.g. "switch to nederlands please").
        padded = f" {candidate} "
        for alias in normalized_aliases:
            if alias and f" {alias} " in padded:
                return language_name

    if candidate == "en":
        return "english"
    if candidate == "nl":
        return "dutch"
    if candidate == "fr":
        return "french"
    return None


def get_language_profile(
    supported_languages: Dict[str, dict],
    language_name: Optional[str],
    fallback_language: str,
) -> dict:
    resolved = resolve_language_name(language_name or fallback_language, supported_languages) or "english"
    return supported_languages[resolved]


def localized_text(
    localized_templates: Dict[str, Dict[str, str]],
    supported_languages: Dict[str, dict],
    key: str,
    language_name: Optional[str],
    fallback_language: str,
    **kwargs,
) -> str:
    profile = get_language_profile(supported_languages, language_name, fallback_language)
    profile_key = resolve_language_name(profile["display"], supported_languages) or "english"
    templates = localized_templates.get(key, {})
    if key not in localized_templates:
        warning_key = ("missing_key", key)
        if warning_key not in _MISSING_LOCALIZATION_WARNINGS:
            _LOGGER.warning("Missing localization key: %s", key)
            _MISSING_LOCALIZATION_WARNINGS.add(warning_key)

    if templates and profile_key not in templates:
        warning_key = ("missing_language_template", key, profile_key)
        if warning_key not in _MISSING_LOCALIZATION_WARNINGS:
            _LOGGER.warning(
                "Missing localization template for key '%s' and language '%s'",
                key,
                profile_key,
            )
            _MISSING_LOCALIZATION_WARNINGS.add(warning_key)

    template = templates.get(profile_key) or templates.get("english", "")
    return template.format(**kwargs)


def stt_language_candidates(
    supported_languages: Dict[str, dict],
    language_name: Optional[str],
    fallback_language: str,
) -> List[str]:
    profile = get_language_profile(supported_languages, language_name, fallback_language)
    seen: List[str] = []
    for item in profile.get("stt_candidates", []):
        if item and item not in seen:
            seen.append(item)
    return seen or [profile["default_stt"]]


def _score_markers(normalized_text: str, markers: List[str]) -> int:
    """Score language markers using whole-token/phrase matching only."""
    padded = f" {normalized_text} "
    tokens = set(normalized_text.split())
    score = 0

    for raw_marker in markers:
        marker = normalize_command_text(raw_marker)
        if not marker:
            continue

        # Multi-word markers are strong signals.
        if " " in marker:
            if f" {marker} " in padded:
                score += 2
            continue

        # Ignore tiny 1-2 char tokens that are too ambiguous across languages,
        # except language-specific confirmations that are high-signal in context.
        if len(marker) <= 2 and marker not in _ALLOWED_SHORT_MARKERS:
            continue

        if marker in tokens:
            score += 1

    return score


def detect_code_switching(dutch_score: int, french_score: int) -> bool:
    """Detect Belgian code-switching (Dutch/French mixing).
    
    Returns True if both languages have meaningful presence (> 0 and within 2 points of each other),
    indicating mixed language input typical of Belgian bilingual speakers.
    """
    if dutch_score <= 0 or french_score <= 0:
        return False
    return abs(dutch_score - french_score) <= 2


def detect_language_by_markers(text: str) -> str:
    """Lightweight language guess from word presence in spoken text.
    
    For Belgian code-switching (Dutch/French mixing), intelligently handles ties
    rather than falling back to English.
    """
    normalized = normalize_command_text(text)
    if not normalized:
        return "english"

    if normalized == "ja":
        return "dutch"
    if normalized == "oui":
        return "french"

    dutch_score = _score_markers(normalized, _DUTCH_MARKERS)
    french_score = _score_markers(normalized, _FRENCH_MARKERS)
    english_score = _score_markers(normalized, _ENGLISH_MARKERS)

    # Detect code-switching (Belgian Dutch/French mixing)
    is_codeswitching = detect_code_switching(dutch_score, french_score)
    if is_codeswitching:
        _LOGGER.debug(
            "Code-switching detected (Dutch=%d, French=%d): %s",
            dutch_score,
            french_score,
            text[:60],
        )

    # Require a minimal signal to avoid random language flips.
    # For code-switching: accept score >= 1 since mixing is intentional signal
    # For single language: require >= 2
    top = max(dutch_score, french_score, english_score)
    if is_codeswitching:
        # Code-switching detected: both languages have signals, so lower threshold
        if max(dutch_score, french_score) < 1:
            return "english"
    else:
        # No code-switching: need stronger signal of single language
        if top < 2:
            return "english"

    # Strong single-language signal with sufficient margin
    if dutch_score >= french_score + 1 and dutch_score >= english_score + 1:
        return "dutch"
    if french_score >= dutch_score + 1 and french_score >= english_score + 1:
        return "french"
    if english_score >= dutch_score + 1 and english_score >= french_score + 1:
        return "english"
    
    # Tie-breaking: when scores are close, intelligently choose
    if is_codeswitching or abs(dutch_score - french_score) <= 1:
        # Code-switching or tied Dutch/French: prefer Dutch in Belgian context
        # (Flanders is majority Dutch-speaking, North-South bilingualism)
        if dutch_score > 0 or french_score > 0:
            _LOGGER.debug(
                "Language tie or code-switching (Dutch=%d, French=%d): preferring Dutch",
                dutch_score,
                french_score,
            )
            return "dutch" if dutch_score >= french_score else "french"
    
    # Default: choose highest scorer
    if dutch_score > french_score:
        return "dutch"
    if french_score > dutch_score:
        return "french"
    if english_score > 0:
        return "english"
    
    return "english"


def extract_language_switch_request(text: str, supported_languages: Dict[str, dict]) -> Optional[str]:
    normalized = normalize_command_text(text)
    prefixes = [
        "language",
        "set language to",
        "set language",
        "change language to",
        "change language",
        "switch language to",
        "switch language",
        "switch to",
        "use",
        "speak in",
        "speak",
        "taal",
        "stel taal in op",
        "stel taal in",
        "verander taal naar",
        "verander taal",
        "wissel naar",
        "gebruik",
        "spreek in",
        "spreek",
        "langue",
        "regle la langue sur",
        "change la langue en",
        "change la langue",
        "passe en",
        "utilise",
        "parle en",
        "parle",
    ]
    for prefix in sorted(prefixes, key=len, reverse=True):
        if normalized.startswith(prefix + " "):
            requested = resolve_language_name(normalized[len(prefix):].strip(), supported_languages)
            if requested:
                return requested

    # Fallback: detect switch intent + any mentioned supported language.
    switch_markers = [
        "language", "switch", "set", "change", "speak", "use",
        "taal", "wissel", "verander", "stel", "spreek", "gebruik",
        "langue", "passe", "change", "parle", "utilise", "regle",
    ]
    if any(marker in normalized for marker in switch_markers):
        requested = resolve_language_name(normalized, supported_languages)
        if requested:
            return requested
    return None
