"""Tests for MemoryAgent — the memory domain agent wrapper."""

import unittest
from unittest.mock import MagicMock

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.memory_agent import MemoryAgent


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


def _make_agent(**overrides) -> MemoryAgent:
    """Create a MemoryAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"semantic_memory_enabled": True, "semantic_memory_top_k": 3},
        audit_fn=lambda *a, **kw: None,
        memory_semantic_search_fn=lambda q, k: [],
        episodic_search_fn=lambda q, l: [],
        procedural_search_fn=lambda q, l: [],
        list_pending_fn=lambda: [],
    )
    defaults.update(overrides)
    return MemoryAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestMemoryAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "memory")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("memory", cap.domains)
        self.assertIn("learning", cap.domains)

    def test_capability_priority_is_low_number(self):
        agent = _make_agent()
        self.assertLessEqual(agent.capability.priority, 50)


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

    def test_recall_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("recall my name")))

    def test_remember_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("remember my email is foo@bar.com")))

    def test_what_do_you_know_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what do you know about me?")))

    def test_history_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what happened last time?")))

    def test_how_to_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("how do I restart the server?")))

    def test_pending_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("show pending facts")))

    def test_my_name_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what is my name?")))

    def test_command_prefix_declined(self):
        agent = _make_agent()
        for cmd in ["play music", "open chrome", "set timer 5 min",
                     "remind me at noon", "launch calculator"]:
            self.assertFalse(agent.can_handle(_make_ctx(cmd)),
                             f"Should decline: {cmd}")

    def test_unrelated_query_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is 2+2?")))

    def test_require_memory_extra_flag(self):
        agent = _make_agent()
        ctx = _make_ctx("random text", extra={"require_memory": True})
        self.assertTrue(agent.can_handle(ctx))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning phase — store selection."""

    def test_plan_always_includes_semantic(self):
        agent = _make_agent()
        ctx = _make_ctx("recall my city")
        plan = agent.plan(ctx)
        self.assertIn("semantic", plan)
        self.assertTrue(plan["semantic"])

    def test_plan_episodic_on_history_query(self):
        agent = _make_agent()
        ctx = _make_ctx("what happened last time?")
        plan = agent.plan(ctx)
        self.assertIn("episodic", plan)

    def test_plan_procedural_on_howto_query(self):
        agent = _make_agent()
        ctx = _make_ctx("how do I deploy the app?")
        plan = agent.plan(ctx)
        self.assertIn("procedural", plan)

    def test_plan_pending_on_approval_query(self):
        agent = _make_agent()
        ctx = _make_ctx("show pending facts")
        plan = agent.plan(ctx)
        self.assertIn("pending", plan)

    def test_plan_only_semantic_for_simple_recall(self):
        agent = _make_agent()
        ctx = _make_ctx("recall my email")
        plan = agent.plan(ctx)
        self.assertIn("semantic", plan)
        self.assertNotIn("episodic", plan)
        self.assertNotIn("procedural", plan)
        self.assertNotIn("pending", plan)


# ---------------------------------------------------------------------------
# execute — semantic recall
# ---------------------------------------------------------------------------

class TestExecuteSemantic(unittest.TestCase):
    """Semantic search path."""

    def test_semantic_results_returned(self):
        hits = [{"key": "name", "value": "Alice", "score": 0.95}]
        agent = _make_agent(memory_semantic_search_fn=lambda q, k: hits)
        ctx = _make_ctx("what is my name?")
        result = agent.execute(ctx, {"semantic": True})

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("semantic-memory", result.sources)
        self.assertIn("Alice", result.body)
        self.assertEqual(result.data["semantic"], hits)

    def test_no_results_returns_partial(self):
        agent = _make_agent()
        ctx = _make_ctx("recall something unknown")
        result = agent.execute(ctx, {"semantic": True})

        self.assertEqual(result.status, AgentStatus.PARTIAL)
        self.assertEqual(result.confidence, 0.0)


# ---------------------------------------------------------------------------
# execute — episodic recall
# ---------------------------------------------------------------------------

class TestExecuteEpisodic(unittest.TestCase):

    def test_episodic_results_returned(self):
        episodes = [{"timestamp": "2026-04-01T12:00:00Z",
                      "summary": "User asked about weather"}]
        agent = _make_agent(episodic_search_fn=lambda q, l: episodes)
        ctx = _make_ctx("what happened last time?")
        result = agent.execute(ctx, {"semantic": True, "episodic": True})

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("episodic-memory", result.sources)
        self.assertIn("weather", result.body)

    def test_empty_episodic_omitted_from_sources(self):
        agent = _make_agent()
        ctx = _make_ctx("what happened?")
        result = agent.execute(ctx, {"semantic": True, "episodic": True})
        self.assertNotIn("episodic-memory", result.sources)


# ---------------------------------------------------------------------------
# execute — procedural recall
# ---------------------------------------------------------------------------

class TestExecuteProcedural(unittest.TestCase):

    def test_procedural_results_returned(self):
        procs = [{"name": "deploy", "description": "Deploy app",
                   "steps": ["build", "push", "restart"]}]
        agent = _make_agent(procedural_search_fn=lambda q, l: procs)
        ctx = _make_ctx("how do I deploy?")
        result = agent.execute(ctx, {"semantic": True, "procedural": True})

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("procedural-memory", result.sources)
        self.assertIn("deploy", result.body)

    def test_procedural_step_count(self):
        procs = [{"name": "test", "description": "Run tests",
                   "steps": ["lint", "unit", "integration"]}]
        agent = _make_agent(procedural_search_fn=lambda q, l: procs)
        ctx = _make_ctx("how do I run tests?")
        result = agent.execute(ctx, {"procedural": True})
        self.assertIn("3 steps", result.body)


# ---------------------------------------------------------------------------
# execute — pending facts
# ---------------------------------------------------------------------------

class TestExecutePending(unittest.TestCase):

    def test_pending_facts_surfaced(self):
        pending = [{"id": 1, "key": "city", "value": "Brussels"}]
        agent = _make_agent(list_pending_fn=lambda: pending)
        ctx = _make_ctx("show pending")
        result = agent.execute(ctx, {"pending": True})

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("pending-facts", result.sources)
        self.assertIn("1 pending", result.body)

    def test_no_pending_omitted(self):
        agent = _make_agent()
        ctx = _make_ctx("show pending")
        result = agent.execute(ctx, {"pending": True})
        self.assertNotIn("pending-facts", result.sources)


# ---------------------------------------------------------------------------
# execute — multi-store
# ---------------------------------------------------------------------------

class TestExecuteMultiStore(unittest.TestCase):

    def test_multi_store_merges_sources(self):
        semantic = [{"key": "name", "value": "Alice", "score": 0.9}]
        episodes = [{"timestamp": "2026-01-01", "summary": "Session start"}]
        agent = _make_agent(
            memory_semantic_search_fn=lambda q, k: semantic,
            episodic_search_fn=lambda q, l: episodes,
        )
        ctx = _make_ctx("what do you remember?")
        result = agent.execute(ctx, {"semantic": True, "episodic": True})

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("semantic-memory", result.sources)
        self.assertIn("episodic-memory", result.sources)
        self.assertGreater(result.confidence, 0.3)


# ---------------------------------------------------------------------------
# execute — full lifecycle via run()
# ---------------------------------------------------------------------------

class TestRunLifecycle(unittest.TestCase):
    """End-to-end via the inherited run() orchestrator."""

    def test_run_success(self):
        hits = [{"key": "email", "value": "a@b.com", "score": 0.88}]
        agent = _make_agent(memory_semantic_search_fn=lambda q, k: hits)
        ctx = _make_ctx("recall my email")
        result = agent.run(ctx)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.agent_name, "memory")

    def test_run_declined_for_unrelated(self):
        agent = _make_agent()
        ctx = _make_ctx("play some jazz")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_records_trace(self):
        hits = [{"key": "k", "value": "v", "score": 0.5}]
        agent = _make_agent(memory_semantic_search_fn=lambda q, k: hits)
        ctx = _make_ctx("what is my name?")
        agent.run(ctx)

        summary = ctx.trace.summary()
        agents_invoked = {e["agent"] for e in summary}
        self.assertIn("memory", agents_invoked)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain(unittest.TestCase):

    def test_explain_success(self):
        agent = _make_agent()
        result = AgentResult.success("answer", sources=["semantic-memory"])
        explanation = agent.explain(result)
        self.assertIn("semantic-memory", explanation)

    def test_explain_declined(self):
        agent = _make_agent()
        result = AgentResult.declined("not relevant")
        self.assertIn("declined", agent.explain(result))

    def test_explain_error(self):
        agent = _make_agent()
        result = AgentResult.error("something broke")
        self.assertIn("error", agent.explain(result))
        self.assertIn("something broke", agent.explain(result))


if __name__ == "__main__":
    unittest.main()
