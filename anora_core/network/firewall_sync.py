"""Firewall sync — auto-block threat IPs via OS firewall rules (K-bonus.2).

Provides :class:`FirewallSync` which can add/remove block rules on
Windows (``netsh advfirewall``) and Linux (``iptables``).  Rules are
tracked in a JSON state file so they can be cleaned up after a cooloff
period.

Safety:
* Only *block* rules are created (INPUT DROP / inbound deny).
* Private/loopback IPs are never blocked.
* A maximum rule count prevents runaway rule creation.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import subprocess
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_RULE_PREFIX = "Anora-Block-"  # prefix for firewall rule names (Windows)
MAX_RULES = 500  # safety cap — never create more than this many rules

DEFAULT_STATE_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        os.pardir,
        "data",
        "runtime",
        "firewall_state.json",
    )
)

DEFAULT_COOLOFF_SECONDS = 24 * 3600  # 24 hours


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class BlockRule:
    """Metadata for a single firewall block rule."""

    ip: str
    reason: str
    created_at: str  # ISO-8601
    expires_at: float  # Unix timestamp


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _load_state(path: str) -> Dict[str, dict]:
    """Load ``{ip: rule_dict}`` from *path*."""
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        logger.warning("Corrupt firewall state at %s — resetting", path)
        return {}


def _save_state(path: str, state: Dict[str, dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)


# ---------------------------------------------------------------------------
# OS-level firewall helpers
# ---------------------------------------------------------------------------

def _is_private_or_loopback(ip: str) -> bool:
    """Refuse to block private/loopback addresses."""
    try:
        parts = ip.split(".")
        if len(parts) != 4:
            return True  # not a valid IPv4 — refuse
        first, second = int(parts[0]), int(parts[1])
        if first == 127 or first == 10:
            return True
        if first == 172 and 16 <= second <= 31:
            return True
        if first == 192 and second == 168:
            return True
        if ip == "0.0.0.0":
            return True
    except (ValueError, IndexError):
        return True
    return False


def _add_rule_windows(ip: str, rule_name: str) -> bool:
    """Add an inbound block rule via ``netsh advfirewall``."""
    try:
        subprocess.check_call(
            [
                "netsh", "advfirewall", "firewall", "add", "rule",
                f"name={rule_name}",
                "dir=in",
                "action=block",
                f"remoteip={ip}",
                "protocol=any",
            ],
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        logger.error("Failed to add Windows firewall rule for %s: %s", ip, exc)
        return False


def _remove_rule_windows(rule_name: str) -> bool:
    """Remove a named firewall rule on Windows."""
    try:
        subprocess.check_call(
            [
                "netsh", "advfirewall", "firewall", "delete", "rule",
                f"name={rule_name}",
            ],
            timeout=10,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        logger.error("Failed to remove Windows firewall rule %s: %s", rule_name, exc)
        return False


def _add_rule_linux(ip: str) -> bool:
    """Add an iptables INPUT DROP rule for *ip*."""
    try:
        subprocess.check_call(
            ["iptables", "-A", "INPUT", "-s", ip, "-j", "DROP"],
            timeout=10,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        logger.error("Failed to add iptables rule for %s: %s", ip, exc)
        return False


def _remove_rule_linux(ip: str) -> bool:
    """Remove an iptables INPUT DROP rule for *ip*."""
    try:
        subprocess.check_call(
            ["iptables", "-D", "INPUT", "-s", ip, "-j", "DROP"],
            timeout=10,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except (subprocess.SubprocessError, FileNotFoundError, OSError) as exc:
        logger.error("Failed to remove iptables rule for %s: %s", ip, exc)
        return False


# ---------------------------------------------------------------------------
# FirewallSync
# ---------------------------------------------------------------------------

class FirewallSync:
    """Manage OS-level firewall block rules for threat IPs.

    Parameters
    ----------
    state_path : str, optional
        Path to the JSON state file tracking active rules.
    cooloff_seconds : int
        How long a block rule stays active before auto-removal.
        Default 24 hours.
    dry_run : bool
        If ``True``, skip actual OS commands (for testing).
    """

    def __init__(
        self,
        state_path: Optional[str] = None,
        cooloff_seconds: int = DEFAULT_COOLOFF_SECONDS,
        dry_run: bool = False,
    ) -> None:
        self._path = state_path or DEFAULT_STATE_PATH
        self._cooloff = cooloff_seconds
        self._dry_run = dry_run
        self._system = platform.system().lower()
        self._lock = threading.Lock()
        self._state = _load_state(self._path)

    # -- public API ---------------------------------------------------------

    def add_block_rule(self, ip: str, reason: str = "threat detected") -> bool:
        """Block inbound traffic from *ip*.

        Returns ``True`` if the rule was added (or already exists),
        ``False`` on failure or if the IP is private/loopback.
        """
        if _is_private_or_loopback(ip):
            logger.debug("Refusing to block private/loopback IP %s", ip)
            return False

        with self._lock:
            if ip in self._state:
                logger.debug("Block rule already exists for %s", ip)
                return True

            if len(self._state) >= MAX_RULES:
                logger.warning(
                    "Max firewall rules (%d) reached — not blocking %s",
                    MAX_RULES, ip,
                )
                return False

            rule_name = f"{_RULE_PREFIX}{ip.replace('.', '-')}"
            now = time.time()

            if not self._dry_run:
                if self._system == "windows":
                    ok = _add_rule_windows(ip, rule_name)
                else:
                    ok = _add_rule_linux(ip)
                if not ok:
                    return False

            self._state[ip] = {
                "rule_name": rule_name,
                "reason": reason,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "expires_at": now + self._cooloff,
            }
            _save_state(self._path, self._state)
            logger.info("Blocked %s — reason: %s (cooloff=%ds)", ip, reason, self._cooloff)
            return True

    def remove_block_rule(self, ip: str) -> bool:
        """Remove the block rule for *ip*.

        Returns ``True`` if removed, ``False`` if not found or failed.
        """
        with self._lock:
            entry = self._state.pop(ip, None)
            if entry is None:
                return False

            if not self._dry_run:
                if self._system == "windows":
                    _remove_rule_windows(entry["rule_name"])
                else:
                    _remove_rule_linux(ip)

            _save_state(self._path, self._state)
            logger.info("Unblocked %s", ip)
            return True

    def cleanup_expired(self) -> List[str]:
        """Remove all rules past their cooloff period.

        Returns a list of IPs that were unblocked.
        """
        now = time.time()
        expired: List[str] = []

        with self._lock:
            for ip, entry in list(self._state.items()):
                if now >= entry.get("expires_at", 0):
                    expired.append(ip)

            for ip in expired:
                entry = self._state.pop(ip)
                if not self._dry_run:
                    if self._system == "windows":
                        _remove_rule_windows(entry["rule_name"])
                    else:
                        _remove_rule_linux(ip)
                logger.info("Cooloff expired — unblocked %s", ip)

            if expired:
                _save_state(self._path, self._state)

        return expired

    def list_blocked(self) -> List[Dict[str, str]]:
        """Return all currently blocked IPs with metadata."""
        with self._lock:
            result = []
            for ip, entry in self._state.items():
                result.append({
                    "ip": ip,
                    "reason": entry.get("reason", ""),
                    "created_at": entry.get("created_at", ""),
                    "rule_name": entry.get("rule_name", ""),
                })
            return result

    def is_blocked(self, ip: str) -> bool:
        """Check if *ip* is currently blocked."""
        with self._lock:
            return ip in self._state

    @property
    def blocked_count(self) -> int:
        """Number of active block rules."""
        with self._lock:
            return len(self._state)
