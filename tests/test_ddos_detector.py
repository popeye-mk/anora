"""Tests for anora_core.network.ddos_detector — DDoSDetector (K-bonus.3)."""

import pytest

from anora_core.network.ddos_detector import DDoSAlert, DDoSDetector
from anora_core.network.traffic_monitor import ConnectionInfo


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _conn(remote_ip: str, remote_port: int = 443) -> ConnectionInfo:
    """Shortcut to build a ConnectionInfo with sensible defaults."""
    return ConnectionInfo(
        local_ip="192.168.1.5",
        local_port=49000,
        remote_ip=remote_ip,
        remote_port=remote_port,
        pid=1234,
        process_name="test.exe",
        state="ESTABLISHED",
    )


# ---------------------------------------------------------------------------
# DDoSDetector.check
# ---------------------------------------------------------------------------

class TestDDoSDetectorCheck:
    """Tests for DDoSDetector.check()."""

    def test_no_connections_no_alerts(self):
        det = DDoSDetector(threshold=5)
        assert det.check([]) == []

    def test_below_threshold_no_alert(self):
        det = DDoSDetector(threshold=5)
        conns = [_conn("8.8.8.8") for _ in range(4)]
        alerts = det.check(conns)
        assert alerts == []

    def test_at_threshold_triggers_alert(self):
        det = DDoSDetector(threshold=5)
        conns = [_conn("8.8.8.8") for _ in range(5)]
        alerts = det.check(conns)
        assert len(alerts) == 1
        assert alerts[0].ip == "8.8.8.8"
        assert alerts[0].connection_count == 5
        assert alerts[0].threshold == 5
        assert alerts[0].severity == "critical"

    def test_above_threshold_triggers_alert(self):
        det = DDoSDetector(threshold=3)
        conns = [_conn("1.2.3.4") for _ in range(10)]
        alerts = det.check(conns)
        assert len(alerts) == 1
        assert alerts[0].connection_count == 10

    def test_multiple_ips_only_offender_alerted(self):
        det = DDoSDetector(threshold=5)
        conns = (
            [_conn("8.8.8.8") for _ in range(10)]  # over threshold
            + [_conn("1.1.1.1") for _ in range(2)]  # under threshold
        )
        alerts = det.check(conns)
        assert len(alerts) == 1
        assert alerts[0].ip == "8.8.8.8"

    def test_multiple_offenders(self):
        det = DDoSDetector(threshold=3)
        conns = (
            [_conn("8.8.8.8") for _ in range(5)]
            + [_conn("9.9.9.9") for _ in range(4)]
        )
        alerts = det.check(conns)
        assert len(alerts) == 2
        ips = {a.ip for a in alerts}
        assert ips == {"8.8.8.8", "9.9.9.9"}

    def test_private_ips_ignored(self):
        """Private/loopback IPs should never trigger DDoS alerts."""
        det = DDoSDetector(threshold=2)
        conns = [_conn("192.168.1.100") for _ in range(100)]
        alerts = det.check(conns)
        assert alerts == []

    def test_loopback_ignored(self):
        det = DDoSDetector(threshold=2)
        conns = [_conn("127.0.0.1") for _ in range(100)]
        assert det.check(conns) == []


# ---------------------------------------------------------------------------
# on_alert callback
# ---------------------------------------------------------------------------

class TestDDoSDetectorCallback:
    """Tests for the on_alert callback."""

    def test_callback_fires_on_new_offender(self):
        fired = []
        det = DDoSDetector(threshold=3, on_alert=lambda a: fired.append(a))
        conns = [_conn("8.8.8.8") for _ in range(5)]
        det.check(conns)
        assert len(fired) == 1
        assert fired[0].ip == "8.8.8.8"

    def test_callback_not_repeated_for_same_offender(self):
        """Same IP over threshold on consecutive checks → callback only once."""
        fired = []
        det = DDoSDetector(threshold=3, on_alert=lambda a: fired.append(a))
        conns = [_conn("8.8.8.8") for _ in range(5)]
        det.check(conns)
        det.check(conns)
        det.check(conns)
        assert len(fired) == 1

    def test_callback_fires_again_after_ip_drops_and_returns(self):
        """If IP drops below threshold then comes back, callback fires again."""
        fired = []
        det = DDoSDetector(threshold=3, on_alert=lambda a: fired.append(a))

        # First wave — triggers
        det.check([_conn("8.8.8.8") for _ in range(5)])
        assert len(fired) == 1

        # IP drops off
        det.check([])

        # Second wave — triggers again
        det.check([_conn("8.8.8.8") for _ in range(5)])
        assert len(fired) == 2

    def test_callback_exception_does_not_crash(self):
        """A failing callback should not prevent alerts from being returned."""
        def bad_cb(alert):
            raise RuntimeError("boom")

        det = DDoSDetector(threshold=2, on_alert=bad_cb)
        conns = [_conn("8.8.8.8") for _ in range(5)]
        alerts = det.check(conns)
        assert len(alerts) == 1  # still returns the alert


# ---------------------------------------------------------------------------
# active_offenders property
# ---------------------------------------------------------------------------

class TestActiveOffenders:
    """Tests for DDoSDetector.active_offenders."""

    def test_empty_initially(self):
        det = DDoSDetector(threshold=5)
        assert det.active_offenders == set()

    def test_tracks_offenders(self):
        det = DDoSDetector(threshold=3)
        det.check([_conn("8.8.8.8") for _ in range(5)])
        assert "8.8.8.8" in det.active_offenders

    def test_clears_when_ip_drops(self):
        det = DDoSDetector(threshold=3)
        det.check([_conn("8.8.8.8") for _ in range(5)])
        det.check([])  # no connections
        assert det.active_offenders == set()

    def test_reset(self):
        det = DDoSDetector(threshold=3)
        det.check([_conn("8.8.8.8") for _ in range(5)])
        det.reset()
        assert det.active_offenders == set()


# ---------------------------------------------------------------------------
# get_connection_counts
# ---------------------------------------------------------------------------

class TestConnectionCounts:
    """Tests for DDoSDetector.get_connection_counts."""

    def test_counts_public_ips(self):
        det = DDoSDetector(threshold=100)
        conns = [_conn("8.8.8.8")] * 3 + [_conn("1.1.1.1")] * 2
        counts = det.get_connection_counts(conns)
        assert counts == {"8.8.8.8": 3, "1.1.1.1": 2}

    def test_excludes_private_ips(self):
        det = DDoSDetector(threshold=100)
        conns = [_conn("192.168.1.1")] * 5 + [_conn("8.8.8.8")] * 2
        counts = det.get_connection_counts(conns)
        assert "192.168.1.1" not in counts
        assert counts == {"8.8.8.8": 2}
