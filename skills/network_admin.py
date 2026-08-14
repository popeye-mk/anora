"""Network administration skills: device scanning, new-device alerts, DNS & threat management."""

from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List

from anora_core.network.device_inventory import arp_scan, resolve_mac_vendor
from anora_core.network.dns_filter import DNSFilter
from anora_core.network.traffic_monitor import (
    detect_suspicious,
    get_active_connections,
    load_threat_ips,
)
from anora_core.smart_home.discovery import (
    DEVICE_TYPE_LABELS,
    DeviceFingerprint,
    fingerprint_devices,
    is_locally_administered_mac,
    load_profiles,
)

logger = logging.getLogger(__name__)

# Default path for persisted known-devices file.
_KNOWN_DEVICES_PATH = os.path.join(
    os.path.dirname(__file__),
    os.pardir,
    "data",
    "runtime",
    "network_devices.json",
)
_KNOWN_DEVICES_PATH = os.path.normpath(_KNOWN_DEVICES_PATH)

# Default paths for DNS filter persistence.
_BLOCKLISTS_DIR = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__), os.pardir, "data", "runtime", "blocklists",
    )
)
_ALLOWLIST_PATH = os.path.join(_BLOCKLISTS_DIR, "allowlist.txt")
_CUSTOM_BLOCKLIST_PATH = os.path.join(_BLOCKLISTS_DIR, "custom.txt")

# Module-level DNS filter (lazy-loaded via _get_dns_filter).
_dns_filter: DNSFilter | None = None


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_dns_filter() -> DNSFilter:
    """Return the module-level DNSFilter, creating it on first call."""
    global _dns_filter
    if _dns_filter is None:
        _dns_filter = DNSFilter.from_directory(
            _BLOCKLISTS_DIR,
            allowlist_path=_ALLOWLIST_PATH,
            custom_blocklist_path=_CUSTOM_BLOCKLIST_PATH,
        )
    return _dns_filter


# ── Persistence helpers ──────────────────────────────────────────────────

def _load_known_devices(path: str | None = None) -> Dict[str, Dict[str, str]]:
    """Load known devices from the JSON file.

    Returns a dict mapping MAC addresses to device info dicts::

        {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Netgear"}}
    """
    filepath = path or _KNOWN_DEVICES_PATH
    if not os.path.isfile(filepath):
        return {}
    try:
        with open(filepath, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not load known devices from %s: %s", filepath, exc)
        return {}


def _save_known_devices(
    devices: Dict[str, Dict[str, str]],
    path: str | None = None,
) -> None:
    """Persist known devices to the JSON file (atomic write)."""
    filepath = path or _KNOWN_DEVICES_PATH
    tmp = filepath + ".tmp"
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(devices, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, filepath)
    except OSError as exc:
        logger.error("Failed to save known devices to %s: %s", filepath, exc)
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


# ── Skill implementations ───────────────────────────────────────────────

def skill_network_devices(args: str, speaker: Any):
    """Scan the local network and return discovered devices with vendors and types."""
    del speaker
    rt = _rt()

    try:
        devices = arp_scan()
    except RuntimeError as exc:
        return rt.CommandResult(False, f"Network scan failed: {exc}")

    if not devices:
        return rt.CommandResult(True, "No devices found on the network.")

    # Resolve vendors first.
    device_tuples = []
    for dev in devices:
        vendor = resolve_mac_vendor(dev.mac)
        device_tuples.append((dev.ip, dev.mac, vendor))

    # Fingerprint all devices (parallel, includes hostname + port probing).
    deep = any(kw in args.lower() for kw in ("identify", "fingerprint", "deep", "detail"))
    fingerprints = fingerprint_devices(
        device_tuples,
        probe_http=deep,
        probe_mdns=True,
    )

    # Build human-readable list and update known devices.
    known = _load_known_devices()
    lines: List[str] = []
    for fp in sorted(fingerprints, key=lambda f: f.ip):
        type_label = DEVICE_TYPE_LABELS.get(fp.device_type, fp.device_type)
        if fp.device_type == "unknown" and is_locally_administered_mac(fp.mac):
            type_label = "Phone/Tablet (randomized MAC)"

        # Build display line.
        parts = [f"{fp.ip}  {fp.mac}"]
        if fp.vendor and fp.vendor != "Unknown":
            parts.append(f"({fp.vendor})")
        if fp.device_type != "unknown":
            parts.append(f"[{type_label}]")
            if fp.device_model:
                parts.append(f"— {fp.device_model}")
        elif is_locally_administered_mac(fp.mac):
            parts.append(f"[{type_label}]")
        if fp.hostname:
            parts.append(f"hostname: {fp.hostname}")

        lines.append("  ".join(parts))

        # Persist enriched device info.
        known[fp.mac] = {
            "ip": fp.ip,
            "vendor": fp.vendor,
            "hostname": fp.hostname,
            "device_type": fp.device_type,
            "device_model": fp.device_model,
            "friendly_name": fp.friendly_name,
        }

    _save_known_devices(known)

    summary = f"Found {len(fingerprints)} device(s) on the network:\n" + "\n".join(lines)
    return rt.CommandResult(True, summary)


def skill_new_device_alert(args: str, speaker: Any):
    """Compare current network devices against known devices.

    Reports any MAC addresses that have not been seen before.
    New devices are automatically fingerprinted and added to the known-devices file.
    """
    del speaker
    rt = _rt()

    try:
        devices = arp_scan()
    except RuntimeError as exc:
        return rt.CommandResult(False, f"Network scan failed: {exc}")

    known = _load_known_devices()
    new_raw: List[tuple] = []

    for dev in devices:
        if dev.mac not in known:
            vendor = resolve_mac_vendor(dev.mac)
            new_raw.append((dev.ip, dev.mac, vendor))

    if not new_raw:
        return rt.CommandResult(True, "No new devices detected. All devices are known.")

    # Fingerprint new devices for identification.
    fingerprints = fingerprint_devices(new_raw, probe_http=True, probe_mdns=True)

    lines: List[str] = []
    for fp in fingerprints:
        type_label = DEVICE_TYPE_LABELS.get(fp.device_type, fp.device_type)
        parts = [f"{fp.ip}  {fp.mac}  ({fp.vendor})"]
        if fp.device_type != "unknown":
            parts.append(f"[{type_label}]")
            if fp.device_model:
                parts.append(f"— {fp.device_model}")
        if fp.hostname:
            parts.append(f"hostname: {fp.hostname}")
        lines.append("  ".join(parts))

        # Add to known devices with enriched info.
        known[fp.mac] = {
            "ip": fp.ip,
            "vendor": fp.vendor,
            "hostname": fp.hostname,
            "device_type": fp.device_type,
            "device_model": fp.device_model,
            "friendly_name": fp.friendly_name,
        }

    _save_known_devices(known)

    msg = (
        f"{len(fingerprints)} new device(s) detected:\n"
        + "\n".join(lines)
    )
    return rt.CommandResult(True, msg)


# ── DNS management skills ────────────────────────────────────────────────


def _extract_domain(args: str) -> str | None:
    """Extract a plausible domain name from the user's args string."""
    for token in args.split():
        token = token.strip().lower().rstrip(".")
        if "." in token and len(token) > 3:
            return token
    return None


def skill_block_domain(args: str, speaker: Any):
    """Block a domain via the DNS filter's custom blocklist."""
    del speaker
    rt = _rt()
    domain = _extract_domain(args)
    if not domain:
        return rt.CommandResult(False, "Please specify a domain to block, e.g. 'block facebook.com'.")
    filt = _get_dns_filter()
    filt.add_to_blocklist(domain, category="custom")
    filt.save_custom_blocklist()
    return rt.CommandResult(True, f"Blocked {domain}. It will be filtered by DNS.")


def skill_unblock_domain(args: str, speaker: Any):
    """Unblock a domain by adding it to the DNS allowlist."""
    del speaker
    rt = _rt()
    domain = _extract_domain(args)
    if not domain:
        return rt.CommandResult(False, "Please specify a domain to unblock, e.g. 'unblock facebook.com'.")
    filt = _get_dns_filter()
    # Remove from all blocklists and add to allowlist so it stays allowed.
    filt.remove_from_blocklist(domain)
    filt.add_to_allowlist(domain)
    filt.save_allowlist()
    return rt.CommandResult(True, f"Unblocked {domain}. It is now on the allowlist.")


def skill_dns_stats(args: str, speaker: Any):
    """Show DNS filtering statistics — categories loaded, total domains blocked."""
    del speaker, args
    rt = _rt()
    filt = _get_dns_filter()
    total = filt.total_blocked_domains()
    cats = filt.categories
    lines = [f"DNS filter: {total:,} domains blocked across {len(cats)} categories."]
    for cat in cats:
        count = len(filt.blocklists.get(cat, set()))
        lines.append(f"  • {cat}: {count:,}")
    return rt.CommandResult(True, "\n".join(lines))


# ── Device identification & naming skills ────────────────────────────────


def skill_identify_devices(args: str, speaker: Any):
    """Deep-scan the network to identify all device types.

    Uses multi-signal fingerprinting: OUI vendor, reverse DNS hostname,
    mDNS, HTTP banner, and port probing.
    """
    del speaker
    rt = _rt()

    try:
        devices = arp_scan()
    except RuntimeError as exc:
        return rt.CommandResult(False, f"Network scan failed: {exc}")

    if not devices:
        return rt.CommandResult(True, "No devices found on the network.")

    device_tuples = []
    for dev in devices:
        vendor = resolve_mac_vendor(dev.mac)
        device_tuples.append((dev.ip, dev.mac, vendor))

    # Deep scan: probe HTTP + mDNS for all devices.
    fingerprints = fingerprint_devices(
        device_tuples,
        probe_http=True,
        probe_mdns=True,
    )

    known = _load_known_devices()
    identified = []
    unidentified = []

    for fp in sorted(fingerprints, key=lambda f: f.ip):
        type_label = DEVICE_TYPE_LABELS.get(fp.device_type, fp.device_type)

        # Build info dict.
        info = {
            "ip": fp.ip,
            "vendor": fp.vendor,
            "hostname": fp.hostname,
            "device_type": fp.device_type,
            "device_model": fp.device_model,
            "friendly_name": fp.friendly_name,
        }
        # Preserve user-assigned name if present.
        existing = known.get(fp.mac, {})
        if existing.get("user_name"):
            info["user_name"] = existing["user_name"]

        known[fp.mac] = info

        if fp.device_type != "unknown":
            name = existing.get("user_name") or fp.friendly_name
            identified.append(f"  {fp.ip}  {name}  [{type_label}]")
        else:
            label = fp.vendor if fp.vendor != "Unknown" else fp.mac
            if is_locally_administered_mac(fp.mac):
                label = f"{fp.mac} (phone/tablet — randomized MAC)"
            identified_line = f"  {fp.ip}  {label}"
            if fp.hostname:
                identified_line += f"  hostname: {fp.hostname}"
            unidentified.append(identified_line)

    _save_known_devices(known)

    lines = [f"Scanned {len(fingerprints)} devices:"]
    if identified:
        lines.append(f"\n✓ Identified ({len(identified)}):")
        lines.extend(identified)
    if unidentified:
        lines.append(f"\n? Unidentified ({len(unidentified)}):")
        lines.extend(unidentified)
        lines.append(
            '\nTip: say "name device 192.168.x.x as Kitchen Thermostat" '
            "to label unidentified devices."
        )

    return rt.CommandResult(True, "\n".join(lines))


def skill_name_device(args: str, speaker: Any):
    """Assign a friendly name to a device by IP or MAC address.

    Usage: "name device 192.168.178.23 as Kitchen Thermostat"
           "name device DC:EF:CA:A4:89:16 as Solar Inverter"
    """
    del speaker
    rt = _rt()

    import re as _re
    # Parse: "<ip_or_mac> as <name>" or "<ip_or_mac> <name>"
    m = _re.search(
        r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}|"
        r"[0-9A-Fa-f]{2}[:\-][0-9A-Fa-f]{2}[:\-][0-9A-Fa-f]{2}[:\-]"
        r"[0-9A-Fa-f]{2}[:\-][0-9A-Fa-f]{2}[:\-][0-9A-Fa-f]{2})"
        r"\s+(?:as\s+)?(.+)",
        args,
        _re.IGNORECASE,
    )
    if not m:
        return rt.CommandResult(
            False,
            'Please specify IP/MAC and name, e.g. '
            '"name device 192.168.178.23 as Kitchen Thermostat"',
        )

    identifier = m.group(1).strip()
    user_name = m.group(2).strip().strip('"').strip("'")

    if not user_name:
        return rt.CommandResult(False, "Please provide a name for the device.")

    known = _load_known_devices()

    # Find device by IP or MAC.
    target_mac = None
    if ":" in identifier or "-" in identifier:
        # Direct MAC address.
        target_mac = identifier.upper().replace("-", ":")
    else:
        # Search by IP.
        for mac, info in known.items():
            if info.get("ip") == identifier:
                target_mac = mac
                break

    if target_mac is None or target_mac not in known:
        return rt.CommandResult(
            False,
            f"Device {identifier} not found. Run a network scan first.",
        )

    known[target_mac]["user_name"] = user_name
    _save_known_devices(known)

    return rt.CommandResult(
        True,
        f'Named device {known[target_mac].get("ip", target_mac)} as "{user_name}".',
    )


def skill_show_device_types(args: str, speaker: Any):
    """Show all known devices grouped by type."""
    del speaker, args
    rt = _rt()

    known = _load_known_devices()
    if not known:
        return rt.CommandResult(True, "No known devices. Run a network scan first.")

    # Group by device_type.
    groups: Dict[str, List[tuple]] = {}
    for mac, info in known.items():
        dtype = info.get("device_type", "unknown")
        name = info.get("user_name") or info.get("friendly_name") or info.get("vendor", "Unknown")
        ip = info.get("ip", "?")
        groups.setdefault(dtype, []).append((ip, mac, name))

    lines = [f"Known devices ({len(known)} total):"]
    for dtype in sorted(groups.keys()):
        label = DEVICE_TYPE_LABELS.get(dtype, dtype.replace("_", " ").title())
        lines.append(f"\n{label}:")
        for ip, mac, name in sorted(groups[dtype]):
            lines.append(f"  {ip}  {name}")

    return rt.CommandResult(True, "\n".join(lines))


# ── Threat detection skill ───────────────────────────────────────────────


def skill_check_network_threats(args: str, speaker: Any):
    """Scan active network connections for suspicious or threat-related traffic."""
    del speaker
    rt = _rt()

    try:
        connections = get_active_connections()
    except RuntimeError as exc:
        return rt.CommandResult(False, f"Connection scan failed: {exc}")

    threat_ips = load_threat_ips()

    # Use known devices as trusted remote IPs.
    known = _load_known_devices()
    known_ips = {info.get("ip") for info in known.values() if info.get("ip")}

    alerts = detect_suspicious(connections, threat_ips, known_devices=known_ips)

    if not alerts:
        return rt.CommandResult(
            True,
            f"No suspicious connections found ({len(connections)} connections scanned).",
        )

    # Group by severity for readable output.
    lines: List[str] = []
    for alert in sorted(alerts, key=lambda a: {"critical": 0, "high": 1, "medium": 2, "low": 3}.get(a.severity, 4)):
        c = alert.connection
        lines.append(
            f"  [{alert.severity.upper()}] pid {c.pid} ({c.process_name}) "
            f"→ {c.remote_ip}:{c.remote_port} — {alert.reason}"
        )

    summary = (
        f"{len(alerts)} suspicious connection(s) found "
        f"({len(connections)} total scanned):\n" + "\n".join(lines)
    )
    return rt.CommandResult(True, summary)


# ── Connectivity monitoring skill (F4.1) ─────────────────────────────────


def skill_connectivity_status(args: str, speaker: Any):
    """Check internet connectivity status."""
    del speaker, args
    rt = _rt()

    from anora_core.network.connectivity import get_monitor, check_internet

    monitor = get_monitor()
    if monitor is not None:
        status = monitor.get_status()
        if status.online:
            msg = "Internet connection is active."
            if status.downtime_seconds > 0:
                msg += f" Last outage lasted {status.downtime_seconds:.0f} seconds."
        else:
            msg = "Internet connection is currently DOWN."
            if status.downtime_seconds > 0:
                mins = status.downtime_seconds / 60
                msg += f" Offline for {mins:.1f} minutes."
            msg += " Local features (voice, smart home, memory) are still working."
        return rt.CommandResult(True, msg)

    # No monitor running — do a one-shot check
    online = check_internet()
    if online:
        return rt.CommandResult(True, "Internet connection is active (one-shot check).")
    return rt.CommandResult(True, "Internet connection appears to be DOWN (one-shot check).")


# ── Power monitoring skill (F4.3) ────────────────────────────────────────


def skill_power_status(args: str, speaker: Any):
    """Check power/battery/UPS status."""
    del speaker, args
    rt = _rt()

    from anora_core.network.power_monitor import get_power_monitor, get_battery_status

    monitor = get_power_monitor()
    if monitor is not None and monitor.last_status is not None:
        status = monitor.last_status
    else:
        status = get_battery_status()

    if status.source == "none":
        return rt.CommandResult(
            True,
            "No battery or UPS detected. System is running on mains power.",
        )

    parts = []
    if status.on_battery:
        parts.append("⚠️ Running on BATTERY power.")
    else:
        parts.append("Running on mains power (AC).")

    if status.battery_percent is not None:
        parts.append(f"Battery: {status.battery_percent:.0f}%.")

    if status.runtime_minutes is not None:
        parts.append(f"Estimated runtime: {status.runtime_minutes:.0f} minutes.")

    if status.charging:
        parts.append("Battery is charging.")

    parts.append(f"Source: {status.source}.")

    return rt.CommandResult(True, " ".join(parts))


# ── Registration ─────────────────────────────────────────────────────────

SKILLS = [
    {
        "name": "network_devices",
        "fn": skill_network_devices,
        "aliases": [
            "who's on my network", "who is on my network",
            "network devices", "scan network", "network scan",
            "show network devices", "list network devices",
            # Dutch
            "wie zit op mijn netwerk", "netwerk apparaten",
            "scan netwerk", "netwerk scannen",
            "toon netwerk apparaten",
            # French
            "qui est sur mon réseau", "appareils réseau",
            "scanner le réseau", "analyser le réseau",
        ],
    },
    {
        "name": "identify_devices",
        "fn": skill_identify_devices,
        "aliases": [
            "identify devices", "identify my devices",
            "what devices are on my network", "fingerprint devices",
            "deep scan", "deep network scan", "identify network",
            "what are these devices",
            # Dutch
            "identificeer apparaten", "welke apparaten",
            "herken apparaten", "diep scannen",
            "wat zijn deze apparaten",
            # French
            "identifier les appareils", "quels appareils",
            "analyse approfondie", "identifier réseau",
        ],
    },
    {
        "name": "name_device",
        "fn": skill_name_device,
        "aliases": [
            "name device", "rename device", "label device",
            "call device", "set device name",
            # Dutch
            "noem apparaat", "hernoem apparaat",
            "geef apparaat naam", "apparaat naam",
            # French
            "nommer appareil", "renommer appareil",
            "nom appareil",
        ],
    },
    {
        "name": "show_device_types",
        "fn": skill_show_device_types,
        "aliases": [
            "show device types", "device types", "list device types",
            "show my devices", "what devices do I have",
            "known devices", "device list",
            # Dutch
            "toon apparaat types", "apparaat types",
            "welke apparaten heb ik", "bekende apparaten",
            # French
            "types d'appareils", "montrer les appareils",
            "quels appareils ai-je", "appareils connus",
        ],
    },
    {
        "name": "new_device_alert",
        "fn": skill_new_device_alert,
        "aliases": [
            "new device alert", "new devices", "unknown devices",
            "check for new devices", "any new devices",
            # Dutch
            "nieuwe apparaten", "onbekende apparaten",
            "controleer nieuwe apparaten",
            # French
            "nouveaux appareils", "appareils inconnus",
            "vérifier nouveaux appareils",
        ],
    },
    {
        "name": "block_domain",
        "fn": skill_block_domain,
        "aliases": [
            "block", "block domain", "block site", "block website",
            "block this domain", "block this site",
            # Dutch
            "blokkeer", "blokkeer domein", "blokkeer site", "blokkeer website",
            # French
            "bloquer", "bloquer domaine", "bloquer site", "bloquer le site",
            "bloque", "bloque domaine", "bloque site", "bloque le site",
        ],
    },
    {
        "name": "unblock_domain",
        "fn": skill_unblock_domain,
        "aliases": [
            "unblock", "unblock domain", "unblock site", "unblock website",
            "unblock this domain", "unblock this site",
            # Dutch
            "deblokkeer", "deblokkeer domein", "deblokkeer site", "deblokkeer website",
            # French
            "débloquer", "débloquer domaine", "débloquer site", "débloquer le site",
        ],
    },
    {
        "name": "dns_stats",
        "fn": skill_dns_stats,
        "aliases": [
            "dns stats", "dns statistics", "dns status",
            "how many sites blocked", "blocked sites",
            "how many domains blocked",
            # Dutch
            "dns statistieken", "dns status",
            "hoeveel sites geblokkeerd",
            # French
            "statistiques dns", "statut dns",
            "combien de sites bloqués",
        ],
    },
    {
        "name": "check_network_threats",
        "fn": skill_check_network_threats,
        "aliases": [
            "check threats", "check network threats",
            "suspicious connections", "are there suspicious connections",
            "network threats", "threat scan", "threat check",
            "security scan", "run security scan",
            # Dutch
            "controleer bedreigingen", "verdachte verbindingen",
            "netwerk bedreigingen", "bedreigingen controleren",
            # French
            "vérifier menaces", "connexions suspectes",
            "menaces réseau", "vérifier les menaces",
        ],
    },
    {
        "name": "connectivity_status",
        "fn": skill_connectivity_status,
        "aliases": [
            "internet status", "is the internet working",
            "am I online", "connectivity status",
            "check internet", "internet check",
            "is internet down", "is the internet down",
            # Dutch
            "internet status", "werkt het internet",
            "ben ik online", "connectiviteit status",
            "controleer internet", "is het internet down",
            # French
            "statut internet", "est-ce que internet fonctionne",
            "suis-je en ligne", "statut connectivité",
            "vérifier internet", "internet est en panne",
        ],
    },
    {
        "name": "power_status",
        "fn": skill_power_status,
        "aliases": [
            "power status", "battery status", "ups status",
            "am I on battery", "is the power on",
            "check power", "check battery", "check ups",
            # Dutch
            "stroom status", "batterij status", "ups status",
            "zit ik op batterij", "controleer stroom",
            # French
            "statut alimentation", "statut batterie", "statut onduleur",
            "suis-je sur batterie", "vérifier alimentation",
        ],
    },
]
