"""Tests for SmartHomeAgent — the smart-home domain agent wrapper."""

import unittest
from unittest.mock import MagicMock

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.smart_home_agent import SmartHomeAgent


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


def _make_agent(**overrides) -> SmartHomeAgent:
    """Create a SmartHomeAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"smart_home_enabled": True},
        audit_fn=lambda *a, **kw: None,
        device_control_fn=lambda text, action, data: f"Done: {action}",
        device_status_fn=lambda text: "Device is on.",
        device_list_fn=lambda: [{"name": "Living room light"}, {"name": "Thermostat"}],
        routine_run_fn=lambda text: "Routine executed.",
        routine_create_fn=lambda text, steps: "Routine created.",
        routine_list_fn=lambda: [{"name": "goodnight"}, {"name": "morning"}],
        routine_delete_fn=lambda text: "Routine deleted.",
    )
    defaults.update(overrides)
    return SmartHomeAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestSmartHomeAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "smart_home")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("smart_home", cap.domains)
        self.assertIn("devices", cap.domains)
        self.assertIn("routines", cap.domains)

    def test_capability_priority(self):
        agent = _make_agent()
        self.assertEqual(agent.capability.priority, 8)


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

    # -- English keywords --
    def test_turn_on_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("turn on the lights")))

    def test_turn_off_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("turn off the lights")))

    def test_switch_on_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("switch on the bedroom light")))

    def test_set_temperature_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("set thermostat to 21")))

    def test_lock_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("lock the front door")))

    def test_unlock_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("unlock the back door")))

    def test_run_routine_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("run routine goodnight")))

    def test_list_routines_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("list my routines")))

    def test_device_status_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("is the thermostat on?")))

    def test_devices_keyword_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("show me my devices")))

    # -- Dutch keywords --
    def test_dutch_zet_aan_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("zet aan het licht")))

    def test_dutch_zet_uit_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("zet uit de lamp")))

    def test_dutch_thermostaat_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("stel temperatuur in op 20")))

    # -- French keywords --
    def test_french_allume_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("allume la lumière")))

    def test_french_eteins_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("éteins la lampe")))

    # -- Reject prefixes --
    def test_remember_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("remember to turn on the light")))

    def test_add_task_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("add task turn on lights")))

    def test_search_web_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("search the web for smart home")))

    def test_what_is_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is a smart home?")))

    def test_unrelated_query_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is 2+2?")))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning phase — action selection."""

    def test_plan_device_on(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("turn on the kitchen light"))
        self.assertIn("device_on", plan)

    def test_plan_device_off(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("turn off the bedroom light"))
        self.assertIn("device_off", plan)

    def test_plan_set_temperature(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("set thermostat to 22"))
        self.assertIn("set_temperature", plan)

    def test_plan_lock(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("lock the front door"))
        self.assertIn("lock", plan)

    def test_plan_unlock(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("unlock the garage"))
        self.assertIn("unlock", plan)

    def test_plan_routine_run(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("run routine goodnight"))
        self.assertIn("routine_run", plan)

    def test_plan_routine_create(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("create routine morning"))
        self.assertIn("routine_create", plan)

    def test_plan_routine_list(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("list routines"))
        self.assertIn("routine_list", plan)

    def test_plan_routine_delete(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("delete routine test"))
        self.assertIn("routine_delete", plan)

    def test_plan_device_list(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("show devices"))
        self.assertIn("device_list", plan)

    def test_plan_device_status(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("is the light on?"))
        self.assertIn("device_status", plan)

    def test_plan_none_for_unrecognized(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("random text about devices"))
        self.assertIsNone(plan)

    def test_plan_dutch_turn_on(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("zet aan het licht"))
        self.assertIn("device_on", plan)

    def test_plan_french_turn_off(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("éteins la lumière"))
        self.assertIn("device_off", plan)


# ---------------------------------------------------------------------------
# execute — device control
# ---------------------------------------------------------------------------

class TestExecuteDeviceControl(unittest.TestCase):

    def test_device_on_success(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("turn on the light"), {"device_on": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: on", result.body)
        self.assertIn("smart-home-control", result.sources)

    def test_device_off_success(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("turn off the light"), {"device_off": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: off", result.body)

    def test_set_temperature_success(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("set thermostat to 22"),
                               {"set_temperature": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: set_temperature", result.body)

    def test_lock_success(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("lock the door"), {"lock": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: lock", result.body)

    def test_unlock_success(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("unlock the door"), {"unlock": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: unlock", result.body)

    def test_device_control_error_handled(self):
        def fail_fn(text, action, data):
            raise RuntimeError("Connection lost")
        agent = _make_agent(device_control_fn=fail_fn)
        result = agent.execute(_make_ctx("turn on light"), {"device_on": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Failed", result.body)

    def test_device_control_not_configured(self):
        agent = _make_agent(device_control_fn=None)
        result = agent.execute(_make_ctx("turn on light"), {"device_on": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("not configured", result.body)

    def test_no_plan_returns_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("something"), None)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_empty_plan_returns_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("something"), {})
        self.assertEqual(result.status, AgentStatus.DECLINED)


# ---------------------------------------------------------------------------
# execute — routines
# ---------------------------------------------------------------------------

class TestExecuteRoutines(unittest.TestCase):

    def test_routine_run(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("run routine goodnight"),
                               {"routine_run": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Routine executed", result.body)
        self.assertIn("routines", result.sources)

    def test_routine_create(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("create routine morning"),
                               {"routine_create": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Routine created", result.body)

    def test_routine_list(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("list routines"),
                               {"routine_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("goodnight", result.body)
        self.assertIn("morning", result.body)

    def test_routine_list_empty(self):
        agent = _make_agent(routine_list_fn=lambda: [])
        result = agent.execute(_make_ctx("list routines"),
                               {"routine_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("No routines", result.body)

    def test_routine_delete(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("delete routine test"),
                               {"routine_delete": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Routine deleted", result.body)

    def test_routine_run_error_handled(self):
        def fail_fn(text):
            raise RuntimeError("Routine not found")
        agent = _make_agent(routine_run_fn=fail_fn)
        result = agent.execute(_make_ctx("run routine test"),
                               {"routine_run": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Failed", result.body)

    def test_routine_not_configured(self):
        agent = _make_agent(routine_run_fn=None)
        result = agent.execute(_make_ctx("run routine test"),
                               {"routine_run": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("not configured", result.body)


# ---------------------------------------------------------------------------
# execute — device listing & status
# ---------------------------------------------------------------------------

class TestExecuteDeviceInfo(unittest.TestCase):

    def test_device_list(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("show devices"),
                               {"device_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Living room light", result.body)
        self.assertIn("Thermostat", result.body)

    def test_device_list_empty(self):
        agent = _make_agent(device_list_fn=lambda: [])
        result = agent.execute(_make_ctx("show devices"),
                               {"device_list": True})
        self.assertIn("No devices", result.body)

    def test_device_list_not_configured(self):
        agent = _make_agent(device_list_fn=None)
        result = agent.execute(_make_ctx("show devices"),
                               {"device_list": True})
        self.assertIn("not configured", result.body)

    def test_device_status(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("is the light on?"),
                               {"device_status": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Device is on", result.body)

    def test_device_status_not_configured(self):
        agent = _make_agent(device_status_fn=None)
        result = agent.execute(_make_ctx("is the light on?"),
                               {"device_status": True})
        self.assertIn("not configured", result.body)


# ---------------------------------------------------------------------------
# run (full lifecycle)
# ---------------------------------------------------------------------------

class TestFullLifecycle(unittest.TestCase):

    def test_run_turn_on(self):
        agent = _make_agent()
        ctx = _make_ctx("turn on the kitchen light")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Done: on", result.body)

    def test_run_declined_for_unrelated(self):
        agent = _make_agent()
        ctx = _make_ctx("what time is it?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_routine_list_lifecycle(self):
        agent = _make_agent()
        ctx = _make_ctx("list my routines")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("goodnight", result.body)


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------

class TestAudit(unittest.TestCase):

    def test_audit_called_on_success(self):
        audit = MagicMock()
        agent = _make_agent(audit_fn=audit)
        agent.execute(_make_ctx("turn on the light"), {"device_on": True})
        audit.assert_called_once()
        call_args = audit.call_args
        self.assertEqual(call_args[0][0], "smart_home_agent_action")


if __name__ == "__main__":
    unittest.main()
