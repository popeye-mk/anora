"""
Tests for Strict Factual Mode (Step 3.1).

15 tests across 3 agents (KnowledgeAgent, MemoryAgent, CareAgent):
  - 5 tests: unsure → correct "I don't know" output
  - 5 tests: ambiguous → correct clarification request
  - 5 tests: conflicting → correct both-sides output
"""

import unittest
from typing import Any, Dict, List, Optional

from anora_core.knowledge.strict_factual import (
    AMBIGUOUS_RESPONSES,
    CONFLICTING_RESPONSES,
    UNSURE_RESPONSES,
    StrictFactualResult,
    enforce_strict_factual,
    is_strict_factual_enabled,
    _has_speculation,
    _has_uncertainty,
    _is_ambiguous_query,
    _is_unsourced,
    _detect_source_conflict,
)


def _cfg(strict: bool = True, **overrides) -> Dict[str, Any]:
    """Build a minimal config dict with strict_factual_mode set."""
    base = {
        "strict_factual_mode": strict,
        "knowledge_confidence_threshold": 0.6,
        "knowledge_ask_clarification_threshold": 0.4,
    }
    base.update(overrides)
    return base


# ============================================================================
# UNSURE TESTS — 5 tests: unsure → correct "I don't know" output
# ============================================================================


class TestStrictFactualUnsure(unittest.TestCase):
    """Verify that unsure answers produce the correct 'I don't know' output."""

    def test_unsure_en_no_sources_with_uncertainty(self):
        """KnowledgeAgent: English answer with uncertainty markers and no
        source backing → replaced with 'I'm not sure' message."""
        result = enforce_strict_factual(
            answer="I'm not sure, but I think the capital of Belgium might be Antwerp.",
            query="What is the capital of Belgium?",
            cfg=_cfg(),
            sources=[],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "unsure")
        self.assertEqual(result.final_answer, UNSURE_RESPONSES["english"])
        self.assertIn("uncertainty markers", result.details)

    def test_unsure_nl_speculation_no_sources(self):
        """MemoryAgent: Dutch answer with speculation markers and no
        meaningful sources → replaced with Dutch 'I'm not sure' message."""
        result = enforce_strict_factual(
            answer="Waarschijnlijk is het antwoord 42, maar ik weet het niet zeker.",
            query="Wat is het antwoord op de ultieme vraag?",
            cfg=_cfg(),
            sources=["llm"],  # only LLM, no real source
            language="dutch",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "unsure")
        self.assertEqual(result.final_answer, UNSURE_RESPONSES["dutch"])

    def test_unsure_fr_low_confidence(self):
        """CareAgent: French answer with explicitly low confidence score
        → replaced with French 'I'm not sure' message."""
        result = enforce_strict_factual(
            answer="Le médicament doit être pris le matin.",
            query="Quand dois-je prendre mon médicament?",
            cfg=_cfg(),
            sources=["care-medication"],
            language="french",
            confidence=0.2,  # very low confidence
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "unsure")
        self.assertEqual(result.final_answer, UNSURE_RESPONSES["french"])
        self.assertIn("low confidence", result.details)

    def test_unsure_en_speculation_markers_only(self):
        """KnowledgeAgent: English answer with 'probably' and 'it seems'
        but no source backing → unsure."""
        result = enforce_strict_factual(
            answer="It seems that Belgium probably has the best chocolate in Europe.",
            query="Does Belgium have the best chocolate?",
            cfg=_cfg(),
            sources=[],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "unsure")
        self.assertIn("speculation markers", result.details)

    def test_unsure_confidence_below_threshold(self):
        """MemoryAgent: Answer with confidence 0.35 (below 0.4 threshold)
        → unsure regardless of content."""
        result = enforce_strict_factual(
            answer="Your favorite color is blue.",
            query="What is my favorite color?",
            cfg=_cfg(),
            sources=["semantic-memory"],
            language="english",
            confidence=0.35,
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "unsure")
        self.assertEqual(result.final_answer, UNSURE_RESPONSES["english"])


# ============================================================================
# AMBIGUOUS TESTS — 5 tests: ambiguous → correct clarification request
# ============================================================================


class TestStrictFactualAmbiguous(unittest.TestCase):
    """Verify that ambiguous queries produce the correct clarification request."""

    def test_ambiguous_en_single_word_query(self):
        """KnowledgeAgent: Single-word query 'it' → ambiguous, ask to clarify."""
        result = enforce_strict_factual(
            answer="I can help you with that.",
            query="it",
            cfg=_cfg(),
            sources=[],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "ambiguous")
        self.assertEqual(result.final_answer, AMBIGUOUS_RESPONSES["english"])

    def test_ambiguous_nl_empty_query(self):
        """MemoryAgent: Empty query → ambiguous, ask to clarify in Dutch."""
        result = enforce_strict_factual(
            answer="Hier is wat ik weet.",
            query="",
            cfg=_cfg(),
            sources=[],
            language="dutch",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "ambiguous")
        self.assertEqual(result.final_answer, AMBIGUOUS_RESPONSES["dutch"])

    def test_ambiguous_fr_pronoun_only_query(self):
        """CareAgent: Query with only pronouns/determiners → ambiguous in French."""
        result = enforce_strict_factual(
            answer="Voici les informations.",
            query="le la",
            cfg=_cfg(),
            sources=[],
            language="french",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "ambiguous")
        self.assertEqual(result.final_answer, AMBIGUOUS_RESPONSES["french"])

    def test_ambiguous_en_vague_query(self):
        """KnowledgeAgent: Very vague query with only stop words → ambiguous."""
        result = enforce_strict_factual(
            answer="Here is some information.",
            query="what is that",
            cfg=_cfg(),
            sources=["llm"],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "ambiguous")
        self.assertEqual(result.final_answer, AMBIGUOUS_RESPONSES["english"])

    def test_ambiguous_nl_single_stop_word(self):
        """MemoryAgent: Query 'het' (Dutch stop word) → ambiguous."""
        result = enforce_strict_factual(
            answer="Dat is een goed punt.",
            query="het",
            cfg=_cfg(),
            sources=[],
            language="nl",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "ambiguous")
        self.assertEqual(result.final_answer, AMBIGUOUS_RESPONSES["dutch"])


# ============================================================================
# CONFLICTING TESTS — 5 tests: conflicting → correct both-sides output
# ============================================================================


class TestStrictFactualConflicting(unittest.TestCase):
    """Verify that conflicting sources produce the correct both-sides output."""

    def test_conflicting_en_two_sources_disagree(self):
        """KnowledgeAgent: Two English sources with negation asymmetry
        → show both sides."""
        result = enforce_strict_factual(
            answer="Belgium has the best chocolate.",
            query="Does Belgium have the best chocolate?",
            cfg=_cfg(),
            sources=["belgium-kb", "web"],
            source_dicts=[
                {"text": "Belgium chocolate production is the largest and best quality in Europe."},
                {"text": "Belgium chocolate production is not the largest and quality varies widely in Europe."},
            ],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "conflicting")
        self.assertIn("recommend verifying", result.final_answer.lower())

    def test_conflicting_nl_medication_sources(self):
        """CareAgent: Two Dutch sources about medication timing disagree
        → show both sides in Dutch."""
        result = enforce_strict_factual(
            answer="Neem het medicijn 's ochtends.",
            query="Wanneer moet ik mijn medicijn nemen?",
            cfg=_cfg(),
            sources=["care-medication", "web"],
            source_dicts=[
                {"text": "Dit medicijn moet worden ingenomen in de ochtend voor het ontbijt."},
                {"text": "Dit medicijn moet niet worden ingenomen in de ochtend maar in de avond."},
            ],
            language="dutch",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "conflicting")
        self.assertIn("verifiëren", result.final_answer.lower())

    def test_conflicting_fr_memory_sources(self):
        """MemoryAgent: Two French sources about a fact disagree
        → show both sides in French."""
        result = enforce_strict_factual(
            answer="Votre couleur préférée est le bleu.",
            query="Quelle est ma couleur préférée?",
            cfg=_cfg(),
            sources=["semantic-memory", "episodic-memory"],
            source_dicts=[
                {"text": "L'utilisateur a mentionné que sa couleur préférée est le bleu depuis longtemps."},
                {"text": "L'utilisateur a mentionné que sa couleur préférée n'est pas le bleu mais le rouge."},
            ],
            language="french",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "conflicting")
        self.assertIn("vérifier", result.final_answer.lower())

    def test_conflicting_en_three_sources_two_disagree(self):
        """KnowledgeAgent: Three sources where two disagree → detect conflict."""
        result = enforce_strict_factual(
            answer="The pharmacy is open on Sunday.",
            query="Is the pharmacy open on Sunday?",
            cfg=_cfg(),
            sources=["belgium-kb", "web", "memory"],
            source_dicts=[
                {"text": "The pharmacy schedule shows it is open every Sunday morning."},
                {"text": "The pharmacy schedule shows it is not open every Sunday morning."},
                {"text": "Pharmacy hours vary by location."},
            ],
            language="english",
        )
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "conflicting")
        self.assertIn("Source A says", result.final_answer)
        self.assertIn("Source B says", result.final_answer)

    def test_conflicting_takes_priority_over_unsure(self):
        """When both conflicting sources AND uncertainty markers are present,
        conflicting takes priority (checked first)."""
        result = enforce_strict_factual(
            answer="I'm not sure, but maybe the store closes at 6pm.",
            query="When does the store close?",
            cfg=_cfg(),
            sources=[],
            source_dicts=[
                {"text": "The store closing time is confirmed at exactly 6pm every weekday."},
                {"text": "The store closing time is not confirmed at exactly 6pm but varies daily."},
            ],
            language="english",
        )
        # Conflicting should take priority over unsure
        self.assertTrue(result.was_modified)
        self.assertEqual(result.action, "conflicting")


# ============================================================================
# CONFIG & BYPASS TESTS — verify mode can be disabled and skills bypass
# ============================================================================


class TestStrictFactualConfig(unittest.TestCase):
    """Verify config flag and bypass behavior."""

    def test_disabled_mode_passes_through(self):
        """When strict_factual_mode is False, answer passes through unchanged."""
        result = enforce_strict_factual(
            answer="I'm not sure, maybe it's 42.",
            query="it",
            cfg=_cfg(strict=False),
            sources=[],
            language="english",
        )
        self.assertFalse(result.was_modified)
        self.assertEqual(result.action, "pass")
        self.assertEqual(result.final_answer, "I'm not sure, maybe it's 42.")

    def test_definitive_skill_bypasses(self):
        """Definitive skill answers bypass strict factual mode."""
        result = enforce_strict_factual(
            answer="The time is 14:30.",
            query="What time is it?",
            cfg=_cfg(),
            sources=[],
            language="english",
            is_definitive_skill=True,
        )
        self.assertFalse(result.was_modified)
        self.assertEqual(result.action, "pass")
        self.assertEqual(result.final_answer, "The time is 14:30.")

    def test_is_strict_factual_enabled_true(self):
        """is_strict_factual_enabled returns True when config flag is True."""
        self.assertTrue(is_strict_factual_enabled({"strict_factual_mode": True}))

    def test_is_strict_factual_enabled_false(self):
        """is_strict_factual_enabled returns False when config flag is False."""
        self.assertFalse(is_strict_factual_enabled({"strict_factual_mode": False}))

    def test_is_strict_factual_enabled_default(self):
        """is_strict_factual_enabled defaults to True when key is missing."""
        self.assertTrue(is_strict_factual_enabled({}))

    def test_well_sourced_answer_passes(self):
        """A well-sourced, confident answer passes through unchanged."""
        result = enforce_strict_factual(
            answer="Belgium's capital is Brussels, located in the Brussels-Capital Region.",
            query="What is the capital of Belgium?",
            cfg=_cfg(),
            sources=["belgium-kb", "web"],
            language="english",
            confidence=0.85,
        )
        self.assertFalse(result.was_modified)
        self.assertEqual(result.action, "pass")
        self.assertEqual(
            result.final_answer,
            "Belgium's capital is Brussels, located in the Brussels-Capital Region.",
        )


# ============================================================================
# HELPER FUNCTION TESTS — verify internal detection heuristics
# ============================================================================


class TestStrictFactualHelpers(unittest.TestCase):
    """Verify internal helper functions work correctly."""

    def test_has_uncertainty_english(self):
        self.assertTrue(_has_uncertainty("I'm not sure about that."))
        self.assertTrue(_has_uncertainty("I think it might be correct."))
        self.assertFalse(_has_uncertainty("Belgium's capital is Brussels."))

    def test_has_uncertainty_dutch(self):
        self.assertTrue(_has_uncertainty("Ik weet het niet precies."))
        self.assertTrue(_has_uncertainty("Misschien is dat correct."))

    def test_has_uncertainty_french(self):
        self.assertTrue(_has_uncertainty("Je ne sais pas exactement."))
        self.assertTrue(_has_uncertainty("Peut-être que c'est correct."))

    def test_has_speculation_english(self):
        self.assertTrue(_has_speculation("It probably costs around 50 euros."))
        self.assertTrue(_has_speculation("I believe the answer is yes."))
        self.assertFalse(_has_speculation("The answer is 42."))

    def test_has_speculation_dutch(self):
        self.assertTrue(_has_speculation("Het lijkt erop dat het klopt."))
        self.assertTrue(_has_speculation("Waarschijnlijk is dat zo."))

    def test_has_speculation_french(self):
        self.assertTrue(_has_speculation("Il semble que ce soit correct."))
        self.assertTrue(_has_speculation("Probablement oui."))

    def test_is_unsourced_empty(self):
        self.assertTrue(_is_unsourced([]))

    def test_is_unsourced_llm_only(self):
        self.assertTrue(_is_unsourced(["llm"]))

    def test_is_unsourced_with_real_source(self):
        self.assertFalse(_is_unsourced(["belgium-kb"]))
        self.assertFalse(_is_unsourced(["web", "llm"]))

    def test_is_ambiguous_empty(self):
        self.assertTrue(_is_ambiguous_query(""))
        self.assertTrue(_is_ambiguous_query("   "))

    def test_is_ambiguous_single_word(self):
        self.assertTrue(_is_ambiguous_query("it"))
        self.assertTrue(_is_ambiguous_query("what"))

    def test_is_ambiguous_real_question(self):
        self.assertFalse(_is_ambiguous_query("What is the capital of Belgium?"))
        self.assertFalse(_is_ambiguous_query("When does the pharmacy close?"))

    def test_detect_conflict_no_sources(self):
        has_conflict, _, _ = _detect_source_conflict([])
        self.assertFalse(has_conflict)

    def test_detect_conflict_single_source(self):
        has_conflict, _, _ = _detect_source_conflict([{"text": "Belgium is great."}])
        self.assertFalse(has_conflict)

    def test_detect_conflict_agreeing_sources(self):
        has_conflict, _, _ = _detect_source_conflict([
            {"text": "Belgium chocolate production is excellent quality."},
            {"text": "Belgium chocolate production is indeed excellent quality."},
        ])
        self.assertFalse(has_conflict)

    def test_detect_conflict_disagreeing_sources(self):
        has_conflict, side_a, side_b = _detect_source_conflict([
            {"text": "Belgium chocolate production is the largest in Europe."},
            {"text": "Belgium chocolate production is not the largest in Europe."},
        ])
        self.assertTrue(has_conflict)
        self.assertTrue(len(side_a) > 0)
        self.assertTrue(len(side_b) > 0)


if __name__ == "__main__":
    unittest.main()
