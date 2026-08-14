"""Tests for NetworkAgent — the network domain agent wrapper."""

import unittest
from unittest.mock import MagicMock

from anora_core.agents.types import AgentContext, AgentResult, AgentStatus, AgentTrace
from anora_core.agents.base import AgentCapability
from anora_core.agents.network_agent import NetworkAgent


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


def _make_agent(**overrides) -> NetworkAgent:
    """Create a NetworkAgent with safe defaults (no real I/O)."""
    defaults = dict(
        cfg={"network_enabled": True},
        audit_fn=lambda *a, **kw: None,
        network_scan_fn=lambda: [
            {"ip": "192.168.1.10", "mac": "AA:BB:CC:DD:EE:01", "name": "Desktop"},
            {"ip": "192.168.1.11", "mac": "AA:BB:CC:DD:EE:02", "name": "Phone"},
        ],
        known_devices_fn=lambda: [
            {"ip": "192.168.1.10", "name": "Desktop"},
        ],
        block_domain_fn=lambda text: "Domain blocked.",
        unblock_domain_fn=lambda text: "Domain unblocked.",
        dns_stats_fn=lambda: {"total_queries": 1500, "blocked": 320},
        new_device_check_fn=lambda: [
            {"ip": "192.168.1.99", "mac": "FF:FF:FF:00:00:01"},
        ],
    )
    defaults.update(overrides)
    return NetworkAgent(**defaults)


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestNetworkAgentMetadata(unittest.TestCase):
    """Agent name and capability."""

    def test_name(self):
        agent = _make_agent()
        self.assertEqual(agent.name, "network")

    def test_capability_domains(self):
        agent = _make_agent()
        cap = agent.capability
        self.assertIsInstance(cap, AgentCapability)
        self.assertIn("network", cap.domains)
        self.assertIn("dns", cap.domains)
        self.assertIn("devices", cap.domains)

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
    def test_whos_on_network_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("who's on my network?")))

    def test_network_scan_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("run a network scan")))

    def test_block_domain_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("block domain facebook.com")))

    def test_unblock_site_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("unblock site youtube.com")))

    def test_dns_stats_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("show dns stats")))

    def test_blocked_sites_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("how many sites blocked?")))

    def test_new_device_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("any new device on network?")))

    def test_network_status_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("what's the network status?")))

    def test_connected_devices_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("show connected devices")))

    def test_internet_status_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("check internet status")))

    # -- Dutch keywords --
    def test_dutch_netwerk_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("wie zit op mijn netwerk?")))

    def test_dutch_blokkeer_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("blokkeer domein facebook.com")))

    def test_dutch_deblokkeer_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("deblokkeer site youtube.com")))

    def test_dutch_nieuw_apparaat_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("is er een nieuw apparaat?")))

    # -- French keywords --
    def test_french_reseau_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("qui est sur mon réseau?")))

    def test_french_bloquer_accepted(self):
        agent = _make_agent()
        self.assertTrue(agent.can_handle(_make_ctx("bloquer domaine facebook.com")))

    # -- Reject prefixes --
    def test_remember_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("remember the network password")))

    def test_turn_on_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("turn on the network switch")))

    def test_add_task_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("add task check network")))

    def test_play_rejected(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("play network documentary")))

    def test_unrelated_query_declined(self):
        agent = _make_agent()
        self.assertFalse(agent.can_handle(_make_ctx("what is 2+2?")))


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------

class TestPlan(unittest.TestCase):
    """Planning phase — action selection."""

    def test_plan_network_scan(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("who's on my network?"))
        self.assertIn("network_scan", plan)

    def test_plan_device_list(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("show connected devices"))
        self.assertIn("network_device_list", plan)

    def test_plan_block_domain(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("block domain facebook.com"))
        self.assertIn("block_domain", plan)

    def test_plan_unblock_domain(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("unblock site youtube.com"))
        self.assertIn("unblock_domain", plan)

    def test_plan_dns_stats(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("show dns stats"))
        self.assertIn("dns_stats", plan)

    def test_plan_new_devices(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("any new device detected?"))
        self.assertIn("new_device_check", plan)

    def test_plan_network_status(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("network status please"))
        self.assertIn("network_status", plan)

    def test_plan_none_for_unrecognized(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("random text about something"))
        self.assertIsNone(plan)

    def test_plan_dutch_scan(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("wie zit op mijn netwerk?"))
        self.assertIn("network_scan", plan)

    def test_plan_french_scan(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("qui est sur mon réseau?"))
        self.assertIn("network_scan", plan)

    def test_plan_dutch_block(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("blokkeer domein test.com"))
        self.assertIn("block_domain", plan)

    def test_plan_french_unblock(self):
        agent = _make_agent()
        plan = agent.plan(_make_ctx("débloquer site test.com"))
        self.assertIn("unblock_domain", plan)


# ---------------------------------------------------------------------------
# execute — network scan
# ---------------------------------------------------------------------------

class TestExecuteNetworkScan(unittest.TestCase):

    def test_scan_returns_device_count(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("who's on my network"),
                               {"network_scan": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("2 devices", result.body)
        self.assertIn("network-scan", result.sources)

    def test_scan_singular_device(self):
        agent = _make_agent(network_scan_fn=lambda: [{"ip": "192.168.1.10"}])
        result = agent.execute(_make_ctx("network scan"),
                               {"network_scan": True})
        self.assertIn("1 device ", result.body)  # no trailing 's'

    def test_scan_empty(self):
        agent = _make_agent(network_scan_fn=lambda: [])
        result = agent.execute(_make_ctx("network scan"),
                               {"network_scan": True})
        self.assertIn("No devices found", result.body)

    def test_scan_error_handled(self):
        def fail_fn():
            raise RuntimeError("Interface not found")
        agent = _make_agent(network_scan_fn=fail_fn)
        result = agent.execute(_make_ctx("network scan"),
                               {"network_scan": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("failed", result.body)

    def test_scan_not_configured(self):
        agent = _make_agent(network_scan_fn=None)
        result = agent.execute(_make_ctx("network scan"),
                               {"network_scan": True})
        self.assertIn("not configured", result.body)


# ---------------------------------------------------------------------------
# execute — block/unblock domain
# ---------------------------------------------------------------------------

class TestExecuteDNSFiltering(unittest.TestCase):

    def test_block_domain(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("block domain facebook.com"),
                               {"block_domain": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Domain blocked", result.body)
        self.assertIn("dns-filter", result.sources)

    def test_unblock_domain(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("unblock site youtube.com"),
                               {"unblock_domain": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Domain unblocked", result.body)

    def test_block_error_handled(self):
        def fail_fn(text):
            raise RuntimeError("Blocklist write error")
        agent = _make_agent(block_domain_fn=fail_fn)
        result = agent.execute(_make_ctx("block domain test.com"),
                               {"block_domain": True})
        self.assertIn("Failed", result.body)

    def test_block_not_configured(self):
        agent = _make_agent(block_domain_fn=None)
        result = agent.execute(_make_ctx("block domain test.com"),
                               {"block_domain": True})
        self.assertIn("not configured", result.body)


# ---------------------------------------------------------------------------
# execute — DNS stats
# ---------------------------------------------------------------------------

class TestExecuteDNSStats(unittest.TestCase):

    def test_dns_stats(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("dns stats"),
                               {"dns_stats": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("1500 queries", result.body)
        self.assertIn("320 blocked", result.body)
        self.assertIn("dns-stats", result.sources)

    def test_dns_stats_error_handled(self):
        def fail_fn():
            raise RuntimeError("Stats unavailable")
        agent = _make_agent(dns_stats_fn=fail_fn)
        result = agent.execute(_make_ctx("dns stats"),
                               {"dns_stats": True})
        self.assertIn("Failed", result.body)

    def test_dns_stats_not_configured(self):
        agent = _make_agent(dns_stats_fn=None)
        result = agent.execute(_make_ctx("dns stats"),
                               {"dns_stats": True})
        self.assertIn("not configured", result.body)


# ---------------------------------------------------------------------------
# execute — new device check
# ---------------------------------------------------------------------------

class TestExecuteNewDevices(unittest.TestCase):

    def test_new_devices_found(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("any new devices?"),
                               {"new_device_check": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("1 new device", result.body)
        self.assertIn("device-inventory", result.sources)

    def test_no_new_devices(self):
        agent = _make_agent(new_device_check_fn=lambda: [])
        result = agent.execute(_make_ctx("new devices?"),
                               {"new_device_check": True})
        self.assertIn("No new devices", result.body)


# ---------------------------------------------------------------------------
# execute — device list & network status
# ---------------------------------------------------------------------------

class TestExecuteDeviceListAndStatus(unittest.TestCase):

    def test_device_list(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("show network devices"),
                               {"network_device_list": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Desktop", result.body)

    def test_device_list_empty(self):
        agent = _make_agent(known_devices_fn=lambda: [])
        result = agent.execute(_make_ctx("network devices"),
                               {"network_device_list": True})
        self.assertIn("No known devices", result.body)

    def test_device_list_not_configured(self):
        agent = _make_agent(known_devices_fn=None)
        result = agent.execute(_make_ctx("network devices"),
                               {"network_device_list": True})
        self.assertIn("not configured", result.body)

    def test_network_status(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("network status"),
                               {"network_status": True})
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("operational", result.body)


# ---------------------------------------------------------------------------
# execute — edge cases
# ---------------------------------------------------------------------------

class TestExecuteEdgeCases(unittest.TestCase):

    def test_no_plan_returns_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("something"), None)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_empty_plan_returns_declined(self):
        agent = _make_agent()
        result = agent.execute(_make_ctx("something"), {})
        self.assertEqual(result.status, AgentStatus.DECLINED)


# ---------------------------------------------------------------------------
# run (full lifecycle)
# ---------------------------------------------------------------------------

class TestFullLifecycle(unittest.TestCase):

    def test_run_network_scan(self):
        agent = _make_agent()
        ctx = _make_ctx("who's on my network?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("2 devices", result.body)

    def test_run_declined_for_unrelated(self):
        agent = _make_agent()
        ctx = _make_ctx("what time is it?")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.DECLINED)

    def test_run_block_domain_lifecycle(self):
        agent = _make_agent()
        ctx = _make_ctx("block domain facebook.com")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("Domain blocked", result.body)

    def test_run_dns_stats_lifecycle(self):
        agent = _make_agent()
        ctx = _make_ctx("show dns statistics")
        result = agent.run(ctx)
        self.assertEqual(result.status, AgentStatus.SUCCESS)
        self.assertIn("1500", result.body)


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------

class TestAudit(unittest.TestCase):

    def test_audit_called_on_success(self):
        audit = MagicMock()
        agent = _make_agent(audit_fn=audit)
        agent.execute(_make_ctx("block domain test.com"),
                      {"block_domain": True})
        audit.assert_called_once()
        call_args = audit.call_args
        self.assertEqual(call_args[0][0], "network_agent_action")


if __name__ == "__main__":
    unittest.main()
