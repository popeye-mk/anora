"""Tests for B4: confidence-based clarification and "I don't know" honesty.

Verifies that:
- Prompt templates exist and are well-formed.
- generate_clarification_question returns None when LLM is disabled.
- generate_clarification_question returns a string on a successful LLM call.
- Medium-confidence disclaimers exist for all supported languages.
- Dispatcher logic: low confidence triggers clarification or "I'm not sure" fallback.
- Dispatcher logic: medium confidence prepends a disclaimer.
- Dispatcher logic: high confidence passes the answer through unchanged.
- Config schema includes the new keys.
- Honesty gate returns "I don't know" when confidence < 0.3 and no sources.
- Honesty gate is bypassed when sources exist or confidence is above threshold.
- Honesty messages exist for all supported languages.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.prompts import (
    CONFIDENCE_CLARIFICATION_SYSTEM,
    CONFIDENCE_CLARIFICATION_USER_TEMPLATE,
    CONFIDENCE_MEDIUM_DISCLAIMERS,
)
from anora_core.knowledge.confidence import (
    generate_clarification_question,
    score_generated_reply_confidence,
)
from anora_core.knowledge.answer_scoring import (
    score_and_refine_answer,
    HONESTY_MESSAGES,
    _HONESTY_CONFIDENCE_THRESHOLD,
)


# ---------------------------------------------------------------------------
# Prompt template tests
# ---------------------------------------------------------------------------

class TestClarificationPrompts(unittest.TestCase):
    """Prompt templates are present and well-formed."""

    def test_system_prompt_not_empty(self):
        self.assertTrue(len(CONFIDENCE_CLARIFICATION_SYSTEM) > 20)

    def test_user_template_has_placeholders(self):
        self.assertIn("{question}", CONFIDENCE_CLARIFICATION_USER_TEMPLATE)
        self.assertIn("{draft_answer}", CONFIDENCE_CLARIFICATION_USER_TEMPLATE)

    def test_user_template_renders(self):
        rendered = CONFIDENCE_CLARIFICATION_USER_TEMPLATE.format(
            question="What is X?",
            draft_answer="X might be Y.",
        )
        self.assertIn("What is X?", rendered)
        self.assertIn("X might be Y.", rendered)


class TestMediumDisclaimers(unittest.TestCase):
    """Medium-confidence disclaimers exist for all supported languages."""

    def test_english_disclaimer(self):
        self.assertIn("english", CONFIDENCE_MEDIUM_DISCLAIMERS)
        self.assertIn("not fully sure", CONFIDENCE_MEDIUM_DISCLAIMERS["english"].lower())

    def test_dutch_disclaimer(self):
        self.assertIn("dutch", CONFIDENCE_MEDIUM_DISCLAIMERS)
        self.assertTrue(len(CONFIDENCE_MEDIUM_DISCLAIMERS["dutch"]) > 5)

    def test_french_disclaimer(self):
        self.assertIn("french", CONFIDENCE_MEDIUM_DISCLAIMERS)
        self.assertTrue(len(CONFIDENCE_MEDIUM_DISCLAIMERS["french"]) > 5)


# ---------------------------------------------------------------------------
# generate_clarification_question unit tests
# ---------------------------------------------------------------------------

class TestGenerateClarificationQuestion(unittest.TestCase):
    """Unit tests for generate_clarification_question."""

    def test_returns_none_when_llm_disabled(self):
        cfg = {"local_llm_enabled": False}
        result = generate_clarification_question(
            "What is X?", "X might be Y.", cfg,
        )
        self.assertIsNone(result)

    @patch("anora_core.knowledge.confidence.requests.post")
    def test_returns_clarification_on_success(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Did you mean X or Y?"},
        }
        mock_post.return_value = mock_resp

        cfg = {"local_llm_enabled": True, "ollama_fast_model": "test:1b"}
        result = generate_clarification_question(
            "What is X?", "X might be Y.", cfg,
        )
        self.assertEqual(result, "Did you mean X or Y?")
        mock_post.assert_called_once()

    @patch("anora_core.knowledge.confidence.requests.post")
    def test_returns_none_on_empty_response(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {"message": {"content": ""}}
        mock_post.return_value = mock_resp

        cfg = {"local_llm_enabled": True}
        result = generate_clarification_question("Q?", "A.", cfg)
        self.assertIsNone(result)

    @patch("anora_core.knowledge.confidence.requests.post")
    def test_returns_none_on_http_error(self, mock_post):
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_post.return_value = mock_resp

        cfg = {"local_llm_enabled": True}
        result = generate_clarification_question("Q?", "A.", cfg)
        self.assertIsNone(result)

    @patch("anora_core.knowledge.confidence.requests.post", side_effect=Exception("timeout"))
    def test_returns_none_on_exception(self, mock_post):
        cfg = {"local_llm_enabled": True}
        result = generate_clarification_question("Q?", "A.", cfg)
        self.assertIsNone(result)


# ---------------------------------------------------------------------------
# Config schema tests
# ---------------------------------------------------------------------------

class TestConfigSchema(unittest.TestCase):
    """New config keys exist in the schema."""

    def test_medium_threshold_in_schema(self):
        from anora_core.config.schema import CONFIG_SCHEMA
        self.assertIn("answer_confidence_medium_threshold", CONFIG_SCHEMA)
        entry = CONFIG_SCHEMA["answer_confidence_medium_threshold"]
        self.assertEqual(entry["type"], "float")
        self.assertEqual(entry["default"], 0.8)

    def test_clarification_enabled_in_schema(self):
        from anora_core.config.schema import CONFIG_SCHEMA
        self.assertIn("answer_confidence_clarification_enabled", CONFIG_SCHEMA)
        entry = CONFIG_SCHEMA["answer_confidence_clarification_enabled"]
        self.assertEqual(entry["type"], "bool")
        self.assertTrue(entry["default"])


# ---------------------------------------------------------------------------
# Dispatcher integration tests (mocked)
# ---------------------------------------------------------------------------

class TestDispatcherConfidenceClarification(unittest.TestCase):
    """Dispatcher applies confidence-based clarification correctly."""

    def _make_anora_mock(self, llm_answer="Some LLM answer", confidence=0.3):
        """Build a mock 'anora' module with the stubs the dispatcher needs."""
        m = MagicMock()
        m.try_local_llm.return_value = llm_answer
        m.score_generated_reply_confidence.return_value = confidence
        m.should_try_online_fallback_for_unknown.return_value = False
        m.knowledge_cache_set = MagicMock()
        m.belgium_quick_answer.return_value = None
        m.try_answer_math_text.return_value = None
        m._REASONING_AVAILABLE = False
        m._ANORA_SERVICES_AVAILABLE = False
        m.resolve_language_name.return_value = "english"
        m.current_response_language.return_value = "english"
        return m

    def _make_cfg(self, **overrides):
        base = {
            "answer_confidence_scoring_enabled": True,
            "answer_confidence_low_threshold": 0.45,
            "answer_confidence_medium_threshold": 0.8,
            "answer_confidence_auto_web_search": False,
            "answer_confidence_append_uncertainty": True,
            "answer_confidence_clarification_enabled": True,
            "local_llm_enabled": True,
            "source_attribution_enabled": False,
        }
        base.update(overrides)
        return base

    @patch("anora_core.runtime.dispatcher._audit")
    @patch("anora_core.runtime.dispatcher._gather_question_web_context", return_value=(None, None))
    def test_low_confidence_returns_clarification(self, _web, _aud):
        """When confidence < low_threshold and LLM produces a clarification, return it."""
        from anora_core.runtime.dispatcher import _handle_question_intent

        a_mock = self._make_anora_mock(confidence=0.3)
        cfg = self._make_cfg()

        with patch(
            "anora_core.knowledge.answer_scoring.generate_clarification_question",
            return_value="Did you mean X or Y?",
        ):
            result = _handle_question_intent(
                a_mock, "vague question", cfg,
                {"intent": "question", "sub_intent": "general", "confidence": 0.5},
                "general", None, "english", False, None,
            )
        self.assertIn("Did you mean X or Y?", result.message)

    @patch("anora_core.runtime.dispatcher._audit")
    @patch("anora_core.runtime.dispatcher._gather_question_web_context", return_value=(None, None))
    def test_low_confidence_fallback_not_sure(self, _web, _aud):
        """When clarification fails, fall back to 'I'm not sure' prefix."""
        from anora_core.runtime.dispatcher import _handle_question_intent

        a_mock = self._make_anora_mock(confidence=0.3)
        cfg = self._make_cfg()

        with patch(
            "anora_core.knowledge.answer_scoring.generate_clarification_question",
            return_value=None,
        ):
            result = _handle_question_intent(
                a_mock, "vague question", cfg,
                {"intent": "question", "sub_intent": "general", "confidence": 0.5},
                "general", None, "english", False, None,
            )
        self.assertTrue(result.message.startswith("I'm not sure."))

    @patch("anora_core.runtime.dispatcher._audit")
    @patch("anora_core.runtime.dispatcher._gather_question_web_context", return_value=(None, None))
    def test_medium_confidence_adds_disclaimer(self, _web, _aud):
        """When low <= confidence < medium threshold, prepend disclaimer."""
        from anora_core.runtime.dispatcher import _handle_question_intent

        a_mock = self._make_anora_mock(confidence=0.65)
        cfg = self._make_cfg()

        result = _handle_question_intent(
            a_mock, "some question", cfg,
            {"intent": "question", "sub_intent": "general", "confidence": 0.8},
            "general", None, "english", False, None,
        )
        self.assertIn("I'm not fully sure about this.", result.message)
        self.assertIn("Some LLM answer", result.message)

    @patch("anora_core.runtime.dispatcher._audit")
    @patch("anora_core.runtime.dispatcher._gather_question_web_context", return_value=(None, None))
    def test_high_confidence_no_modification(self, _web, _aud):
        """When confidence >= medium threshold, answer passes through unchanged."""
        from anora_core.runtime.dispatcher import _handle_question_intent

        a_mock = self._make_anora_mock(confidence=0.9)
        cfg = self._make_cfg()

        result = _handle_question_intent(
            a_mock, "clear question", cfg,
            {"intent": "question", "sub_intent": "general", "confidence": 0.9},
            "general", None, "english", False, None,
        )
        self.assertEqual(result.message, "Some LLM answer")

    @patch("anora_core.runtime.dispatcher._audit")
    @patch("anora_core.runtime.dispatcher._gather_question_web_context", return_value=(None, None))
    def test_clarification_disabled_falls_through(self, _web, _aud):
        """When clarification is disabled and no sources, honesty gate fires."""
        from anora_core.runtime.dispatcher import _handle_question_intent

        a_mock = self._make_anora_mock(confidence=0.2)
        cfg = self._make_cfg(answer_confidence_clarification_enabled=False)

        result = _handle_question_intent(
            a_mock, "vague question", cfg,
            {"intent": "question", "sub_intent": "general", "confidence": 0.5},
            "general", None, "english", False, None,
        )
        # No sources + confidence 0.2 < 0.3 → honesty gate fires
        self.assertIn("enough information", result.message)


# ---------------------------------------------------------------------------
# Honesty gate unit tests  (Milestone 3B.4)
# ---------------------------------------------------------------------------

class _ScoringTestBase(unittest.TestCase):
    """Shared helpers for score_and_refine_answer unit tests."""

    def _make_cfg(self, **overrides):
        base = {
            "answer_confidence_scoring_enabled": True,
            "answer_confidence_low_threshold": 0.45,
            "answer_confidence_medium_threshold": 0.8,
            "answer_confidence_auto_web_search": False,
            "answer_confidence_append_uncertainty": True,
            "answer_confidence_clarification_enabled": False,
            "answer_honesty_enabled": True,
            "answer_honesty_threshold": 0.3,
            "local_llm_enabled": True,
        }
        base.update(overrides)
        return base

    def _call(self, confidence=0.2, has_source_evidence=False,
              had_web_context=False, lang="en", cfg_overrides=None):
        cfg = self._make_cfg(**(cfg_overrides or {}))
        audit_events = []
        result = score_and_refine_answer(
            text="obscure question nobody knows",
            llm_answer="Some speculative LLM guess.",
            CFG=cfg,
            response_language=lang,
            had_web_context=had_web_context,
            gather_web_fn=lambda t, l: (None, None),
            llm_fn=lambda *a, **kw: None,
            score_fn=lambda *a, **kw: confidence,
            audit_fn=lambda e: audit_events.append(e),
            resolve_language_name_fn=lambda l: {"en": "english", "nl": "dutch", "fr": "french"}.get(l, "english"),
            current_response_language_fn=lambda: lang,
            has_source_evidence=has_source_evidence,
        )
        return result, audit_events


class TestHonestyMessages(unittest.TestCase):
    """Honesty messages exist for supported languages."""

    def test_english_message(self):
        self.assertIn("english", HONESTY_MESSAGES)
        self.assertIn("enough information", HONESTY_MESSAGES["english"])

    def test_dutch_message(self):
        self.assertIn("dutch", HONESTY_MESSAGES)
        self.assertTrue(len(HONESTY_MESSAGES["dutch"]) > 10)

    def test_french_message(self):
        self.assertIn("french", HONESTY_MESSAGES)
        self.assertTrue(len(HONESTY_MESSAGES["french"]) > 10)


class TestHonestyThreshold(unittest.TestCase):
    """The default honesty threshold is 0.3."""

    def test_default_threshold(self):
        self.assertAlmostEqual(_HONESTY_CONFIDENCE_THRESHOLD, 0.3)


class TestHonestyGateFires(_ScoringTestBase):
    """Honesty gate triggers when confidence < 0.3 and no sources."""

    def test_very_low_confidence_no_sources_returns_honesty_message(self):
        result, events = self._call(confidence=0.1, has_source_evidence=False)
        self.assertEqual(result, HONESTY_MESSAGES["english"])

    def test_confidence_exactly_at_threshold_does_not_fire(self):
        result, _ = self._call(confidence=0.3, has_source_evidence=False)
        # 0.3 is NOT less than 0.3, so honesty gate should not fire
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_confidence_just_below_threshold_fires(self):
        result, _ = self._call(confidence=0.29, has_source_evidence=False)
        self.assertEqual(result, HONESTY_MESSAGES["english"])

    def test_dutch_honesty_message(self):
        result, _ = self._call(confidence=0.1, has_source_evidence=False, lang="nl")
        self.assertEqual(result, HONESTY_MESSAGES["dutch"])

    def test_french_honesty_message(self):
        result, _ = self._call(confidence=0.1, has_source_evidence=False, lang="fr")
        self.assertEqual(result, HONESTY_MESSAGES["french"])

    def test_audit_event_emitted(self):
        _, events = self._call(confidence=0.15, has_source_evidence=False)
        honesty_events = [e for e in events if e.get("type") == "answer_honesty_gate"]
        self.assertEqual(len(honesty_events), 1)
        self.assertAlmostEqual(honesty_events[0]["confidence"], 0.15, places=2)
        self.assertFalse(honesty_events[0]["has_source_evidence"])


class TestHonestyGateBypassed(_ScoringTestBase):
    """Honesty gate does NOT fire when conditions are not met."""

    def test_low_confidence_with_source_evidence_bypasses(self):
        result, _ = self._call(confidence=0.1, has_source_evidence=True)
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_low_confidence_with_web_context_bypasses(self):
        result, _ = self._call(confidence=0.1, has_source_evidence=False,
                               had_web_context=True)
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_high_confidence_no_sources_bypasses(self):
        result, _ = self._call(confidence=0.9, has_source_evidence=False)
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_medium_confidence_no_sources_bypasses(self):
        result, _ = self._call(confidence=0.5, has_source_evidence=False)
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_honesty_disabled_in_config_bypasses(self):
        result, _ = self._call(
            confidence=0.1, has_source_evidence=False,
            cfg_overrides={"answer_honesty_enabled": False},
        )
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_custom_threshold_from_config(self):
        # Set threshold to 0.1 — confidence 0.2 should now bypass
        result, _ = self._call(
            confidence=0.2, has_source_evidence=False,
            cfg_overrides={"answer_honesty_threshold": 0.1},
        )
        self.assertNotEqual(result, HONESTY_MESSAGES["english"])

    def test_custom_threshold_still_fires_below(self):
        result, _ = self._call(
            confidence=0.05, has_source_evidence=False,
            cfg_overrides={"answer_honesty_threshold": 0.1},
        )
        self.assertEqual(result, HONESTY_MESSAGES["english"])


class TestHonestyGateInteractionWithClarification(_ScoringTestBase):
    """Honesty gate takes priority over clarification when both could fire."""

    @patch("anora_core.knowledge.answer_scoring.generate_clarification_question",
           return_value="Did you mean X?")
    def test_honesty_beats_clarification_when_no_sources(self, _mock_clar):
        result, _ = self._call(
            confidence=0.1, has_source_evidence=False,
            cfg_overrides={"answer_confidence_clarification_enabled": True},
        )
        # Honesty message should win — the LLM is just guessing
        self.assertEqual(result, HONESTY_MESSAGES["english"])
        # Clarification should not even be attempted
        _mock_clar.assert_not_called()

    @patch("anora_core.knowledge.answer_scoring.generate_clarification_question",
           return_value="Did you mean X?")
    def test_clarification_used_when_sources_exist(self, _mock_clar):
        from anora_core.knowledge.answer_scoring import is_clarification, unwrap_clarification
        result, _ = self._call(
            confidence=0.1, has_source_evidence=True,
            cfg_overrides={"answer_confidence_clarification_enabled": True},
        )
        # With sources, honesty gate bypassed → clarification should fire
        self.assertTrue(is_clarification(result))
        self.assertEqual(unwrap_clarification(result), "Did you mean X?")


if __name__ == "__main__":
    unittest.main()
