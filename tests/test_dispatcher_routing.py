#!/usr/bin/env python3
"""Focused unit tests for dispatcher routing and safe skill execution."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from anora_core.knowledge.web import CommandResult
from anora_core.profile.query_adaptation import QueryAdaptation
from anora_core.runtime import dispatcher


class _NoOpThread:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs

    def start(self):
        return None


class _FakeRegistry:
    def __init__(self, skills, resolver=None):
        self.skills = skills
        self._resolver = resolver or (lambda text: (None, text))

    def resolve(self, text):
        return self._resolver(text)

    def get_skill_catalog(self):
        return None


class TestDispatcherRouting(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speaker = SimpleNamespace(enabled=True)

    def _make_runtime(self, skills, resolver=None, classifier=None, llm_reply="LLM_REPLY"):
        fake_registry = _FakeRegistry(skills, resolver=resolver)
        return SimpleNamespace(
            CFG={
                "assistant_name": "Anora",
                "internet_fallback_enabled": True,
            },
            REG=fake_registry,
            _active_request_context=[None],
            _last_bot_reply=[None],
            RequestContext=lambda **kwargs: SimpleNamespace(**kwargs),
            detect_response_language=MagicMock(return_value="english"),
            propose_facts_from_text=MagicMock(),
            _maybe_summarize_evicted=MagicMock(),
            should_enforce_wake_word=MagicMock(return_value=False),
            extract_language_switch_request=MagicMock(return_value=None),
            _svc_classify_intent=classifier,
            audit=MagicMock(),
            try_local_llm=MagicMock(return_value=llm_reply),
            should_try_online_fallback_for_unknown=MagicMock(return_value=False),
            resolve_language_name=MagicMock(return_value="english"),
            current_response_language=MagicMock(return_value="english"),
            belgium_quick_answer=MagicMock(return_value=None),
            try_answer_math_text=MagicMock(return_value=None),
            knowledge_cache_set=MagicMock(),
            score_generated_reply_confidence=MagicMock(return_value=0.95),
            _REASONING_AVAILABLE=False,
            _ANORA_SERVICES_AVAILABLE=False,
        )

    def _dispatch(self, text, skills, resolver=None, classifier=None, llm_reply="LLM_REPLY"):
        runtime = self._make_runtime(skills, resolver=resolver, classifier=classifier, llm_reply=llm_reply)

        def _fake_conversation_add(_role, _message):
            return []

        with (
            patch.object(dispatcher, "_anora", return_value=runtime),
            patch.object(dispatcher, "conversation_add", side_effect=_fake_conversation_add),
            patch.object(dispatcher, "conversation_get", return_value=[]),
            patch.object(dispatcher, "_finalize_response", side_effect=lambda result, *a, **kw: result),
            patch.object(dispatcher, "adapt_for_query", return_value=QueryAdaptation()),
            patch.object(dispatcher, "localize_response_message", side_effect=lambda message, _lang: message),
            patch.object(dispatcher, "resolve_references", side_effect=lambda raw, _history: raw),
            patch.object(dispatcher, "strip_wake_word_prefix", side_effect=lambda raw: (False, raw)),
            patch.object(dispatcher.threading, "Thread", _NoOpThread),
        ):
            result = dispatcher.handle_command(
                text,
                self.speaker,
                typed_input=True,
                bypass_wake_word=True,
            )

        return result, runtime

    def test_time_query_routes_to_time_skill(self):
        time_skill = MagicMock(return_value=CommandResult(True, "TIME_OK"))

        result, _runtime = self._dispatch(
            "what time is it",
            {"time": time_skill},
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "TIME_OK")
        time_skill.assert_called_once_with("", self.speaker)

    def test_weather_query_routes_via_registry_resolution(self):
        weather_skill = MagicMock(return_value=CommandResult(True, "WEATHER_OK"))
        resolver = MagicMock(return_value=("weather", "Brussels"))

        result, _runtime = self._dispatch(
            "weather in brussels",
            {"weather": weather_skill},
            resolver=resolver,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "WEATHER_OK")
        resolver.assert_called_once_with("weather in brussels")
        weather_skill.assert_called_once_with("Brussels", self.speaker)

    def test_my_name_query_routes_to_recall_skill(self):
        recall_skill = MagicMock(return_value=CommandResult(True, "NAME_OK"))

        result, _runtime = self._dispatch(
            "what is my name",
            {"recall": recall_skill},
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "NAME_OK")
        recall_skill.assert_called_once_with("name", self.speaker)

    def test_location_approval_routes_to_location_skill(self):
        location_skill = MagicMock(return_value=CommandResult(True, "LOCATION_ON"))

        result, _runtime = self._dispatch(
            "please approve use my location",
            {"location": location_skill},
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "LOCATION_ON")
        location_skill.assert_called_once_with("on", self.speaker)

    def test_command_intent_uses_suggested_skill_when_registered(self):
        weather_skill = MagicMock(return_value=CommandResult(True, "SUGGESTED_OK"))
        resolver = MagicMock(return_value=(None, "check the weather in brussels"))
        classifier = MagicMock(
            return_value={
                "intent": dispatcher._ROUTING_COMMAND,
                "sub_intent": "general",
                "confidence": 0.96,
                "source": "llm",
                "suggested_skill": "weather",
            }
        )

        result, _runtime = self._dispatch(
            "check the weather in brussels",
            {"weather": weather_skill},
            resolver=resolver,
            classifier=classifier,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "SUGGESTED_OK")
        classifier.assert_called_once()
        weather_skill.assert_called_once_with("check the weather in brussels", self.speaker)

    def test_command_intent_strips_polite_phrasing_before_fallback_resolution(self):
        weather_skill = MagicMock(return_value=CommandResult(True, "RELAXED_OK"))

        def fake_resolve(raw):
            lowered = (raw or "").strip().lower()
            if lowered.startswith("could you"):
                return None, raw
            if lowered == "show weather":
                return "weather", "Antwerp"
            return None, raw

        classifier = MagicMock(
            return_value={
                "intent": dispatcher._ROUTING_COMMAND,
                "sub_intent": "general",
                "confidence": 0.94,
                "source": "llm",
            }
        )

        result, _runtime = self._dispatch(
            "could you show weather please",
            {"weather": weather_skill},
            resolver=fake_resolve,
            classifier=classifier,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "RELAXED_OK")
        weather_skill.assert_called_once_with("Antwerp", self.speaker)


class TestRunSkillSafe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speaker = SimpleNamespace(enabled=True)

    def test_run_skill_safe_returns_skill_result(self):
        skill = MagicMock(return_value=CommandResult(True, "SAFE_OK"))

        result = dispatcher._run_skill_safe(
            {"weather": skill},
            "weather",
            "Brussels",
            self.speaker,
        )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "SAFE_OK")
        skill.assert_called_once_with("Brussels", self.speaker)

    def test_run_skill_safe_catches_exceptions_and_returns_error_result(self):
        failing_skill = MagicMock(side_effect=RuntimeError("boom"))

        with (
            patch.object(dispatcher, "classify_error", return_value=SimpleNamespace(value="runtime")),
            patch.object(dispatcher, "report_error") as report_error_mock,
            patch.object(dispatcher, "_audit") as audit_mock,
        ):
            result = dispatcher._run_skill_safe(
                {"weather": failing_skill},
                "weather",
                "Brussels",
                self.speaker,
            )

        self.assertFalse(result.ok)
        self.assertEqual(
            result.message,
            "Something went wrong running that command. The error has been logged.",
        )
        report_error_mock.assert_called_once()
        audit_mock.assert_called_once_with(
            {
                "type": "skill_error",
                "skill": "weather",
                "error": "boom",
                "kind": "runtime",
            }
        )


class TestQuestionIntentRouting(unittest.TestCase):
    def _make_cfg(self, **overrides):
        cfg = {
            "internet_fallback_enabled": True,
            "local_llm_enabled": True,
            "source_attribution_enabled": False,
            "answer_confidence_low_threshold": 0.45,
            "answer_confidence_medium_threshold": 0.8,
            "answer_confidence_auto_web_search": True,
            "answer_confidence_clarification_enabled": False,
            "answer_confidence_append_uncertainty": False,
        }
        cfg.update(overrides)
        return cfg

    def _make_anora_mock(self, **overrides):
        a = MagicMock()
        a.try_local_llm.return_value = "LLM_OK"
        a.score_generated_reply_confidence.return_value = 0.95
        a.should_try_online_fallback_for_unknown.return_value = False
        a.belgium_quick_answer.return_value = None
        a.try_answer_math_text.return_value = None
        a.knowledge_cache_set = MagicMock()
        a.resolve_language_name.return_value = "english"
        a.current_response_language.return_value = "english"
        a._REASONING_AVAILABLE = False
        a._ANORA_SERVICES_AVAILABLE = False
        for key, value in overrides.items():
            setattr(a, key, value)
        return a

    def _run_question(self, text, a_mock, cfg=None):
        cfg = cfg or self._make_cfg()
        with (
            patch.object(dispatcher, "_audit"),
            patch.object(dispatcher, "_gather_question_web_context", return_value=(None, None)),
        ):
            return dispatcher._handle_question_intent(
                a_mock,
                text,
                cfg,
                {"intent": "question", "sub_intent": "general", "confidence": 0.9},
                "general",
                None,
                "english",
                False,
                None,
            )

    def test_belgium_query_injects_kb_context_into_llm(self):
        a_mock = self._make_anora_mock()
        a_mock.belgium_quick_answer.return_value = "Belgium KB context"
        a_mock.try_local_llm.return_value = "LLM_WITH_KB"

        result = self._run_question("belgium tax filing rules", a_mock)

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "LLM_WITH_KB")
        a_mock.belgium_quick_answer.assert_called_once_with("belgium tax filing rules", "english")
        self.assertEqual(
            a_mock.try_local_llm.call_args.kwargs.get("belgium_kb_context"),
            "Belgium KB context",
        )

    def test_belgium_query_low_match_falls_through_to_llm_without_kb_context(self):
        a_mock = self._make_anora_mock()
        a_mock.belgium_quick_answer.return_value = None
        a_mock.try_local_llm.return_value = "LLM_FALLTHROUGH"

        result = self._run_question("belgium licensing edge case", a_mock)

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "LLM_FALLTHROUGH")
        a_mock.belgium_quick_answer.assert_called_once_with("belgium licensing edge case", "english")
        self.assertIsNone(a_mock.try_local_llm.call_args.kwargs.get("belgium_kb_context"))

    def test_unknown_query_routes_to_llm_path(self):
        a_mock = self._make_anora_mock()
        a_mock.try_local_llm.return_value = "OLLAMA_MOCK_REPLY"
        a_mock.should_try_online_fallback_for_unknown.return_value = False

        with (
            patch.object(dispatcher, "_audit"),
            patch.object(dispatcher, "_gather_question_web_context") as web_mock,
        ):
            result = dispatcher._handle_question_intent(
                a_mock,
                "what is a glorbax in quantum folklore",
                self._make_cfg(),
                {"intent": "question", "sub_intent": "general", "confidence": 0.8},
                "general",
                None,
                "english",
                False,
                None,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "OLLAMA_MOCK_REPLY")
        web_mock.assert_not_called()
        a_mock.try_local_llm.assert_called_once()

    def test_low_confidence_retries_with_web_and_uses_better_answer(self):
        a_mock = self._make_anora_mock()
        a_mock.should_try_online_fallback_for_unknown.return_value = True
        a_mock.try_local_llm.side_effect = ["DRAFT_ANSWER", "BETTER_ANSWER"]
        a_mock.score_generated_reply_confidence.side_effect = [0.2, 0.6]

        with (
            patch.object(dispatcher, "_audit"),
            patch.object(
                dispatcher,
                "_gather_question_web_context",
                side_effect=[(None, None), ("Web quick", None)],
            ),
        ):
            result = dispatcher._handle_question_intent(
                a_mock,
                "obscure unknown question",
                self._make_cfg(answer_confidence_medium_threshold=0.55),
                {"intent": "question", "sub_intent": "general", "confidence": 0.8},
                "general",
                None,
                "english",
                False,
                None,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "BETTER_ANSWER")
        self.assertEqual(a_mock.try_local_llm.call_count, 2)
        retry_call = a_mock.try_local_llm.call_args_list[1]
        self.assertIn("Web search results:\n[1] Quick answer: Web quick", retry_call.kwargs.get("web_context"))

    def test_low_confidence_retry_keeps_first_answer_when_retry_is_worse(self):
        a_mock = self._make_anora_mock()
        a_mock.should_try_online_fallback_for_unknown.return_value = True
        a_mock.try_local_llm.side_effect = ["FIRST_ANSWER", "SECOND_ANSWER"]
        a_mock.score_generated_reply_confidence.side_effect = [0.4, 0.2]

        with (
            patch.object(dispatcher, "_audit"),
            patch.object(
                dispatcher,
                "_gather_question_web_context",
                side_effect=[(None, None), ("Retry web", None)],
            ),
        ):
            result = dispatcher._handle_question_intent(
                a_mock,
                "hard unknown question",
                self._make_cfg(),
                {"intent": "question", "sub_intent": "general", "confidence": 0.9},
                "general",
                None,
                "english",
                False,
                None,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "FIRST_ANSWER")
        self.assertEqual(a_mock.try_local_llm.call_count, 2)

    def test_low_confidence_no_retry_when_unknown_fallback_disabled(self):
        a_mock = self._make_anora_mock()
        a_mock.should_try_online_fallback_for_unknown.return_value = False
        a_mock.try_local_llm.return_value = "SINGLE_PASS_ANSWER"
        a_mock.score_generated_reply_confidence.return_value = 0.2

        with (
            patch.object(dispatcher, "_audit"),
            patch.object(dispatcher, "_gather_question_web_context") as web_mock,
        ):
            result = dispatcher._handle_question_intent(
                a_mock,
                "another unknown question",
                self._make_cfg(answer_honesty_enabled=False),
                {"intent": "question", "sub_intent": "general", "confidence": 0.8},
                "general",
                None,
                "english",
                False,
                None,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "SINGLE_PASS_ANSWER")
        self.assertEqual(a_mock.try_local_llm.call_count, 1)
        web_mock.assert_not_called()

    def test_non_belgium_query_skips_belgium_lookup(self):
        a_mock = self._make_anora_mock()
        a_mock.try_local_llm.return_value = "GENERIC_ANSWER"

        result = self._run_question("who wrote dune", a_mock)

        self.assertTrue(result.ok)
        self.assertEqual(result.message, "GENERIC_ANSWER")
        a_mock.belgium_quick_answer.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)