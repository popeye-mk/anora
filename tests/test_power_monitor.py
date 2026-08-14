"""Tests for F4.3 — Power-aware auto-backup (UPS/mains monitoring)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from anora_core.network.power_monitor import (
    PowerMonitor,
    PowerStatus,
    get_battery_status,
    get_power_monitor,
    set_power_monitor,
)


class TestGetBatteryStatus:
    """Tests for the one-shot battery status check."""

    @patch("anora_core.network.power_monitor._check_nut", return_value=None)
    @patch("anora_core.network.power_monitor._check_wmi_battery", return_value=None)
    def test_returns_none_source_when_no_battery(self, mock_wmi, mock_nut):
        status = get_battery_status()
        assert status.source == "none"
        assert status.on_battery is False
        assert status.ac_present is True

    @patch("anora_core.network.power_monitor._check_nut", return_value=None)
    @patch("anora_core.network.power_monitor._check_wmi_battery")
    def test_wmi_battery_detected(self, mock_wmi, mock_nut):
        mock_wmi.return_value = PowerStatus(
            on_battery=False,
            battery_percent=85.0,
            runtime_minutes=None,
            charging=False,
            ac_present=True,
            source="wmi",
        )
        status = get_battery_status()
        assert status.source == "wmi"
        assert status.battery_percent == 85.0
        assert status.on_battery is False

    @patch("anora_core.network.power_monitor._check_wmi_battery", return_value=None)
    @patch("anora_core.network.power_monitor._check_nut")
    def test_nut_ups_detected(self, mock_nut, mock_wmi):
        mock_nut.return_value = PowerStatus(
            on_battery=True,
            battery_percent=60.0,
            runtime_minutes=30.0,
            charging=False,
            ac_present=False,
            source="nut",
        )
        status = get_battery_status()
        assert status.source == "nut"
        assert status.on_battery is True
        assert status.battery_percent == 60.0
        assert status.runtime_minutes == 30.0


class TestPowerMonitor:
    """Tests for the background power monitor."""

    def test_initial_state_not_on_battery(self):
        monitor = PowerMonitor()
        assert monitor.on_battery is False

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_detects_power_loss(self, mock_status):
        mock_status.return_value = PowerStatus(
            on_battery=True,
            battery_percent=90.0,
            runtime_minutes=60.0,
            source="wmi",
        )
        speak_cb = MagicMock()
        audit_cb = MagicMock()
        backup_cb = MagicMock()

        monitor = PowerMonitor(
            speak_cb=speak_cb,
            audit_cb=audit_cb,
            backup_cb=backup_cb,
        )
        monitor.check_now()

        assert monitor.on_battery is True
        speak_cb.assert_called_once()
        assert "battery" in speak_cb.call_args[0][0].lower()
        backup_cb.assert_called_once()
        audit_cb.assert_called()

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_detects_power_restore(self, mock_status):
        speak_cb = MagicMock()
        audit_cb = MagicMock()

        monitor = PowerMonitor(speak_cb=speak_cb, audit_cb=audit_cb)

        # Go on battery
        mock_status.return_value = PowerStatus(
            on_battery=True, battery_percent=80.0, source="wmi",
        )
        monitor.check_now()
        assert monitor.on_battery is True

        # Restore power
        mock_status.return_value = PowerStatus(
            on_battery=False, ac_present=True, source="wmi",
        )
        monitor.check_now()
        assert monitor.on_battery is False
        assert speak_cb.call_count == 2
        assert "restored" in speak_cb.call_args[0][0].lower()

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_low_battery_warning(self, mock_status):
        speak_cb = MagicMock()
        audit_cb = MagicMock()

        monitor = PowerMonitor(
            speak_cb=speak_cb,
            audit_cb=audit_cb,
            low_battery_threshold=20.0,
        )

        # Go on battery at low level
        mock_status.return_value = PowerStatus(
            on_battery=True, battery_percent=15.0, source="wmi",
        )
        monitor.check_now()

        assert monitor.on_battery is True
        # Should have spoken about power loss AND low battery
        assert speak_cb.call_count >= 1

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_critical_battery_triggers_shutdown(self, mock_status):
        speak_cb = MagicMock()
        backup_cb = MagicMock()
        shutdown_cb = MagicMock()

        monitor = PowerMonitor(
            speak_cb=speak_cb,
            backup_cb=backup_cb,
            shutdown_cb=shutdown_cb,
            critical_battery_threshold=5.0,
        )

        # Go on battery at critical level
        mock_status.return_value = PowerStatus(
            on_battery=True, battery_percent=3.0, source="wmi",
        )
        monitor.check_now()

        shutdown_cb.assert_called_once()

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_no_action_when_no_battery_detected(self, mock_status):
        mock_status.return_value = PowerStatus(source="none")
        speak_cb = MagicMock()

        monitor = PowerMonitor(speak_cb=speak_cb)
        monitor.check_now()

        speak_cb.assert_not_called()

    @patch("anora_core.network.power_monitor.get_battery_status")
    def test_backup_triggered_on_power_loss(self, mock_status):
        mock_status.return_value = PowerStatus(
            on_battery=True, battery_percent=80.0, source="wmi",
        )
        backup_cb = MagicMock()
        monitor = PowerMonitor(backup_cb=backup_cb)
        monitor.check_now()
        backup_cb.assert_called_once()

    def test_module_singleton(self):
        monitor = PowerMonitor()
        set_power_monitor(monitor)
        assert get_power_monitor() is monitor
        set_power_monitor(None)
        assert get_power_monitor() is None
