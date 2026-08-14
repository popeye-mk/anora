"""Tests for E+3.4: Answer Enrichment Module (AnswerEnricher).

Verifies:
- enrich adds source attribution when enabled
- enrich applies style formatting
- enrich passes through when disabled
- health answers get structured template
- Belgian answers get gemeente context
- raw skill output preserved when definitive
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.conversation.answer_enricher import (
    AnswerEnricher,
    _is_health_answer,
    _is_belgian_topic,
    _extract_gemeente,
)


class TestAnswerEnricherSourceAttribution(unittest.TestCase):
    """Source attribution is appended when show_answer_source is enabled."""

    def test_source_attribution_web_en(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("The answer is 42.", "web", {"language": "en"})
        self.assertIn("Based on: web search", result)
        self.assertTrue(result.startswith("The answer is 42."))

    def test_source_attribution_faiss_nl(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("Het antwoord is 42.", "faiss", {"language": "nl"})
        self.assertIn("herinneringen", result)

    def test_source_attribution_kb_fr(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("La réponse est 42.", "kb", {"language": "fr"})
        self.assertIn("base de connaissances", result)

    def test_no_source_attribution_when_none(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("Some answer.", "none", {"language": "en"})
        # "none" source should NOT produce an attribution line
        self.assertEqual(result, "Some answer.")

    def test_no_source_attribution_when_disabled(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("The answer is 42.", "web", {"language": "en"})
        self.assertNotIn("Based on", result)
        self.assertEqual(result, "The answer is 42.")


class TestAnswerEnricherStyleFormatting(unittest.TestCase):
    """Answer style formatting preserves short / well-structured answers."""

    def test_single_sentence_unchanged(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        answer = "Reminder set for 3pm."
        result = enricher.enrich(answer, "none", {"language": "en"})
        self.assertEqual(result, answer)

    def test_multi_sentence_short_first_unchanged(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        answer = "Your BP is 130/85. Slightly elevated. Keep monitoring."
        result = enricher.enrich(answer, "none", {"language": "en"})
        self.assertEqual(result, answer)


class TestAnswerEnricherDisabled(unittest.TestCase):
    """Enrichment passes through when answer_enrichment_enabled is false."""

    def test_disabled_returns_raw(self):
        cfg = {"answer_enrichment_enabled": False, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        raw = "Raw skill output."
        result = enricher.enrich(raw, "web", {"language": "en"})
        self.assertEqual(result, raw)

    def test_disabled_by_default_missing_key(self):
        """When answer_enrichment_enabled is not in config, defaults to True."""
        cfg = {"show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("Hello.", "web", {"language": "en"})
        # Enrichment IS active (default True), so source attribution is added
        self.assertIn("Based on", result)

    def test_empty_answer_passes_through(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("", "web", {"language": "en"})
        self.assertEqual(result, "")


class TestAnswerEnricherHealth(unittest.TestCase):
    """Health answers get structured template when context has vital info."""

    @patch("anora_core.conversation.answer_enricher.format_health_response",
           create=True)
    def test_health_template_applied(self, mock_format):
        """When health context is full, the formatter is invoked."""
        # Patch at the import target inside answer_enricher
        with patch("skills.health.format_health_response",
                    return_value="BP today: 130/85. Stable.") as fmt:
            cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
            enricher = AnswerEnricher(cfg)
            ctx = {
                "language": "en",
                "agent_id": "health",
                "skill_id": "log_vital_bp",
                "vital_type": "blood_pressure",
                "current_values": {"systolic": 130, "diastolic": 85},
                "history": [{"systolic": 130, "diastolic": 85}],
            }
            result = enricher.enrich("Logged.", "none", ctx)
            self.assertIn("130/85", result)
            fmt.assert_called_once()

    def test_health_no_vital_type_passthrough(self):
        """Without vital_type in context, answer passes through."""
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {"language": "en", "agent_id": "health", "skill_id": "log_vital"}
        result = enricher.enrich("Logged.", "none", ctx)
        self.assertEqual(result, "Logged.")

    def test_is_health_answer_by_agent(self):
        self.assertTrue(_is_health_answer({"agent_id": "health"}))
        self.assertFalse(_is_health_answer({"agent_id": "safety"}))

    def test_is_health_answer_by_skill(self):
        self.assertTrue(_is_health_answer({"skill_id": "log_vital_bp"}))
        self.assertTrue(_is_health_answer({"skill_id": "vital_history"}))
        self.assertFalse(_is_health_answer({"skill_id": "scam_check"}))


class TestAnswerEnricherBelgian(unittest.TestCase):
    """Belgian answers get gemeente context."""

    def test_gemeente_added_en(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {
            "language": "en",
            "agent_id": "belgian_life",
            "skill_id": "garbage_schedule",
            "gemeente": "Beringen",
        }
        result = enricher.enrich("PMD collection on Thursday.", "kb", ctx)
        self.assertIn("(municipality: Beringen)", result)

    def test_gemeente_added_nl(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {
            "language": "nl",
            "agent_id": "belgian_life",
            "skill_id": "garbage_schedule",
            "gemeente": "Beringen",
        }
        result = enricher.enrich("PMD ophaling op donderdag.", "kb", ctx)
        self.assertIn("(gemeente: Beringen)", result)

    def test_gemeente_not_duplicated(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {"language": "en", "gemeente": "Beringen"}
        answer = "Garbage collection for Beringen: PMD Thursday."
        result = enricher.enrich(answer, "kb", ctx)
        # Beringen already in answer → don't add again
        self.assertEqual(result.count("Beringen"), 1)

    def test_no_gemeente_no_addition(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {"language": "en"}
        result = enricher.enrich("PMD collection Thursday.", "kb", ctx)
        self.assertNotIn("municipality:", result)

    def test_is_belgian_topic_by_source(self):
        self.assertTrue(_is_belgian_topic("anything", {"source_used": "kb"}))

    def test_is_belgian_topic_by_keyword(self):
        self.assertTrue(_is_belgian_topic("when is garbage day?", {}))
        self.assertTrue(_is_belgian_topic("apotheek open?", {}))
        self.assertFalse(_is_belgian_topic("what time is it?", {}))

    def test_extract_gemeente_from_context(self):
        self.assertEqual(_extract_gemeente({"gemeente": "Reet"}), "Reet")
        self.assertEqual(
            _extract_gemeente({"user_profile": {"gemeente": "Antwerp"}}),
            "Antwerp",
        )
        self.assertEqual(_extract_gemeente({}), "")


class TestAnswerEnricherDefinitive(unittest.TestCase):
    """When context has definitive=True, skip formatting and health template."""

    def test_definitive_preserves_raw(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        raw = "Reminder set: dentist at 3pm."
        ctx = {"language": "en", "definitive": True}
        result = enricher.enrich(raw, "none", ctx)
        self.assertEqual(result, raw)

    def test_definitive_still_gets_source(self):
        """Even definitive answers get source attribution if enabled."""
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": True}
        enricher = AnswerEnricher(cfg)
        raw = "Reminder set."
        ctx = {"language": "en", "definitive": True}
        result = enricher.enrich(raw, "web", ctx)
        self.assertIn("Based on: web search", result)


class TestAnswerEnricherProactiveHints(unittest.TestCase):
    """Proactive hints from E+6.1 wired through context."""

    def test_hint_appended(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        ctx = {
            "language": "en",
            "proactive_hint": "Would you like to compare with last month?",
        }
        result = enricher.enrich("Your BP is 130/85.", "none", ctx)
        self.assertIn("Would you like to compare with last month?", result)
        self.assertTrue(result.startswith("Your BP is 130/85."))

    def test_no_hint_no_addition(self):
        cfg = {"answer_enrichment_enabled": True, "show_answer_source": False}
        enricher = AnswerEnricher(cfg)
        result = enricher.enrich("Answer.", "none", {"language": "en"})
        self.assertEqual(result, "Answer.")


class TestHelperFunctions(unittest.TestCase):
    """Unit tests for module-level helper functions."""

    def test_extract_gemeente_fallback_municipality(self):
        ctx = {"user_profile": {"municipality": "Mol"}}
        self.assertEqual(_extract_gemeente(ctx), "Mol")

    def test_is_health_answer_empty_context(self):
        self.assertFalse(_is_health_answer({}))


if __name__ == "__main__":
    unittest.main()
