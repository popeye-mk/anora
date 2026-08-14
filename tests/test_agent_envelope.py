"""Tests for the shared request envelope (Phase 0E.2).

Validates:
- AgentContext has request_id and timestamp fields
- AgentContext.validate() catches malformed envelopes
- build_agent_context() factory assembles from runtime objects
- Builder handles SessionMemory, UserProfile, memory search correctly
- Builder fallback behavior for missing inputs
"""

import unittest
from dataclasses import dataclass, field
from typing import List, Optional
from unittest.mock import MagicMock

from anora_core.agents import AgentContext, build_agent_context
from anora_core.agents.types import AgentTrace


# ---------------------------------------------------------------------------
# Lightweight stand-ins for runtime objects (avoid importing full domain)
# ---------------------------------------------------------------------------

@dataclass
class _FakeTurn:
    user_text: str = ""
    bot_response: str = ""


@dataclass
class _FakeSession:
    user_id: str = "test-user"
    turns: List[_FakeTurn] = field(default_factory=list)


@dataclass
class _FakeProfile:
    user_id: str = "test-user"
    preferred_language: str = "nl"
    topic_interests: List[str] = field(default_factory=list)
    region: Optional[str] = "flanders"


# ---------------------------------------------------------------------------
# AgentContext envelope fields
# ---------------------------------------------------------------------------

class TestAgentContextEnvelope(unittest.TestCase):
    """New envelope fields added in 0E.2."""

    def test_request_id_auto_generated(self):
        ctx = AgentContext(user_text="hello")
        self.assertTrue(ctx.request_id)
        self.assertEqual(len(ctx.request_id), 12)

    def test_request_id_unique(self):
        ctx1 = AgentContext(user_text="a")
        ctx2 = AgentContext(user_text="b")
        self.assertNotEqual(ctx1.request_id, ctx2.request_id)

    def test_timestamp_auto_generated(self):
        ctx = AgentContext(user_text="hello")
        self.assertTrue(ctx.timestamp)
        # ISO format contains "T" separator
        self.assertIn("T", ctx.timestamp)

    def test_explicit_request_id_preserved(self):
        ctx = AgentContext(user_text="x", request_id="custom-id")
        self.assertEqual(ctx.request_id, "custom-id")


# ---------------------------------------------------------------------------
# AgentContext.validate()
# ---------------------------------------------------------------------------

class TestAgentContextValidation(unittest.TestCase):
    """Envelope validation checks."""

    def test_valid_context_no_errors(self):
        ctx = AgentContext(user_text="tell me about taxes")
        self.assertEqual(ctx.validate(), [])

    def test_empty_user_text_flagged(self):
        ctx = AgentContext(user_text="")
        errors = ctx.validate()
        self.assertTrue(any("user_text" in e for e in errors))

    def test_whitespace_only_user_text_flagged(self):
        ctx = AgentContext(user_text="   ")
        errors = ctx.validate()
        self.assertTrue(any("user_text" in e for e in errors))

    def test_missing_request_id_flagged(self):
        ctx = AgentContext(user_text="hello", request_id="")
        errors = ctx.validate()
        self.assertTrue(any("request_id" in e for e in errors))

    def test_missing_language_flagged(self):
        ctx = AgentContext(user_text="hello", language="")
        errors = ctx.validate()
        self.assertTrue(any("language" in e for e in errors))


# ---------------------------------------------------------------------------
# build_agent_context() factory
# ---------------------------------------------------------------------------

class TestBuildAgentContext(unittest.TestCase):
    """Factory function that bridges runtime objects to AgentContext."""

    def test_minimal_build(self):
        ctx = build_agent_context("hello world")
        self.assertEqual(ctx.user_text, "hello world")
        self.assertEqual(ctx.normalized_query, "hello world")
        self.assertEqual(ctx.language, "english")
        self.assertIsInstance(ctx.trace, AgentTrace)
        self.assertTrue(ctx.request_id)
        self.assertTrue(ctx.timestamp)

    def test_normalized_query_fallback(self):
        ctx = build_agent_context("  HELLO World  ")
        self.assertEqual(ctx.normalized_query, "hello world")

    def test_explicit_normalized_query(self):
        ctx = build_agent_context("Hello", normalized_query="greeting")
        self.assertEqual(ctx.normalized_query, "greeting")

    def test_session_memory_extracts_turns(self):
        session = _FakeSession(
            user_id="u1",
            turns=[
                _FakeTurn("hi", "hello!"),
                _FakeTurn("weather?", "sunny"),
            ],
        )
        ctx = build_agent_context("next?", session_memory=session)
        # 2 turns × 2 entries (user + assistant) = 4
        self.assertEqual(len(ctx.session_turns), 4)
        self.assertEqual(ctx.session_turns[0]["role"], "user")
        self.assertEqual(ctx.session_turns[0]["text"], "hi")
        self.assertEqual(ctx.session_turns[1]["role"], "assistant")
        self.assertEqual(ctx.session_turns[1]["text"], "hello!")

    def test_session_memory_populates_session_id(self):
        session = _FakeSession(user_id="u42")
        ctx = build_agent_context("x", session_memory=session)
        self.assertEqual(ctx.session_id, "u42")

    def test_explicit_session_id_takes_precedence(self):
        session = _FakeSession(user_id="u42")
        ctx = build_agent_context("x", session_id="override", session_memory=session)
        self.assertEqual(ctx.session_id, "override")

    def test_session_turns_limited_by_max_turns(self):
        session = _FakeSession(
            turns=[_FakeTurn(f"q{i}", f"a{i}") for i in range(20)],
        )
        ctx = build_agent_context("x", session_memory=session, max_turns=3)
        # 3 turns × 2 entries = 6
        self.assertEqual(len(ctx.session_turns), 6)
        # should be the last 3 turns
        self.assertEqual(ctx.session_turns[0]["text"], "q17")

    def test_user_profile_snapshotted(self):
        profile = _FakeProfile(
            user_id="u1",
            preferred_language="nl",
            region="flanders",
        )
        ctx = build_agent_context("x", user_profile=profile)
        self.assertEqual(ctx.profile_snapshot["preferred_language"], "nl")
        self.assertEqual(ctx.profile_snapshot["region"], "flanders")

    def test_explicit_memory_snippets(self):
        ctx = build_agent_context("x", memory_snippets=["fact1", "fact2"])
        self.assertEqual(ctx.memory_snippets, ["fact1", "fact2"])

    def test_memory_snippets_limited(self):
        snippets = [f"fact{i}" for i in range(20)]
        ctx = build_agent_context("x", memory_snippets=snippets, max_snippets=3)
        self.assertEqual(len(ctx.memory_snippets), 3)

    def test_memory_search_fn_called_when_no_snippets(self):
        search_fn = MagicMock(return_value=["found1", "found2"])
        ctx = build_agent_context("query", memory_search_fn=search_fn)
        search_fn.assert_called_once_with("query")
        self.assertEqual(ctx.memory_snippets, ["found1", "found2"])

    def test_memory_search_fn_skipped_when_snippets_provided(self):
        search_fn = MagicMock(return_value=["should not appear"])
        ctx = build_agent_context(
            "q", memory_snippets=["pre"], memory_search_fn=search_fn,
        )
        search_fn.assert_not_called()
        self.assertEqual(ctx.memory_snippets, ["pre"])

    def test_memory_search_fn_failure_returns_empty(self):
        def broken_search(q):
            raise RuntimeError("db down")

        ctx = build_agent_context("q", memory_search_fn=broken_search)
        self.assertEqual(ctx.memory_snippets, [])

    def test_tool_permissions_passed_through(self):
        perms = {"web_search": True, "write_memory": False}
        ctx = build_agent_context("x", tool_permissions=perms)
        self.assertEqual(ctx.tool_permissions, perms)

    def test_extra_passed_through(self):
        ctx = build_agent_context("x", extra={"debug": True})
        self.assertEqual(ctx.extra, {"debug": True})

    def test_none_session_and_profile_ok(self):
        ctx = build_agent_context("hello")
        self.assertEqual(ctx.session_turns, [])
        self.assertEqual(ctx.profile_snapshot, {})

    def test_built_context_validates(self):
        ctx = build_agent_context("valid input")
        self.assertEqual(ctx.validate(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
