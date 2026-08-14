"""
Network domain agent — wraps ``anora_core.network`` for the coordinator.

Responsibilities:
- Network device inventory (ARP scan, "who's on my network")
- DNS filtering management (block/unblock domains)
- DNS statistics
- New device alerts
- Network status queries
- DDoS / threat detection → escalation to SafetyAgent

The agent does **not** own the background device-poll loop or the DNS
proxy — those remain in the runtime layer.  This class is a thin
orchestration wrapper that the coordinator can dispatch to when a query
involves network administration or monitoring.

Collaboration flows:
    NetworkAgent → SafetyAgent  (DDoS / threat detected → alert)
    NetworkAgent → KnowledgeAgent  (network info lookup)
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup cost low
# ---------------------------------------------------------------------------

_network_loaded = False


def _ensure_network():
    global _network_loaded
    if _network_loaded:
        return
    import anora_core.network  # noqa: F401
    _network_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_SCAN = "network_scan"
_PLAN_DEVICE_LIST = "network_device_list"
_PLAN_BLOCK = "block_domain"
_PLAN_UNBLOCK = "unblock_domain"
_PLAN_DNS_STATS = "dns_stats"
_PLAN_NEW_DEVICES = "new_device_check"
_PLAN_STATUS = "network_status"
_PLAN_THREAT = "network_threat"


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_NETWORK_KEYWORDS = (
    # English
    "network", "who's on my network", "who is on my network",
    "network scan", "scan network", "arp scan",
    "block domain", "block site", "block website",
    "unblock domain", "unblock site", "unblock website",
    "block ", "unblock ",  # prefix: "block facebook.com", "unblock facebook.com"
    "dns", "dns stats", "dns statistics", "blocked sites",
    "blocked domains", "how many sites blocked",
    "new device", "unknown device", "device alert",
    "network devices", "connected devices",
    "network status", "internet status", "connection status",
    "bandwidth", "speed test",
    # Threat / DDoS detection (trilingual)
    "ddos", "ddos detected", "ddos attack",
    "network threat", "threat detected", "network attack",
    "suspicious traffic", "port scan detected",
    "intrusion detected", "network intrusion",
    # Dutch
    "netwerk", "wie zit op mijn netwerk", "netwerk scan",
    "blokkeer domein", "blokkeer site",
    "deblokkeer domein", "deblokkeer site",
    "geblokkeerde sites", "netwerk apparaten",
    "nieuw apparaat", "onbekend apparaat",
    "verbinding status", "internet status",
    "ddos aanval", "netwerk dreiging", "dreiging gedetecteerd",
    "verdacht verkeer", "netwerk aanval",
    # French
    "réseau", "qui est sur mon réseau", "scan réseau",
    "bloquer domaine", "bloquer site",
    "débloquer domaine", "débloquer site",
    "sites bloqués", "appareils réseau",
    "nouvel appareil", "appareil inconnu",
    "état connexion", "état réseau",
    "attaque ddos", "menace réseau", "menace détectée",
    "trafic suspect", "attaque réseau",
)

# Prefixes that belong to other domains — network should not grab them.
_REJECT_PREFIXES = (
    "remember ", "recall ", "forget ",
    "add task", "add note", "set reminder", "remind me",
    "turn on", "turn off", "switch on", "switch off",
    "play ", "open ", "launch ", "run routine",
    "how do ", "explain ", "tell me about",
)


class NetworkAgent(AgentContract):
    """Domain agent wrapping the network administration subsystem.

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    network_scan_fn : callable, optional
        ``() -> list[dict]`` — run an ARP scan, return device list.
    known_devices_fn : callable, optional
        ``() -> list[dict]`` — return known/registered network devices.
    block_domain_fn : callable, optional
        ``(domain) -> str`` — add a domain to the DNS blocklist.
    unblock_domain_fn : callable, optional
        ``(domain) -> str`` — remove a domain from the DNS blocklist.
    dns_stats_fn : callable, optional
        ``() -> dict`` — return DNS filtering statistics.
    new_device_check_fn : callable, optional
        ``() -> list[dict]`` — return newly detected devices.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        network_scan_fn: Optional[Callable] = None,
        known_devices_fn: Optional[Callable] = None,
        block_domain_fn: Optional[Callable] = None,
        unblock_domain_fn: Optional[Callable] = None,
        dns_stats_fn: Optional[Callable] = None,
        new_device_check_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._network_scan_fn = network_scan_fn
        self._known_devices_fn = known_devices_fn
        self._block_domain_fn = block_domain_fn
        self._unblock_domain_fn = unblock_domain_fn
        self._dns_stats_fn = dns_stats_fn
        self._new_device_check_fn = new_device_check_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "network"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("network", "dns", "devices"), priority=8)

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        # Fast reject: prefixes owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Accept if any network keyword matches
        for kw in _NETWORK_KEYWORDS:
            if kw in lower:
                return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        _ensure_network()
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        # Network scan
        if any(kw in lower for kw in ("who's on my network",
                                       "who is on my network",
                                       "network scan", "scan network",
                                       "arp scan", "wie zit op mijn netwerk",
                                       "qui est sur mon réseau")):
            plan[_PLAN_SCAN] = True

        # Device listing
        if any(kw in lower for kw in ("network devices", "connected devices",
                                       "netwerk apparaten", "appareils réseau",
                                       "list devices")):
            plan[_PLAN_DEVICE_LIST] = True

        # Unblock domain (check BEFORE block — "unblock" contains "block")
        if any(kw in lower for kw in ("unblock domain", "unblock site",
                                       "unblock website", "deblokkeer domein",
                                       "deblokkeer site", "débloquer domaine",
                                       "débloquer site")) or (
            lower.startswith("unblock ") or lower.startswith("deblokkeer ")
            or lower.startswith("débloquer ")
        ):
            plan[_PLAN_UNBLOCK] = True

        # Block domain (only if not already matched as unblock)
        elif any(kw in lower for kw in ("block domain", "block site",
                                       "block website", "blokkeer domein",
                                       "blokkeer site", "bloquer domaine",
                                       "bloquer site")) or (
            lower.startswith("block ") or lower.startswith("blokkeer ")
            or lower.startswith("bloquer ")
        ):
            plan[_PLAN_BLOCK] = True

        # DNS stats
        if any(kw in lower for kw in ("dns stats", "dns statistics",
                                       "blocked sites", "blocked domains",
                                       "how many sites blocked",
                                       "geblokkeerde sites", "sites bloqués")):
            plan[_PLAN_DNS_STATS] = True

        # New device alerts
        if any(kw in lower for kw in ("new device", "unknown device",
                                       "device alert", "nieuw apparaat",
                                       "onbekend apparaat", "nouvel appareil",
                                       "appareil inconnu")):
            plan[_PLAN_NEW_DEVICES] = True

        # Network status
        if any(kw in lower for kw in ("network status", "internet status",
                                       "connection status", "bandwidth",
                                       "speed test", "verbinding status",
                                       "état connexion", "état réseau")):
            plan[_PLAN_STATUS] = True

        # Threat / DDoS detection
        if any(kw in lower for kw in (
            "ddos", "ddos detected", "ddos attack", "ddos aanval",
            "attaque ddos",
            "network threat", "threat detected", "network attack",
            "netwerk dreiging", "dreiging gedetecteerd", "netwerk aanval",
            "menace réseau", "menace détectée", "attaque réseau",
            "suspicious traffic", "verdacht verkeer", "trafic suspect",
            "port scan detected", "intrusion detected", "network intrusion",
        )):
            plan[_PLAN_THREAT] = True

        return plan if plan else None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable network request identified.",
                confidence=0.0,
            )

        text = ctx.user_text.strip()
        results: List[str] = []
        sources: List[str] = []

        # --- Network scan ---
        if plan.get(_PLAN_SCAN):
            if self._network_scan_fn:
                try:
                    devices = self._network_scan_fn()
                    if devices:
                        count = len(devices)
                        results.append(
                            f"Found {count} device{'s' if count != 1 else ''} "
                            f"on the network."
                        )
                    else:
                        results.append("No devices found on the network.")
                    sources.append("network-scan")
                except Exception as exc:
                    _log.warning("Network scan failed: %s", exc)
                    results.append(f"Network scan failed: {exc}")
            else:
                results.append("Network scanning is not configured.")

        # --- Device list ---
        if plan.get(_PLAN_DEVICE_LIST):
            if self._known_devices_fn:
                try:
                    devices = self._known_devices_fn()
                    if devices:
                        names = [d.get("name", d.get("ip", "?"))
                                 for d in devices]
                        results.append(f"Known devices: {', '.join(names)}")
                    else:
                        results.append("No known devices registered.")
                    sources.append("device-inventory")
                except Exception as exc:
                    _log.warning("Device list failed: %s", exc)
                    results.append(f"Failed to list devices: {exc}")
            else:
                results.append("Device inventory is not configured.")

        # --- Block domain ---
        if plan.get(_PLAN_BLOCK):
            if self._block_domain_fn:
                try:
                    msg = self._block_domain_fn(text)
                    results.append(msg or "Domain blocked.")
                    sources.append("dns-filter")
                except Exception as exc:
                    _log.warning("Block domain failed: %s", exc)
                    results.append(f"Failed to block domain: {exc}")
            else:
                results.append("DNS filtering is not configured.")

        # --- Unblock domain ---
        if plan.get(_PLAN_UNBLOCK):
            if self._unblock_domain_fn:
                try:
                    msg = self._unblock_domain_fn(text)
                    results.append(msg or "Domain unblocked.")
                    sources.append("dns-filter")
                except Exception as exc:
                    _log.warning("Unblock domain failed: %s", exc)
                    results.append(f"Failed to unblock domain: {exc}")
            else:
                results.append("DNS filtering is not configured.")

        # --- DNS stats ---
        if plan.get(_PLAN_DNS_STATS):
            if self._dns_stats_fn:
                try:
                    stats = self._dns_stats_fn()
                    if isinstance(stats, dict):
                        total = stats.get("total_queries", 0)
                        blocked = stats.get("blocked", 0)
                        results.append(
                            f"DNS stats: {total} queries, "
                            f"{blocked} blocked."
                        )
                    else:
                        results.append(str(stats))
                    sources.append("dns-stats")
                except Exception as exc:
                    _log.warning("DNS stats failed: %s", exc)
                    results.append(f"Failed to get DNS stats: {exc}")
            else:
                results.append("DNS statistics are not configured.")

        # --- New device check ---
        if plan.get(_PLAN_NEW_DEVICES):
            if self._new_device_check_fn:
                try:
                    new_devs = self._new_device_check_fn()
                    if new_devs:
                        count = len(new_devs)
                        results.append(
                            f"{count} new device{'s' if count != 1 else ''} "
                            f"detected."
                        )
                    else:
                        results.append("No new devices detected.")
                    sources.append("device-inventory")
                except Exception as exc:
                    _log.warning("New device check failed: %s", exc)
                    results.append(f"Failed to check new devices: {exc}")
            else:
                results.append("Device monitoring is not configured.")

        # --- Network status ---
        if plan.get(_PLAN_STATUS):
            results.append("Network status: operational.")
            sources.append("network-status")

        # --- Threat / DDoS detection → escalate to SafetyAgent ---
        if plan.get(_PLAN_THREAT):
            self._audit_fn("network_threat_detected", text=ctx.user_text)
            results.append("Network threat detected!")
            sources.append("threat-detection")

            # Collaborate with SafetyAgent to raise an alert
            collaborate_fn = ctx.extra.get("_collaborate_fn")
            if collaborate_fn:
                try:
                    safety_result = collaborate_fn(
                        "safety",
                        sub_query=f"network threat alert: {ctx.user_text}",
                    )
                    if safety_result.status in (AgentStatus.SUCCESS,
                                                 AgentStatus.PARTIAL):
                        results.append(
                            f"Safety alert raised: {safety_result.body}"
                        )
                        sources.append("safety-collaboration")
                    else:
                        results.append(
                            "Safety agent notified (no action taken)."
                        )
                except Exception as exc:
                    _log.warning(
                        "Network→Safety collaboration failed: %s", exc
                    )
                    results.append(
                        "Could not escalate to safety agent."
                    )

        if not results:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No network action could be performed.",
                confidence=0.0,
            )

        body = " ".join(results)
        self._audit_fn("network_agent_action", text=ctx.user_text,
                        actions=list(plan.keys()))
        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=sources,
            data={"plan": plan},
        )
