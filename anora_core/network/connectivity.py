"""Internet connectivity monitoring + graceful offline mode (F4.1).

Provides background monitoring of internet connectivity with automatic
skill degradation when offline and restoration when back online.

Classes
-------
ConnectivityMonitor
    Background thread that checks internet connectivity periodically.

Functions
---------
check_internet(timeout)
    One-shot connectivity check.
"""

from __future__ import annotations

import logging
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logger = logging.getLogger(__name__)

# Skills that require internet — disabled when offline
WEB_DEPENDENT_SKILLS = frozenset({
    "web_search", "deep_web_search", "news",
    "safeonweb_alerts", "safeonweb_refresh",
    "package_track", "package_add",
})

# DNS targets for connectivity check (reliable public DNS)
_CHECK_HOSTS = [
    ("8.8.8.8", 53),        # Google DNS
    ("1.1.1.1", 53),        # Cloudflare DNS
    ("9.9.9.9", 53),        # Quad9 DNS
]

# Domain to resolve as secondary check
_CHECK_DOMAIN = "dns.google"


@dataclass
class ConnectivityStatus:
    """Snapshot of current connectivity state."""
    online: bool
    last_check: float = 0.0
    last_change: float = 0.0
    downtime_seconds: float = 0.0
    checks_since_change: int = 0


def check_internet(timeout: float = 5.0) -> bool:
    """Check internet connectivity by attempting socket connections.

    Tries multiple DNS servers. Returns ``True`` if at least one
    responds within *timeout* seconds.

    Parameters
    ----------
    timeout : float
        Socket timeout in seconds (default 5).

    Returns
    -------
    bool
        ``True`` if internet is reachable.
    """
    for host, port in _CHECK_HOSTS:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(timeout)
            sock.connect((host, port))
            sock.close()
            return True
        except (OSError, socket.timeout):
            continue

    # Fallback: try DNS resolution
    try:
        socket.setdefaulttimeout(timeout)
        socket.getaddrinfo(_CHECK_DOMAIN, 80)
        return True
    except (OSError, socket.gaierror):
        pass

    return False


def check_gateway(timeout: float = 3.0) -> bool:
    """Check if the default gateway is reachable (LAN connectivity).

    Uses a quick ping to the gateway. Returns ``True`` if the gateway
    responds.

    Parameters
    ----------
    timeout : float
        Ping timeout in seconds.

    Returns
    -------
    bool
        ``True`` if gateway is reachable.
    """
    try:
        # Get default gateway on Windows
        result = subprocess.run(
            ["ipconfig"],
            capture_output=True, text=True, timeout=5,
        )
        for line in result.stdout.splitlines():
            if "Default Gateway" in line or "Standaard-gateway" in line:
                parts = line.split(":")
                if len(parts) >= 2:
                    gw = parts[-1].strip()
                    if gw and gw[0].isdigit():
                        # Ping the gateway
                        ping = subprocess.run(
                            ["ping", "-n", "1", "-w", str(int(timeout * 1000)), gw],
                            capture_output=True, timeout=timeout + 2,
                        )
                        return ping.returncode == 0
    except (subprocess.TimeoutExpired, OSError, FileNotFoundError):
        pass
    return False


class ConnectivityMonitor:
    """Background internet connectivity monitor.

    Periodically checks internet connectivity and notifies callbacks
    when the state changes (online → offline or offline → online).

    Parameters
    ----------
    interval : float
        Seconds between checks (default 60).
    timeout : float
        Socket timeout per check (default 5).
    speak_cb : callable, optional
        Called with a message string on state change.
    audit_cb : callable, optional
        Called with an audit dict on state change.
    on_offline_cb : callable, optional
        Called (no args) when going offline.
    on_online_cb : callable, optional
        Called (no args) when coming back online.
    """

    def __init__(
        self,
        interval: float = 60.0,
        timeout: float = 5.0,
        speak_cb: Optional[Callable[[str], Any]] = None,
        audit_cb: Optional[Callable[[Dict[str, Any]], Any]] = None,
        on_offline_cb: Optional[Callable[[], Any]] = None,
        on_online_cb: Optional[Callable[[], Any]] = None,
    ) -> None:
        self._interval = max(10.0, interval)
        self._timeout = timeout
        self._speak_cb = speak_cb
        self._audit_cb = audit_cb
        self._on_offline_cb = on_offline_cb
        self._on_online_cb = on_online_cb

        self._online = True  # assume online at start
        self._last_check = 0.0
        self._last_change = time.time()
        self._offline_since: Optional[float] = None
        self._checks_since_change = 0
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()

    @property
    def is_online(self) -> bool:
        """Current connectivity state."""
        return self._online

    def get_status(self) -> ConnectivityStatus:
        """Return a snapshot of the current connectivity state."""
        with self._lock:
            downtime = 0.0
            if self._offline_since is not None:
                downtime = time.time() - self._offline_since
            return ConnectivityStatus(
                online=self._online,
                last_check=self._last_check,
                last_change=self._last_change,
                downtime_seconds=downtime,
                checks_since_change=self._checks_since_change,
            )

    def start(self, stop_event: Optional[threading.Event] = None) -> None:
        """Start the background monitoring thread.

        Parameters
        ----------
        stop_event : threading.Event, optional
            External stop signal. If provided, the monitor stops when
            this event is set.
        """
        if stop_event is not None:
            self._stop_event = stop_event
        self._thread = threading.Thread(
            target=self._poll_loop,
            daemon=True,
            name="anora-connectivity-monitor",
        )
        self._thread.start()
        logger.info("Connectivity monitor started (interval=%ds)", self._interval)

    def stop(self) -> None:
        """Signal the monitor to stop."""
        self._stop_event.set()

    def check_now(self) -> bool:
        """Perform an immediate connectivity check and update state.

        Returns
        -------
        bool
            Current online status after the check.
        """
        now_online = check_internet(self._timeout)
        self._update_state(now_online)
        return now_online

    def _poll_loop(self) -> None:
        """Background polling loop."""
        # Initial check
        self.check_now()

        while not self._stop_event.is_set():
            self._stop_event.wait(self._interval)
            if self._stop_event.is_set():
                break
            self.check_now()

    def _update_state(self, now_online: bool) -> None:
        """Update internal state and fire callbacks on change."""
        with self._lock:
            self._last_check = time.time()
            prev = self._online

            if prev == now_online:
                self._checks_since_change += 1
                return

            # State changed
            self._online = now_online
            self._last_change = time.time()
            self._checks_since_change = 0

            if now_online:
                # Came back online
                downtime = 0.0
                if self._offline_since is not None:
                    downtime = time.time() - self._offline_since
                self._offline_since = None

                logger.info("Internet connection restored (was offline %.0fs)", downtime)

                if self._audit_cb:
                    try:
                        self._audit_cb({
                            "type": "connectivity_restored",
                            "downtime_seconds": round(downtime, 1),
                        })
                    except Exception:
                        pass

                if self._speak_cb:
                    try:
                        self._speak_cb("Internet connection restored.")
                    except Exception:
                        pass

                if self._on_online_cb:
                    try:
                        self._on_online_cb()
                    except Exception:
                        pass
            else:
                # Went offline
                self._offline_since = time.time()

                logger.warning("Internet connection lost")

                if self._audit_cb:
                    try:
                        self._audit_cb({"type": "connectivity_lost"})
                    except Exception:
                        pass

                if self._speak_cb:
                    try:
                        self._speak_cb(
                            "Internet connection lost. "
                            "I'm still operational for local tasks."
                        )
                    except Exception:
                        pass

                if self._on_offline_cb:
                    try:
                        self._on_offline_cb()
                    except Exception:
                        pass


# Module-level singleton (set by startup)
_monitor: Optional[ConnectivityMonitor] = None


def set_monitor(monitor: ConnectivityMonitor) -> None:
    """Set the module-level connectivity monitor singleton."""
    global _monitor
    _monitor = monitor


def get_monitor() -> Optional[ConnectivityMonitor]:
    """Return the module-level connectivity monitor, or ``None``."""
    return _monitor


def is_online() -> bool:
    """Quick check: is the system currently online?

    Returns ``True`` if no monitor is configured (assume online).
    """
    if _monitor is None:
        return True
    return _monitor.is_online


def is_skill_available(skill_name: str) -> bool:
    """Check if a skill is available given current connectivity.

    Web-dependent skills are disabled when offline.

    Parameters
    ----------
    skill_name : str
        The skill name to check.

    Returns
    -------
    bool
        ``True`` if the skill can run.
    """
    if is_online():
        return True
    return skill_name not in WEB_DEPENDENT_SKILLS
