"""Tests for skills/conversation.py, skills/entertainment.py, skills/info.py.

Smoke tests: each function runs, returns a CommandResult, doesn't crash.
"""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so skill modules can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {
    "speech_language": "english",
    "typed_language": "english",
    "local_llm_enabled": False,
    "online_jokes_enabled": False,
    "ollama_model": "llama3.2:3b",
    "ollama_url": "http://127.0.0.1:11434/api/chat",
}
_fake_anora.audit = MagicMock()
_fake_anora.localized_text = MagicMock(side_effect=lambda key, *a, **kw: key)
_fake_anora.try_local_llm = MagicMock(return_value=None)
_fake_anora.online_quick_answer = MagicMock(return_value=None)
_fake_anora.request_with_retry = MagicMock(return_value=None)
_fake_anora.require_approval = MagicMock(return_value=True)
_fake_anora.resolve_language_name = MagicMock(return_value=None)
_fake_anora.get_language_profile = MagicMock(return_value={"display": "English"})
_fake_anora.set_speech_language = MagicMock(return_value={"display": "English"})
_fake_anora.current_response_language = MagicMock(return_value="english")
_fake_anora._active_ctx = MagicMock(return_value=MagicMock(typed_input=False))

# --- Stub domain packages so skill imports resolve -----------------------

_fake_core = types.ModuleType("anora_core")

_fake_approval = types.ModuleType("anora_core.workflow.approval")
_fake_approval.conversation_get = MagicMock(return_value=[])

_fake_memory = types.ModuleType("anora_core.memory")
_fake_memory.memory_set_many = MagicMock()

_fake_reasoning = types.ModuleType("anora_core.knowledge.reasoning")
_fake_reasoning.get_last_reasoning_trace = MagicMock(return_value=None)

_fake_profiles = types.ModuleType("languages.profiles")
_fake_profiles.SUPPORTED_SPEECH_LANGUAGES = {
    "english": {"display": "English"},
    "dutch": {"display": "Nederlands"},
    "french": {"display": "Français"},
}

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_core,
    "anora_core.workflow": types.ModuleType("anora_core.workflow"),
    "anora_core.workflow.approval": _fake_approval,
    "anora_core.memory": _fake_memory,
    "anora_core.knowledge": types.ModuleType("anora_core.knowledge"),
    "anora_core.knowledge.reasoning": _fake_reasoning,
    "languages": types.ModuleType("languages"),
    "languages.profiles": _fake_profiles,
}

_SKILL_REBINDS = {
    "skills.conversation": ["skill_history", "skill_repeat"],
    "skills.entertainment": ["skill_joke", "skill_quote", "skill_story", "skill_dice", "skill_flip"],
    "skills.info": ["skill_ask", "skill_ollama", "skill_define", "skill_explain_why"],
}

# Placeholders — conftest re-imports skill modules and binds these names.
skill_history = skill_repeat = None
skill_joke = skill_quote = skill_story = skill_dice = skill_flip = None
skill_ask = skill_ollama = skill_define = skill_explain_why = None

_speaker = MagicMock()


# =========================================================================
# conversation.py
# =========================================================================

class TestSkillHistory(unittest.TestCase):
    def test_empty_history(self):
        _fake_approval.conversation_get.return_value = []
        result = skill_history("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        # Uses localized text key for empty state
        self.assertEqual(result.message, "no_conversation_history")

    def test_with_history(self):
        _fake_approval.conversation_get.return_value = [
            {"role": "user", "text": "hello"},
            {"role": "assistant", "text": "hi there"},
        ]
        result = skill_history("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("hello", result.message)
        self.assertIn("hi there", result.message)

    def test_history_shows_turn_count(self):
        _fake_approval.conversation_get.return_value = [
            {"role": "user", "text": "hello"},
            {"role": "assistant", "text": "hi there"},
            {"role": "user", "text": "how are you"},
        ]
        result = skill_history("", _speaker)
        self.assertIn("3 of 3", result.message)

    def test_history_truncates_to_last_10(self):
        entries = [{"role": "user", "text": f"msg{i}"} for i in range(15)]
        _fake_approval.conversation_get.return_value = entries
        result = skill_history("", _speaker)
        self.assertIn("10 of 15", result.message)
        self.assertNotIn("msg0", result.message)
        self.assertIn("msg14", result.message)


class TestSkillRepeat(unittest.TestCase):
    def test_nothing_to_repeat(self):
        _fake_approval.conversation_get.return_value = []
        result = skill_repeat("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        # Uses localized text key for empty state
        self.assertEqual(result.message, "nothing_to_repeat")

    def test_repeats_last_assistant(self):
        _fake_approval.conversation_get.return_value = [
            {"role": "user", "text": "hello"},
            {"role": "assistant", "text": "I said this"},
        ]
        result = skill_repeat("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("I said this", result.message)


# =========================================================================
# entertainment.py
# =========================================================================

class TestSkillJoke(unittest.TestCase):
    def test_returns_joke(self):
        result = skill_joke("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertTrue(len(result.message) > 5)


class TestSkillQuote(unittest.TestCase):
    def test_returns_quote(self):
        result = skill_quote("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertTrue(len(result.message) > 5)


class TestSkillStory(unittest.TestCase):
    def test_returns_story(self):
        result = skill_story("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertTrue(len(result.message) > 20)


class TestSkillDice(unittest.TestCase):
    def test_default_d6(self):
        result = skill_dice("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("d6", result.message)

    def test_2d20(self):
        result = skill_dice("2d20", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("2d20", result.message)

    def test_invalid_expr(self):
        result = skill_dice("abc", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)


class TestSkillFlip(unittest.TestCase):
    def test_returns_heads_or_tails(self):
        result = skill_flip("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertTrue("Heads" in result.message or "Tails" in result.message)


# =========================================================================
# info.py
# =========================================================================

class TestSkillAsk(unittest.TestCase):
    def test_empty_question(self):
        result = skill_ask("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_no_answer_available(self):
        _fake_anora.try_local_llm.return_value = None
        _fake_anora.online_quick_answer.return_value = None
        result = skill_ask("What is Python?", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("search", result.message.lower())


class TestSkillOllama(unittest.TestCase):
    def test_status(self):
        result = skill_ollama("status", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("llama3.2:3b", result.message)

    def test_enable(self):
        result = skill_ollama("on", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_disable(self):
        result = skill_ollama("off", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)


class TestSkillDefine(unittest.TestCase):
    def test_empty_word(self):
        result = skill_define("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)

    def test_service_unavailable(self):
        _fake_anora.request_with_retry.return_value = None
        result = skill_define("hello", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)


# =========================================================================
# info.py — explain_why
# =========================================================================

class _FakeReasoningStep:
    """Minimal stand-in for ReasoningStep for tests."""
    def __init__(self, number, goal, status="completed", source="", source_urls=None, findings=""):
        self.number = number
        self.goal = goal
        self.status = status
        self.source = source
        self.source_urls = source_urls or []
        self.findings = findings


class _FakeReasoningTrace:
    """Minimal stand-in for ReasoningTrace for tests."""
    def __init__(self, query, steps=None, answer="", total_elapsed_seconds=0.0, from_cache=False):
        self.query = query
        self.steps = steps or []
        self.answer = answer
        self.total_elapsed_seconds = total_elapsed_seconds
        self.from_cache = from_cache


class TestSkillExplainWhy(unittest.TestCase):
    def setUp(self):
        _fake_reasoning.get_last_reasoning_trace.return_value = None
        _fake_approval.conversation_get.return_value = []

    def test_no_trace_no_history(self):
        result = skill_explain_why("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("don't have a previous answer", result.message)

    def test_with_reasoning_trace(self):
        trace = _FakeReasoningTrace(
            query="Compare electricity prices",
            steps=[
                _FakeReasoningStep(1, "Search prices", status="completed", source="web_search"),
                _FakeReasoningStep(2, "Synthesise", status="completed", source="llm"),
            ],
            answer="Belgium has higher prices than average.",
            total_elapsed_seconds=2.5,
        )
        _fake_reasoning.get_last_reasoning_trace.return_value = trace
        result = skill_explain_why("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)
        self.assertIn("Compare electricity prices", result.message)
        self.assertIn("Step 1", result.message)
        self.assertIn("Step 2", result.message)
        self.assertIn("web_search", result.message)
        self.assertIn("Belgium has higher prices", result.message)

    def test_trace_with_source_urls(self):
        trace = _FakeReasoningTrace(
            query="What is Python?",
            steps=[
                _FakeReasoningStep(
                    1, "Look up Python",
                    status="completed", source="web_search",
                    source_urls=["https://python.org"],
                    findings="Python is a programming language.",
                ),
            ],
            answer="Python is a programming language.",
            total_elapsed_seconds=1.0,
        )
        _fake_reasoning.get_last_reasoning_trace.return_value = trace
        result = skill_explain_why("", _speaker)
        self.assertTrue(result.ok)
        self.assertIn("python.org", result.message)
        self.assertIn("Finding:", result.message)

    def test_trace_from_cache(self):
        trace = _FakeReasoningTrace(
            query="cached query",
            steps=[],
            answer="cached answer",
            total_elapsed_seconds=0.01,
            from_cache=True,
        )
        _fake_reasoning.get_last_reasoning_trace.return_value = trace
        result = skill_explain_why("", _speaker)
        self.assertTrue(result.ok)
        self.assertIn("cached reasoning", result.message)

    def test_fallback_to_conversation_history(self):
        _fake_approval.conversation_get.return_value = [
            {"role": "user", "text": "what is 2+2?"},
            {"role": "assistant", "text": "The answer is 4."},
        ]
        result = skill_explain_why("", _speaker)
        self.assertTrue(result.ok)
        self.assertIn("The answer is 4.", result.message)

    def test_trace_takes_priority_over_history(self):
        trace = _FakeReasoningTrace(
            query="priority test",
            steps=[],
            answer="trace answer",
            total_elapsed_seconds=0.5,
        )
        _fake_reasoning.get_last_reasoning_trace.return_value = trace
        _fake_approval.conversation_get.return_value = [
            {"role": "assistant", "text": "history answer"},
        ]
        result = skill_explain_why("", _speaker)
        self.assertTrue(result.ok)
        self.assertIn("priority test", result.message)
        self.assertNotIn("history answer", result.message)


if __name__ == "__main__":
    unittest.main()
