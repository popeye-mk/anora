"""
Anora Translation Module
=========================

Machine translation helpers and language-code utilities.

Public API:
- resolve_language_name(raw)
- translate_text(text, target_language, source_language)
- should_machine_translate_message(message)

Constants:
- TRANSLATION_LANGUAGE_CODES
"""

import html
import re
from typing import Dict, Optional

import requests

from languages.parser import (
    detect_language_by_markers as _parser_detect_language_by_markers,
    resolve_language_name as _parser_resolve_language_name,
)
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES

from anora_core.utils import request_with_retry

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

TRANSLATION_LANGUAGE_CODES: Dict[str, str] = {
    "english": "en",
    "dutch": "nl",
    "french": "fr",
}

# ---------------------------------------------------------------------------
# Language helpers
# ---------------------------------------------------------------------------


def resolve_language_name(raw: str) -> Optional[str]:
    return _parser_resolve_language_name(raw, SUPPORTED_SPEECH_LANGUAGES)


# ---------------------------------------------------------------------------
# Machine translation
# ---------------------------------------------------------------------------


def _current_response_language_fn():
    """Deferred import of current_response_language to avoid circular imports."""
    from anora import current_response_language  # noqa: PLC0415
    return current_response_language


def translate_text(
    text: str,
    target_language: Optional[str],
    source_language: Optional[str] = None,
) -> Optional[str]:
    current_response_language = _current_response_language_fn()
    cleaned = (text or "").strip()
    resolved_target = resolve_language_name(target_language or current_response_language()) or "english"
    if not cleaned or resolved_target == "english":
        return cleaned

    detected_source = resolve_language_name(source_language or _parser_detect_language_by_markers(cleaned)) or "english"
    if detected_source == resolved_target:
        return cleaned

    source_code = TRANSLATION_LANGUAGE_CODES.get(detected_source, "en")
    target_code = TRANSLATION_LANGUAGE_CODES.get(resolved_target, "en")
    if source_code == target_code:
        return cleaned

    payload = cleaned[:450]
    api = (
        "https://api.mymemory.translated.net/get?q="
        + requests.utils.quote(payload)
        + f"&langpair={source_code}|{target_code}"
    )
    try:
        response = request_with_retry(api, max_retries=1, timeout=4)
        if not response:
            return None
        data = response.json()
        translated = html.unescape(str(data.get("responseData", {}).get("translatedText", "")).strip())
        return translated or None
    except Exception:
        return None


def should_machine_translate_message(message: str) -> bool:
    cleaned = (message or "").strip()
    if not cleaned:
        return False
    if re.search(r"https?://", cleaned):
        return False
    if cleaned.startswith(("Use:", "Opening ", "Opened ", "Searching ")):
        return False
    if "\n" in cleaned:
        return True
    if len(cleaned) >= 40 and re.search(r"[.!?]", cleaned):
        return True
    return len(cleaned.split()) >= 8
