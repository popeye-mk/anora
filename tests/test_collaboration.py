"""Tests for bounded collaboration patterns (H8).

Validates:
- CollaborationPolicy: whitelist enforcement, depth limits, recursion detection
- collaborate(): coordinator-side execution of collaboration requests
- inject_collaborate_fn(): callback injection into context
- Coordinator integration: agents can use collaborate_fn from ctx.extra
- Allowed flows: conversation→knowledge, profile→knowledge,
                 memory→knowledge, workflow→memory
- Denied flows: arbitrary/unlisted pairs
- Recursion prevention: depth limit, cycle detection
"""

import unittest
from typing import Any, Dict, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.collaboration import (
    ALLOWED_FLOWS,
    COLLABORATE_FN_KEY,
    MAX_COLLABORATION_DEPTH,
    CollaborationPolicy,
    collaborate,
    inject_collaborate_fn,
)
from anora_core.agents.coordinator import Coordinator
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus


# ---------------------------------------------------------------------------
# Test helpers — lightweight stub agents
# ---------------------------------------------------------------------------

class _StubAgent(AgentContract):
    """A configurable stub agent for testing."""

    def __init__(self, agent_name, *, domains=(), priority=100,
                 handle_all=True, response_body="stub-answer",
                 confidence=0.8):
        self._name = agent_name
        self._domains = domains
        self._priority = priority
        self._handle_all = handle_all
        self._response_body = response_body
        self._confidence = confidence
        self.execute_calls = []

    @property
    def name(self) -> str:
        return self._name

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=self._domains, priority=self._priority)

    def can_handle(self, ctx: AgentContext) -> bool:
        return self._handle_all

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        self.execute_calls.append(ctx.user_text)
        return AgentResult.success(
            self._response_body,
            confidence=self._confidence,
            sources=[self._name],
        )


class _CollaboratingAgent(AgentContract):
    """An agent that uses the collaboration callback during execute()."""

    def __init__(self, agent_name, target_name, *, domains=(), priority=100,
                 sub_query=None):
        self._name = agent_name
        self._target = target_name
        self._domains = domains
        self._priority = priority
        self._sub_query = sub_query
        self.collab_result = None

    @property
    def name(self) -> str:
        return self._name

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=self._domains, priority=self._priority)

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        collab_fn = ctx.extra.get(COLLABORATE_FN_KEY)
        if collab_fn is None:
            return AgentResult.error("no collaborate_fn available")

        self.collab_result = collab_fn(
            self._target, sub_query=self._sub_query,
        )
        body = f"collaborated: {self.collab_result.body}"
        return AgentResult.success(body, confidence=0.9,
                                    sources=[self._name, self._target])


class _ErrorAgent(AgentContract):
    """An agent that always raises."""

    @property
    def name(self) -> str:
        return "error_agent"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("error",))

    def can_handle(self, ctx: AgentContext) -> bool:
        return True

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        raise RuntimeError("I always fail")


def _make_ctx(text="test query"):
    return AgentContext(user_text=text, normalized_query=text.lower())


# ===========================================================================
# Policy tests
# ===========================================================================

class TestCollaborationPolicy(unittest.TestCase):
    """Test the CollaborationPolicy whitelist and depth validation."""

    def test_default_allowed_flows(self):
        """Default policy includes all four sanctioned flows."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("conversation", "knowledge"))
        self.assertTrue(policy.is_allowed("profile", "knowledge"))
        self.assertTrue(policy.is_allowed("memory", "knowledge"))
        self.assertTrue(policy.is_allowed("workflow", "memory"))

    def test_denied_flows(self):
        """Flows not in the whitelist are rejected."""
        policy = CollaborationPolicy()
        self.assertFalse(policy.is_allowed("knowledge", "conversation"))
        self.assertFalse(policy.is_allowed("knowledge", "knowledge"))
        self.assertFalse(policy.is_allowed("workflow", "knowledge"))
        self.assertFalse(policy.is_allowed("profile", "memory"))
        self.assertFalse(policy.is_allowed("conversation", "workflow"))
        self.assertFalse(policy.is_allowed("random", "knowledge"))

    def test_custom_flows(self):
        """Custom policy overrides the default flows."""
        custom = frozenset({("a", "b"), ("c", "d")})
        policy = CollaborationPolicy(allowed_flows=custom)
        self.assertTrue(policy.is_allowed("a", "b"))
        self.assertTrue(policy.is_allowed("c", "d"))
        self.assertFalse(policy.is_allowed("conversation", "knowledge"))

    def test_max_depth_default(self):
        """Default max depth is MAX_COLLABORATION_DEPTH."""
        policy = CollaborationPolicy()
        self.assertEqual(policy.max_depth, MAX_COLLABORATION_DEPTH)

    def test_max_depth_custom(self):
        """Custom max depth is respected."""
        policy = CollaborationPolicy(max_depth=5)
        self.assertEqual(policy.max_depth, 5)

    def test_validate_allowed_flow(self):
        """Validation returns None for an allowed flow."""
        policy = CollaborationPolicy()
        ctx = _make_ctx()
        self.assertIsNone(policy.validate("conversation", "knowledge", ctx))

    def test_validate_denied_flow(self):
        """Validation returns a reason for a denied flow."""
        policy = CollaborationPolicy()
        ctx = _make_ctx()
        reason = policy.validate("knowledge", "conversation", ctx)
        self.assertIsNotNone(reason)
        self.assertIn("not in the allowed flows", reason)

    def test_validate_depth_exceeded(self):
        """Validation rejects when depth limit is reached."""
        policy = CollaborationPolicy(max_depth=1)
        ctx = _make_ctx()
        ctx.extra["_collaboration_depth"] = 1
        reason = policy.validate("conversation", "knowledge", ctx)
        self.assertIsNotNone(reason)
        self.assertIn("depth", reason)

    def test_validate_depth_within_limit(self):
        """Validation allows when depth is below limit."""
        policy = CollaborationPolicy(max_depth=2)
        ctx = _make_ctx()
        ctx.extra["_collaboration_depth"] = 1
        self.assertIsNone(
            policy.validate("conversation", "knowledge", ctx)
        )

    def test_validate_recursive_chain(self):
        """Validation rejects when the target is already in the chain."""
        policy = CollaborationPolicy()
        ctx = _make_ctx()
        ctx.extra["_collaboration_chain"] = ["conversation", "knowledge"]
        reason = policy.validate("knowledge", "knowledge", ctx)
        # This would be denied by whitelist too, but let's check a valid flow
        # that would be recursive:
        ctx.extra["_collaboration_chain"] = ["conversation"]
        # conversation→knowledge is allowed, but if conversation is in chain
        # and we try conversation→knowledge again with knowledge as target
        # and knowledge NOT in chain, that's fine
        self.assertIsNone(
            policy.validate("conversation", "knowledge", ctx)
        )
        # Now put knowledge in chain — should be recursive
        ctx.extra["_collaboration_chain"] = ["conversation", "knowledge"]
        reason = policy.validate("memory", "knowledge", ctx)
        self.assertIsNotNone(reason)
        self.assertIn("recursive", reason)

    def test_allowed_flows_property(self):
        """allowed_flows property returns the configured set."""
        policy = CollaborationPolicy()
        self.assertEqual(policy.allowed_flows, ALLOWED_FLOWS)

    def test_allowed_flows_immutable(self):
        """ALLOWED_FLOWS is a frozenset."""
        self.assertIsInstance(ALLOWED_FLOWS, frozenset)
        self.assertEqual(len(ALLOWED_FLOWS), 15)


# ===========================================================================
# collaborate() function tests
# ===========================================================================

class TestCollaborateFunction(unittest.TestCase):
    """Test the collaborate() coordinator-side helper."""

    def _registry_with(self, *agents):
        reg = AgentRegistry()
        for a in agents:
            reg.register(a)
        return reg

    def test_successful_collaboration(self):
        """collaborate() runs the target agent and returns its result."""
        target = _StubAgent("knowledge", response_body="KB answer")
        reg = self._registry_with(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx("what is Belgium?")

        result = collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "KB answer")
        self.assertIn("what is Belgium?", target.execute_calls)

    def test_sub_query_override(self):
        """collaborate() can override the user_text for the target."""
        target = _StubAgent("knowledge", response_body="sub-answer")
        reg = self._registry_with(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx("original query")

        result = collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
            sub_query="refined question",
        )
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("refined question", target.execute_calls)
        self.assertNotIn("original query", target.execute_calls)

    def test_denied_flow_returns_declined(self):
        """collaborate() returns DECLINED for flows not in whitelist."""
        target = _StubAgent("workflow")
        reg = self._registry_with(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        result = collaborate(
            "knowledge", "workflow", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.DECLINED)
        self.assertIn("denied", result.body)

    def test_unregistered_target_returns_declined(self):
        """collaborate() returns DECLINED when target agent is unknown."""
        reg = AgentRegistry()
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        result = collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.DECLINED)
        self.assertIn("not registered", result.body)

    def test_depth_increments(self):
        """collaborate() increments _collaboration_depth for sub-context."""
        calls = []

        class _DepthRecorder(AgentContract):
            @property
            def name(self):
                return "knowledge"

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                calls.append(ctx.extra.get("_collaboration_depth", 0))
                return AgentResult.success("ok")

        reg = self._registry_with(_DepthRecorder())
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        collaborate("conversation", "knowledge", ctx, reg.get, policy)
        self.assertEqual(calls, [1])

    def test_chain_tracking(self):
        """collaborate() adds source agent to _collaboration_chain."""
        chains = []

        class _ChainRecorder(AgentContract):
            @property
            def name(self):
                return "knowledge"

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                chains.append(list(ctx.extra.get("_collaboration_chain", [])))
                return AgentResult.success("ok")

        reg = self._registry_with(_ChainRecorder())
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        collaborate("conversation", "knowledge", ctx, reg.get, policy)
        self.assertEqual(chains, [["conversation"]])

    def test_depth_limit_enforced(self):
        """collaborate() rejects when depth limit is reached."""
        target = _StubAgent("knowledge")
        reg = self._registry_with(target)
        policy = CollaborationPolicy(max_depth=1)
        ctx = _make_ctx()
        ctx.extra["_collaboration_depth"] = 1

        result = collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.DECLINED)
        self.assertIn("denied", result.body)

    def test_target_exception_returns_error(self):
        """collaborate() catches target exceptions and returns ERROR."""
        reg = self._registry_with(_ErrorAgent())
        policy = CollaborationPolicy(
            allowed_flows=frozenset({("conversation", "error_agent")}),
        )
        ctx = _make_ctx()

        result = collaborate(
            "conversation", "error_agent", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.ERROR)

    def test_trace_recorded(self):
        """collaborate() records a trace entry."""
        target = _StubAgent("knowledge")
        reg = self._registry_with(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        collaborate("conversation", "knowledge", ctx, reg.get, policy)

        # Check trace has collaboration entries
        collab_entries = [
            e for e in ctx.trace.summary()
            if e["agent"] == "collaboration"
        ]
        self.assertTrue(len(collab_entries) > 0)

    def test_trace_on_denial(self):
        """collaborate() records a trace even when denied."""
        reg = AgentRegistry()
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        collaborate("workflow", "knowledge", ctx, reg.get, policy)

        collab_entries = [
            e for e in ctx.trace.summary()
            if e["agent"] == "collaboration"
        ]
        self.assertTrue(len(collab_entries) > 0)
        self.assertIn("denied", collab_entries[0]["detail"])

    def test_original_context_unchanged(self):
        """collaborate() does not mutate the original context depth/chain."""
        target = _StubAgent("knowledge")
        reg = self._registry_with(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        collaborate("conversation", "knowledge", ctx, reg.get, policy)

        # Original context should not have depth or chain set
        self.assertNotIn("_collaboration_depth", ctx.extra)
        self.assertNotIn("_collaboration_chain", ctx.extra)


# ===========================================================================
# inject_collaborate_fn() tests
# ===========================================================================

class TestInjectCollaborateFn(unittest.TestCase):
    """Test the context injection helper."""

    def test_callback_injected(self):
        """inject_collaborate_fn places a callable in ctx.extra."""
        ctx = _make_ctx()
        policy = CollaborationPolicy()
        inject_collaborate_fn(ctx, "conversation", lambda n: None, policy)
        self.assertIn(COLLABORATE_FN_KEY, ctx.extra)
        self.assertTrue(callable(ctx.extra[COLLABORATE_FN_KEY]))

    def test_callback_calls_collaborate(self):
        """The injected callback runs the target agent."""
        target = _StubAgent("knowledge", response_body="hello")
        reg = AgentRegistry()
        reg.register(target)
        ctx = _make_ctx("my question")
        policy = CollaborationPolicy()

        inject_collaborate_fn(ctx, "conversation", reg.get, policy)
        fn = ctx.extra[COLLABORATE_FN_KEY]
        result = fn("knowledge")

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(result.body, "hello")

    def test_callback_respects_policy(self):
        """The injected callback enforces the collaboration policy."""
        target = _StubAgent("workflow")
        reg = AgentRegistry()
        reg.register(target)
        ctx = _make_ctx()
        policy = CollaborationPolicy()

        inject_collaborate_fn(ctx, "knowledge", reg.get, policy)
        fn = ctx.extra[COLLABORATE_FN_KEY]
        result = fn("workflow")

        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_callback_supports_sub_query(self):
        """The injected callback forwards sub_query."""
        target = _StubAgent("knowledge")
        reg = AgentRegistry()
        reg.register(target)
        ctx = _make_ctx("original")
        policy = CollaborationPolicy()

        inject_collaborate_fn(ctx, "conversation", reg.get, policy)
        fn = ctx.extra[COLLABORATE_FN_KEY]
        fn("knowledge", sub_query="refined")

        self.assertIn("refined", target.execute_calls)


# ===========================================================================
# Coordinator integration tests
# ===========================================================================

class TestCoordinatorCollaboration(unittest.TestCase):
    """Test that Coordinator injects collaborate_fn for agents."""

    def test_route_injects_callback(self):
        """Coordinator.route() injects collaborate_fn before running."""
        received_ctx = []

        class _CtxCapture(AgentContract):
            @property
            def name(self):
                return "capturer"

            @property
            def capability(self):
                return AgentCapability(domains=("test",), priority=1)

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                received_ctx.append(dict(ctx.extra))
                return AgentResult.success("ok")

        reg = AgentRegistry()
        reg.register(_CtxCapture())
        coord = Coordinator(reg)
        ctx = _make_ctx()

        coord.route(ctx)

        self.assertTrue(len(received_ctx) > 0)
        self.assertIn(COLLABORATE_FN_KEY, received_ctx[0])

    def test_agent_collaborates_via_coordinator(self):
        """An agent can use collaborate_fn to call another agent."""
        # conversation→knowledge is an allowed flow
        knowledge = _StubAgent(
            "knowledge", response_body="KB answer", confidence=0.95,
        )
        conversation = _CollaboratingAgent(
            "conversation", "knowledge",
            domains=("conversation",), priority=1,
            sub_query="what are Belgian tax rules?",
        )

        reg = AgentRegistry()
        reg.register(knowledge)
        reg.register(conversation)

        coord = Coordinator(reg)
        ctx = _make_ctx("tell me about taxes")

        result = coord.route(ctx)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("KB answer", result.body)
        self.assertEqual(conversation.collab_result.status, AgentStatus.SUCCESS)

    def test_agent_denied_collaboration(self):
        """An agent's collaboration request is denied for unlisted flows."""
        # workflow→knowledge is NOT in the allowed flows
        knowledge = _StubAgent("knowledge", response_body="KB answer")
        workflow = _CollaboratingAgent(
            "workflow", "knowledge",
            domains=("workflow",), priority=1,
        )

        reg = AgentRegistry()
        reg.register(knowledge)
        reg.register(workflow)

        coord = Coordinator(reg)
        ctx = _make_ctx("test")

        result = coord.route(ctx)

        # The agent should still return SUCCESS but with 'denied' in body
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("denied", result.body)

    def test_sequential_route_injects_callback(self):
        """route_sequential() injects collaborate_fn for each agent."""
        captured = []

        class _Capture(AgentContract):
            def __init__(self, agent_name):
                self._name = agent_name

            @property
            def name(self):
                return self._name

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                captured.append(
                    (self._name, COLLABORATE_FN_KEY in ctx.extra)
                )
                return AgentResult.success(f"{self._name} done")

        reg = AgentRegistry()
        reg.register(_Capture("conversation"))
        reg.register(_Capture("knowledge"))
        coord = Coordinator(reg)
        ctx = _make_ctx()

        coord.route_sequential(ctx, ["conversation", "knowledge"])

        self.assertEqual(len(captured), 2)
        self.assertTrue(all(has_fn for _, has_fn in captured))

    def test_route_multi_injects_callback(self):
        """route_multi() injects collaborate_fn for each agent."""
        captured = []

        class _Capture(AgentContract):
            def __init__(self, agent_name):
                self._name = agent_name

            @property
            def name(self):
                return self._name

            @property
            def capability(self):
                return AgentCapability(domains=("test",), priority=10)

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                captured.append(COLLABORATE_FN_KEY in ctx.extra)
                return AgentResult.success(f"{self._name} done",
                                            confidence=0.7)

        reg = AgentRegistry()
        reg.register(_Capture("a"))
        reg.register(_Capture("b"))
        coord = Coordinator(reg)
        ctx = _make_ctx()

        coord.route_multi(ctx)

        self.assertTrue(all(captured))

    def test_chained_collaboration_depth_limit(self):
        """Chained collaboration stops at the depth limit."""
        # A collaborating agent that recursively tries to collaborate
        class _RecursiveAgent(AgentContract):
            def __init__(self, agent_name, target):
                self._name = agent_name
                self._target = target
                self.collab_results = []

            @property
            def name(self):
                return self._name

            @property
            def capability(self):
                return AgentCapability(domains=(self._name,), priority=1)

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                fn = ctx.extra.get(COLLABORATE_FN_KEY)
                if fn:
                    r = fn(self._target)
                    self.collab_results.append(r)
                    if r.status == AgentStatus.DECLINED:
                        return AgentResult.success(
                            f"chain stopped: {r.body}",
                        )
                    return AgentResult.success(
                        f"chained: {r.body}",
                    )
                return AgentResult.success("no collab fn")

        # Allow a→b and b→a to test cycle prevention
        # But also test depth: conversation→knowledge
        knowledge = _StubAgent("knowledge", response_body="deep answer")
        conversation = _RecursiveAgent("conversation", "knowledge")

        reg = AgentRegistry()
        reg.register(knowledge)
        reg.register(conversation)

        policy = CollaborationPolicy(max_depth=1)
        coord = Coordinator(reg, collaboration_policy=policy)
        ctx = _make_ctx("test")

        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("deep answer", result.body)

    def test_no_arbitrary_recursive_calling(self):
        """Agents cannot call themselves recursively."""
        class _SelfCaller(AgentContract):
            def __init__(self):
                self.collab_result = None

            @property
            def name(self):
                return "conversation"

            @property
            def capability(self):
                return AgentCapability(domains=("conversation",), priority=1)

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                fn = ctx.extra.get(COLLABORATE_FN_KEY)
                if fn:
                    self.collab_result = fn("conversation")
                return AgentResult.success("tried self-call")

        # conversation→conversation is not in ALLOWED_FLOWS
        reg = AgentRegistry()
        caller = _SelfCaller()
        reg.register(caller)
        coord = Coordinator(reg)
        ctx = _make_ctx("test")

        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        # Self-call should be DECLINED
        self.assertIsNotNone(caller.collab_result)
        self.assertEqual(caller.collab_result.status, AgentStatus.DECLINED)

    def test_custom_policy_on_coordinator(self):
        """Coordinator uses the provided CollaborationPolicy."""
        # Allow ONLY workflow→memory
        custom_policy = CollaborationPolicy(
            allowed_flows=frozenset({("workflow", "memory")}),
        )
        memory = _StubAgent("memory", response_body="memory result")
        workflow = _CollaboratingAgent(
            "workflow", "memory",
            domains=("workflow",), priority=1,
        )

        reg = AgentRegistry()
        reg.register(memory)
        reg.register(workflow)

        coord = Coordinator(reg, collaboration_policy=custom_policy)
        ctx = _make_ctx("list my tasks")

        result = coord.route(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("memory result", result.body)


# ===========================================================================
# Allowed flows coverage tests
# ===========================================================================

class TestAllowedFlowsCoverage(unittest.TestCase):
    """Test each of the four sanctioned collaboration flows end-to-end."""

    def _run_flow(self, source_name, target_name, target_body="target ok"):
        target = _StubAgent(target_name, response_body=target_body)
        source = _CollaboratingAgent(
            source_name, target_name,
            domains=(source_name,), priority=1,
        )
        reg = AgentRegistry()
        reg.register(target)
        reg.register(source)
        coord = Coordinator(reg)
        ctx = _make_ctx(f"{source_name} asks {target_name}")
        result = coord.route(ctx)
        return result, source.collab_result

    def test_conversation_to_knowledge(self):
        result, collab = self._run_flow("conversation", "knowledge",
                                         "KB answer")
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(collab.status, AgentStatus.SUCCESS)
        self.assertIn("KB answer", result.body)

    def test_profile_to_knowledge(self):
        result, collab = self._run_flow("profile", "knowledge",
                                         "KB profile answer")
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(collab.status, AgentStatus.SUCCESS)
        self.assertIn("KB profile answer", result.body)

    def test_memory_to_knowledge(self):
        result, collab = self._run_flow("memory", "knowledge",
                                         "KB memory answer")
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(collab.status, AgentStatus.SUCCESS)
        self.assertIn("KB memory answer", result.body)

    def test_workflow_to_memory(self):
        result, collab = self._run_flow("workflow", "memory",
                                         "memory info")
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertEqual(collab.status, AgentStatus.SUCCESS)
        self.assertIn("memory info", result.body)


# ===========================================================================
# Edge case tests
# ===========================================================================

class TestCollaborationEdgeCases(unittest.TestCase):
    """Edge cases and safety checks."""

    def test_default_policy_exactly_fifteen_flows(self):
        """ALLOWED_FLOWS contains exactly the fifteen sanctioned pairs."""
        expected = {
            ("conversation", "knowledge"),
            ("profile", "knowledge"),
            ("memory", "knowledge"),
            ("workflow", "memory"),
            ("smart_home", "memory"),
            ("network", "knowledge"),
            ("network", "safety"),
            ("safety", "smart_home"),
            ("safety", "network"),
            ("care", "safety"),
            ("care", "memory"),
            ("privacy", "memory"),
            ("health", "care"),
            ("automation", "smart_home"),
            ("automation", "network"),
        }
        self.assertEqual(ALLOWED_FLOWS, expected)

    def test_max_depth_default_is_two(self):
        """MAX_COLLABORATION_DEPTH is 2."""
        self.assertEqual(MAX_COLLABORATION_DEPTH, 2)

    def test_collaborate_fn_key_is_string(self):
        """COLLABORATE_FN_KEY is a stable string constant."""
        self.assertIsInstance(COLLABORATE_FN_KEY, str)
        self.assertEqual(COLLABORATE_FN_KEY, "_collaborate_fn")

    def test_empty_registry_collaboration(self):
        """Collaboration with an empty registry returns DECLINED."""
        reg = AgentRegistry()
        policy = CollaborationPolicy()
        ctx = _make_ctx()

        result = collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
        )
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_double_inject_replaces_callback(self):
        """Injecting again replaces the previous callback."""
        ctx = _make_ctx()
        policy = CollaborationPolicy()
        reg = AgentRegistry()

        inject_collaborate_fn(ctx, "conversation", reg.get, policy)
        fn1 = ctx.extra[COLLABORATE_FN_KEY]

        inject_collaborate_fn(ctx, "profile", reg.get, policy)
        fn2 = ctx.extra[COLLABORATE_FN_KEY]

        self.assertIsNot(fn1, fn2)

    def test_collaborate_preserves_language(self):
        """Sub-context preserves the language from the original context."""
        languages = []

        class _LangRecorder(AgentContract):
            @property
            def name(self):
                return "knowledge"

            def can_handle(self, ctx):
                return True

            def execute(self, ctx, plan=None):
                languages.append(ctx.language)
                return AgentResult.success("ok")

        reg = AgentRegistry()
        reg.register(_LangRecorder())
        policy = CollaborationPolicy()
        ctx = AgentContext(
            user_text="test", normalized_query="test", language="dutch",
        )

        collaborate("conversation", "knowledge", ctx, reg.get, policy)
        self.assertEqual(languages, ["dutch"])

    def test_sub_query_does_not_mutate_original(self):
        """Using sub_query does not alter the original context."""
        target = _StubAgent("knowledge")
        reg = AgentRegistry()
        reg.register(target)
        policy = CollaborationPolicy()
        ctx = _make_ctx("original text")

        collaborate(
            "conversation", "knowledge", ctx,
            reg.get, policy,
            sub_query="different text",
        )
        self.assertEqual(ctx.user_text, "original text")


if __name__ == "__main__":
    unittest.main()
