"""Tests for agent observability rules (Phase 0E.4).

Validates:
- AgentTrace.total_elapsed_ms and agents_invoked helpers
- emit_trace produces correct structured log record
- format_trace_summary returns human-readable output
- Coordinator.route automatically emits trace logs
- Coordinator.route_sequential and route_multi emit traces
- Log records contain required fields (agents, latency, sources, status)
- Multi-result traces aggregate sources correctly
"""

import unittest
from typing import Any, Dict, List, Optional
from unittest.mock import patch

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.coordinator import Coordinator
from anora_core.agents.observability import (
    _build_record,
    _primary_result,
    emit_trace,
    format_trace_summary,
)
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import (
    AgentContext,
    AgentResult,
    AgentStatus,
    AgentTrace,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _ctx(text: str = "test query") -> AgentContext:
    return AgentContext(user_text=text, normalized_query=text.lower())


class _EchoAgent(AgentContract):
    @property
    def name(self) -> str:
        return "echo"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("test",), priority=10)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success(
            f"echo: {ctx.user_text}",
            confidence=0.95,
            sources=["memory", "kb"],
        )


class _DecliningAgent(AgentContract):
    @property
    def name(self) -> str:
        return "decliner"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("test",), priority=5)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.declined("not my job")


class _WebAgent(AgentContract):
    @property
    def name(self) -> str:
        return "web"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("knowledge",), priority=20)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        return AgentResult.success("web result", confidence=0.7,
                                   sources=["web"])


# ===================================================================
# AgentTrace helper tests
# ===================================================================

class TestAgentTraceHelpers(unittest.TestCase):

    def test_total_elapsed_ms_empty(self):
        trace = AgentTrace()
        self.assertEqual(trace.total_elapsed_ms, 0.0)

    def test_total_elapsed_ms_sums_entries(self):
        trace = AgentTrace()
        trace.record("a", "can_handle", 1.5)
        trace.record("a", "execute", 10.3)
        trace.record("b", "can_handle", 0.2)
        self.assertAlmostEqual(trace.total_elapsed_ms, 12.0, places=1)

    def test_agents_invoked_deduplicates(self):
        trace = AgentTrace()
        trace.record("alpha", "can_handle", 0.1)
        trace.record("alpha", "execute", 5.0)
        trace.record("beta", "can_handle", 0.1)
        trace.record("beta", "execute", 3.0)
        trace.record("alpha", "explain", 0.0)
        self.assertEqual(trace.agents_invoked, ["alpha", "beta"])

    def test_agents_invoked_preserves_order(self):
        trace = AgentTrace()
        trace.record("coordinator", "select", 0.5)
        trace.record("memory", "execute", 2.0)
        trace.record("knowledge", "execute", 3.0)
        self.assertEqual(
            trace.agents_invoked,
            ["coordinator", "memory", "knowledge"],
        )


# ===================================================================
# emit_trace / _build_record tests
# ===================================================================

class TestEmitTrace(unittest.TestCase):

    @patch("anora_core.agents.observability._agent_logger")
    def test_emit_trace_returns_record(self, mock_logger):
        ctx = _ctx("hello")
        result = AgentResult.success("hi", sources=["memory"])
        record = emit_trace(ctx, result)
        self.assertIn("request_id", record)
        self.assertIn("turn_id", record)
        self.assertEqual(record["strategy"], "route")
        self.assertEqual(record["status"], "success")
        self.assertEqual(record["sources"], ["memory"])

    @patch("anora_core.agents.observability._agent_logger")
    def test_emit_trace_logs_json(self, mock_logger):
        ctx = _ctx("hello")
        result = AgentResult.success("hi")
        emit_trace(ctx, result)
        mock_logger.info.assert_called_once()

    @patch("anora_core.agents.observability._agent_logger")
    def test_emit_trace_multi_result(self, mock_logger):
        ctx = _ctx("hello")
        results = [
            AgentResult.success("a", sources=["memory"], confidence=0.9),
            AgentResult.success("b", sources=["web", "memory"], confidence=0.7),
        ]
        record = emit_trace(ctx, results, routing_strategy="route_multi")
        self.assertEqual(record["strategy"], "route_multi")
        # Sources deduplicated, order preserved
        self.assertEqual(record["sources"], ["memory", "web"])
        # Primary is the first SUCCESS
        self.assertEqual(record["confidence"], 0.9)

    def test_build_record_has_required_fields(self):
        ctx = _ctx("test")
        ctx.trace.record("coordinator", "select", 1.0, detail="found 1")
        ctx.trace.record("echo", "execute", 5.0, detail="status=success")
        result = AgentResult.success("ok", sources=["kb"])

        record = _build_record(ctx, [result], "route")
        required = {
            "request_id", "turn_id", "strategy", "agents_invoked",
            "status", "confidence", "sources", "total_ms", "phases",
            "language", "session_id",
        }
        self.assertTrue(required.issubset(record.keys()))

    def test_build_record_phases_match_trace(self):
        ctx = _ctx("test")
        ctx.trace.record("coordinator", "select", 1.0)
        ctx.trace.record("echo", "can_handle", 0.1)
        ctx.trace.record("echo", "execute", 5.0)
        result = AgentResult.success("ok")

        record = _build_record(ctx, [result], "route")
        self.assertEqual(len(record["phases"]), 3)
        self.assertEqual(record["phases"][0]["agent"], "coordinator")


# ===================================================================
# _primary_result tests
# ===================================================================

class TestPrimaryResult(unittest.TestCase):

    def test_picks_first_success(self):
        results = [
            AgentResult.declined("nope"),
            AgentResult.success("yes", confidence=0.8),
        ]
        primary = _primary_result(results)
        self.assertEqual(primary.status, AgentStatus.SUCCESS)

    def test_picks_partial_over_declined(self):
        results = [
            AgentResult.declined("nope"),
            AgentResult(status=AgentStatus.PARTIAL, body="maybe",
                        confidence=0.4),
        ]
        primary = _primary_result(results)
        self.assertEqual(primary.status, AgentStatus.PARTIAL)

    def test_empty_list_returns_none(self):
        self.assertIsNone(_primary_result([]))

    def test_all_declined_returns_first(self):
        results = [AgentResult.declined("a"), AgentResult.declined("b")]
        primary = _primary_result(results)
        self.assertEqual(primary.body, "a")


# ===================================================================
# format_trace_summary tests
# ===================================================================

class TestFormatTraceSummary(unittest.TestCase):

    def test_empty_trace(self):
        ctx = _ctx("hi")
        summary = format_trace_summary(ctx)
        self.assertIn("(empty)", summary)
        self.assertIn(ctx.trace.turn_id, summary)

    def test_includes_agents_and_timing(self):
        ctx = _ctx("hi")
        ctx.trace.record("coordinator", "select", 1.23, detail="found 2")
        ctx.trace.record("echo", "execute", 4.56)
        summary = format_trace_summary(ctx)
        self.assertIn("coordinator→select(1.23ms)", summary)
        self.assertIn("echo→execute(4.56ms)", summary)
        self.assertIn("[found 2]", summary)
        self.assertIn("total=", summary)


# ===================================================================
# Coordinator integration — verify emit_trace is called
# ===================================================================

class TestCoordinatorEmitsTrace(unittest.TestCase):

    def setUp(self):
        self.registry = AgentRegistry()
        self.registry.register(_EchoAgent())
        self.registry.register(_WebAgent())

    @patch("anora_core.agents.coordinator.emit_trace")
    def test_route_emits_trace(self, mock_emit):
        coord = Coordinator(self.registry)
        ctx = _ctx("test query")
        coord.route(ctx)
        mock_emit.assert_called_once()
        call_kwargs = mock_emit.call_args
        self.assertEqual(call_kwargs.kwargs["routing_strategy"], "route")

    @patch("anora_core.agents.coordinator.emit_trace")
    def test_route_sequential_emits_trace(self, mock_emit):
        coord = Coordinator(self.registry)
        ctx = _ctx("test query")
        coord.route_sequential(ctx, ["echo", "web"])
        mock_emit.assert_called_once()
        call_kwargs = mock_emit.call_args
        self.assertEqual(
            call_kwargs.kwargs["routing_strategy"], "route_sequential",
        )

    @patch("anora_core.agents.coordinator.emit_trace")
    def test_route_multi_emits_trace(self, mock_emit):
        coord = Coordinator(self.registry)
        ctx = _ctx("test query")
        coord.route_multi(ctx)
        mock_emit.assert_called_once()
        call_kwargs = mock_emit.call_args
        self.assertEqual(
            call_kwargs.kwargs["routing_strategy"], "route_multi",
        )

    @patch("anora_core.agents.coordinator.emit_trace")
    def test_route_no_candidates_emits_trace(self, mock_emit):
        empty_reg = AgentRegistry()
        coord = Coordinator(empty_reg)
        ctx = _ctx("unknown")
        coord.route(ctx)
        mock_emit.assert_called_once()

    @patch("anora_core.agents.coordinator.emit_trace")
    def test_route_declined_then_accepted_emits_once(self, mock_emit):
        reg = AgentRegistry()
        reg.register(_DecliningAgent())
        reg.register(_EchoAgent())
        coord = Coordinator(reg)
        ctx = _ctx("test")
        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        # Only one emit_trace call for the final routing decision
        self.assertEqual(mock_emit.call_count, 1)


# ===================================================================
# End-to-end: full coordinator turn with real logging
# ===================================================================

class TestEndToEndTrace(unittest.TestCase):

    @patch("anora_core.agents.observability._agent_logger")
    def test_full_turn_log_record(self, mock_logger):
        reg = AgentRegistry()
        reg.register(_EchoAgent())
        coord = Coordinator(reg)
        ctx = _ctx("hello world")
        result = coord.route(ctx)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        # Logger was called at least once
        self.assertTrue(mock_logger.info.called)

        # Trace should have entries from coordinator + agent
        agents = ctx.trace.agents_invoked
        self.assertIn("coordinator", agents)
        self.assertIn("echo", agents)
        self.assertGreater(ctx.trace.total_elapsed_ms, 0.0)


if __name__ == "__main__":
    unittest.main()
