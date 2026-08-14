"""Network device inventory — ARP scanning and MAC vendor lookup.

Discovers devices on the local network via the system ``arp`` command
and resolves MAC addresses to vendor names using a local OUI prefix file.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import json
import logging
import os
import platform
import re
import socket
import subprocess
from dataclasses import dataclass
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# Pattern for a valid MAC address (colon- or dash-separated).
_MAC_RE = re.compile(
    r"([0-9A-Fa-f]{2}[:\-]){5}[0-9A-Fa-f]{2}"
)

# Default location for the OUI prefix lookup file.
_DEFAULT_OUI_PATH = os.path.join(
    os.path.dirname(__file__),
    os.pardir,
    os.pardir,
    "data",
    "runtime",
    "oui_prefixes.json",
)


@dataclass
class NetworkDevice:
    """A single device discovered on the network."""

    ip: str
    mac: str


def _normalise_mac(mac: str) -> str:
    """Normalise a MAC to upper-case colon-separated format."""
    return mac.upper().replace("-", ":")


# ── ARP scanning ─────────────────────────────────────────────────────

def _run_arp_command(interface: Optional[str] = None) -> str:
    """Execute the system ARP command and return its stdout.

    On Windows: ``arp -a``
    On Linux/macOS: ``arp -a`` (optionally ``-i <interface>``).

    Raises:
        RuntimeError: If the arp command fails or is not found.
    """
    cmd: List[str] = ["arp", "-a"]
    if interface and platform.system() != "Windows":
        cmd.extend(["-i", interface])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except FileNotFoundError:
        raise RuntimeError("'arp' command not found on this system")
    except subprocess.TimeoutExpired:
        raise RuntimeError("'arp' command timed out after 30 seconds")

    if result.returncode != 0:
        raise RuntimeError(
            f"'arp' command failed (exit {result.returncode}): "
            f"{result.stderr.strip()}"
        )
    return result.stdout


def _parse_arp_output(output: str) -> List[NetworkDevice]:
    """Parse ``arp -a`` output into a list of *NetworkDevice* entries.

    Handles both Windows and Unix output formats.
    Filters out multicast (224.0.0.0/4), link-local (169.254.0.0/16),
    and broadcast addresses.

    Windows example line::

        192.168.1.1           aa-bb-cc-dd-ee-ff     dynamic

    Unix example line::

        ? (192.168.1.1) at aa:bb:cc:dd:ee:ff [ether] on eth0
    """
    devices: List[NetworkDevice] = []
    seen_macs: set[str] = set()

    # IP pattern: four octets.
    ip_re = re.compile(r"(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})")

    for line in output.splitlines():
        mac_match = _MAC_RE.search(line)
        if not mac_match:
            continue
        ip_match = ip_re.search(line)
        if not ip_match:
            continue

        mac = _normalise_mac(mac_match.group())
        ip = ip_match.group()

        # Skip broadcast / incomplete entries.
        if mac == "FF:FF:FF:FF:FF:FF" or mac == "00:00:00:00:00:00":
            continue

        # Skip multicast MACs (first octet LSB is 1, e.g. 01:00:5E:*).
        first_octet = int(mac[:2], 16)
        if first_octet & 1:
            continue

        # Skip multicast IPs (224.0.0.0/4) and link-local (169.254.0.0/16).
        try:
            ip_obj = ipaddress.IPv4Address(ip)
            if ip_obj.is_multicast or ip_obj.is_link_local:
                continue
        except ValueError:
            continue

        if mac not in seen_macs:
            seen_macs.add(mac)
            devices.append(NetworkDevice(ip=ip, mac=mac))

    return devices


def arp_scan(interface: Optional[str] = None) -> List[NetworkDevice]:
    """Run an ARP scan and return discovered devices.

    On Windows, first performs a quick subnet ping sweep to populate
    the ARP cache (since ``arp -a`` only shows cached entries).

    Args:
        interface: Network interface name (Linux/macOS only,
            e.g. ``"eth0"``).  Ignored on Windows.

    Returns:
        List of :class:`NetworkDevice` with *ip* and *mac* fields.

    Raises:
        RuntimeError: If the underlying ``arp`` command fails.
    """
    _populate_arp_cache()
    output = _run_arp_command(interface)
    devices = _parse_arp_output(output)
    logger.info("ARP scan found %d device(s)", len(devices))
    return devices


# ── Subnet ping sweep ───────────────────────────────────────────────


def _get_local_subnet() -> Optional[ipaddress.IPv4Network]:
    """Detect the local /24 subnet from the machine's default IP."""
    try:
        # Connect to a public DNS IP (no traffic sent) to find local IP.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            local_ip = s.getsockname()[0]
        network = ipaddress.IPv4Network(f"{local_ip}/24", strict=False)
        return network
    except (OSError, ValueError) as exc:
        logger.warning("Could not detect local subnet: %s", exc)
        return None


def _ping_host(ip: str) -> None:
    """Send a single ping to *ip* with a short timeout (fire-and-forget)."""
    try:
        if platform.system() == "Windows":
            subprocess.run(
                ["ping", "-n", "1", "-w", "200", str(ip)],
                capture_output=True,
                timeout=2,
            )
        else:
            subprocess.run(
                ["ping", "-c", "1", "-W", "1", str(ip)],
                capture_output=True,
                timeout=2,
            )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass  # Best-effort — ignore failures.


def _populate_arp_cache() -> None:
    """Ping-sweep the local /24 subnet to populate the ARP cache.

    Uses a thread pool to ping all 254 hosts concurrently so the
    sweep completes in ~2 seconds rather than minutes.
    """
    subnet = _get_local_subnet()
    if subnet is None:
        logger.debug("Skipping ARP cache population — subnet unknown")
        return

    hosts = [str(ip) for ip in subnet.hosts()]
    logger.info("Ping-sweeping %d hosts on %s to populate ARP cache …", len(hosts), subnet)

    with concurrent.futures.ThreadPoolExecutor(max_workers=64) as pool:
        pool.map(_ping_host, hosts)


# ── MAC vendor lookup ────────────────────────────────────────────────

_oui_cache: Optional[Dict[str, str]] = None


def _load_oui_table(path: Optional[str] = None) -> Dict[str, str]:
    """Load the OUI prefix → vendor mapping from a JSON file.

    The file maps ``"AA:BB:CC"`` (first 3 octets) to a vendor name.
    Results are cached after the first call.
    """
    global _oui_cache  # noqa: PLW0603
    if _oui_cache is not None:
        return _oui_cache

    oui_path = path or os.path.normpath(_DEFAULT_OUI_PATH)
    try:
        with open(oui_path, encoding="utf-8") as fh:
            raw = json.load(fh)
        # Normalise keys to upper-case colon-separated.
        _oui_cache = {
            _normalise_mac(k): v for k, v in raw.items()
        }
    except (FileNotFoundError, json.JSONDecodeError) as exc:
        logger.warning("Could not load OUI table from %s: %s", oui_path, exc)
        _oui_cache = {}

    return _oui_cache


def resolve_mac_vendor(
    mac: str,
    *,
    oui_path: Optional[str] = None,
) -> str:
    """Return the vendor name for a MAC address.

    Uses the first 3 octets (OUI prefix) to look up the vendor in the
    local JSON table.

    Args:
        mac: A MAC address string (``"AA:BB:CC:DD:EE:FF"`` or
            ``"AA-BB-CC-DD-EE-FF"``).
        oui_path: Optional custom path to the OUI JSON file.

    Returns:
        Vendor name string, or ``"Unknown"`` if not found.
    """
    table = _load_oui_table(oui_path)
    prefix = _normalise_mac(mac)[:8]  # "AA:BB:CC"
    return table.get(prefix, "Unknown")


def reset_oui_cache() -> None:
    """Clear the cached OUI table (useful for testing)."""
    global _oui_cache  # noqa: PLW0603
    _oui_cache = None
