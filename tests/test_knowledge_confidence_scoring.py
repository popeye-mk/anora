"""Tests for Step 1.2: Confidence scoring in KnowledgeAgent answers.

Verifies:
- Composite confidence computation (KB match + source count + contradiction).
- Threshold behavior:
  - Score >= 0.6 → answer normally (no modification).
  - Score 0.4–0.6 → answer with "I'm not fully certain" note.
  - Score < 0.4 → ask user for clarification instead of answering.
  - Conflicting sources → show both sides, let user decide.
- Config keys exist in schema.
- Confidence score is INTERNAL (not exposed in answer text as a number).
"""

import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.knowledge.confidence import (
    compute_composite_confidence,
    detect_source_contradiction,
    KNOWLEDGE_UNCERTAIN_NOTES,
    KNOWLEDGE_CLARIFICATION_REQUESTS,
    KNOWLEDGE_CONFLICTING_SOURCES,
)
from anora_core.agents.types import AgentContext, AgentStatus, AgentTrace
from anora_core.agents.knowledge_agent import KnowledgeAgent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_ctx(text: str, **overrides) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    defaults = dict(
        user_text=text,
        normalized_query=text.lower(),
        language="english",
        session_turns=[],
        profile_snapshot={"expertise_level": "intermediate"},
        memory_snippets=[],
        tool_permissions={"web_search": True},
        trace=AgentTrace(),
    )
    defaults.update(overrides)
    return AgentContext(**defaults)


def _make_agent(cfg_overrides=None) -> KnowledgeAgent:
    """Create a KnowledgeAgent with safe defaults and scoring enabled."""
    cfg = {
        "web_search_enabled": False,
        "answer_confidence_scoring_enabled": True,
        "knowledge_confidence_threshold": 0.6,
        "knowledge_ask_clarification_threshold": 0.4,
    }
    if cfg_overrides:
        cfg.update(cfg_overrides)
    return KnowledgeAgent(
        cfg=cfg,
        resolve_language_name_fn=lambda l: l or "english",
        current_response_language_fn=lambda: "english",
        audit_fn=lambda *a, **kw: None,
        load_json_fn=lambda p, d=None: d,
        conversation_get_fn=lambda: [],
        conversation_summary_get_fn=lambda: "",
    )


# The LLM import is lazy (inside execute()), so we patch at the source module.
_LLM_PATCH = "anora_core.knowledge.llm.try_local_llm"
_ENSURE_PATCH = "anora_core.agents.knowledge_agent._ensure_knowledge"


# ===================================================================
# Test 1: Composite confidence — high KB + multiple sources → high
# ===================================================================

class TestCompositeConfidenceHighScore(unittest.TestCase):
    """High KB match + multiple sources → composite >= 0.6."""

    def test_high_confidence_score(self):
        score = compute_composite_confidence(
            kb_match_score=0.9,
            source_count=3,
            has_contradiction=False,
            llm_self_score=0.8,
        )
        # 0.8*0.4 + 0.9*0.3 + 1.0*0.3 = 0.32 + 0.27 + 0.30 = 0.89
        self.assertGreaterEqual(score, 0.6)
        self.assertAlmostEqual(score, 0.89, places=2)


# ===================================================================
# Test 2: Composite confidence — no KB + no sources → low
# ===================================================================

class TestCompositeConfidenceLowScore(unittest.TestCase):
    """No KB match + zero sources → composite < 0.4."""

    def test_low_confidence_score(self):
        score = compute_composite_confidence(
            kb_match_score=0.0,
            source_count=0,
            has_contradiction=False,
            llm_self_score=0.35,
        )
        # 0.35*0.4 + 0.0*0.3 + 0.0*0.3 = 0.14
        self.assertLess(score, 0.4)
        self.assertAlmostEqual(score, 0.14, places=2)


# ===================================================================
# Test 3: Composite confidence — contradiction halves the score
# ===================================================================

class TestCompositeConfidenceContradiction(unittest.TestCase):
    """Contradiction detected → score is halved."""

    def test_contradiction_penalty(self):
        base = compute_composite_confidence(
            kb_match_score=0.8, source_count=2,
            has_contradiction=False, llm_self_score=0.7,
        )
        penalised = compute_composite_confidence(
            kb_match_score=0.8, source_count=2,
            has_contradiction=True, llm_self_score=0.7,
        )
        self.assertAlmostEqual(penalised, base * 0.5, places=3)


# ===================================================================
# Test 4: High confidence → answer passes through unchanged
# ===================================================================

class TestKnowledgeThresholdHighConfidence(unittest.TestCase):
    """Score >= 0.6 → answer returned without modification."""

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_high_confidence_no_modification(self, mock_llm, _ek):
        mock_llm.return_value = "Belgium uses the euro as its currency."
        agent = _make_agent()
        ctx = _make_ctx("What currency does Belgium use?")

        plan = {
            "belgium_kb": {
                "topic": "currency", "score": 80,
                "answer": "Belgium uses the euro (EUR).",
            },
            "web_allowed": False,
        }

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertNotIn("not fully certain", result.body.lower())
        self.assertNotIn("Could you provide more details", result.body)
        self.assertGreaterEqual(result.confidence, 0.6)


# ===================================================================
# Test 5: Medium confidence → "not fully certain" note
# ===================================================================

class TestKnowledgeThresholdMediumConfidence(unittest.TestCase):
    """Score between thresholds → answer with uncertainty note."""

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_medium_confidence_note_present(self, mock_llm, _ek):
        """Force medium confidence by using custom thresholds."""
        mock_llm.return_value = (
            "Belgium has a population of approximately 11.5 million people "
            "according to the latest census data available."
        )
        # Raise high threshold so composite falls in medium bucket
        agent = _make_agent(cfg_overrides={
            "knowledge_confidence_threshold": 0.8,
            "knowledge_ask_clarification_threshold": 0.3,
        })
        ctx = _make_ctx("How many people live in Belgium?")

        # KB score 40 → 0.4 normalised; llm_self_score ≈ 0.7 (long answer)
        # 2 sources (belgium-kb, llm) → source_bonus = 0.75
        # composite ≈ 0.7*0.4 + 0.4*0.3 + 0.75*0.3 = 0.625
        # 0.3 <= 0.625 < 0.8 → medium bucket
        plan = {
            "belgium_kb": {
                "topic": "population", "score": 40,
                "answer": "Belgium population is about 11.5 million.",
            },
            "web_allowed": False,
        }

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("not fully certain", result.body.lower())
        self.assertGreaterEqual(result.confidence, 0.3)
        self.assertLess(result.confidence, 0.8)


# ===================================================================
# Test 6: Low confidence → clarification request
# ===================================================================

class TestKnowledgeThresholdLowConfidence(unittest.TestCase):
    """Score < 0.4 → ask user for clarification."""

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_low_confidence_asks_clarification(self, mock_llm, _ek):
        # Short uncertain answer → heuristic returns 0.35
        mock_llm.return_value = "I'm not sure about that."
        agent = _make_agent()
        ctx = _make_ctx("What is the meaning of life?")

        # No KB match, 1 source (llm), llm_self_score=0.35
        # composite = 0.35*0.4 + 0.0*0.3 + 0.5*0.3 = 0.29 < 0.4
        plan = {"web_allowed": False}

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("enough context", result.body.lower())
        self.assertIn("more details", result.body.lower())
        self.assertLess(result.confidence, 0.4)


# ===================================================================
# Test 7: Conflicting sources → show both sides
# ===================================================================

class TestKnowledgeThresholdConflictingSources(unittest.TestCase):
    """Conflicting sources detected → show both sides."""

    def test_contradiction_detection(self):
        sources = [
            {"text": "Belgium does not have a king. The country is a republic with elected officials."},
            {"text": "Belgium does have a king. King Philippe has been the monarch since 2013."},
        ]
        has_conflict, side_a, side_b = detect_source_contradiction(sources)
        self.assertTrue(has_conflict)
        self.assertTrue(len(side_a) > 0)
        self.assertTrue(len(side_b) > 0)

    def test_no_contradiction_when_sources_agree(self):
        sources = [
            {"text": "Belgium uses the euro as its official currency since 2002."},
            {"text": "The euro is the official currency of Belgium, adopted in 2002."},
        ]
        has_conflict, _, _ = detect_source_contradiction(sources)
        self.assertFalse(has_conflict)

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_conflicting_sources_penalises_confidence(self, mock_llm, _ek):
        # Use longer texts with enough shared content words (>3 chars each)
        # so the contradiction detector finds 3+ overlapping content words.
        mock_llm.return_value = (
            "Belgium does have a constitutional monarchy with King Philippe "
            "as the current head of state since 2013."
        )
        agent = _make_agent()
        ctx = _make_ctx("Does Belgium have a king?")

        plan = {
            "belgium_kb": {
                "topic": "monarchy", "score": 70,
                "answer": (
                    "Belgium does not have a constitutional monarchy. "
                    "The country abolished the monarchy and King Philippe "
                    "is no longer the head of state."
                ),
            },
            "web_allowed": False,
        }

        # KB says "not" + shares "constitutional", "monarchy", "King",
        # "Philippe", "head", "state" with LLM → contradiction detected
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        # Contradiction penalty halves the score
        self.assertLessEqual(result.confidence, 0.5)


# ===================================================================
# Test 8: Config schema has the new keys
# ===================================================================

class TestKnowledgeConfidenceConfigSchema(unittest.TestCase):
    """New config keys exist in the schema."""

    def test_knowledge_confidence_threshold_in_schema(self):
        from anora_core.config.schema import CONFIG_SCHEMA
        self.assertIn("knowledge_confidence_threshold", CONFIG_SCHEMA)
        entry = CONFIG_SCHEMA["knowledge_confidence_threshold"]
        self.assertEqual(entry["type"], "float")
        self.assertAlmostEqual(entry["default"], 0.6)

    def test_knowledge_ask_clarification_threshold_in_schema(self):
        from anora_core.config.schema import CONFIG_SCHEMA
        self.assertIn("knowledge_ask_clarification_threshold", CONFIG_SCHEMA)
        entry = CONFIG_SCHEMA["knowledge_ask_clarification_threshold"]
        self.assertEqual(entry["type"], "float")
        self.assertAlmostEqual(entry["default"], 0.4)


# ===================================================================
# Test 9: Confidence score is INTERNAL — not shown as a number
# ===================================================================

class TestConfidenceScoreInternal(unittest.TestCase):
    """The numeric confidence score must NOT appear in the answer text."""

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_score_not_in_answer_text(self, mock_llm, _ek):
        mock_llm.return_value = (
            "Belgium has three official languages: Dutch, French, and German."
        )
        agent = _make_agent()
        ctx = _make_ctx("What languages are spoken in Belgium?")

        plan = {
            "belgium_kb": {
                "topic": "languages", "score": 90,
                "answer": "Belgium has three official languages.",
            },
            "web_allowed": False,
        }

        result = agent.execute(ctx, plan)
        # No "0.XX" pattern should appear in the answer text
        confidence_pattern = re.compile(r"\b0\.\d{2,4}\b")
        self.assertIsNone(
            confidence_pattern.search(result.body),
            f"Confidence score leaked into answer: {result.body}",
        )
        # But the confidence IS available in the result metadata
        self.assertIsNotNone(result.confidence)
        self.assertGreater(result.confidence, 0.0)


# ===================================================================
# Test 10: Localised messages exist for all three languages
# ===================================================================

class TestKnowledgeConfidenceLocalisedMessages(unittest.TestCase):
    """Uncertainty notes, clarification requests, and conflict messages
    exist for EN, NL, FR."""

    def test_uncertain_notes_all_languages(self):
        for lang in ("english", "dutch", "french"):
            self.assertIn(lang, KNOWLEDGE_UNCERTAIN_NOTES)
            self.assertTrue(len(KNOWLEDGE_UNCERTAIN_NOTES[lang]) > 10)

    def test_clarification_requests_all_languages(self):
        for lang in ("english", "dutch", "french"):
            self.assertIn(lang, KNOWLEDGE_CLARIFICATION_REQUESTS)
            self.assertIn("?", KNOWLEDGE_CLARIFICATION_REQUESTS[lang])

    def test_conflicting_sources_all_languages(self):
        for lang in ("english", "dutch", "french"):
            self.assertIn(lang, KNOWLEDGE_CONFLICTING_SOURCES)
            template = KNOWLEDGE_CONFLICTING_SOURCES[lang]
            self.assertIn("{side_a}", template)
            self.assertIn("{side_b}", template)

    @patch(_ENSURE_PATCH)
    @patch(_LLM_PATCH)
    def test_dutch_uncertainty_note(self, mock_llm, _ek):
        """Dutch language → Dutch uncertainty note."""
        mock_llm.return_value = (
            "België heeft drie officiële talen: Nederlands, Frans en Duits. "
            "Dit is vastgelegd in de Belgische grondwet."
        )
        agent = _make_agent(cfg_overrides={
            "knowledge_confidence_threshold": 0.8,
            "knowledge_ask_clarification_threshold": 0.3,
        })
        ctx = _make_ctx(
            "Welke talen worden er gesproken in België?",
            language="dutch",
        )

        plan = {
            "belgium_kb": {
                "topic": "talen", "score": 40,
                "answer": "België heeft drie officiële talen.",
            },
            "web_allowed": False,
        }

        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("niet helemaal zeker", result.body.lower())


if __name__ == "__main__":
    unittest.main()
