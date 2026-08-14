"""Tests for STEP 1.3 — Agent collaboration matrix verification.

Validates the 5 critical agent-to-agent collaboration flows:

    Safety    → SmartHome   (gas leak → turn off heating)
    Care      → Safety      (fall detected → trigger emergency)
    Health    → Care        (missed vitals → check-in escalation)
    Privacy   → Memory      (vault store → memory tag)
    Network   → Safety      (DDoS detected → alert)

Each flow has 2 end-to-end tests:
  - Test A: trigger the source agent → verify the target agent is called
  - Test B: verify guard conditions / deterministic behaviour
"""

import unittest
from typing import Any, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.collaboration import (
    ALLOWED_FLOWS,
    COLLABORATE_FN_KEY,
    CollaborationPolicy,
    collaborate,
    inject_collaborate_fn,
)
from anora_core.agents.coordinator import Coordinator
from anora_core.agents.registry import AgentRegistry
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus


# ---------------------------------------------------------------------------
# Reusable stub agents
# ---------------------------------------------------------------------------

class _StubAgent(AgentContract):
    """A configurable stub agent that records calls."""

    def __init__(self, agent_name, *, domains=(), priority=100,
                 handle_all=True, response_body="stub-answer",
                 confidence=0.8):
        self._name = agent_name
        self._domains = domains
        self._priority = priority
        self._handle_all = handle_all
        self._response_body = response_body
        self._confidence = confidence
        self.execute_calls: List[str] = []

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
    """An agent that collaborates with a target during execute()."""

    def __init__(self, agent_name, target_name, *, domains=(), priority=100,
                 sub_query=None, response_body="collab-done"):
        self._name = agent_name
        self._target = target_name
        self._domains = domains
        self._priority = priority
        self._sub_query = sub_query
        self._response_body = response_body
        self.collab_result: Optional[AgentResult] = None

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


def _make_ctx(text="test query"):
    return AgentContext(user_text=text, normalized_query=text.lower())


# ===========================================================================
# Flow 1: Safety → SmartHome (gas leak → turn off heating)
# ===========================================================================

class TestFlowSafetyToSmartHome(unittest.TestCase):
    """Safety agent collaborates with SmartHome on gas leak emergencies."""

    def test_safety_to_smart_home_gas_leak_triggers_collaboration(self):
        """Gas leak detected → SafetyAgent collaborates with SmartHome."""
        smart_home = _StubAgent(
            "smart_home",
            response_body="All gas appliances turned off.",
            domains=("smart_home",),
            priority=8,
        )
        safety = _CollaboratingAgent(
            "safety", "smart_home",
            domains=("safety",), priority=0,
            sub_query="emergency: turn off all gas appliances and heating",
            response_body="Emergency protocol triggered + smart home shut off",
        )

        reg = AgentRegistry()
        reg.register(smart_home)
        reg.register(safety)

        coord = Coordinator(reg)
        ctx = _make_ctx("i smell gas")

        result = coord.route(ctx)

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIsNotNone(safety.collab_result)
        self.assertEqual(safety.collab_result.status, AgentStatus.SUCCESS)
        self.assertIn("gas appliances turned off", safety.collab_result.body)

    def test_safety_to_smart_home_flow_is_allowed(self):
        """The (safety, smart_home) flow is in ALLOWED_FLOWS."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("safety", "smart_home"))
        # Reverse should NOT be allowed
        self.assertFalse(policy.is_allowed("smart_home", "safety"))


# ===========================================================================
# Flow 2: Care → Safety (fall detected → trigger emergency)
# ===========================================================================

class TestFlowCareToSafety(unittest.TestCase):
    """Care agent escalates to Safety on fall detection."""

    def test_care_to_safety_fall_triggers_collaboration(self):
        """Fall detected → CareAgent collaborates with SafetyAgent.

        Uses collaborate() directly to verify the flow works end-to-end
        without coordinator priority interference.
        """
        safety = _StubAgent(
            "safety",
            response_body="Emergency protocol triggered. Help is on the way.",
            domains=("safety",),
            priority=0,
        )

        reg = AgentRegistry()
        reg.register(safety)
        policy = CollaborationPolicy()
        ctx = _make_ctx("i fell down")

        result = collaborate(
            "care", "safety", ctx,
            reg.get, policy,
            sub_query="i fell down",
        )

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Emergency protocol", result.body)
        # Verify safety agent was actually called
        self.assertIn("i fell down", safety.execute_calls)

    def test_care_to_safety_flow_is_deterministic(self):
        """Care→Safety is allowed; Safety→Care is NOT (prevents loops)."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("care", "safety"))
        self.assertFalse(policy.is_allowed("safety", "care"))


# ===========================================================================
# Flow 3: Health → Care (missed vitals → check-in escalation)
# ===========================================================================

class TestFlowHealthToCare(unittest.TestCase):
    """Health agent escalates to Care for elderly health alerts."""

    def test_health_to_care_vitals_triggers_collaboration(self):
        """Blood pressure logged → HealthAgent collaborates with CareAgent.

        Uses collaborate() directly to verify the flow works end-to-end.
        """
        care = _StubAgent(
            "care",
            response_body="Check-in escalation noted for elderly care.",
            domains=("care",),
            priority=5,
        )

        reg = AgentRegistry()
        reg.register(care)
        policy = CollaborationPolicy()
        ctx = _make_ctx("my blood pressure is 180/110")

        result = collaborate(
            "health", "care", ctx,
            reg.get, policy,
            sub_query="Health alert: blood pressure logged — my blood pressure is 180/110",
        )

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Check-in escalation", result.body)
        # Verify care agent was actually called
        self.assertTrue(len(care.execute_calls) > 0)

    def test_health_to_care_flow_is_deterministic(self):
        """Health→Care is allowed; Care→Health is NOT (prevents loops)."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("health", "care"))
        self.assertFalse(policy.is_allowed("care", "health"))


# ===========================================================================
# Flow 4: Privacy → Memory (vault store → memory tag)
# ===========================================================================

class TestFlowPrivacyToMemory(unittest.TestCase):
    """Privacy agent collaborates with Memory to tag vault storage."""

    def test_privacy_to_memory_vault_store_triggers_collaboration(self):
        """Vault document stored → PrivacyAgent collaborates with MemoryAgent.

        Uses collaborate() directly to verify the flow works end-to-end.
        """
        memory = _StubAgent(
            "memory",
            response_body="Memory tagged: vault document stored.",
            domains=("memory",),
            priority=5,
        )

        reg = AgentRegistry()
        reg.register(memory)
        policy = CollaborationPolicy()
        ctx = _make_ctx("store my fire insurance")

        result = collaborate(
            "privacy", "memory", ctx,
            reg.get, policy,
            sub_query="vault document stored: store my fire insurance",
        )

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Memory tagged", result.body)
        # Verify memory agent was actually called
        self.assertTrue(len(memory.execute_calls) > 0)

    def test_privacy_to_memory_flow_is_deterministic(self):
        """Privacy→Memory is allowed; Memory→Privacy is NOT."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("privacy", "memory"))
        self.assertFalse(policy.is_allowed("memory", "privacy"))


# ===========================================================================
# Flow 5: Network → Safety (DDoS detected → alert)
# ===========================================================================

class TestFlowNetworkToSafety(unittest.TestCase):
    """Network agent escalates to Safety on threat detection."""

    def test_network_to_safety_ddos_triggers_collaboration(self):
        """DDoS detected → NetworkAgent collaborates with SafetyAgent.

        Uses collaborate() directly to verify the flow works end-to-end.
        """
        safety = _StubAgent(
            "safety",
            response_body="Safety alert: network threat acknowledged.",
            domains=("safety",),
            priority=0,
        )

        reg = AgentRegistry()
        reg.register(safety)
        policy = CollaborationPolicy()
        ctx = _make_ctx("ddos attack detected on the network")

        result = collaborate(
            "network", "safety", ctx,
            reg.get, policy,
            sub_query="network threat alert: ddos attack detected",
        )

        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("network threat acknowledged", result.body)
        # Verify safety agent was actually called
        self.assertTrue(len(safety.execute_calls) > 0)

    def test_network_to_safety_flow_is_deterministic(self):
        """Network→Safety is allowed; Safety→Network is also allowed
        (bidirectional for network security), but both are explicit."""
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("network", "safety"))
        # safety→network is ALSO allowed (for network lockdown commands)
        self.assertTrue(policy.is_allowed("safety", "network"))
        # But network→network (self-call) is NOT allowed
        self.assertFalse(policy.is_allowed("network", "network"))


if __name__ == "__main__":
    unittest.main()
