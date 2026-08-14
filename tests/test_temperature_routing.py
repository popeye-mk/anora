"""Tests for E5.2: temperature routing by query type.

Verifies that:
- Factual query sends temperature 0.1
- Conversational query sends temperature 0.4
- Creative query sends temperature 0.7
- Unknown intent falls back to conversational
- Config values respected (overridable via anora_config keys)
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_services.intent_classifier import (
    get_temperature_for_intent,
    _FACTUAL_INTENTS,
    _CREATIVE_INTENTS,
)


class TestTemperatureRoutingFactual(unittest.TestCase):
    """Factual queries (knowledge, info, status) should use low temperature."""

    DEFAULT_CFG = {
        "llm_temperature_factual": 0.1,
        "llm_temperature_conversational": 0.4,
        "llm_temperature_creative": 0.7,
    }

    def test_procedural_sends_factual_temperature(self):
        result = get_temperature_for_intent("procedural", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.1)

    def test_definition_sends_factual_temperature(self):
        result = get_temperature_for_intent("definition", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.1)

    def test_troubleshoot_sends_factual_temperature(self):
        result = get_temperature_for_intent("troubleshoot", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.1)

    def test_search_sends_factual_temperature(self):
        result = get_temperature_for_intent("search", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.1)

    def test_all_factual_intents_covered(self):
        """Every intent in _FACTUAL_INTENTS should return factual temperature."""
        for intent in _FACTUAL_INTENTS:
            with self.subTest(intent=intent):
                result = get_temperature_for_intent(intent, None, self.DEFAULT_CFG)
                self.assertAlmostEqual(result, 0.1, msg=f"{intent} should be factual")


class TestTemperatureRoutingConversational(unittest.TestCase):
    """Conversational queries (default) should use medium temperature."""

    DEFAULT_CFG = {
        "llm_temperature_factual": 0.1,
        "llm_temperature_conversational": 0.4,
        "llm_temperature_creative": 0.7,
    }

    def test_general_sends_conversational_temperature(self):
        result = get_temperature_for_intent("general", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_personal_sends_conversational_temperature(self):
        result = get_temperature_for_intent("personal", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_comparison_sends_conversational_temperature(self):
        result = get_temperature_for_intent("comparison", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_explanation_sends_conversational_temperature(self):
        result = get_temperature_for_intent("explanation", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_chitchat_sends_conversational_temperature(self):
        result = get_temperature_for_intent("chitchat", "chitchat", self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)


class TestTemperatureRoutingCreative(unittest.TestCase):
    """Creative queries (jokes, stories, poems, roleplay) should use high temperature."""

    DEFAULT_CFG = {
        "llm_temperature_factual": 0.1,
        "llm_temperature_conversational": 0.4,
        "llm_temperature_creative": 0.7,
    }

    def test_creative_sends_creative_temperature(self):
        result = get_temperature_for_intent("creative", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.7)

    def test_all_creative_intents_covered(self):
        """Every intent in _CREATIVE_INTENTS should return creative temperature."""
        for intent in _CREATIVE_INTENTS:
            with self.subTest(intent=intent):
                result = get_temperature_for_intent(intent, None, self.DEFAULT_CFG)
                self.assertAlmostEqual(result, 0.7, msg=f"{intent} should be creative")


class TestTemperatureRoutingFallback(unittest.TestCase):
    """Unknown or missing intents should fall back to conversational."""

    DEFAULT_CFG = {
        "llm_temperature_factual": 0.1,
        "llm_temperature_conversational": 0.4,
        "llm_temperature_creative": 0.7,
    }

    def test_unknown_intent_falls_back_to_conversational(self):
        result = get_temperature_for_intent("unknown_intent_xyz", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_none_intent_falls_back_to_conversational(self):
        result = get_temperature_for_intent(None, None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)

    def test_empty_string_intent_falls_back_to_conversational(self):
        result = get_temperature_for_intent("", None, self.DEFAULT_CFG)
        self.assertAlmostEqual(result, 0.4)


class TestTemperatureRoutingConfigRespected(unittest.TestCase):
    """Config keys override the default temperature values."""

    def test_custom_factual_temperature(self):
        cfg = {
            "llm_temperature_factual": 0.05,
            "llm_temperature_conversational": 0.4,
            "llm_temperature_creative": 0.7,
        }
        result = get_temperature_for_intent("definition", None, cfg)
        self.assertAlmostEqual(result, 0.05)

    def test_custom_conversational_temperature(self):
        cfg = {
            "llm_temperature_factual": 0.1,
            "llm_temperature_conversational": 0.55,
            "llm_temperature_creative": 0.7,
        }
        result = get_temperature_for_intent("general", None, cfg)
        self.assertAlmostEqual(result, 0.55)

    def test_custom_creative_temperature(self):
        cfg = {
            "llm_temperature_factual": 0.1,
            "llm_temperature_conversational": 0.4,
            "llm_temperature_creative": 0.9,
        }
        result = get_temperature_for_intent("creative", None, cfg)
        self.assertAlmostEqual(result, 0.9)

    def test_missing_config_keys_use_defaults(self):
        """When config keys are absent, built-in defaults apply."""
        cfg = {}
        self.assertAlmostEqual(
            get_temperature_for_intent("definition", None, cfg), 0.1,
        )
        self.assertAlmostEqual(
            get_temperature_for_intent("general", None, cfg), 0.4,
        )
        self.assertAlmostEqual(
            get_temperature_for_intent("creative", None, cfg), 0.7,
        )

    def test_all_three_tiers_distinct_with_custom_config(self):
        """Factual < conversational < creative — always."""
        cfg = {
            "llm_temperature_factual": 0.0,
            "llm_temperature_conversational": 0.5,
            "llm_temperature_creative": 1.0,
        }
        f = get_temperature_for_intent("procedural", None, cfg)
        c = get_temperature_for_intent("general", None, cfg)
        cr = get_temperature_for_intent("creative", None, cfg)
        self.assertLess(f, c)
        self.assertLess(c, cr)


if __name__ == "__main__":
    unittest.main()
