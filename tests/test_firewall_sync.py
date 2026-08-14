"""Tests for anora_core.network.firewall_sync — FirewallSync (K-bonus.2)."""

import json
import os
import time

import pytest

from anora_core.network.firewall_sync import FirewallSync


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def state_path(tmp_path):
    return str(tmp_path / "firewall_state.json")


@pytest.fixture()
def fw(state_path):
    """FirewallSync in dry_run mode (no real OS commands)."""
    return FirewallSync(state_path=state_path, cooloff_seconds=60, dry_run=True)


# ---------------------------------------------------------------------------
# add_block_rule
# ---------------------------------------------------------------------------

class TestAddBlockRule:
    """Tests for FirewallSync.add_block_rule."""

    def test_add_block_persists(self, fw, state_path):
        """Adding a block rule writes to the state file."""
        assert fw.add_block_rule("8.8.8.8", "test threat") is True
        assert fw.is_blocked("8.8.8.8") is True

        # Verify on disk
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "8.8.8.8" in data
        assert data["8.8.8.8"]["reason"] == "test threat"

    def test_add_block_idempotent(self, fw):
        """Adding the same IP twice returns True without duplicating."""
        fw.add_block_rule("8.8.8.8")
        fw.add_block_rule("8.8.8.8")
        assert fw.blocked_count == 1

    def test_refuses_private_ip(self, fw):
        """Private IPs must not be blocked."""
        assert fw.add_block_rule("192.168.1.1") is False
        assert fw.add_block_rule("10.0.0.1") is False
        assert fw.add_block_rule("172.16.0.1") is False
        assert fw.add_block_rule("127.0.0.1") is False
        assert fw.blocked_count == 0

    def test_refuses_loopback(self, fw):
        assert fw.add_block_rule("127.0.0.1") is False

    def test_max_rules_cap(self, state_path):
        """Cannot exceed MAX_RULES."""
        fw = FirewallSync(state_path=state_path, dry_run=True)
        # Manually fill state to near max
        from anora_core.network.firewall_sync import MAX_RULES
        for i in range(MAX_RULES):
            fw._state[f"99.99.{i // 256}.{i % 256}"] = {
                "rule_name": f"test-{i}",
                "reason": "fill",
                "created_at": "2026-01-01T00:00:00Z",
                "expires_at": time.time() + 9999,
            }
        assert fw.add_block_rule("1.2.3.4") is False


# ---------------------------------------------------------------------------
# remove_block_rule
# ---------------------------------------------------------------------------

class TestRemoveBlockRule:
    """Tests for FirewallSync.remove_block_rule."""

    def test_remove_existing(self, fw, state_path):
        fw.add_block_rule("8.8.8.8")
        assert fw.remove_block_rule("8.8.8.8") is True
        assert fw.is_blocked("8.8.8.8") is False

        # Verify on disk
        with open(state_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "8.8.8.8" not in data

    def test_remove_nonexistent(self, fw):
        assert fw.remove_block_rule("1.2.3.4") is False


# ---------------------------------------------------------------------------
# cleanup_expired (cooloff)
# ---------------------------------------------------------------------------

class TestCleanupExpired:
    """Tests for FirewallSync.cleanup_expired."""

    def test_cooloff_removes_rule_after_expiry(self, state_path):
        """Rules past their cooloff period are auto-removed."""
        fw = FirewallSync(state_path=state_path, cooloff_seconds=1, dry_run=True)
        fw.add_block_rule("8.8.8.8", "test")
        assert fw.is_blocked("8.8.8.8") is True

        # Fast-forward expiry
        fw._state["8.8.8.8"]["expires_at"] = time.time() - 1
        expired = fw.cleanup_expired()
        assert "8.8.8.8" in expired
        assert fw.is_blocked("8.8.8.8") is False

    def test_non_expired_not_removed(self, fw):
        fw.add_block_rule("8.8.8.8")
        expired = fw.cleanup_expired()
        assert expired == []
        assert fw.is_blocked("8.8.8.8") is True


# ---------------------------------------------------------------------------
# list_blocked
# ---------------------------------------------------------------------------

class TestListBlocked:
    """Tests for FirewallSync.list_blocked."""

    def test_list_empty(self, fw):
        assert fw.list_blocked() == []

    def test_list_multiple(self, fw):
        fw.add_block_rule("8.8.8.8", "threat A")
        fw.add_block_rule("1.2.3.4", "threat B")
        items = fw.list_blocked()
        assert len(items) == 2
        ips = {item["ip"] for item in items}
        assert ips == {"8.8.8.8", "1.2.3.4"}


# ---------------------------------------------------------------------------
# Persistence across instances
# ---------------------------------------------------------------------------

class TestPersistenceReload:
    """Verify that a new FirewallSync instance picks up saved state."""

    def test_reload_from_disk(self, state_path):
        fw1 = FirewallSync(state_path=state_path, dry_run=True)
        fw1.add_block_rule("8.8.8.8", "test")

        fw2 = FirewallSync(state_path=state_path, dry_run=True)
        assert fw2.is_blocked("8.8.8.8") is True
        assert fw2.blocked_count == 1


# ---------------------------------------------------------------------------
# Integration: DDoS → Firewall
# ---------------------------------------------------------------------------

class TestDDoSFirewallIntegration:
    """Test DDoSDetector + FirewallSync wired together."""

    def test_ddos_auto_blocks_via_callback(self, state_path):
        from anora_core.network.ddos_detector import DDoSDetector
        from anora_core.network.traffic_monitor import ConnectionInfo

        fw = FirewallSync(state_path=state_path, dry_run=True)
        det = DDoSDetector(
            threshold=3,
            on_alert=lambda alert: fw.add_block_rule(alert.ip, f"DDoS: {alert.connection_count} conns"),
        )

        conns = [
            ConnectionInfo("192.168.1.5", 49000, "8.8.8.8", 443, 1, "x", "ESTABLISHED")
            for _ in range(10)
        ]
        alerts = det.check(conns)
        assert len(alerts) == 1
        assert fw.is_blocked("8.8.8.8") is True
        blocked = fw.list_blocked()
        assert blocked[0]["reason"].startswith("DDoS:")
