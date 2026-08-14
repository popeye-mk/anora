"""Tests for F4.1 — Internet connectivity monitoring + graceful offline mode."""

from __future__ import annotations

import threading
import time
from unittest.mock import MagicMock, patch

import pytest

from anora_core.network.connectivity import (
    ConnectivityMonitor,
    ConnectivityStatus,
    WEB_DEPENDENT_SKILLS,
    check_internet,
    is_online,
    is_skill_available,
    set_monitor,
    get_monitor,
)


# ── check_internet ──────────────────────────────────────────────────────

class TestCheckInternet:
    """Tests for the one-shot connectivity check."""

    @patch("anora_core.network.connectivity.socket.socket")
    def test_returns_true_when_reachable(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock
        assert check_internet(timeout=2) is True
        mock_sock.connect.assert_called_once()
        mock_sock.close.assert_called_once()

    @patch("anora_core.network.connectivity.socket.socket")
    @patch("anora_core.network.connectivity.socket.getaddrinfo", side_effect=OSError)
    def test_returns_false_when_unreachable(self, mock_getaddr, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.connect.side_effect = OSError("unreachable")
        mock_socket_cls.return_value = mock_sock
        assert check_internet(timeout=1) is False

    @patch("anora_core.network.connectivity.socket.socket")
    @patch("anora_core.network.connectivity.socket.getaddrinfo")
    def test_dns_fallback_works(self, mock_getaddr, mock_socket_cls):
        """If socket connect fails, DNS resolution fallback should work."""
        mock_sock = MagicMock()
        mock_sock.connect.side_effect = OSError("unreachable")
        mock_socket_cls.return_value = mock_sock
        mock_getaddr.return_value = [("AF_INET", None, None, None, ("1.2.3.4", 80))]
        assert check_internet(timeout=1) is True


# ── ConnectivityMonitor ─────────────────────────────────────────────────

class TestConnectivityMonitor:
    """Tests for the background connectivity monitor."""

    def test_initial_state_is_online(self):
        monitor = ConnectivityMonitor()
        assert monitor.is_online is True

    def test_get_status_returns_snapshot(self):
        monitor = ConnectivityMonitor()
        status = monitor.get_status()
        assert isinstance(status, ConnectivityStatus)
        assert status.online is True

    @patch("anora_core.network.connectivity.check_internet", return_value=False)
    def test_detects_disconnect(self, mock_check):
        speak_cb = MagicMock()
        audit_cb = MagicMock()
        on_offline_cb = MagicMock()

        monitor = ConnectivityMonitor(
            speak_cb=speak_cb,
            audit_cb=audit_cb,
            on_offline_cb=on_offline_cb,
        )
        monitor.check_now()

        assert monitor.is_online is False
        speak_cb.assert_called_once()
        assert "lost" in speak_cb.call_args[0][0].lower()
        audit_cb.assert_called()
        on_offline_cb.assert_called_once()

    @patch("anora_core.network.connectivity.check_internet")
    def test_detects_reconnect(self, mock_check):
        speak_cb = MagicMock()
        audit_cb = MagicMock()
        on_online_cb = MagicMock()

        monitor = ConnectivityMonitor(
            speak_cb=speak_cb,
            audit_cb=audit_cb,
            on_online_cb=on_online_cb,
        )

        # Go offline
        mock_check.return_value = False
        monitor.check_now()
        assert monitor.is_online is False

        # Come back online
        mock_check.return_value = True
        monitor.check_now()
        assert monitor.is_online is True
        on_online_cb.assert_called_once()
        # speak_cb called twice: once for offline, once for online
        assert speak_cb.call_count == 2
        assert "restored" in speak_cb.call_args[0][0].lower()

    @patch("anora_core.network.connectivity.check_internet", return_value=True)
    def test_no_callback_when_state_unchanged(self, mock_check):
        speak_cb = MagicMock()
        monitor = ConnectivityMonitor(speak_cb=speak_cb)
        # Already online, check returns online — no change
        monitor.check_now()
        speak_cb.assert_not_called()

    @patch("anora_core.network.connectivity.check_internet", return_value=True)
    def test_start_and_stop(self, mock_check):
        stop = threading.Event()
        monitor = ConnectivityMonitor(interval=0.1)
        monitor.start(stop_event=stop)
        time.sleep(0.3)
        stop.set()
        assert monitor.is_online is True

    def test_downtime_tracked(self):
        monitor = ConnectivityMonitor()
        # Simulate going offline
        with patch("anora_core.network.connectivity.check_internet", return_value=False):
            monitor.check_now()
        time.sleep(0.1)
        status = monitor.get_status()
        assert status.online is False
        assert status.downtime_seconds > 0


# ── Offline mode helpers ────────────────────────────────────────────────

class TestOfflineMode:
    """Tests for skill availability in offline mode."""

    def test_is_online_true_when_no_monitor(self):
        set_monitor(None)
        assert is_online() is True

    def test_is_online_reflects_monitor_state(self):
        monitor = ConnectivityMonitor()
        set_monitor(monitor)
        assert is_online() is True

        with patch("anora_core.network.connectivity.check_internet", return_value=False):
            monitor.check_now()
        assert is_online() is False

        # Cleanup
        set_monitor(None)

    def test_web_skills_disabled_offline(self):
        monitor = ConnectivityMonitor()
        set_monitor(monitor)
        with patch("anora_core.network.connectivity.check_internet", return_value=False):
            monitor.check_now()

        for skill_name in WEB_DEPENDENT_SKILLS:
            assert is_skill_available(skill_name) is False

        # Cleanup
        set_monitor(None)

    def test_offline_capable_skills_still_work(self):
        monitor = ConnectivityMonitor()
        set_monitor(monitor)
        with patch("anora_core.network.connectivity.check_internet", return_value=False):
            monitor.check_now()

        # These should still work offline
        assert is_skill_available("lights_on") is True
        assert is_skill_available("medication_add") is True
        assert is_skill_available("emergency_gas") is True
        assert is_skill_available("wol") is True

        # Cleanup
        set_monitor(None)

    def test_all_skills_available_online(self):
        set_monitor(None)  # No monitor = assume online
        assert is_skill_available("web_search") is True
        assert is_skill_available("news") is True
        assert is_skill_available("lights_on") is True
