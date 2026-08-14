"""DDoS detector — connection-count-based auto-escalation (K-bonus.3).

Counts concurrent connections per remote IP and raises alerts when a
single IP exceeds a configurable threshold.  Integrates with
:mod:`anora_core.network.traffic_monitor` for connection data and
optionally with :mod:`anora_core.network.firewall_sync` for auto-blocking.
"""

from __future__ import annotations

import logging
import threading
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Set

from anora_core.network.traffic_monitor import ConnectionInfo, _is_private_or_loopback

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class DDoSAlert:
    """Alert raised when a single IP exceeds the connection threshold."""

    ip: str
    connection_count: int
    threshold: int
    severity: str = "critical"


# ---------------------------------------------------------------------------
# DDoSDetector
# ---------------------------------------------------------------------------

class DDoSDetector:
    """Detect potential DDoS by counting concurrent connections per remote IP.

    When a single remote IP has more than *threshold* concurrent connections,
    a :class:`DDoSAlert` is generated.  An optional *on_alert* callback is
    invoked for each **new** alert (e.g. to trigger firewall blocking).

    Parameters
    ----------
    threshold : int
        Number of concurrent connections from a single IP that triggers
        an alert.  Default ``100``.
    on_alert : callable, optional
        ``fn(alert: DDoSAlert) -> None`` — called once per newly-detected
        offending IP (not repeated until the IP drops below threshold and
        re-appears).
    """

    def __init__(
        self,
        threshold: int = 100,
        on_alert: Optional[Callable[[DDoSAlert], None]] = None,
    ) -> None:
        self.threshold = max(1, threshold)
        self.on_alert = on_alert
        self._lock = threading.Lock()
        # IPs currently considered "active offenders" — prevents repeated alerts
        self._active_offenders: Set[str] = set()

    # -- public API ---------------------------------------------------------

    def check(self, connections: List[ConnectionInfo]) -> List[DDoSAlert]:
        """Analyse *connections* and return alerts for IPs over threshold.

        Only public (non-private, non-loopback) IPs are counted.
        """
        counts = self.get_connection_counts(connections)
        alerts: List[DDoSAlert] = []
        new_offenders: Set[str] = set()

        for ip, count in counts.items():
            if count >= self.threshold:
                new_offenders.add(ip)
                alert = DDoSAlert(
                    ip=ip,
                    connection_count=count,
                    threshold=self.threshold,
                )
                alerts.append(alert)

                with self._lock:
                    if ip not in self._active_offenders:
                        self._active_offenders.add(ip)
                        logger.warning(
                            "DDoS detected: %s has %d connections (threshold=%d)",
                            ip, count, self.threshold,
                        )
                        if self.on_alert:
                            try:
                                self.on_alert(alert)
                            except Exception:
                                logger.exception(
                                    "on_alert callback failed for %s", ip
                                )

        # Clear IPs that dropped below threshold
        with self._lock:
            self._active_offenders &= new_offenders

        return alerts

    def get_connection_counts(
        self, connections: List[ConnectionInfo]
    ) -> Dict[str, int]:
        """Return a dict of ``{remote_ip: count}`` for all public IPs."""
        counts: Counter[str] = Counter()
        for conn in connections:
            if not _is_private_or_loopback(conn.remote_ip):
                counts[conn.remote_ip] += 1
        return dict(counts)

    @property
    def active_offenders(self) -> Set[str]:
        """Return the set of IPs currently flagged as DDoS offenders."""
        with self._lock:
            return set(self._active_offenders)

    def reset(self) -> None:
        """Clear all tracked offenders."""
        with self._lock:
            self._active_offenders.clear()
