"""Network traffic monitor — active connection scanning and threat detection.

Parses live connection data from ``netstat`` (Windows) or ``ss`` (Linux)
and compares against known threat-IP lists and known devices to flag
suspicious activity.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import platform
import re
import socket
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Set

logger = logging.getLogger(__name__)

# Default path for the threat-IP list.
_DEFAULT_THREAT_IPS_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        os.pardir,
        "data",
        "runtime",
        "blocklists",
        "threat_ips.txt",
    )
)

# Hours considered "normal" (inclusive).  Traffic outside this window is
# flagged as odd-hour.  Configurable via *normal_hours* parameter.
DEFAULT_NORMAL_HOURS = (6, 23)

# ---------------------------------------------------------------------------
# Well-known IP ranges → organisation / service label.
# Each entry is (network, label).  Checked in order; first match wins.
# ---------------------------------------------------------------------------
_WELL_KNOWN_RANGES: list[tuple[ipaddress.IPv4Network, str]] = [
    # Microsoft (Azure, OneDrive, Office 365, Teams, etc.)
    (ipaddress.IPv4Network("13.64.0.0/11"), "Microsoft Azure"),
    (ipaddress.IPv4Network("13.104.0.0/14"), "Microsoft 365"),
    (ipaddress.IPv4Network("20.0.0.0/11"), "Microsoft Azure"),
    (ipaddress.IPv4Network("20.33.0.0/16"), "Microsoft Azure"),
    (ipaddress.IPv4Network("20.40.0.0/13"), "Microsoft Azure"),
    (ipaddress.IPv4Network("20.128.0.0/16"), "Microsoft Azure"),
    (ipaddress.IPv4Network("40.64.0.0/10"), "Microsoft Azure"),
    (ipaddress.IPv4Network("52.96.0.0/12"), "Microsoft 365"),
    (ipaddress.IPv4Network("52.108.0.0/14"), "Microsoft 365"),
    (ipaddress.IPv4Network("52.112.0.0/14"), "Microsoft Teams"),
    (ipaddress.IPv4Network("52.120.0.0/14"), "Microsoft 365"),
    (ipaddress.IPv4Network("104.208.0.0/13"), "Microsoft Azure"),
    (ipaddress.IPv4Network("134.170.0.0/16"), "Microsoft"),
    (ipaddress.IPv4Network("150.171.0.0/16"), "Microsoft"),
    (ipaddress.IPv4Network("157.55.0.0/16"), "Microsoft"),
    (ipaddress.IPv4Network("172.187.0.0/16"), "Microsoft Azure"),
    # Google / Google Cloud
    (ipaddress.IPv4Network("34.0.0.0/9"), "Google Cloud"),
    (ipaddress.IPv4Network("35.184.0.0/13"), "Google Cloud"),
    (ipaddress.IPv4Network("74.125.0.0/16"), "Google"),
    (ipaddress.IPv4Network("142.250.0.0/15"), "Google"),
    (ipaddress.IPv4Network("172.217.0.0/16"), "Google"),
    (ipaddress.IPv4Network("216.58.0.0/16"), "Google"),
    # Amazon Web Services
    (ipaddress.IPv4Network("3.0.0.0/9"), "AWS"),
    (ipaddress.IPv4Network("18.0.0.0/11"), "AWS"),
    (ipaddress.IPv4Network("18.128.0.0/9"), "AWS"),
    (ipaddress.IPv4Network("52.0.0.0/11"), "AWS"),
    (ipaddress.IPv4Network("54.64.0.0/11"), "AWS"),
    (ipaddress.IPv4Network("100.24.0.0/13"), "AWS"),
    (ipaddress.IPv4Network("174.129.0.0/16"), "AWS"),
    # Cloudflare
    (ipaddress.IPv4Network("104.16.0.0/13"), "Cloudflare"),
    (ipaddress.IPv4Network("172.64.0.0/13"), "Cloudflare"),
    (ipaddress.IPv4Network("1.1.1.0/24"), "Cloudflare DNS"),
    # Akamai
    (ipaddress.IPv4Network("23.0.0.0/12"), "Akamai CDN"),
    (ipaddress.IPv4Network("96.16.0.0/15"), "Akamai CDN"),
    (ipaddress.IPv4Network("104.64.0.0/10"), "Akamai CDN"),
    # Norton / Symantec / Gen Digital
    (ipaddress.IPv4Network("199.16.128.0/20"), "NortonLifeLock"),
    # Apple
    (ipaddress.IPv4Network("17.0.0.0/8"), "Apple"),
    # Valve / Steam
    (ipaddress.IPv4Network("155.133.224.0/19"), "Valve/Steam"),
    (ipaddress.IPv4Network("162.254.192.0/21"), "Valve/Steam"),
    (ipaddress.IPv4Network("185.25.180.0/22"), "Valve/Steam"),
    (ipaddress.IPv4Network("208.64.200.0/21"), "Valve/Steam"),
    # Discord
    (ipaddress.IPv4Network("162.159.128.0/17"), "Discord/Cloudflare"),
    # OpenAI
    (ipaddress.IPv4Network("13.107.253.0/24"), "GitHub/Microsoft"),
]


def identify_remote_service(ip: str) -> str | None:
    """Return a human-readable service label for *ip*, or *None*.

    First checks the static well-known ranges, then falls back to a
    cached reverse-DNS lookup.
    """
    try:
        addr = ipaddress.IPv4Address(ip)
    except (ipaddress.AddressValueError, ValueError):
        return None

    for network, label in _WELL_KNOWN_RANGES:
        if addr in network:
            return label

    # Fallback: try reverse-DNS (cached by OS) — fast on cache hit.
    try:
        hostname = socket.getfqdn(ip)
        if hostname and hostname != ip:
            return hostname
    except OSError:
        pass

    return None

# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------


@dataclass
class ConnectionInfo:
    """A single active network connection."""

    local_ip: str
    local_port: int
    remote_ip: str
    remote_port: int
    pid: int
    process_name: str
    state: str


@dataclass
class SuspiciousAlert:
    """A connection flagged as suspicious."""

    connection: ConnectionInfo
    reason: str
    severity: str  # "critical", "high", "medium", "low"


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------

# Regex for a Windows netstat -ano line:
#   TCP    192.168.1.5:49762      93.184.216.34:443      ESTABLISHED     1234
_NETSTAT_LINE_RE = re.compile(
    r"^\s*(TCP|UDP)\s+"
    r"(\d+\.\d+\.\d+\.\d+):(\d+)\s+"
    r"(\d+\.\d+\.\d+\.\d+):(\d+)\s+"
    r"(\S+)\s+"
    r"(\d+)\s*$",
    re.IGNORECASE,
)

# Regex for a Linux ss -tunap line:
#   tcp   ESTAB  0  0  192.168.1.5:49762  93.184.216.34:443  users:(("firefox",pid=1234,fd=42))
_SS_LINE_RE = re.compile(
    r"^\s*(tcp|udp)\s+"
    r"(\S+)\s+"            # state
    r"\d+\s+\d+\s+"       # recv-q / send-q
    r"(\d+\.\d+\.\d+\.\d+):(\d+)\s+"   # local addr:port
    r"(\d+\.\d+\.\d+\.\d+):(\d+)\s*"   # remote addr:port
    r"(?:users:\(\(\"([^\"]*)\",pid=(\d+).*?\)\))?"  # optional users
)


def _resolve_pid_name_windows(pid: int) -> str:
    """Best-effort process name for a PID on Windows."""
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        # Output: "name.exe","1234","Console","1","12,345 K"
        parts = out.strip().split(",")
        if parts:
            return parts[0].strip('"')
    except Exception:
        pass
    return "unknown"


def parse_netstat_output(raw: str) -> List[ConnectionInfo]:
    """Parse Windows ``netstat -ano`` output into :class:`ConnectionInfo` list."""
    results: List[ConnectionInfo] = []
    for line in raw.splitlines():
        m = _NETSTAT_LINE_RE.match(line)
        if not m:
            continue
        local_ip = m.group(2)
        local_port = int(m.group(3))
        remote_ip = m.group(4)
        remote_port = int(m.group(5))
        state = m.group(6)
        pid = int(m.group(7))
        results.append(
            ConnectionInfo(
                local_ip=local_ip,
                local_port=local_port,
                remote_ip=remote_ip,
                remote_port=remote_port,
                pid=pid,
                process_name="",  # resolved later if needed
                state=state,
            )
        )
    return results


def parse_ss_output(raw: str) -> List[ConnectionInfo]:
    """Parse Linux ``ss -tunap`` output into :class:`ConnectionInfo` list."""
    results: List[ConnectionInfo] = []
    for line in raw.splitlines():
        m = _SS_LINE_RE.match(line)
        if not m:
            continue
        state = m.group(2)
        local_ip = m.group(3)
        local_port = int(m.group(4))
        remote_ip = m.group(5)
        remote_port = int(m.group(6))
        process_name = m.group(7) or ""
        pid = int(m.group(8)) if m.group(8) else 0
        results.append(
            ConnectionInfo(
                local_ip=local_ip,
                local_port=local_port,
                remote_ip=remote_ip,
                remote_port=remote_port,
                pid=pid,
                process_name=process_name,
                state=state,
            )
        )
    return results


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_active_connections() -> List[ConnectionInfo]:
    """Return a list of active TCP/UDP connections on this host.

    Uses ``netstat -ano`` on Windows and ``ss -tunap`` on Linux.

    Raises:
        RuntimeError: If the subprocess command fails.
    """
    system = platform.system().lower()
    try:
        if system == "windows":
            raw = subprocess.check_output(
                ["netstat", "-ano"],
                text=True,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            connections = parse_netstat_output(raw)
            # Best-effort PID→name resolution (batch).
            pid_names: dict[int, str] = {}
            for conn in connections:
                if conn.pid and conn.pid not in pid_names:
                    pid_names[conn.pid] = _resolve_pid_name_windows(conn.pid)
                conn.process_name = pid_names.get(conn.pid, "unknown")
            return connections
        else:
            raw = subprocess.check_output(
                ["ss", "-tunap"],
                text=True,
                timeout=15,
            )
            return parse_ss_output(raw)
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        raise RuntimeError(f"Failed to retrieve active connections: {exc}") from exc


def load_threat_ips(path: Optional[str] = None) -> Set[str]:
    """Load a set of known-threat IP addresses from a text file.

    The file is expected to contain one IP per line.  Blank lines and
    lines starting with ``#`` are ignored.

    Args:
        path: Path to the threat-IP file.  Defaults to
            ``data/runtime/blocklists/threat_ips.txt``.

    Returns:
        A set of IP address strings.
    """
    filepath = path or _DEFAULT_THREAT_IPS_PATH
    ips: Set[str] = set()
    if not os.path.isfile(filepath):
        logger.debug("Threat-IP file not found: %s", filepath)
        return ips
    try:
        with open(filepath, encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped and not stripped.startswith("#"):
                    ips.add(stripped)
    except OSError as exc:
        logger.warning("Could not load threat IPs from %s: %s", filepath, exc)
    return ips


def detect_suspicious(
    connections: List[ConnectionInfo],
    threat_ips: Set[str],
    known_devices: Optional[Set[str]] = None,
    *,
    normal_hours: tuple[int, int] = DEFAULT_NORMAL_HOURS,
    now: Optional[datetime] = None,
) -> List[SuspiciousAlert]:
    """Analyse connections and return alerts for suspicious activity.

    Checks performed:

    1. **Threat-IP match** — remote IP is in *threat_ips*.
    2. **Unknown device outbound** — remote IP not in *known_devices*
       and not a private/loopback address (low severity, informational).
    3. **Odd-hour traffic** — current hour is outside *normal_hours*.

    Args:
        connections: Output of :func:`get_active_connections` or a parser.
        threat_ips: Set of known malicious IPs.
        known_devices: Set of trusted remote IPs (LAN devices, etc.).
            If *None*, the unknown-device check is skipped.
        normal_hours: ``(start_hour, end_hour)`` inclusive range of
            "normal" hours (0–23).  Defaults to ``(6, 23)``.
        now: Override current time (for testing).

    Returns:
        A list of :class:`SuspiciousAlert` objects.
    """
    alerts: List[SuspiciousAlert] = []
    current_time = now or datetime.now()
    current_hour = current_time.hour
    start_h, end_h = normal_hours

    for conn in connections:
        remote = conn.remote_ip

        # 1. Threat-IP match
        if remote in threat_ips:
            alerts.append(
                SuspiciousAlert(
                    connection=conn,
                    reason="connection to threat IP",
                    severity="critical",
                )
            )
            continue  # already flagged — skip lower-severity checks

        # 2. Unknown device outbound
        if known_devices is not None and remote not in known_devices:
            if not _is_private_or_loopback(remote):
                service = identify_remote_service(remote)
                if service:
                    reason = f"outbound to {service} ({remote})"
                else:
                    reason = f"unknown remote endpoint ({remote})"
                alerts.append(
                    SuspiciousAlert(
                        connection=conn,
                        reason=reason,
                        severity="low",
                    )
                )

        # 3. Odd-hour traffic
        if start_h <= end_h:
            is_normal = start_h <= current_hour <= end_h
        else:
            # Wraps midnight, e.g. (22, 5)
            is_normal = current_hour >= start_h or current_hour <= end_h

        if not is_normal:
            alerts.append(
                SuspiciousAlert(
                    connection=conn,
                    reason="odd-hour traffic",
                    severity="medium",
                )
            )

    return alerts


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _is_private_or_loopback(ip: str) -> bool:
    """Return True if *ip* is a private (RFC 1918) or loopback address."""
    try:
        parts = ip.split(".")
        if len(parts) != 4:
            return False
        first = int(parts[0])
        second = int(parts[1])
        if first == 127:
            return True
        if first == 10:
            return True
        if first == 172 and 16 <= second <= 31:
            return True
        if first == 192 and second == 168:
            return True
        if ip == "0.0.0.0":
            return True
    except (ValueError, IndexError):
        return False
    return False
