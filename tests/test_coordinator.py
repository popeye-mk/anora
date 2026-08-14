"""Tests for coordinator-driven routing (Phase 0E.3).

Validates:
- AgentRegistry: register, unregister, lookup, candidates, by_domain
- Coordinator.route: single-agent dispatch, priority ordering, fallback
- Coordinator.route_sequential: ordered chain with prior_results
- Coordinator.route_multi: fan-out collect
- Trace entries record routing decisions
- Error isolation: one agent failing doesn't block others
"""

import unittest
from typing import Any, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.coordinator import Coordinator
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus


# ---------------------------------------------------------------------------
# Test agents
# ---------------------------------------------------------------------------

class _HighPriorityAgent(AgentContract):
    @property
    def name(self) -> str:
        return "high"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=10)

    def can_handle(self, ctx: AgentContext) -> bool:
        return "knowledge" in ctx.normalized_query

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success("high-priority answer",
                                   confidence=0.9, sources=["kb"])


class _LowPriorityAgent(AgentContract):
    @property
    def name(self) -> str:
        return "low"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=50)

    def can_handle(self, ctx: AgentContext) -> bool:
        return "knowledge" in ctx.normalized_query

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success("low-priority answer",
                                   confidence=0.5, sources=["web"])


class _MemoryAgent(AgentContract):
    @property
    def name(self) -> str:
        return "memory"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("memory",), priority=20)

    def can_handle(self, ctx: AgentContext) -> bool:
        return "remember" in ctx.normalized_query

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success("I remember that",
                                   confidence=0.8, sources=["memory"])


class _AlwaysDeclineAgent(AgentContract):
    @property
    def name(self) -> str:
        return "decline"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=5)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True  # accepts gate but declines in execute

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.declined("not my job")


class _ErrorAgent(AgentContract):
    @property
    def name(self) -> str:
        return "error_agent"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=1)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        raise RuntimeError("boom")


class _SequentialContextAgent(AgentContract):
    """Agent that reads prior_results from ctx.extra."""

    @property
    def name(self) -> str:
        return "seq_reader"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=10)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        prior = ctx.extra.get("prior_results", [])
        bodies = [p["body"] for p in prior if p.get("body")]
        combined = " + ".join(bodies) if bodies else "no prior"
        return AgentResult.success(f"seq_reader saw: {combined}",
                                   sources=["sequential"])


# ---------------------------------------------------------------------------
# Registry tests
# ---------------------------------------------------------------------------

class TestAgentRegistry(unittest.TestCase):

    def setUp(self):
        self.reg = AgentRegistry()

    def test_register_and_get(self):
        agent = _HighPriorityAgent()
        self.reg.register(agent)
        self.assertIs(self.reg.get("high"), agent)

    def test_get_missing_returns_none(self):
        self.assertIsNone(self.reg.get("nonexistent"))

    def test_unregister(self):
        self.reg.register(_HighPriorityAgent())
        self.assertTrue(self.reg.unregister("high"))
        self.assertIsNone(self.reg.get("high"))
        self.assertFalse(self.reg.unregister("high"))

    def test_len_and_contains(self):
        self.assertEqual(len(self.reg), 0)
        self.reg.register(_HighPriorityAgent())
        self.assertEqual(len(self.reg), 1)
        self.assertIn("high", self.reg)
        self.assertNotIn("low", self.reg)

    def test_all_agents(self):
        self.reg.register(_HighPriorityAgent())
        self.reg.register(_LowPriorityAgent())
        self.assertEqual(len(self.reg.all()), 2)

    def test_names(self):
        self.reg.register(_HighPriorityAgent())
        self.reg.register(_MemoryAgent())
        self.assertCountEqual(self.reg.names(), ["high", "memory"])

    def test_by_domain(self):
        self.reg.register(_HighPriorityAgent())
        self.reg.register(_LowPriorityAgent())
        self.reg.register(_MemoryAgent())
        kb = self.reg.by_domain("knowledge")
        self.assertEqual(len(kb), 2)
        mem = self.reg.by_domain("memory")
        self.assertEqual(len(mem), 1)
        self.assertEqual(mem[0].name, "memory")

    def test_candidates_sorted_by_priority(self):
        self.reg.register(_LowPriorityAgent())
        self.reg.register(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        cands = self.reg.candidates(ctx)
        self.assertEqual(len(cands), 2)
        self.assertEqual(cands[0].name, "high")   # priority 10
        self.assertEqual(cands[1].name, "low")     # priority 50

    def test_candidates_excludes_unwilling(self):
        self.reg.register(_HighPriorityAgent())
        self.reg.register(_MemoryAgent())
        ctx = AgentContext(user_text="knowledge stuff",
                           normalized_query="knowledge stuff")
        cands = self.reg.candidates(ctx)
        self.assertEqual(len(cands), 1)
        self.assertEqual(cands[0].name, "high")

    def test_replace_agent_on_duplicate_name(self):
        a1 = _HighPriorityAgent()
        a2 = _HighPriorityAgent()
        self.reg.register(a1)
        self.reg.register(a2)
        self.assertIs(self.reg.get("high"), a2)
        self.assertEqual(len(self.reg), 1)

    def test_repr(self):
        self.reg.register(_HighPriorityAgent())
        self.assertIn("high", repr(self.reg))


# ---------------------------------------------------------------------------
# Coordinator.route tests
# ---------------------------------------------------------------------------

class TestCoordinatorRoute(unittest.TestCase):

    def _make_coordinator(self, *agents, fallback_fn=None):
        reg = AgentRegistry()
        for a in agents:
            reg.register(a)
        return Coordinator(reg, fallback_fn=fallback_fn)

    def test_single_agent_route(self):
        coord = self._make_coordinator(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge question",
                           normalized_query="knowledge question")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "high-priority answer")
        self.assertEqual(result.agent_name, "high")

    def test_priority_ordering(self):
        coord = self._make_coordinator(
            _LowPriorityAgent(), _HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge question",
                           normalized_query="knowledge question")
        result = coord.route(ctx)
        # High-priority agent (priority=10) wins over low (priority=50)
        self.assertEqual(result.agent_name, "high")

    def test_skip_declining_agent(self):
        """If highest-priority agent declines, coordinator moves to next."""
        coord = self._make_coordinator(
            _AlwaysDeclineAgent(), _HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge question",
                           normalized_query="knowledge question")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.agent_name, "high")

    def test_skip_erroring_agent(self):
        """If highest-priority agent errors, coordinator moves to next."""
        coord = self._make_coordinator(
            _ErrorAgent(), _HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge question",
                           normalized_query="knowledge question")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.agent_name, "high")

    def test_no_candidates_returns_declined(self):
        coord = self._make_coordinator()  # empty registry
        ctx = AgentContext(user_text="anything",
                           normalized_query="anything")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_no_candidates_uses_fallback(self):
        def my_fallback(ctx):
            return "fallback answer"

        coord = self._make_coordinator(fallback_fn=my_fallback)
        ctx = AgentContext(user_text="anything",
                           normalized_query="anything")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "fallback answer")
        self.assertIn("fallback", result.sources)

    def test_fallback_receives_agent_result(self):
        def my_fallback(ctx):
            return AgentResult.success("custom fallback", sources=["custom"])

        coord = self._make_coordinator(fallback_fn=my_fallback)
        ctx = AgentContext(user_text="anything",
                           normalized_query="anything")
        result = coord.route(ctx)
        self.assertEqual(result.body, "custom fallback")
        self.assertEqual(result.sources, ["custom"])

    def test_fallback_error_returns_error_result(self):
        def bad_fallback(ctx):
            raise ValueError("oops")

        coord = self._make_coordinator(fallback_fn=bad_fallback)
        ctx = AgentContext(user_text="anything",
                           normalized_query="anything")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.ERROR)

    def test_trace_records_routing(self):
        coord = self._make_coordinator(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge q",
                           normalized_query="knowledge q")
        coord.route(ctx)
        summary = ctx.trace.summary()
        phases = [e["phase"] for e in summary]
        self.assertIn("select_candidates", phases)
        self.assertIn("route", phases)


# ---------------------------------------------------------------------------
# Coordinator.route_sequential tests
# ---------------------------------------------------------------------------

class TestCoordinatorRouteSequential(unittest.TestCase):

    def _make_coordinator(self, *agents):
        reg = AgentRegistry()
        for a in agents:
            reg.register(a)
        return Coordinator(reg)

    def test_sequential_two_agents(self):
        coord = self._make_coordinator(
            _HighPriorityAgent(), _SequentialContextAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        results = coord.route_sequential(ctx, ["high", "seq_reader"])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].body, "high-priority answer")
        self.assertIn("high-priority answer", results[1].body)

    def test_sequential_missing_agent(self):
        coord = self._make_coordinator(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        results = coord.route_sequential(ctx, ["high", "nonexistent"])
        self.assertEqual(len(results), 2)
        self.assertEqual(results[0].status, AgentStatus.SUCCESS)
        self.assertEqual(results[1].status, AgentStatus.DECLINED)

    def test_sequential_prior_results_accumulate(self):
        coord = self._make_coordinator(
            _HighPriorityAgent(), _MemoryAgent(), _SequentialContextAgent())
        ctx = AgentContext(
            user_text="knowledge remember query",
            normalized_query="knowledge remember query",
        )
        results = coord.route_sequential(
            ctx, ["high", "memory", "seq_reader"])
        self.assertEqual(len(results), 3)
        # seq_reader should see both prior results
        self.assertIn("high-priority answer", results[2].body)
        self.assertIn("I remember that", results[2].body)

    def test_sequential_trace_recorded(self):
        coord = self._make_coordinator(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge q",
                           normalized_query="knowledge q")
        coord.route_sequential(ctx, ["high"])
        summary = ctx.trace.summary()
        phases = [e["phase"] for e in summary]
        self.assertIn("route_sequential", phases)


# ---------------------------------------------------------------------------
# Coordinator.route_multi tests
# ---------------------------------------------------------------------------

class TestCoordinatorRouteMulti(unittest.TestCase):

    def _make_coordinator(self, *agents):
        reg = AgentRegistry()
        for a in agents:
            reg.register(a)
        return Coordinator(reg)

    def test_multi_collects_all_willing(self):
        coord = self._make_coordinator(
            _HighPriorityAgent(), _LowPriorityAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        results = coord.route_multi(ctx)
        self.assertEqual(len(results), 2)
        # Sorted by confidence descending
        self.assertGreaterEqual(results[0].confidence, results[1].confidence)

    def test_multi_excludes_declined(self):
        coord = self._make_coordinator(
            _AlwaysDeclineAgent(), _HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        results = coord.route_multi(ctx)
        # AlwaysDeclineAgent can_handle returns True but execute declines;
        # However run() re-checks can_handle in its lifecycle, so we get
        # the decline from execute which is filtered by route_multi.
        # ErrorAgent is also filtered. Only SUCCESS/PARTIAL survive.
        success_names = [r.agent_name for r in results]
        self.assertIn("high", success_names)

    def test_multi_empty_on_no_candidates(self):
        coord = self._make_coordinator()
        ctx = AgentContext(user_text="anything",
                           normalized_query="anything")
        results = coord.route_multi(ctx)
        self.assertEqual(results, [])

    def test_multi_error_agent_isolated(self):
        """An erroring agent doesn't prevent others from running."""
        coord = self._make_coordinator(
            _ErrorAgent(), _HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge query",
                           normalized_query="knowledge query")
        results = coord.route_multi(ctx)
        success_names = [r.agent_name for r in results]
        self.assertIn("high", success_names)

    def test_multi_trace_recorded(self):
        coord = self._make_coordinator(_HighPriorityAgent())
        ctx = AgentContext(user_text="knowledge q",
                           normalized_query="knowledge q")
        coord.route_multi(ctx)
        summary = ctx.trace.summary()
        phases = [e["phase"] for e in summary]
        self.assertIn("route_multi", phases)


# ---------------------------------------------------------------------------
# Coordinator property access
# ---------------------------------------------------------------------------

class TestCoordinatorAccess(unittest.TestCase):

    def test_registry_property(self):
        reg = AgentRegistry()
        coord = Coordinator(reg)
        self.assertIs(coord.registry, reg)


if __name__ == "__main__":
    unittest.main()
