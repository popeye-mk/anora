"""Tests for anora_core.safety.scam_tips — tips + second opinion prompts."""

import pytest

from anora_core.safety.scam_tips import (
    get_scam_tip,
    get_all_tips,
    get_second_opinion_prompt,
    TIPS,
)


class TestGetScamTip:
    def test_returns_string(self):
        tip = get_scam_tip("en")
        assert isinstance(tip, str)
        assert len(tip) > 10

    def test_english_tip(self):
        tip = get_scam_tip("en")
        assert tip in TIPS["en"]

    def test_dutch_tip(self):
        tip = get_scam_tip("nl")
        assert tip in TIPS["nl"]

    def test_french_tip(self):
        tip = get_scam_tip("fr")
        assert tip in TIPS["fr"]

    def test_unknown_language_falls_back_to_en(self):
        tip = get_scam_tip("xx")
        assert tip in TIPS["en"]

    def test_no_immediate_repeat(self):
        """Two consecutive calls should not return the same tip (usually)."""
        tips = set()
        for _ in range(10):
            tips.add(get_scam_tip("en"))
        # With 20+ tips and no-repeat logic, we should get variety
        assert len(tips) > 1

    def test_trilingual_tips_available(self):
        for lang in ("en", "nl", "fr"):
            assert len(TIPS[lang]) >= 20


class TestGetAllTips:
    def test_returns_list(self):
        tips = get_all_tips("en")
        assert isinstance(tips, list)
        assert len(tips) >= 20

    def test_dutch_tips(self):
        tips = get_all_tips("nl")
        assert len(tips) >= 20

    def test_french_tips(self):
        tips = get_all_tips("fr")
        assert len(tips) >= 20


class TestSecondOpinionPrompt:
    def test_with_guardian_en(self):
        prompt = get_second_opinion_prompt("en", guardian_name="Jan")
        assert "Jan" in prompt
        assert "second opinion" in prompt.lower() or "ask" in prompt.lower()

    def test_with_guardian_nl(self):
        prompt = get_second_opinion_prompt("nl", guardian_name="Jan")
        assert "Jan" in prompt

    def test_with_guardian_fr(self):
        prompt = get_second_opinion_prompt("fr", guardian_name="Jan")
        assert "Jan" in prompt

    def test_without_guardian_en(self):
        prompt = get_second_opinion_prompt("en")
        assert "trust" in prompt.lower() or "call" in prompt.lower()

    def test_without_guardian_nl(self):
        prompt = get_second_opinion_prompt("nl")
        assert "vertrouwt" in prompt.lower() or "bellen" in prompt.lower()

    def test_without_guardian_fr(self):
        prompt = get_second_opinion_prompt("fr")
        assert "confiance" in prompt.lower() or "appeler" in prompt.lower()

    def test_unknown_language_falls_back(self):
        prompt = get_second_opinion_prompt("xx", guardian_name="Jan")
        assert "Jan" in prompt  # Falls back to English
