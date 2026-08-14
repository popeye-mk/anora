#!/usr/bin/env python3
"""End-to-end smoke tests for the full Anora dispatch pipeline.

Boots the dispatcher with a minimal mock runtime (no voice hardware, no
real Ollama, no real network) and sends representative queries through the
full wiring.  Proves that after any refactor the core request→response path
still works.

Phase 2G.1 of the Refactoring Plan.
"""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from anora_core.knowledge.web import CommandResult
from anora_core.profile.query_adaptation import QueryAdaptation
from anora_core.runtime import dispatcher


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class _NoOpThread:
    """Replaces ``threading.Thread`` so background tasks don't fire."""

    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass


class _FakeRegistry:
    """Minimal SkillRegistry stand-in with deterministic resolve()."""

    def __init__(self, skills, resolver=None):
        self.skills = skills
        self._resolver = resolver or (lambda text: (None, text))

    def resolve(self, text):
        return self._resolver(text)

    def get_skill_catalog(self):
        return None


def _build_skills():
    """Return a dict of fake skill callables covering the deterministic
    fast-path routes (date, time, recall, youtube, photos, location,
    whereami) plus a few common ones (weather, notes)."""
    return {
        "time": MagicMock(return_value=CommandResult(True, "It is 19:45.")),
        "date": MagicMock(return_value=CommandResult(True, "Today is Wednesday, April 2, 2026.")),
        "recall": MagicMock(return_value=CommandResult(True, "Your name is Stefan.")),
        "youtube": MagicMock(return_value=CommandResult(True, "Opening YouTube.")),
        "photos": MagicMock(return_value=CommandResult(True, "Opening Photos.")),
        "location": MagicMock(return_value=CommandResult(True, "Location enabled.")),
        "whereami": MagicMock(return_value=CommandResult(True, "You are in Brussels.")),
        "weather": MagicMock(return_value=CommandResult(True, "Partly cloudy, 14 °C.")),
        "notes": MagicMock(return_value=CommandResult(True, "Note saved.")),
    }


def _build_runtime(skills=None, resolver=None, classifier=None,
                   llm_reply="I'm Anora, your local assistant."):
    """Assemble a SimpleNamespace that mimics the ``anora`` module enough
    for ``handle_command()`` to run the full path."""
    if skills is None:
        skills = _build_skills()
    return SimpleNamespace(
        CFG={
            "assistant_name": "Anora",
            "internet_fallback_enabled": True,
            "local_llm_enabled": True,
            "source_attribution_enabled": False,
            "answer_confidence_low_threshold": 0.45,
            "answer_confidence_medium_threshold": 0.8,
            "answer_confidence_auto_web_search": True,
            "answer_confidence_clarification_enabled": False,
            "answer_confidence_append_uncertainty": False,
        },
        REG=_FakeRegistry(skills, resolver=resolver),
        _active_request_context=[None],
        _last_bot_reply=[None],
        RequestContext=lambda **kw: SimpleNamespace(**kw),

        # Language / profile helpers
        detect_response_language=MagicMock(return_value="english"),
        resolve_language_name=MagicMock(return_value="english"),
        current_response_language=MagicMock(return_value="english"),
        extract_language_switch_request=MagicMock(return_value=None),

        # Skills / knowledge helpers
        propose_facts_from_text=MagicMock(),
        _maybe_summarize_evicted=MagicMock(),
        should_enforce_wake_word=MagicMock(return_value=False),
        belgium_quick_answer=MagicMock(return_value=None),
        try_answer_math_text=MagicMock(return_value=None),
        knowledge_cache_set=MagicMock(),

        # LLM
        _svc_classify_intent=classifier,
        try_local_llm=MagicMock(return_value=llm_reply),
        should_try_online_fallback_for_unknown=MagicMock(return_value=False),
        score_generated_reply_confidence=MagicMock(return_value=0.95),

        # Feature flags
        _REASONING_AVAILABLE=False,
        _ANORA_SERVICES_AVAILABLE=False,

        # Audit
        audit=MagicMock(),
    )


def _dispatch(text, runtime):
    """Send *text* through ``handle_command()`` with all side-effect
    producing module-level functions safely mocked."""
    speaker = SimpleNamespace(enabled=True)

    with (
        patch.object(dispatcher, "_anora", return_value=runtime),
        patch.object(dispatcher, "conversation_add",
                     side_effect=lambda _role, _msg: []),
        patch.object(dispatcher, "conversation_get", return_value=[]),
        patch.object(dispatcher, "_finalize_response",
                     side_effect=lambda result, *a, **kw: result),
        patch.object(dispatcher, "adapt_for_query",
                     return_value=QueryAdaptation()),
        patch.object(dispatcher, "localize_response_message",
                     side_effect=lambda msg, _lang: msg),
        patch.object(dispatcher, "resolve_references",
                     side_effect=lambda raw, _hist: raw),
        patch.object(dispatcher, "strip_wake_word_prefix",
                     side_effect=lambda raw: (False, raw)),
        patch.object(dispatcher.threading, "Thread", _NoOpThread),
    ):
        return dispatcher.handle_command(
            text, speaker, typed_input=True, bypass_wake_word=True,
        )


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestE2ESmokeRegexRoutes(unittest.TestCase):
    """Prove that deterministic regex fast-paths survive the full pipeline."""

    def setUp(self):
        self.runtime = _build_runtime()

    def test_time_query_returns_response(self):
        result = _dispatch("what time is it", self.runtime)

        self.assertTrue(result.ok)
        self.assertIn("19:45", result.message)
        self.runtime.REG.skills["time"].assert_called_once()

    def test_date_query_returns_response(self):
        result = _dispatch("what is the date today", self.runtime)

        self.assertTrue(result.ok)
        self.assertIn("April", result.message)
        self.runtime.REG.skills["date"].assert_called_once()

    def test_recall_name_returns_response(self):
        result = _dispatch("what is my name", self.runtime)

        self.assertTrue(result.ok)
        self.assertIn("Stefan", result.message)
        self.runtime.REG.skills["recall"].assert_called_once()


class TestE2ESmokeLLMFallback(unittest.TestCase):
    """Prove that queries with no regex/skill match reach the LLM path."""

    def test_general_question_reaches_llm(self):
        runtime = _build_runtime(
            llm_reply="The capital of Belgium is Brussels.",
            classifier=MagicMock(return_value={
                "intent": "QUESTION",
                "sub_intent": "general",
                "confidence": 0.92,
                "source": "llm",
            }),
        )

        result = _dispatch("what is the capital of Belgium", runtime)

        self.assertTrue(result.ok)
        self.assertIn("Brussels", result.message)
        runtime.try_local_llm.assert_called_once()

    def test_chitchat_shortcut_reaches_llm_directly(self):
        runtime = _build_runtime(llm_reply="I'm doing great, thanks!")

        result = _dispatch("how are you doing today", runtime)

        self.assertTrue(result.ok)
        self.assertTrue(len(result.message) > 0)

    def test_empty_input_returns_error(self):
        runtime = _build_runtime()

        result = _dispatch("", runtime)

        self.assertFalse(result.ok)


class TestE2ESmokeSkillResolution(unittest.TestCase):
    """Prove that registry-resolved skills work through the full pipeline."""

    def test_weather_skill_via_resolver(self):
        resolver = MagicMock(return_value=("weather", "Antwerp"))
        runtime = _build_runtime(resolver=resolver)

        result = _dispatch("weather in Antwerp", runtime)

        self.assertTrue(result.ok)
        self.assertIn("14", result.message)
        runtime.REG.skills["weather"].assert_called_once()
        resolver.assert_called()


if __name__ == "__main__":
    unittest.main()
