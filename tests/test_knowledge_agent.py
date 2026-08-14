"""Tests for KnowledgeAgent — the knowledge domain agent wrapper."""

import unittest
from unittest.mock import MagicMock, patch

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.knowledge_agent import KnowledgeAgent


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


def _make_agent(**overrides) -> KnowledgeAgent:
    """Create a KnowledgeAgent with safe defaults."""
    defaults = dict(
        cfg={"web_search_enabled": True, "answer_confidence_scoring_enabled": False},
        resolve_language_name_fn=lambda l: l or "english",
        current_response_language_fn=lambda: "english",
        audit_fn=lambda *a, **kw: None,
        load_json_fn=lambda p, d=None: d,
        conversation_get_fn=lambda: [],
        conversation_summary_get_fn=lambda: "",
    )
    defaults.update(overrides)
    return KnowledgeAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestKnowledgeAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "knowledge")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("knowledge", cap.domains)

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
        ctx = _make_ctx("")
        self.assertFalse(agent.can_handle(ctx))

    def test_whitespace_only_declined(self):
        agent = _make_agent()
        ctx = _make_ctx("   ")
        self.assertFalse(agent.can_handle(ctx))

    def test_question_accepted(self):
        agent = _make_agent()
        ctx = _make_ctx("What is the capital of Belgium?")
        self.assertTrue(agent.can_handle(ctx))

    def test_command_prefix_declined(self):
        """Commands like 'open chrome' belong to other agents."""
        agent = _make_agent()
        for cmd in ["open chrome", "remind me at 5pm", "delete task 3"]:
            ctx = _make_ctx(cmd)
            self.assertFalse(agent.can_handle(ctx), f"Should decline: {cmd}")

    def test_general_text_accepted(self):
        """Non-command, non-question text is accepted (agent will try)."""
        agent = _make_agent()
        ctx = _make_ctx("Belgian tax rates for 2026")
        self.assertTrue(agent.can_handle(ctx))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning phase — source selection."""

    @patch("anora_core.knowledge.reasoning.needs_multistep", return_value=False)
    @patch("anora_core.knowledge.belgium_scoring.best_belgium_topic_match",
           return_value=(None, 0))
    def test_plan_no_sources(self, _mock_match, _mock_ms):
        """No KB match, no multistep → plan has only web_allowed flag."""
        agent = _make_agent()
        ctx = _make_ctx("How does photosynthesis work?")
        plan = agent.plan(ctx)
        self.assertIsInstance(plan, dict)
        self.assertNotIn("belgium_kb", plan)
        self.assertNotIn("multistep", plan)
        self.assertIn("web_allowed", plan)

    def test_plan_returns_dict(self):
        agent = _make_agent()
        ctx = _make_ctx("What are Belgian taxes?")
        plan = agent.plan(ctx)
        self.assertIsInstance(plan, dict)


# ---------------------------------------------------------------------------
# execute (with mocked knowledge functions)
# ---------------------------------------------------------------------------

class TestExecute(unittest.TestCase):
    """Execute phase — answer production."""

    @patch("anora_core.knowledge.llm.try_local_llm",
           return_value="Belgium's capital is Brussels.")
    def test_execute_llm_success(self, mock_llm):
        agent = _make_agent()
        ctx = _make_ctx("What is the capital of Belgium?")
        plan = {"web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Brussels", result.body)
        self.assertIn("llm", result.sources)

    @patch("anora_core.knowledge.llm.try_local_llm", return_value=None)
    @patch("anora_core.knowledge.web.gather_web_context", return_value=None)
    def test_execute_no_answer_returns_partial(self, _web, _llm):
        agent = _make_agent()
        ctx = _make_ctx("Obscure trivia with no answer")
        plan = {"web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.PARTIAL)
        self.assertEqual(result.confidence, 0.0)

    def test_execute_with_kb_context_in_plan(self):
        """When plan includes a KB match, it's used as fallback if LLM fails."""
        agent = _make_agent()
        ctx = _make_ctx("Belgian holiday rules")
        plan = {
            "belgium_kb": {"topic": "holidays", "score": 15,
                           "answer": "Belgium has 10 official public holidays."},
            "web_allowed": False,
        }

        with patch("anora_core.knowledge.llm.try_local_llm", return_value=None):
            result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("public holidays", result.body)
        self.assertIn("belgium-kb", result.sources)

    @patch("anora_core.knowledge.llm.try_local_llm",
           return_value="LLM answer with KB context")
    def test_execute_kb_plus_llm_sources(self, _llm):
        agent = _make_agent()
        ctx = _make_ctx("Belgian taxes")
        plan = {
            "belgium_kb": {"topic": "taxes", "score": 20,
                           "answer": "Tax rates in Belgium..."},
            "web_allowed": True,
        }
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("belgium-kb", result.sources)
        self.assertIn("llm", result.sources)

    @patch("anora_core.knowledge.llm.try_local_llm", return_value=None)
    @patch("anora_core.knowledge.web.gather_web_context",
           return_value="Web results about climate change...")
    def test_execute_web_fallback(self, _web_ctx, _llm_first):
        """When LLM returns nothing, try web fallback."""
        agent = _make_agent()
        ctx = _make_ctx("Latest climate change data")
        plan = {"web_allowed": True}

        # Second LLM call (with web context) succeeds
        with patch("anora_core.knowledge.llm.try_local_llm",
                    side_effect=[None, "Answer from web context"]):
            result = agent.execute(ctx, plan)

        # With the side_effect, the first call returns None (triggering web
        # fallback), and the second call returns the answer
        self.assertIn("web", result.sources)

    @patch("anora_core.knowledge.llm.try_local_llm", return_value=None)
    @patch("anora_core.knowledge.web.gather_web_context", return_value=None)
    def test_execute_web_not_allowed(self, _web, _llm):
        """When web_allowed=False, no web fallback attempted."""
        agent = _make_agent()
        ctx = _make_ctx("Something")
        plan = {"web_allowed": False}
        result = agent.execute(ctx, plan)

        _web.assert_not_called()
        self.assertEqual(result.status, AgentStatus.PARTIAL)


# ---------------------------------------------------------------------------
# execute with multistep
# ---------------------------------------------------------------------------

class TestMultistep(unittest.TestCase):
    """Multi-step reasoning path."""

    @patch("anora_core.knowledge.reasoning.execute_multistep",
           return_value="Step 1... Step 2... Final answer.")
    def test_multistep_success(self, _mock_ms):
        agent = _make_agent()
        ctx = _make_ctx("Compare Belgian vs Dutch tax systems")
        plan = {"multistep": True, "web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("multistep", result.sources)
        self.assertIn("llm", result.sources)
        _mock_ms.assert_called_once()

    @patch("anora_core.knowledge.reasoning.execute_multistep",
           return_value=None)
    def test_multistep_failure_returns_partial(self, _mock_ms):
        agent = _make_agent()
        ctx = _make_ctx("Complex comparison query")
        plan = {"multistep": True, "web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.PARTIAL)


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain(unittest.TestCase):
    """Explain method for human-readable output."""

    def test_explain_success_with_sources(self):
        agent = _make_agent()
        result = AgentResult.success("Answer text", sources=["llm", "web"])
        explanation = agent.explain(result)
        self.assertIn("Answer text", explanation)
        self.assertIn("[llm]", explanation)
        self.assertIn("[web]", explanation)

    def test_explain_declined(self):
        agent = _make_agent()
        result = AgentResult.declined("not my domain")
        explanation = agent.explain(result)
        self.assertIn("declined", explanation)

    def test_explain_error(self):
        agent = _make_agent()
        result = AgentResult.error("timeout")
        explanation = agent.explain(result)
        self.assertIn("error", explanation)
        self.assertIn("timeout", explanation)

    def test_explain_no_sources(self):
        agent = _make_agent()
        result = AgentResult.success("Just a plain answer")
        explanation = agent.explain(result)
        self.assertEqual(explanation, "Just a plain answer")


# ---------------------------------------------------------------------------
# Full lifecycle via run()
# ---------------------------------------------------------------------------

class TestRunLifecycle(unittest.TestCase):
    """End-to-end lifecycle via AgentContract.run()."""

    @patch("anora_core.knowledge.llm.try_local_llm",
           return_value="The answer is 42.")
    def test_run_produces_result_and_trace(self, _llm):
        agent = _make_agent()
        ctx = _make_ctx("What is the answer to everything?")
        result = agent.run(ctx)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("42", result.body)
        # Trace should have entries for can_handle, plan, execute
        phases = [e.phase for e in ctx.trace.entries]
        self.assertIn("can_handle", phases)
        self.assertIn("plan", phases)
        self.assertIn("execute", phases)

    def test_run_declined_for_command(self):
        agent = _make_agent()
        ctx = _make_ctx("open chrome")
        result = agent.run(ctx)

        self.assertEqual(result.status, AgentStatus.DECLINED)
        phases = [e.phase for e in ctx.trace.entries]
        self.assertIn("can_handle", phases)
        # No plan or execute since it was declined
        self.assertNotIn("execute", phases)


# ---------------------------------------------------------------------------
# Confidence scoring path
# ---------------------------------------------------------------------------

class TestConfidenceScoring(unittest.TestCase):
    """Confidence-gated web retry."""

    @patch("anora_core.knowledge.web.gather_web_context",
           return_value="Web info about topic")
    @patch("anora_core.knowledge.confidence.score_generated_reply_confidence",
           return_value=0.3)
    @patch("anora_core.knowledge.llm.try_local_llm")
    def test_low_confidence_triggers_web_retry(self, mock_llm, _score, _web):
        mock_llm.side_effect = ["Low quality answer", "Better answer with web"]

        agent = _make_agent(
            cfg={"web_search_enabled": True,
                 "answer_confidence_scoring_enabled": True,
                 "answer_confidence_low_threshold": 0.5}
        )
        ctx = _make_ctx("What is quantum computing?")
        plan = {"web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("web", result.sources)
        self.assertEqual(mock_llm.call_count, 2)

    @patch("anora_core.knowledge.confidence.score_generated_reply_confidence",
           return_value=0.9)
    @patch("anora_core.knowledge.llm.try_local_llm",
           return_value="High confidence answer")
    def test_high_confidence_no_web_retry(self, _llm, _score):
        agent = _make_agent(
            cfg={"web_search_enabled": True,
                 "answer_confidence_scoring_enabled": True,
                 "answer_confidence_low_threshold": 0.5}
        )
        ctx = _make_ctx("What is 2+2?")
        plan = {"web_allowed": True}
        result = agent.execute(ctx, plan)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertNotIn("web", result.sources)


if __name__ == "__main__":
    unittest.main()
