"""
Tests for Step 4.1 — Conversation Engine v2
=============================================

Covers:
- 3 tests: pronoun resolution works correctly across turns
- 3 tests: tone adaptation produces correct register per profile
- 2 tests: long-term memory integrated naturally in answer
- 2 tests: ambiguous reference → clarification requested
"""

import unittest
from unittest.mock import patch

from anora_core.conversation.context_stitching import stitch_context, StitchResult
from anora_core.conversation.tone_adapter import (
    adapt_tone,
    get_tone_for_profile,
    get_tone_instruction,
    normalize_tone,
    TONE_TEMPLATES,
)
from anora_core.conversation.memory_integration import (
    integrate_memory,
    MemoryIntegrationResult,
)
from anora_core.profile.models import UserProfile


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _conv(*pairs):
    """Build a conversation list from (role, text) pairs."""
    return [{"role": role, "text": text} for role, text in pairs]


def _conv_multi_turn():
    """Build a 5-turn conversation about weather, then taxes."""
    return _conv(
        ("user", "What's the weather in Brussels?"),
        ("assistant", "It will be sunny with 18°C in Brussels today."),
        ("user", "And tomorrow?"),
        ("assistant", "Tomorrow will be cloudy with 14°C."),
        ("user", "What about the tax deadline?"),
        ("assistant", "The Belgian tax filing deadline for Tax-on-Web is June 30."),
        ("user", "When does it open?"),
        ("assistant", "Tax-on-Web opens on April 28 each year."),
        ("user", "What about the paper filing?"),
        ("assistant", "Paper filing deadline is usually June 30 as well."),
    )


# ===========================================================================
# 1. Pronoun resolution across turns (3 tests)
# ===========================================================================

class TestPronounResolution(unittest.TestCase):
    """Pronoun resolution works correctly across multiple turns."""

    def test_context_stitch_resolves_it_from_recent_turn(self):
        """'it' in a short query resolves to the topic from the most recent turn."""
        conv = _conv(
            ("user", "Tell me about VLAN configuration"),
            ("assistant", "VLAN configuration involves setting up virtual LANs on your switch."),
        )
        result = stitch_context("what is it used for?", conv, max_turns=5)
        self.assertTrue(result.was_resolved)
        self.assertIn("VLAN", result.resolved_query)
        self.assertNotIn(" it ", result.resolved_query.lower().split("vlan")[0])

    def test_context_stitch_resolves_that_across_multiple_turns(self):
        """'that' resolves correctly when the topic is consistent across turns.

        Note: In the real dispatcher, the current query is NOT yet in the
        conversation history when stitch_context is called.
        """
        conv = _conv(
            ("user", "Tell me about Home Assistant"),
            ("assistant", "Home Assistant is an open-source home automation platform."),
            ("user", "How do I install Home Assistant?"),
            ("assistant", "You can install Home Assistant on a Raspberry Pi or in Docker."),
        )
        result = stitch_context("explain that in more detail", conv, max_turns=5)
        # Should resolve 'that' to the referent from recent context
        self.assertTrue(result.was_resolved)
        self.assertIn("Home Assistant", result.resolved_query)

    def test_context_stitch_dutch_pronoun_het(self):
        """Dutch pronoun 'het' resolves from conversation context."""
        conv = _conv(
            ("user", "Vertel me over DNS configuratie"),
            ("assistant", "DNS configuratie bepaalt hoe domeinnamen worden omgezet."),
        )
        result = stitch_context("hoe werkt het?", conv, max_turns=5)
        self.assertTrue(result.was_resolved)
        # 'het' should be replaced with the referent
        self.assertNotEqual(result.resolved_query, "hoe werkt het?")


# ===========================================================================
# 2. Tone adaptation (3 tests)
# ===========================================================================

class TestToneAdaptation(unittest.TestCase):
    """Tone adaptation produces correct register per profile."""

    def test_tone_adapt_formal_expands_contractions(self):
        """Formal tone expands English contractions."""
        text = "I don't think it's a good idea. You can't do that."
        result = adapt_tone(text, "formal", "en")
        self.assertIn("do not", result)
        self.assertIn("it is", result)
        self.assertIn("cannot", result)
        self.assertNotIn("don't", result)
        self.assertNotIn("it's", result)
        self.assertNotIn("can't", result)

    def test_tone_adapt_brief_strips_filler(self):
        """Brief tone strips filler phrases and pleasantries."""
        text = "Sure! Well, basically the answer is 42. I hope this helps!"
        result = adapt_tone(text, "brief", "en")
        self.assertNotIn("Sure!", result)
        self.assertNotIn("I hope this helps", result)
        self.assertIn("42", result)

    def test_tone_adapt_friendly_unchanged(self):
        """Friendly tone returns text unchanged (default style)."""
        text = "Here's the info you asked for. The deadline is June 30."
        result = adapt_tone(text, "friendly", "en")
        self.assertEqual(result, text)

    def test_tone_templates_all_three_tones_exist(self):
        """All three tone templates (formal, friendly, brief) exist for all languages."""
        for tone in ("formal", "friendly", "brief"):
            self.assertIn(tone, TONE_TEMPLATES, f"Missing tone template: {tone}")
            for lang in ("en", "nl", "fr"):
                self.assertIn(lang, TONE_TEMPLATES[tone],
                              f"Missing {lang} template for tone {tone}")

    def test_get_tone_for_profile_brief(self):
        """Profile with tone_preference='brief' returns 'brief'."""
        profile = UserProfile(user_id="test", tone_preference="brief")
        self.assertEqual(get_tone_for_profile(profile), "brief")

    def test_get_tone_for_profile_default(self):
        """Profile with no tone preference returns 'friendly'."""
        profile = UserProfile(user_id="test")
        # Default tone_preference is "casual" which maps to "friendly"
        tone = get_tone_for_profile(profile)
        self.assertEqual(tone, "friendly")

    def test_normalize_tone_aliases(self):
        """Tone aliases map correctly to canonical values."""
        self.assertEqual(normalize_tone("formal"), "formal")
        self.assertEqual(normalize_tone("casual"), "friendly")
        self.assertEqual(normalize_tone("friendly"), "friendly")
        self.assertEqual(normalize_tone("brief"), "brief")
        self.assertEqual(normalize_tone("beknopt"), "brief")
        self.assertEqual(normalize_tone("bref"), "brief")
        self.assertEqual(normalize_tone("formeel"), "formal")
        self.assertEqual(normalize_tone(""), "friendly")
        self.assertEqual(normalize_tone(None), "friendly")


# ===========================================================================
# 3. Long-term memory integration (2 tests)
# ===========================================================================

class TestMemoryIntegration(unittest.TestCase):
    """Long-term memory integrated naturally in answer."""

    def test_memory_integration_weaves_relevant_fact(self):
        """A relevant memory fact is woven into the answer naturally."""
        memory_results = [
            {"key": "favorite_color", "value": "blue is preferred", "score": 0.85},
        ]
        cfg = {"memory_relevance_threshold": 0.7}
        answer = "Here are some color options for your room."

        result = integrate_memory(
            query="what is my favorite color for the room?",
            answer=answer,
            memory_results=memory_results,
            cfg=cfg,
            language="en",
        )

        self.assertTrue(result.was_enriched)
        self.assertIn("blue", result.enriched_answer.lower())
        self.assertIn("favorite", result.enriched_answer.lower())
        self.assertEqual(len(result.facts_used), 1)

    def test_memory_integration_ignores_low_relevance(self):
        """Memory facts below the relevance threshold are not integrated."""
        memory_results = [
            {"key": "favorite_color", "value": "blue", "score": 0.3},
            {"key": "pet_name", "value": "Max", "score": 0.2},
        ]
        cfg = {"memory_relevance_threshold": 0.7}
        answer = "The weather will be sunny tomorrow."

        result = integrate_memory(
            query="what's the weather tomorrow?",
            answer=answer,
            memory_results=memory_results,
            cfg=cfg,
            language="en",
        )

        self.assertFalse(result.was_enriched)
        self.assertEqual(result.enriched_answer, answer)
        self.assertEqual(len(result.facts_used), 0)


# ===========================================================================
# 4. Ambiguous reference → clarification (2 tests)
# ===========================================================================

class TestAmbiguousReference(unittest.TestCase):
    """Ambiguous reference triggers clarification request."""

    def test_context_stitch_ambiguous_two_different_topics(self):
        """When two recent turns have different referents, ask for clarification."""
        conv = _conv(
            ("user", "Tell me about Active Directory"),
            ("assistant", "Active Directory is a directory service by Microsoft."),
            ("user", "What about Home Assistant?"),
            ("assistant", "Home Assistant is an open-source home automation platform."),
        )
        result = stitch_context("how do I configure it?", conv, max_turns=5)
        self.assertTrue(result.needs_clarification)
        self.assertIn("Active Directory", result.clarification_prompt)
        self.assertIn("Home Assistant", result.clarification_prompt)

    def test_context_stitch_ambiguous_dutch_clarification(self):
        """Ambiguous reference in Dutch produces Dutch clarification prompt."""
        conv = _conv(
            ("user", "Vertel me over Active Directory"),
            ("assistant", "Active Directory is een directoryservice van Microsoft."),
            ("user", "Wat over Home Assistant?"),
            ("assistant", "Home Assistant is een open-source domoticaplatform."),
        )
        result = stitch_context("hoe configureer ik het?", conv, max_turns=5, language="nl")
        self.assertTrue(result.needs_clarification)
        self.assertIn("Bedoel je", result.clarification_prompt)


# ===========================================================================
# Run
# ===========================================================================

if __name__ == "__main__":
    unittest.main()
