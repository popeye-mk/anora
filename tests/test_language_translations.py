"""Tests for languages/response_translations.py and languages/texts.py.

Covers: key lookup per language, missing-key fallback, pattern-based
translations, and no-crash on unknown keys.
"""

import pytest

from languages.parser import localized_text
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES
from languages.texts import LOCALIZED_TEXT
from languages.response_translations import (
    STATIC_RESPONSE_TRANSLATIONS,
    STATIC_RESPONSE_PATTERNS,
)

LANGS = SUPPORTED_SPEECH_LANGUAGES


# ── LOCALIZED_TEXT via localized_text() helper ───────────────────────────

class TestLocalizedTextLookup:
    """Test the localized_text() helper that reads from LOCALIZED_TEXT."""

    def test_english_lookup(self):
        result = localized_text(LOCALIZED_TEXT, LANGS, "goodbye", "english", "english")
        assert result == "Goodbye."

    def test_dutch_lookup(self):
        result = localized_text(LOCALIZED_TEXT, LANGS, "goodbye", "dutch", "english")
        assert result == "Tot ziens."

    def test_french_lookup(self):
        result = localized_text(LOCALIZED_TEXT, LANGS, "goodbye", "french", "english")
        assert result == "Au revoir."

    def test_format_kwargs_substituted(self):
        result = localized_text(
            LOCALIZED_TEXT, LANGS, "weather_unavailable", "english", "english",
            city="Brussels",
        )
        assert "Brussels" in result

    def test_missing_key_returns_empty_string(self):
        result = localized_text(
            LOCALIZED_TEXT, LANGS, "nonexistent_key_xyz", "english", "english",
        )
        assert result == ""

    def test_fallback_language_used_when_none(self):
        result = localized_text(LOCALIZED_TEXT, LANGS, "cancelled", None, "dutch")
        assert result == "Geannuleerd."


# ── LOCALIZED_TEXT structural completeness ───────────────────────────────

class TestLocalizedTextCompleteness:
    """Every key in LOCALIZED_TEXT must have entries for all three languages."""

    REQUIRED_LANGS = {"english", "dutch", "french"}

    @pytest.mark.parametrize("key", list(LOCALIZED_TEXT.keys()))
    def test_all_languages_present(self, key):
        missing = self.REQUIRED_LANGS - set(LOCALIZED_TEXT[key].keys())
        assert not missing, f"LOCALIZED_TEXT['{key}'] missing languages: {missing}"


# ── STATIC_RESPONSE_TRANSLATIONS ────────────────────────────────────────

class TestStaticResponseTranslations:
    def test_known_key_dutch(self):
        assert STATIC_RESPONSE_TRANSLATIONS["Goodbye."]["dutch"] == "Tot ziens."

    def test_known_key_french(self):
        assert STATIC_RESPONSE_TRANSLATIONS["Goodbye."]["french"] == "Au revoir."

    def test_unknown_key_returns_empty_dict(self):
        result = STATIC_RESPONSE_TRANSLATIONS.get("This key does not exist.", {})
        assert result == {}


# ── STATIC_RESPONSE_PATTERNS ────────────────────────────────────────────

class TestStaticResponsePatterns:
    def test_opening_pattern_dutch(self):
        for pattern, templates in STATIC_RESPONSE_PATTERNS:
            m = pattern.match("Opening Google Chrome")
            if m:
                assert templates["dutch"].format(*m.groups()) == "Openen: Google Chrome"
                return
        pytest.fail("No pattern matched 'Opening Google Chrome'")

    def test_current_time_pattern_french(self):
        for pattern, templates in STATIC_RESPONSE_PATTERNS:
            m = pattern.match("Current time: 14:30")
            if m:
                assert templates["french"].format(*m.groups()) == "Heure actuelle : 14:30"
                return
        pytest.fail("No pattern matched 'Current time: 14:30'")
