"""Tests for session summary generation (Milestone A4).

Tests cover:
- Conversation block formatting
- Fallback (non-LLM) summary from detected topics
- Threshold gating (no summary before N turns)
- Force-summarize on session end
- Duplicate-summary prevention
- LLM call wiring (mocked)
- Episodic memory storage (mocked)
"""

import importlib
import sys
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Guard against test pollution: ensure the real anora_core.memory is loaded
# so that @patch("anora_core.memory.episodic_add") can find the attribute.
import anora_core.memory as _mem_mod
if not hasattr(_mem_mod, "episodic_add"):
    importlib.reload(_mem_mod)

from anora_core.conversation.session_store import SessionMemory
from anora_core.conversation.summaries import (
    SUMMARY_TURN_THRESHOLD,
    _build_conversation_block,
    _fallback_summary,
    generate_session_summary,
    maybe_summarize_session,
)


def _make_session(turns):
    """Helper: build a SessionMemory with pre-filled turns."""
    session = SessionMemory("test-user")
    for user_text, bot_response in turns:
        session.add_turn(user_text, bot_response, intent="general", language="en")
    return session


class TestBuildConversationBlock(unittest.TestCase):
    """Test conversation block formatting for LLM input."""

    def test_empty_session(self):
        session = SessionMemory("u1")
        self.assertEqual(_build_conversation_block(session), "")

    def test_formats_turns(self):
        session = _make_session([
            ("hello", "Hi there!"),
            ("how are you?", "I'm fine."),
        ])
        block = _build_conversation_block(session)
        self.assertIn("User: hello", block)
        self.assertIn("Assistant: Hi there!", block)
        self.assertIn("User: how are you?", block)
        self.assertIn("Assistant: I'm fine.", block)


class TestFallbackSummary(unittest.TestCase):
    """Test the non-LLM fallback summary."""

    def test_no_topics(self):
        session = _make_session([("hello", "Hi!"), ("ok", "Alright.")])
        self.assertEqual(_fallback_summary(session), "General conversation.")

    def test_single_topic(self):
        session = _make_session([("Belgian taxes", "Info..."), ("deadline?", "June.")])
        summary = _fallback_summary(session)
        self.assertIn("taxes", summary)

    def test_multiple_topics(self):
        session = _make_session([
            ("weather today", "Sunny."),
            ("train to Ghent", "NMBS."),
        ])
        summary = _fallback_summary(session)
        self.assertIn("transport", summary)
        self.assertIn("weather", summary)


class TestThresholdGating(unittest.TestCase):
    """Test that summaries are only produced when threshold conditions are met."""

    def test_below_threshold_returns_none(self):
        session = _make_session([("q", "a")] * (SUMMARY_TURN_THRESHOLD - 1))
        cfg = {"local_llm_enabled": False}
        result = maybe_summarize_session(session, cfg)
        self.assertIsNone(result)

    def test_at_threshold_produces_summary(self):
        session = _make_session([("Belgian taxes", "info")] * SUMMARY_TURN_THRESHOLD)
        cfg = {"local_llm_enabled": False}  # LLM off → falls back to keyword summary
        result = maybe_summarize_session(session, cfg)
        self.assertIsNotNone(result)
        self.assertIn("taxes", result)

    def test_force_ignores_threshold(self):
        session = _make_session([("weather today", "Sunny.")])
        cfg = {"local_llm_enabled": False}
        result = maybe_summarize_session(session, cfg, force=True)
        self.assertIsNotNone(result)
        self.assertIn("weather", result)


class TestDuplicatePrevention(unittest.TestCase):
    """Test that the same turn count doesn't produce duplicate summaries."""

    def test_no_duplicate_summary(self):
        session = _make_session([("taxes", "info")] * SUMMARY_TURN_THRESHOLD)
        cfg = {"local_llm_enabled": False}
        first = maybe_summarize_session(session, cfg)
        self.assertIsNotNone(first)
        second = maybe_summarize_session(session, cfg)
        self.assertIsNone(second)

    def test_new_turns_allow_new_summary(self):
        # Use max_turns > SUMMARY_TURN_THRESHOLD so adding a turn doesn't pop the first
        session = SessionMemory("test-user", max_turns=20)
        for _ in range(SUMMARY_TURN_THRESHOLD):
            session.add_turn("taxes", "info", intent="tax", language="en")
        cfg = {"local_llm_enabled": False}
        first = maybe_summarize_session(session, cfg)
        self.assertIsNotNone(first)

        session.add_turn("more about taxes", "more info", intent="tax", language="en")
        # Turn count changed (10 → 11) — should produce a new summary
        second = maybe_summarize_session(session, cfg)
        self.assertIsNotNone(second)

        # Same turn count again → duplicate prevention kicks in
        third = maybe_summarize_session(session, cfg)
        self.assertIsNone(third)


class TestGenerateSessionSummaryLLM(unittest.TestCase):
    """Test LLM-based summary generation (mocked HTTP)."""

    def test_llm_disabled_returns_none(self):
        session = _make_session([("hello", "Hi!")])
        result = generate_session_summary(session, {"local_llm_enabled": False})
        self.assertIsNone(result)

    def test_empty_session_returns_none(self):
        session = SessionMemory("u1")
        result = generate_session_summary(session, {"local_llm_enabled": True})
        self.assertIsNone(result)

    @patch("anora_core.conversation.summaries.requests.post")
    @patch("anora_core.conversation.summaries.ollama_breaker")
    def test_successful_llm_call(self, mock_breaker, mock_post):
        mock_breaker.allow_request.return_value = True
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = {
            "message": {"content": "Discussed Belgian tax deadlines and weather in Brussels."}
        }
        mock_post.return_value = mock_resp

        session = _make_session([("Belgian taxes", "Tax info"), ("weather", "Sunny")])
        result = generate_session_summary(session, {"local_llm_enabled": True})
        self.assertEqual(result, "Discussed Belgian tax deadlines and weather in Brussels.")
        mock_breaker.record_success.assert_called_once()

    @patch("anora_core.conversation.summaries.requests.post")
    @patch("anora_core.conversation.summaries.ollama_breaker")
    def test_llm_error_returns_none(self, mock_breaker, mock_post):
        mock_breaker.allow_request.return_value = True
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_post.return_value = mock_resp

        session = _make_session([("hello", "Hi!")])
        result = generate_session_summary(session, {"local_llm_enabled": True})
        self.assertIsNone(result)

    @patch("anora_core.conversation.summaries.ollama_breaker")
    def test_circuit_open_returns_none(self, mock_breaker):
        mock_breaker.allow_request.return_value = False
        session = _make_session([("hello", "Hi!")])
        result = generate_session_summary(session, {"local_llm_enabled": True})
        self.assertIsNone(result)


class TestMaybeSummarizeEpisodicStorage(unittest.TestCase):
    """Test that episodic_add is called when a summary is produced."""

    @patch("anora_core.memory.episodic_add")
    def test_episodic_add_called(self, mock_episodic_add):
        session = _make_session([("Belgian taxes", "info")] * SUMMARY_TURN_THRESHOLD)
        cfg = {"local_llm_enabled": False}
        result = maybe_summarize_session(session, cfg)
        self.assertIsNotNone(result)

        mock_episodic_add.assert_called_once()
        call_args = mock_episodic_add.call_args
        self.assertEqual(call_args[0][0], "session")  # event_type
        self.assertIn("taxes", call_args[0][1])  # summary text
        self.assertIn("session_summary", call_args[1]["tags"])

    def test_audit_callback_called(self):
        session = _make_session([("taxes", "info")] * SUMMARY_TURN_THRESHOLD)
        cfg = {"local_llm_enabled": False}
        audit_log = []
        maybe_summarize_session(session, cfg, audit_cb=lambda e: audit_log.append(e))
        self.assertEqual(len(audit_log), 1)
        self.assertEqual(audit_log[0]["type"], "session_summary")
        self.assertEqual(audit_log[0]["turn_count"], SUMMARY_TURN_THRESHOLD)


class TestSessionModule(unittest.TestCase):
    """Test runtime session module wiring."""

    def test_end_session_summary_no_store(self):
        """end_session_summary returns None when no store is initialised."""
        from anora_core.runtime.session import end_session_summary
        result = end_session_summary()
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
