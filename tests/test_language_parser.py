"""Tests for languages/parser.py — intent/language detection (EN, FR, NL)."""

import pytest

from languages.parser import (
    detect_language_by_markers,
    extract_language_switch_request,
    normalize_command_text,
    resolve_language_name,
    strip_accents,
)
from languages.profiles import SUPPORTED_SPEECH_LANGUAGES

LANGS = SUPPORTED_SPEECH_LANGUAGES


# ── detect_language_by_markers: English ──────────────────────────────────

class TestDetectEnglish:
    def test_plain_english_sentence(self):
        assert detect_language_by_markers("hello can you tell me the time") == "english"

    def test_english_question(self):
        assert detect_language_by_markers("where is the nearest doctor please") == "english"

    def test_empty_or_nonsense_defaults_english(self):
        assert detect_language_by_markers("") == "english"
        assert detect_language_by_markers("xyz 42") == "english"

    def test_english_smart_home_markers(self):
        assert detect_language_by_markers("turn on the living room light please") == "english"
        assert detect_language_by_markers("turn off the thermostat") == "english"


# ── detect_language_by_markers: Dutch ────────────────────────────────────

class TestDetectDutch:
    def test_dutch_greeting_and_question(self):
        assert detect_language_by_markers("hallo hoe gaat het met jou") == "dutch"

    def test_dutch_municipality_vocabulary(self):
        assert detect_language_by_markers("waar is het gemeentehuis alsjeblieft") == "dutch"

    def test_single_word_ja_returns_dutch(self):
        assert detect_language_by_markers("ja") == "dutch"

    def test_dutch_smart_home_markers(self):
        assert detect_language_by_markers("zet aan de lamp alsjeblieft") == "dutch"
        assert detect_language_by_markers("doe uit het licht") == "dutch"


# ── detect_language_by_markers: French ───────────────────────────────────

class TestDetectFrench:
    def test_french_greeting_and_question(self):
        assert detect_language_by_markers("bonjour comment puis je trouver la gare") == "french"

    def test_french_civic_vocabulary(self):
        assert detect_language_by_markers("je cherche la maison communale pour un rendez vous") == "french"

    def test_single_word_oui_returns_french(self):
        assert detect_language_by_markers("oui") == "french"

    def test_french_smart_home_markers(self):
        assert detect_language_by_markers("allume la lampe merci") == "french"
        assert detect_language_by_markers("eteins le thermostat") == "french"


# ── extract_language_switch_request ──────────────────────────────────────

class TestExtractLanguageSwitchRequest:
    @pytest.mark.parametrize(
        "text, expected",
        [
            ("switch to dutch", "dutch"),
            ("switch to english", "english"),
            ("passe en francais", "french"),
            ("wissel naar nederlands", "dutch"),
            ("set language to french", "french"),
            ("speak in english", "english"),
        ],
    )
    def test_switch_commands(self, text, expected):
        assert extract_language_switch_request(text, LANGS) == expected

    def test_no_switch_intent_returns_none(self):
        assert extract_language_switch_request("what is the weather today", LANGS) is None


# ── normalize_command_text ───────────────────────────────────────────────

class TestNormalizeCommandText:
    def test_strips_accents_and_punctuation(self):
        assert normalize_command_text("Où est l'hôpital?") == "ou est l hopital"

    def test_collapses_whitespace_and_hyphens(self):
        assert normalize_command_text("  rendez-vous   demain  ") == "rendez vous demain"


# ── resolve_language_name ────────────────────────────────────────────────

class TestResolveLanguageName:
    @pytest.mark.parametrize(
        "raw, expected",
        [
            ("Dutch", "dutch"),
            ("nederlands", "dutch"),
            ("nl", "dutch"),
            ("francais", "french"),
            ("en", "english"),
            ("English", "english"),
        ],
    )
    def test_resolve_aliases(self, raw, expected):
        assert resolve_language_name(raw, LANGS) == expected

    def test_unknown_returns_none(self):
        assert resolve_language_name("klingon", LANGS) is None


# ── strip_accents ────────────────────────────────────────────────────────

class TestStripAccents:
    def test_removes_diacritics(self):
        assert strip_accents("français") == "francais"
        assert strip_accents("hôpital") == "hopital"

    def test_plain_ascii_unchanged(self):
        assert strip_accents("hello") == "hello"
