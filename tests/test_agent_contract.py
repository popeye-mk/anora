"""Tests for the multi-agent contract (Phase 0E.1).

Validates:
- AgentContract enforces the required interface
- AgentContext and AgentResult data models work correctly
- The run() lifecycle records traces and handles errors
- AgentCapability metadata is accessible
"""

import unittest
from typing import Any, Dict, Optional

from anora_core.agents import AgentCapability, AgentContract, AgentContext, AgentResult
from anora_core.agents.types import AgentStatus, AgentTrace


# ---------------------------------------------------------------------------
# Concrete test agents
# ---------------------------------------------------------------------------

class _EchoAgent(AgentContract):
    """Minimal agent that echoes the user text."""

    @property
    def name(self) -> str:
        return "echo"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("test",), priority=10)

    def can_handle(self, ctx: AgentContext) -> bool:
        return ctx.user_text.startswith("echo:")

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success(
            ctx.user_text.removeprefix("echo:").strip(),
            sources=["test"],
        )


class _PlanningAgent(AgentContract):
    """Agent that uses the plan phase."""

    @property
    def name(self) -> str:
        return "planner"

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        return {"steps": ["step1", "step2"]}

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        steps = plan.get("steps", []) if plan else []
        return AgentResult.success(f"executed {len(steps)} steps")


class _FailingAgent(AgentContract):
    """Agent whose execute() raises an exception."""

    @property
    def name(self) -> str:
        return "failing"

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        raise RuntimeError("something broke")


class _DecliningAgent(AgentContract):
    """Agent that always declines."""

    @property
    def name(self) -> str:
        return "decliner"

    def can_handle(self, ctx: AgentContext) -> bool:
        return False

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success("unreachable")


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

class TestAgentContract(unittest.TestCase):
    """AgentContract ABC enforcement and defaults."""

    def test_cannot_instantiate_abc_directly(self):
        with self.assertRaises(TypeError):
            AgentContract()  # type: ignore[abstract]

    def test_default_capability(self):
        agent = _EchoAgent()
        cap = agent.capability
        self.assertEqual(cap.domains, ("test",))
        self.assertEqual(cap.priority, 10)

    def test_default_plan_returns_none(self):
        agent = _EchoAgent()
        ctx = AgentContext(user_text="hello")
        self.assertIsNone(agent.plan(ctx))

    def test_default_explain_returns_body(self):
        agent = _EchoAgent()
        result = AgentResult.success("hi there")
        self.assertEqual(agent.explain(result), "hi there")

    def test_explain_error_includes_name(self):
        agent = _EchoAgent()
        result = AgentResult.error("boom")
        explanation = agent.explain(result)
        self.assertIn("echo", explanation)
        self.assertIn("boom", explanation)


class TestAgentContext(unittest.TestCase):
    """AgentContext defaults and field access."""

    def test_minimal_construction(self):
        ctx = AgentContext(user_text="hello")
        self.assertEqual(ctx.user_text, "hello")
        self.assertEqual(ctx.language, "english")
        self.assertEqual(ctx.normalized_query, "")
        self.assertIsInstance(ctx.trace, AgentTrace)

    def test_fields_are_isolated(self):
        ctx1 = AgentContext(user_text="a")
        ctx2 = AgentContext(user_text="b")
        ctx1.memory_snippets.append("fact")
        self.assertEqual(ctx2.memory_snippets, [])

    def test_trace_attached(self):
        ctx = AgentContext(user_text="x")
        ctx.trace.record("test_agent", "can_handle", 0.5, detail="yes")
        self.assertEqual(len(ctx.trace.entries), 1)


class TestAgentResult(unittest.TestCase):
    """AgentResult constructors and fields."""

    def test_success_constructor(self):
        r = AgentResult.success("answer", confidence=0.9, sources=["kb"])
        self.assertEqual(r.status, AgentStatus.SUCCESS)
        self.assertEqual(r.body, "answer")
        self.assertAlmostEqual(r.confidence, 0.9)
        self.assertEqual(r.sources, ["kb"])

    def test_declined_constructor(self):
        r = AgentResult.declined("not my domain")
        self.assertEqual(r.status, AgentStatus.DECLINED)
        self.assertEqual(r.body, "not my domain")

    def test_error_constructor(self):
        r = AgentResult.error("timeout")
        self.assertEqual(r.status, AgentStatus.ERROR)
        self.assertEqual(r.error_message, "timeout")


class TestAgentTrace(unittest.TestCase):
    """AgentTrace recording and serialization."""

    def test_record_and_summary(self):
        trace = AgentTrace()
        trace.record("agent_a", "can_handle", 1.23, detail="true")
        trace.record("agent_a", "execute", 45.6)
        summary = trace.summary()
        self.assertEqual(len(summary), 2)
        self.assertEqual(summary[0]["agent"], "agent_a")
        self.assertEqual(summary[0]["phase"], "can_handle")
        self.assertAlmostEqual(summary[0]["elapsed_ms"], 1.23)

    def test_turn_id_is_unique(self):
        t1 = AgentTrace()
        t2 = AgentTrace()
        self.assertNotEqual(t1.turn_id, t2.turn_id)


class TestRunLifecycle(unittest.TestCase):
    """AgentContract.run() orchestration."""

    def test_run_success(self):
        agent = _EchoAgent()
        ctx = AgentContext(user_text="echo: hello world")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "hello world")
        self.assertEqual(result.agent_name, "echo")
        # trace should have can_handle + plan + execute = 3 entries
        self.assertEqual(len(ctx.trace.entries), 3)

    def test_run_declined(self):
        agent = _DecliningAgent()
        ctx = AgentContext(user_text="anything")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)
        # only can_handle recorded
        self.assertEqual(len(ctx.trace.entries), 1)

    def test_run_with_plan(self):
        agent = _PlanningAgent()
        ctx = AgentContext(user_text="do stuff")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("2 steps", result.body)

    def test_run_catches_execute_error(self):
        agent = _FailingAgent()
        ctx = AgentContext(user_text="crash")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.ERROR)
        self.assertIn("something broke", result.error_message)
        self.assertEqual(result.agent_name, "failing")
        # trace still recorded the failure
        execute_entries = [e for e in ctx.trace.entries if e.phase == "execute"]
        self.assertEqual(len(execute_entries), 1)
        self.assertIn("error", execute_entries[0].detail)


if __name__ == "__main__":
    unittest.main(verbosity=2)
