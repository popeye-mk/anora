"""Power-aware auto-backup — UPS/mains monitoring (F4.3).

Monitors system power state and triggers emergency backups when
power loss is detected. Supports Windows WMI battery detection
and optional NUT (Network UPS Tools) integration.

Classes
-------
PowerMonitor
    Background thread that monitors power state.

Functions
---------
get_battery_status()
    One-shot battery/UPS status check.
"""

from __future__ import annotations

import logging
import os
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

logger = logging.getLogger(__name__)


@dataclass
class PowerStatus:
    """Snapshot of current power state."""
    on_battery: bool = False
    battery_percent: Optional[float] = None
    runtime_minutes: Optional[float] = None
    charging: bool = False
    ac_present: bool = True
    source: str = "unknown"  # "wmi", "nut", "none"


def get_battery_status() -> PowerStatus:
    """Check current power/battery status.

    Tries Windows WMI first, then falls back to NUT protocol.

    Returns
    -------
    PowerStatus
        Current power state snapshot.
    """
    # Try Windows WMI (works for laptops and some UPS with USB)
    status = _check_wmi_battery()
    if status is not None:
        return status

    # Try NUT (Network UPS Tools)
    status = _check_nut()
    if status is not None:
        return status

    # No battery/UPS detected
    return PowerStatus(
        on_battery=False,
        ac_present=True,
        source="none",
    )


def _check_wmi_battery() -> Optional[PowerStatus]:
    """Check battery via Windows WMI (WMIC or PowerShell)."""
    try:
        # Use PowerShell to query battery status
        result = subprocess.run(
            [
                "powershell", "-NoProfile", "-Command",
                "(Get-CimInstance -ClassName Win32_Battery | "
                "Select-Object EstimatedChargeRemaining, BatteryStatus, "
                "EstimatedRunTime | ConvertTo-Json)",
            ],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None

        import json
        data = json.loads(result.stdout.strip())
        if isinstance(data, list):
            data = data[0] if data else {}
        if not data:
            return None

        charge = data.get("EstimatedChargeRemaining")
        status_code = data.get("BatteryStatus", 0)
        runtime = data.get("EstimatedRunTime")

        # BatteryStatus: 1=discharging, 2=AC, 3=fully charged,
        # 4=low, 5=critical, 6=charging, 7=charging+high,
        # 8=charging+low, 9=charging+critical
        on_battery = status_code in (1, 4, 5)
        charging = status_code in (6, 7, 8, 9)
        ac_present = not on_battery

        return PowerStatus(
            on_battery=on_battery,
            battery_percent=float(charge) if charge is not None else None,
            runtime_minutes=float(runtime) if runtime and runtime != 71582788 else None,
            charging=charging,
            ac_present=ac_present,
            source="wmi",
        )
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError,
            ValueError, KeyError, ImportError):
        return None


def _check_nut(host: str = "localhost", port: int = 3493,
               ups_name: str = "ups") -> Optional[PowerStatus]:
    """Check UPS status via NUT (Network UPS Tools) protocol."""
    import socket
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(3)
        sock.connect((host, port))

        def _query(var: str) -> Optional[str]:
            cmd = f"GET VAR {ups_name} {var}\n"
            sock.sendall(cmd.encode())
            resp = sock.recv(1024).decode().strip()
            if resp.startswith("VAR"):
                # VAR ups battery.charge "100"
                parts = resp.split('"')
                if len(parts) >= 2:
                    return parts[1]
            return None

        charge_str = _query("battery.charge")
        status_str = _query("ups.status")
        runtime_str = _query("battery.runtime")

        sock.sendall(b"LOGOUT\n")
        sock.close()

        if status_str is None:
            return None

        on_battery = "OB" in status_str  # On Battery
        charging = "CHRG" in status_str
        ac_present = "OL" in status_str  # On Line

        charge = float(charge_str) if charge_str else None
        runtime = float(runtime_str) / 60.0 if runtime_str else None  # seconds → minutes

        return PowerStatus(
            on_battery=on_battery,
            battery_percent=charge,
            runtime_minutes=runtime,
            charging=charging,
            ac_present=ac_present,
            source="nut",
        )
    except (OSError, socket.timeout, socket.error, ValueError):
        return None


class PowerMonitor:
    """Background power state monitor with auto-backup on power loss.

    Parameters
    ----------
    interval : float
        Seconds between checks (default 30).
    backup_cb : callable, optional
        Called (no args) to trigger emergency backup.
    speak_cb : callable, optional
        Called with a message string on state change.
    audit_cb : callable, optional
        Called with an audit dict on state change.
    shutdown_cb : callable, optional
        Called when battery is critically low for graceful shutdown.
    low_battery_threshold : float
        Battery percentage below which to warn (default 20).
    critical_battery_threshold : float
        Battery percentage below which to trigger shutdown (default 5).
    """

    def __init__(
        self,
        interval: float = 30.0,
        backup_cb: Optional[Callable[[], Any]] = None,
        speak_cb: Optional[Callable[[str], Any]] = None,
        audit_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
        shutdown_cb: Optional[Callable[[], Any]] = None,
        low_battery_threshold: float = 20.0,
        critical_battery_threshold: float = 5.0,
    ) -> None:
        self._interval = max(10.0, interval)
        self._backup_cb = backup_cb
        self._speak_cb = speak_cb
        self._audit_cb = audit_cb
        self._shutdown_cb = shutdown_cb
        self._low_threshold = low_battery_threshold
        self._critical_threshold = critical_battery_threshold

        self._on_battery = False
        self._backup_triggered = False
        self._low_warned = False
        self._critical_triggered = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._last_status: Optional[PowerStatus] = None

    @property
    def on_battery(self) -> bool:
        """Whether the system is currently on battery power."""
        return self._on_battery

    @property
    def last_status(self) -> Optional[PowerStatus]:
        """Most recent power status reading."""
        return self._last_status

    def start(self, stop_event: Optional[threading.Event] = None) -> None:
        """Start the background monitoring thread."""
        if stop_event is not None:
            self._stop_event = stop_event
        self._thread = threading.Thread(
            target=self._poll_loop,
            daemon=True,
            name="anora-power-monitor",
        )
        self._thread.start()
        logger.info("Power monitor started (interval=%ds)", self._interval)

    def stop(self) -> None:
        """Signal the monitor to stop."""
        self._stop_event.set()

    def check_now(self) -> PowerStatus:
        """Perform an immediate power check and update state."""
        status = get_battery_status()
        self._update_state(status)
        return status

    def _poll_loop(self) -> None:
        """Background polling loop."""
        self.check_now()
        while not self._stop_event.is_set():
            self._stop_event.wait(self._interval)
            if self._stop_event.is_set():
                break
            self.check_now()

    def _update_state(self, status: PowerStatus) -> None:
        """Update internal state and fire callbacks on change."""
        with self._lock:
            self._last_status = status
            prev_on_battery = self._on_battery

            if status.source == "none":
                # No battery/UPS detected — nothing to monitor
                return

            self._on_battery = status.on_battery

            # Transition: AC → Battery
            if status.on_battery and not prev_on_battery:
                logger.warning("Power outage detected — running on battery")
                self._backup_triggered = False
                self._low_warned = False
                self._critical_triggered = False

                if self._audit_cb:
                    try:
                        self._audit_cb({
                            "type": "power_outage_detected",
                            "battery_percent": status.battery_percent,
                            "runtime_minutes": status.runtime_minutes,
                        })
                    except Exception:
                        pass

                if self._speak_cb:
                    try:
                        msg = "Power outage detected. Running on battery."
                        if status.battery_percent is not None:
                            msg += f" Battery at {status.battery_percent:.0f}%."
                        if status.runtime_minutes is not None:
                            msg += f" Estimated {status.runtime_minutes:.0f} minutes remaining."
                        self._speak_cb(msg)
                    except Exception:
                        pass

                # Trigger immediate backup
                if self._backup_cb and not self._backup_triggered:
                    self._backup_triggered = True
                    try:
                        self._backup_cb()
                        logger.info("Emergency backup triggered on power loss")
                        if self._audit_cb:
                            self._audit_cb({"type": "power_emergency_backup_triggered"})
                    except Exception as exc:
                        logger.error("Emergency backup failed: %s", exc)

            # Transition: Battery → AC
            elif not status.on_battery and prev_on_battery:
                logger.info("Power restored — back on AC")
                self._backup_triggered = False
                self._low_warned = False
                self._critical_triggered = False

                if self._audit_cb:
                    try:
                        self._audit_cb({"type": "power_restored"})
                    except Exception:
                        pass

                if self._speak_cb:
                    try:
                        self._speak_cb("Power restored. Back on mains electricity.")
                    except Exception:
                        pass

            # While on battery: check levels
            if status.on_battery and status.battery_percent is not None:
                pct = status.battery_percent

                # Low battery warning
                if pct <= self._low_threshold and not self._low_warned:
                    self._low_warned = True
                    logger.warning("Battery low: %.0f%%", pct)

                    if self._speak_cb:
                        try:
                            self._speak_cb(
                                f"Battery low at {pct:.0f}%. "
                                "Saving data and reducing background operations."
                            )
                        except Exception:
                            pass

                    if self._audit_cb:
                        try:
                            self._audit_cb({
                                "type": "power_battery_low",
                                "battery_percent": pct,
                            })
                        except Exception:
                            pass

                # Critical battery — trigger shutdown
                if pct <= self._critical_threshold and not self._critical_triggered:
                    self._critical_triggered = True
                    logger.critical("Battery critical: %.0f%% — initiating shutdown", pct)

                    if self._speak_cb:
                        try:
                            self._speak_cb(
                                f"Battery critical at {pct:.0f}%. "
                                "Saving all data and shutting down safely."
                            )
                        except Exception:
                            pass

                    if self._audit_cb:
                        try:
                            self._audit_cb({
                                "type": "power_battery_critical",
                                "battery_percent": pct,
                            })
                        except Exception:
                            pass

                    # Final backup before shutdown
                    if self._backup_cb:
                        try:
                            self._backup_cb()
                        except Exception:
                            pass

                    if self._shutdown_cb:
                        try:
                            self._shutdown_cb()
                        except Exception:
                            pass


# Module-level singleton
_power_monitor: Optional[PowerMonitor] = None


def set_power_monitor(monitor: PowerMonitor) -> None:
    """Set the module-level power monitor singleton."""
    global _power_monitor
    _power_monitor = monitor


def get_power_monitor() -> Optional[PowerMonitor]:
    """Return the module-level power monitor, or ``None``."""
    return _power_monitor
