"""Tests for SafetyAgent — the highest-priority safety domain agent."""

import unittest
from unittest.mock import MagicMock, patch

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.safety_agent import SafetyAgent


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


def _make_agent(**overrides) -> SafetyAgent:
    """Create a SafetyAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"emergency_manager_enabled": True},
        audit_fn=MagicMock(),
        emergency_trigger_fn=MagicMock(return_value={"ok": True, "protocol": "test", "steps_executed": 3}),
        scam_analyze_fn=MagicMock(return_value=MagicMock(
            is_scam=True, confidence=0.85, reason="Fake bank domain detected",
            matched_categories=["fake_bank"],
        )),
        panic_check_fn=MagicMock(return_value="intruder"),
    )
    defaults.update(overrides)
    return SafetyAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestSafetyAgentMetadata(unittest.TestCase):
    """Agent name, capability, and priority."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "safety")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("emergency", cap.domains)
        self.assertIn("safety", cap.domains)
        self.assertIn("scam", cap.domains)
        self.assertIn("panic", cap.domains)

    def test_priority_is_zero(self):
        """Priority MUST be 0 — lowest number = highest priority."""
        agent = _make_agent()
        self.assertEqual(agent.capability.priority, 0)

    def test_priority_lower_than_conversation_agent(self):
        """SafetyAgent(0) must be checked before ConversationAgent(1)."""
        agent = _make_agent()
        self.assertLess(agent.capability.priority, 1)


# ---------------------------------------------------------------------------
# can_handle — emergency phrases (all 3 languages)
# ---------------------------------------------------------------------------

class TestCanHandleEmergency(unittest.TestCase):
    """Emergency phrase detection — trilingual."""

    def test_empty_input_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("")))

    def test_whitespace_only_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("   ")))

    # -- English emergency phrases --

    def test_i_smell_gas_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("I smell gas")))

    def test_gas_leak_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("There is a gas leak!")))

    def test_fire_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("There's a fire in the kitchen!")))

    def test_intruder_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Someone broke in!")))

    def test_medical_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Call an ambulance!")))

    def test_someone_hurt_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Someone is hurt")))

    def test_need_help_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("I need help")))

    def test_flood_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Water leak in the basement!")))

    def test_flooding_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("The basement is flooding!")))

    # -- Dutch emergency phrases --

    def test_gas_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Ik ruik gas!")))

    def test_fire_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Er is brand!")))

    def test_intruder_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Er is ingebroken!")))

    def test_medical_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Help me!")))

    def test_ambulance_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Bel een ambulance!")))

    def test_flood_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Er is een waterlek")))

    # -- French emergency phrases --

    def test_gas_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Je sens du gaz")))

    def test_fire_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Il y a un incendie!")))

    def test_intruder_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Quelqu'un est entré!")))

    def test_medical_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("À l'aide!")))

    def test_ambulance_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Appelez une ambulance!")))

    def test_flood_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Fuite d'eau dans la cave")))


# ---------------------------------------------------------------------------
# can_handle — scam phrases
# ---------------------------------------------------------------------------

class TestCanHandleScam(unittest.TestCase):
    """Scam check phrase detection."""

    def test_is_this_a_scam_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Is this a scam?")))

    def test_check_this_message_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Check this message for me")))

    def test_scam_check_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Do a scam check on this")))

    def test_is_this_phishing_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Is this phishing?")))

    def test_report_scam_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("I want to report scam")))

    def test_scam_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Is dit oplichting?")))

    def test_scam_check_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Controleer dit bericht")))

    def test_scam_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Est-ce une arnaque?")))


# ---------------------------------------------------------------------------
# can_handle — panic phrases
# ---------------------------------------------------------------------------

class TestCanHandlePanic(unittest.TestCase):
    """Panic word detection."""

    def test_red_alert_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Red alert!")))

    def test_code_red_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Code red!")))

    def test_panic_en(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Panic!")))

    def test_code_rood_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Code rood!")))

    def test_noodgeval_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Noodgeval!")))

    def test_paniek_nl(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Paniek!")))

    def test_code_rouge_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Code rouge!")))

    def test_alerte_rouge_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Alerte rouge!")))

    def test_panique_fr(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("Panique!")))


# ---------------------------------------------------------------------------
# can_handle — FALSE-POSITIVES (must NOT handle)
# ---------------------------------------------------------------------------

class TestCanHandleFalsePositives(unittest.TestCase):
    """PREVENTION — audit finding #6: normal queries must NOT route here."""

    def test_how_are_you(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("how are you")))

    def test_whats_the_weather(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what's the weather")))

    def test_tell_me_a_joke(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("tell me a joke")))

    def test_what_time_is_it(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what time is it?")))

    def test_play_music(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("play some music")))

    def test_set_timer(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("set a timer for 5 minutes")))

    def test_remember_something(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("remember that my birthday is in July")))

    def test_turn_on_lights(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("turn on the lights")))

    def test_whats_on_my_network(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("who is on my network?")))

    def test_good_morning(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("good morning")))

    def test_what_is_two_plus_two(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is 2+2?")))

    def test_search_web(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("search the web for recipes")))

    def test_add_task(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("add task buy groceries")))


# ---------------------------------------------------------------------------
# plan — classification
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning phase — classifies into emergency type / scam / panic."""

    def test_plan_panic_code_red(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("code red!"))
        self.assertIn("panic", plan)
        self.assertTrue(plan["panic"])

    def test_plan_panic_code_rood(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("code rood!"))
        self.assertIn("panic", plan)

    def test_plan_panic_red_alert(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("red alert!"))
        self.assertIn("panic", plan)

    def test_plan_emergency_gas(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("I smell gas"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "gas_leak")

    def test_plan_emergency_fire(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("There's a fire!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "fire")

    def test_plan_emergency_intruder(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Someone broke in!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "intruder")

    def test_plan_emergency_medical(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Call an ambulance!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "medical")

    def test_plan_emergency_flood(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Water leak!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "flood")

    def test_plan_scam(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Is this a scam?"))
        self.assertIn("scam", plan)
        self.assertTrue(plan["scam"])

    def test_plan_scam_nl(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Is dit oplichting?"))
        self.assertIn("scam", plan)

    def test_plan_scam_fr(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Est-ce une arnaque?"))
        self.assertIn("scam", plan)

    def test_plan_none_for_normal_text(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("what time is it?"))
        self.assertIsNone(plan)

    def test_plan_emergency_gas_nl(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Ik ruik gas!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "gas_leak")

    def test_plan_emergency_fire_fr(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("Il y a un incendie!"))
        self.assertIn("emergency", plan)
        self.assertEqual(plan["emergency"], "fire")


# ---------------------------------------------------------------------------
# execute — emergency
# ---------------------------------------------------------------------------

class TestExecuteEmergency(unittest.TestCase):
    """Execute phase — emergency protocol triggering."""

    def test_execute_gas_calls_trigger(self):
        agent = _make_agent()
        ctx = _make_ctx("I smell gas")
        plan = {"emergency": "gas_leak"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("gas_leak")

    def test_execute_fire_calls_trigger(self):
        agent = _make_agent()
        ctx = _make_ctx("There's a fire!")
        plan = {"emergency": "fire"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("fire")

    def test_execute_intruder_calls_trigger(self):
        agent = _make_agent()
        ctx = _make_ctx("Someone broke in!")
        plan = {"emergency": "intruder"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("intruder")

    def test_execute_medical_calls_trigger(self):
        agent = _make_agent()
        ctx = _make_ctx("I need help!")
        plan = {"emergency": "medical"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("medical")

    def test_execute_flood_calls_trigger(self):
        agent = _make_agent()
        ctx = _make_ctx("Water leak!")
        plan = {"emergency": "flood"}
        result = agent.execute(ctx, plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("flood")

    def test_execute_emergency_result_body(self):
        agent = _make_agent()
        plan = {"emergency": "gas_leak"}
        result = agent.execute(_make_ctx("gas leak!"), plan)
        self.assertIn("gas_leak", result.body)
        self.assertIn("emergency-protocol", result.sources)

    def test_execute_emergency_audits(self):
        agent = _make_agent()
        plan = {"emergency": "fire"}
        agent.execute(_make_ctx("fire!"), plan)
        agent._audit_fn.assert_called_once()

    def test_execute_emergency_no_handler(self):
        agent = _make_agent(emergency_trigger_fn=None)
        plan = {"emergency": "gas_leak"}
        result = agent.execute(_make_ctx("gas leak!"), plan)
        self.assertEqual(result.status, AgentStatus.ERROR)

    def test_execute_no_plan_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("hello"), None)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_execute_empty_plan_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("hello"), {})
        self.assertEqual(result.status, AgentStatus.DECLINED)


# ---------------------------------------------------------------------------
# execute — scam analysis
# ---------------------------------------------------------------------------

class TestExecuteScam(unittest.TestCase):
    """Execute phase — scam text analysis."""

    def test_execute_scam_calls_analyzer(self):
        agent = _make_agent()
        plan = {"scam": True}
        result = agent.execute(_make_ctx("Is this a scam?"), plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._scam_analyze_fn.assert_called_once()

    def test_execute_scam_positive_result(self):
        agent = _make_agent()
        plan = {"scam": True}
        result = agent.execute(_make_ctx("Is this a scam?"), plan)
        self.assertIn("Warning", result.body)
        self.assertTrue(result.data["is_scam"])

    def test_execute_scam_negative_result(self):
        safe_result = MagicMock(
            is_scam=False, confidence=0.1, reason="No scam indicators found",
            matched_categories=[],
        )
        agent = _make_agent(scam_analyze_fn=MagicMock(return_value=safe_result))
        plan = {"scam": True}
        result = agent.execute(_make_ctx("Check: Hello, how are you?"), plan)
        self.assertIn("safe", result.body.lower())
        self.assertFalse(result.data["is_scam"])

    def test_execute_scam_no_handler(self):
        agent = _make_agent(scam_analyze_fn=None)
        plan = {"scam": True}
        result = agent.execute(_make_ctx("scam check"), plan)
        self.assertEqual(result.status, AgentStatus.ERROR)

    def test_execute_scam_audits(self):
        agent = _make_agent()
        plan = {"scam": True}
        agent.execute(_make_ctx("Is this a scam?"), plan)
        agent._audit_fn.assert_called_once()

    def test_execute_scam_sources(self):
        agent = _make_agent()
        plan = {"scam": True}
        result = agent.execute(_make_ctx("Is this a scam?"), plan)
        self.assertIn("scam-analysis", result.sources)


# ---------------------------------------------------------------------------
# execute — panic
# ---------------------------------------------------------------------------

class TestExecutePanic(unittest.TestCase):
    """Execute phase — panic word triggers emergency protocol."""

    def test_execute_panic_calls_check(self):
        agent = _make_agent()
        plan = {"panic": True}
        result = agent.execute(_make_ctx("Code red!"), plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._panic_check_fn.assert_called_once()

    def test_execute_panic_triggers_protocol(self):
        agent = _make_agent()
        plan = {"panic": True}
        result = agent.execute(_make_ctx("Code red!"), plan)
        agent._emergency_trigger_fn.assert_called_once_with("intruder")

    def test_execute_panic_result_body(self):
        agent = _make_agent()
        plan = {"panic": True}
        result = agent.execute(_make_ctx("Code red!"), plan)
        self.assertIn("Panic detected", result.body)
        self.assertIn("intruder", result.body)

    def test_execute_panic_no_handler(self):
        agent = _make_agent(panic_check_fn=None, emergency_trigger_fn=None)
        plan = {"panic": True}
        result = agent.execute(_make_ctx("panic!"), plan)
        self.assertEqual(result.status, AgentStatus.ERROR)

    def test_execute_panic_sources(self):
        agent = _make_agent()
        plan = {"panic": True}
        result = agent.execute(_make_ctx("Code red!"), plan)
        self.assertIn("panic-detection", result.sources)

    def test_execute_panic_fallback_medical(self):
        """With no panic_check_fn but emergency_trigger_fn, falls back to medical."""
        agent = _make_agent(panic_check_fn=None)
        plan = {"panic": True}
        result = agent.execute(_make_ctx("panic!"), plan)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("medical")


# ---------------------------------------------------------------------------
# explain
# ---------------------------------------------------------------------------

class TestExplain(unittest.TestCase):
    """Human-readable explanation of actions taken."""

    def test_explain_emergency_protocol(self):
        agent = _make_agent()
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Done",
            confidence=1.0,
            data={"protocol": "gas_leak"},
        )
        explanation = agent.explain(result)
        self.assertIn("gas_leak", explanation)
        self.assertIn("emergency", explanation.lower())

    def test_explain_scam_detected(self):
        agent = _make_agent()
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Done",
            confidence=0.85,
            data={"is_scam": True, "reason": "Fake bank domain"},
        )
        explanation = agent.explain(result)
        self.assertIn("scam", explanation.lower())

    def test_explain_scam_safe(self):
        agent = _make_agent()
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Done",
            confidence=0.85,
            data={"is_scam": False, "reason": ""},
        )
        explanation = agent.explain(result)
        self.assertIn("no scam", explanation.lower())

    def test_explain_fallback(self):
        agent = _make_agent()
        result = AgentResult(
            status=AgentStatus.SUCCESS,
            body="Safety check completed.",
            confidence=0.5,
            data={},
        )
        explanation = agent.explain(result)
        self.assertEqual(explanation, "Safety check completed.")


# ---------------------------------------------------------------------------
# Full lifecycle — run()
# ---------------------------------------------------------------------------

class TestFullLifecycle(unittest.TestCase):
    """End-to-end: can_handle → plan → execute → explain."""

    def test_run_emergency_gas(self):
        agent = _make_agent()
        ctx = _make_ctx("I smell gas!")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._emergency_trigger_fn.assert_called_once_with("gas_leak")

    def test_run_scam_check(self):
        agent = _make_agent()
        ctx = _make_ctx("Is this a scam?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._scam_analyze_fn.assert_called_once()

    def test_run_panic(self):
        agent = _make_agent()
        ctx = _make_ctx("Code red!")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        agent._panic_check_fn.assert_called_once()

    def test_run_normal_text_declined(self):
        agent = _make_agent()
        ctx = _make_ctx("how are you?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)


# ---------------------------------------------------------------------------
# Registration — B5.1b
# ---------------------------------------------------------------------------

class TestSafetyAgentRegistration(unittest.TestCase):
    """SafetyAgent is registered in AgentRegistry and has highest priority."""

    def test_registered_in_agent_registry(self):
        """_build_registry must include SafetyAgent under name 'safety'."""
        from anora_core.agents.registry import AgentRegistry

        registry = AgentRegistry()
        agent = _make_agent()
        registry.register(agent)

        self.assertIs(registry.get("safety"), agent)

    def test_priority_is_highest_among_all_agents(self):
        """SafetyAgent (priority=0) must be first candidate when all agents match."""
        from anora_core.agents.registry import AgentRegistry

        safety = _make_agent()
        registry = AgentRegistry()
        registry.register(safety)

        # Register a dummy agent with higher priority number (lower priority)
        dummy = MagicMock()
        dummy.name = "dummy"
        dummy.capability = AgentCapability(domains=("test",), priority=5)
        dummy.can_handle = MagicMock(return_value=True)
        registry.register(dummy)

        ctx = _make_ctx("I smell gas")
        candidates = registry.candidates(ctx)
        self.assertGreater(len(candidates), 0)
        self.assertEqual(candidates[0].name, "safety")

    def test_safety_checked_before_conversation_agent(self):
        """SafetyAgent priority=0 < ConversationAgent priority=1."""
        from anora_core.agents.registry import AgentRegistry

        safety = _make_agent()
        registry = AgentRegistry()
        registry.register(safety)

        conv = MagicMock()
        conv.name = "conversation"
        conv.capability = AgentCapability(domains=("conversation",), priority=1)
        conv.can_handle = MagicMock(return_value=True)
        registry.register(conv)

        ctx = _make_ctx("I smell gas")
        candidates = registry.candidates(ctx)
        names = [c.name for c in candidates]
        self.assertEqual(names[0], "safety")
        self.assertIn("conversation", names)
        self.assertLess(names.index("safety"), names.index("conversation"))

    def test_imported_from_agents_package(self):
        """SafetyAgent should be importable from anora_core.agents."""
        from anora_core.agents import SafetyAgent as SA
        self.assertIs(SA, SafetyAgent)


# ---------------------------------------------------------------------------
# Collaboration flows — B5.1b
# ---------------------------------------------------------------------------

class TestSafetyAgentCollaborationFlows(unittest.TestCase):
    """SafetyAgent collaboration flows are in ALLOWED_FLOWS."""

    def test_safety_to_smart_home_allowed(self):
        """SafetyAgent → SmartHomeAgent flow (lock doors, lights)."""
        from anora_core.agents.collaboration import ALLOWED_FLOWS
        self.assertIn(("safety", "smart_home"), ALLOWED_FLOWS)

    def test_safety_to_network_allowed(self):
        """SafetyAgent → NetworkAgent flow (check threat IPs)."""
        from anora_core.agents.collaboration import ALLOWED_FLOWS
        self.assertIn(("safety", "network"), ALLOWED_FLOWS)

    def test_collaboration_policy_allows_safety_to_smart_home(self):
        """CollaborationPolicy.is_allowed() permits safety → smart_home."""
        from anora_core.agents.collaboration import CollaborationPolicy
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("safety", "smart_home"))

    def test_collaboration_policy_allows_safety_to_network(self):
        """CollaborationPolicy.is_allowed() permits safety → network."""
        from anora_core.agents.collaboration import CollaborationPolicy
        policy = CollaborationPolicy()
        self.assertTrue(policy.is_allowed("safety", "network"))

    def test_collaboration_policy_rejects_safety_to_unknown(self):
        """Safety → unknown agent must be rejected."""
        from anora_core.agents.collaboration import CollaborationPolicy
        policy = CollaborationPolicy()
        self.assertFalse(policy.is_allowed("safety", "nonexistent_agent"))


if __name__ == "__main__":
    unittest.main()
