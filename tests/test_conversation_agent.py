"""Tests for ConversationAgent — the conversation domain agent wrapper."""

import unittest
from unittest.mock import MagicMock, patch

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.conversation_agent import ConversationAgent


def _make_ctx(text: str, **overrides) -> AgentContext:
    """Build a minimal AgentContext for testing."""
    defaults = dict(
        user_text=text,
        normalized_query=text.lower(),
        language="english",
        session_turns=[],
        profile_snapshot={},
        memory_snippets=[],
        tool_permissions={},
        trace=AgentTrace(),
    )
    defaults.update(overrides)
    return AgentContext(**defaults)


def _make_agent(**overrides) -> ConversationAgent:
    """Create a ConversationAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"local_llm_enabled": False},
        audit_fn=lambda *a, **kw: None,
    )
    defaults.update(overrides)
    return ConversationAgent(**defaults)


class _FakeSessionMemory:
    """Minimal mock of SessionMemory for testing."""

    def __init__(self, turns=None, current_topic=None, user_id="test"):
        self.turns = turns or []
        self.current_topic = current_topic
        self.user_id = user_id


class _FakeTurn:
    """Minimal mock of ConversationTurn."""

    def __init__(self, user_text="", bot_response="", intent="", language="english"):
        self.user_text = user_text
        self.bot_response = bot_response
        self.intent = intent
        self.language = language


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestConversationAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "conversation")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("conversation", cap.domains)

    def test_capability_priority_is_low_number(self):
        agent = _make_agent()
        self.assertLessEqual(agent.capability.priority, 10)


# ---------------------------------------------------------------------------
# can_handle
# ---------------------------------------------------------------------------

class TestCanHandle(unittest.TestCase):
    """Gating logic — what the agent accepts or declines."""

    def test_empty_input_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("")))

    def test_whitespace_only_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("   ")))

    def test_normal_query_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what is the weather today?")))

    def test_followup_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("and tomorrow?")))

    def test_pronoun_reference_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("tell me more about it")))

    def test_play_command_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("play some music")))

    def test_open_command_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("open calculator")))

    def test_set_timer_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("set timer for 5 minutes")))

    def test_navigate_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("navigate to settings")))

    def test_search_web_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("search the web for cats")))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning — what conversation processing steps are identified."""

    def test_plan_no_context_returns_minimal(self):
        agent = _make_agent()
        ctx = _make_ctx("hello there")
        plan = agent.plan(ctx)
        self.assertIsInstance(plan, dict)
        # No followup, no topic for "hello there"
        self.assertNotIn("followup", plan)

    def test_plan_detects_topic(self):
        agent = _make_agent()
        ctx = _make_ctx("what are the Belgian tax rates?")
        plan = agent.plan(ctx)
        self.assertEqual(plan.get("topic"), "taxes")

    def test_plan_detects_weather_topic(self):
        agent = _make_agent()
        ctx = _make_ctx("what's the weather forecast?")
        plan = agent.plan(ctx)
        self.assertEqual(plan.get("topic"), "weather")

    def test_plan_inherits_topic_from_session(self):
        session = _FakeSessionMemory(current_topic="taxes")
        agent = _make_agent(session_memory=session)
        ctx = _make_ctx("what about the deadline?")
        plan = agent.plan(ctx)
        self.assertEqual(plan.get("topic"), "taxes")

    def test_plan_detects_followup(self):
        conversation = [
            {"role": "user", "text": "weather in Brussels"},
            {"role": "assistant", "text": "It will be sunny."},
        ]
        agent = _make_agent(
            conversation_get_fn=lambda: conversation,
        )
        ctx = _make_ctx("and tomorrow?")
        plan = agent.plan(ctx)
        self.assertIn("followup", plan)
        self.assertIn("Brussels", plan["followup"])

    def test_plan_detects_pronoun_followup(self):
        conversation = [
            {"role": "user", "text": "what is Active Directory?"},
            {"role": "assistant", "text": "Active Directory is a directory service."},
        ]
        agent = _make_agent(
            conversation_get_fn=lambda: conversation,
        )
        ctx = _make_ctx("how does it work?")
        plan = agent.plan(ctx)
        self.assertIn("followup", plan)

    def test_plan_detects_multi_action(self):
        agent = _make_agent()
        ctx = _make_ctx("search Belgian tax rates and then save a note about it")
        plan = agent.plan(ctx)
        self.assertIn("multi_action", plan)
        self.assertEqual(len(plan["multi_action"]), 2)

    def test_plan_no_multi_action_for_single_query(self):
        agent = _make_agent()
        ctx = _make_ctx("what is the weather?")
        plan = agent.plan(ctx)
        self.assertNotIn("multi_action", plan)

    def test_plan_summary_threshold(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(12)]
        session = _FakeSessionMemory(turns=turns)
        agent = _make_agent(session_memory=session)
        ctx = _make_ctx("next question")
        plan = agent.plan(ctx)
        self.assertTrue(plan.get("summary"))

    def test_plan_no_summary_below_threshold(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(3)]
        session = _FakeSessionMemory(turns=turns)
        agent = _make_agent(session_memory=session)
        ctx = _make_ctx("next question")
        plan = agent.plan(ctx)
        self.assertNotIn("summary", plan)

    def test_plan_no_summary_when_already_summarized(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(12)]
        session = _FakeSessionMemory(turns=turns)
        session._last_summarized_turn_count = 12
        agent = _make_agent(session_memory=session)
        ctx = _make_ctx("next question")
        plan = agent.plan(ctx)
        self.assertNotIn("summary", plan)


# ---------------------------------------------------------------------------
# execute
# ---------------------------------------------------------------------------

class TestExecute(unittest.TestCase):
    """Execution — conversation processing results."""

    def test_execute_no_plan_returns_success(self):
        agent = _make_agent()
        ctx = _make_ctx("hello")
        result = agent.execute(ctx, plan={})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("resolved_query", result.data)
        self.assertEqual(result.data["resolved_query"], "hello")

    def test_execute_followup_resolution(self):
        agent = _make_agent()
        ctx = _make_ctx("and tomorrow?")
        plan = {"followup": "weather in Brussels tomorrow"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data["resolved_query"], "weather in Brussels tomorrow")
        self.assertIn("followup-resolution", result.sources)

    def test_execute_topic_tracking(self):
        agent = _make_agent()
        ctx = _make_ctx("what are the tax rates?")
        plan = {"topic": "taxes"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.data["topic"], "taxes")
        self.assertIn("topic-tracking", result.sources)

    def test_execute_multi_action(self):
        agent = _make_agent()
        ctx = _make_ctx("do X and then do Y")
        plan = {"multi_action": ["do X", "do Y"]}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.data["actions"], ["do X", "do Y"])
        self.assertIn("multi-action", result.sources)

    def test_execute_summary_triggered(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(12)]
        session = _FakeSessionMemory(turns=turns)
        summarize_called = []
        agent = _make_agent(
            session_memory=session,
            summarize_fn=lambda s, c: summarize_called.append(1) or "Summary text",
        )
        ctx = _make_ctx("next question")
        plan = {"summary": True}
        result = agent.execute(ctx, plan)
        self.assertTrue(result.data.get("summary_triggered"))
        self.assertIn("session-summary", result.sources)
        self.assertEqual(len(summarize_called), 1)

    def test_execute_summary_not_triggered_when_summarize_returns_none(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(12)]
        session = _FakeSessionMemory(turns=turns)
        agent = _make_agent(
            session_memory=session,
            summarize_fn=lambda s, c: None,
        )
        ctx = _make_ctx("next question")
        plan = {"summary": True}
        result = agent.execute(ctx, plan)
        self.assertFalse(result.data.get("summary_triggered", False))

    def test_execute_summary_handles_exception(self):
        turns = [_FakeTurn(f"q{i}", f"a{i}") for i in range(12)]
        session = _FakeSessionMemory(turns=turns)
        agent = _make_agent(
            session_memory=session,
            summarize_fn=lambda s, c: (_ for _ in ()).throw(RuntimeError("boom")),
        )
        ctx = _make_ctx("next question")
        plan = {"summary": True}
        result = agent.execute(ctx, plan)
        # Should not crash — returns False for summary_triggered
        self.assertFalse(result.data.get("summary_triggered", False))

    def test_execute_confidence_scales_with_sources(self):
        agent = _make_agent()
        ctx = _make_ctx("and tomorrow?")
        # One source only
        result_one = agent.execute(ctx, {"followup": "weather tomorrow"})
        # Two sources
        result_two = agent.execute(ctx, {
            "followup": "weather tomorrow",
            "topic": "weather",
        })
        self.assertGreater(result_two.confidence, result_one.confidence)

    def test_execute_with_none_plan(self):
        agent = _make_agent()
        ctx = _make_ctx("hello")
        result = agent.execute(ctx, None)
        self.assertEqual(result.status, AgentStatus.SUCCESS)


# ---------------------------------------------------------------------------
# run (full lifecycle)
# ---------------------------------------------------------------------------

class TestRun(unittest.TestCase):
    """Full lifecycle run — can_handle → plan → execute."""

    def test_run_with_followup(self):
        conversation = [
            {"role": "user", "text": "weather in Brussels"},
            {"role": "assistant", "text": "It will be sunny with 18°C."},
        ]
        agent = _make_agent(
            conversation_get_fn=lambda: conversation,
        )
        ctx = _make_ctx("and tomorrow?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("followup-resolution", result.sources)
        self.assertIn("Brussels", result.data["resolved_query"])

    def test_run_declined_for_rejected_prefix(self):
        agent = _make_agent()
        ctx = _make_ctx("play some jazz")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_declined_for_empty(self):
        agent = _make_agent()
        ctx = _make_ctx("")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_with_topic_detection(self):
        agent = _make_agent()
        ctx = _make_ctx("how do Belgian taxes work?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.data.get("topic"), "taxes")

    def test_run_records_trace(self):
        agent = _make_agent()
        ctx = _make_ctx("what is the tax rate?")
        agent.run(ctx)
        # Trace should have entries for can_handle, plan, execute
        phases = [e.phase for e in ctx.trace.entries]
        self.assertIn("can_handle", phases)
        self.assertIn("plan", phases)
        self.assertIn("execute", phases)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain(unittest.TestCase):
    """Explanation output."""

    def test_explain_declined(self):
        agent = _make_agent()
        result = AgentResult.declined("not for me")
        explanation = agent.explain(result)
        self.assertIn("declined", explanation)

    def test_explain_error(self):
        agent = _make_agent()
        result = AgentResult.error("something broke")
        explanation = agent.explain(result)
        self.assertIn("error", explanation)
        self.assertIn("something broke", explanation)

    def test_explain_success_with_topic(self):
        agent = _make_agent()
        result = AgentResult.success("ok", data={"topic": "taxes"})
        explanation = agent.explain(result)
        self.assertIn("topic=taxes", explanation)

    def test_explain_success_with_summary(self):
        agent = _make_agent()
        result = AgentResult.success("ok", data={"summary_triggered": True})
        explanation = agent.explain(result)
        self.assertIn("summary triggered", explanation)

    def test_explain_success_with_actions(self):
        agent = _make_agent()
        result = AgentResult.success("ok", data={"actions": ["a", "b"]})
        explanation = agent.explain(result)
        self.assertIn("2 actions", explanation)


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

class TestHelpers(unittest.TestCase):
    """Internal helper methods."""

    def test_get_conversation_from_callback(self):
        expected = [{"role": "user", "text": "hi"}]
        agent = _make_agent(conversation_get_fn=lambda: expected)
        ctx = _make_ctx("test")
        result = agent._get_conversation(ctx)
        self.assertEqual(result, expected)

    def test_get_conversation_from_session_turns(self):
        agent = _make_agent()
        ctx = _make_ctx("test", session_turns=[
            {"role": "user", "text": "hello"},
            {"role": "assistant", "text": "hi there"},
        ])
        result = agent._get_conversation(ctx)
        self.assertEqual(len(result), 2)

    def test_get_conversation_from_session_memory(self):
        turns = [_FakeTurn("hello", "hi there")]
        session = _FakeSessionMemory(turns=turns)
        agent = _make_agent(session_memory=session)
        ctx = _make_ctx("test")
        result = agent._get_conversation(ctx)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["role"], "user")
        self.assertEqual(result[0]["text"], "hello")
        self.assertEqual(result[1]["role"], "assistant")
        self.assertEqual(result[1]["text"], "hi there")

    def test_get_conversation_empty_fallback(self):
        agent = _make_agent()
        ctx = _make_ctx("test")
        result = agent._get_conversation(ctx)
        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
