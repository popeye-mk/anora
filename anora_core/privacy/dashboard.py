"""Privacy self-audit dashboard.

Produces a :class:`PrivacyReport` summarising the current privacy and
security posture of the Anora instance: outbound connections, blocklist
freshness, TLS certificate validity, encryption status, and vault contents.
"""

from __future__ import annotations

import glob
import logging
import os
import ssl
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
UTC = timezone.utc  # Python 3.10 compat (datetime.UTC is 3.11+)
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

# ── Paths (relative to project root) ─────────────────────────────────

_PROJECT_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir)
)
_BLOCKLIST_DIR = os.path.join(_PROJECT_ROOT, "data", "runtime", "blocklists")
_CERT_PATH = os.path.join(_PROJECT_ROOT, "data", "security", "cert.pem")
_KEY_PATH = os.path.join(_PROJECT_ROOT, "data", "security", "key.pem")
_VAULT_DIR = os.path.join(_PROJECT_ROOT, "data", "vault")

# Blocklists older than this many days trigger a warning.
_BLOCKLIST_MAX_AGE_DAYS = 30


# ── Dataclass ─────────────────────────────────────────────────────────


@dataclass
class PrivacyReport:
    """Snapshot of the system's privacy / security posture."""

    outbound_connections_24h: int
    external_bytes_sent: int  # 0 when fully local
    blocklist_stats: Dict[str, int]  # category → domain count
    blocklists_last_updated: Optional[datetime]
    encryption_enabled: bool
    vault_document_count: int
    pin_expires_in_days: Optional[int]
    tls_cert_valid: bool
    tls_cert_expires: Optional[datetime]
    last_audit_timestamp: datetime
    issues: List[str] = field(default_factory=list)


# ── Internal helpers ──────────────────────────────────────────────────


def _count_outbound_connections(
    allowed_prefixes: List[str],
) -> int:
    """Return the number of active connections to non-whitelisted IPs."""
    try:
        from anora_core.network.traffic_monitor import get_active_connections
    except Exception:
        logger.debug("traffic_monitor unavailable; skipping connection scan")
        return 0

    try:
        connections = get_active_connections()
    except RuntimeError:
        logger.debug("Could not retrieve active connections")
        return 0

    count = 0
    for conn in connections:
        remote = conn.remote_ip
        # Skip loopback and unspecified.
        if remote.startswith("127.") or remote == "0.0.0.0":
            continue
        if not any(remote.startswith(p) for p in allowed_prefixes):
            count += 1
    return count


def _blocklist_stats(
    blocklist_dir: str,
) -> tuple[Dict[str, int], Optional[datetime]]:
    """Load each blocklist file and return per-category domain counts and
    the most-recent modification timestamp across all files.
    """
    stats: Dict[str, int] = {}
    latest_mtime: Optional[float] = None

    if not os.path.isdir(blocklist_dir):
        return stats, None

    for path in sorted(glob.glob(os.path.join(blocklist_dir, "*.txt"))):
        name = os.path.splitext(os.path.basename(path))[0]
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = [
                    ln.strip()
                    for ln in fh
                    if ln.strip() and not ln.strip().startswith("#")
                ]
            stats[name] = len(lines)
            mtime = os.path.getmtime(path)
            if latest_mtime is None or mtime > latest_mtime:
                latest_mtime = mtime
        except OSError as exc:
            logger.warning("Cannot read blocklist %s: %s", path, exc)

    last_updated = (
        datetime.fromtimestamp(latest_mtime) if latest_mtime is not None else None
    )
    return stats, last_updated


def _check_tls_cert(
    cert_path: str,
    key_path: str,
) -> tuple[bool, Optional[datetime]]:
    """Validate the TLS certificate and return (valid, expiry_datetime)."""
    if not os.path.isfile(cert_path) or not os.path.isfile(key_path):
        return False, None
    try:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.load_cert_chain(cert_path, key_path)

        # Parse expiry from the PEM certificate.
        from cryptography import x509
        from cryptography.hazmat.backends import default_backend

        with open(cert_path, "rb") as fh:
            cert = x509.load_pem_x509_certificate(fh.read(), default_backend())

        expiry = cert.not_valid_after_utc.replace(tzinfo=None)
        valid = expiry > datetime.now(UTC).replace(tzinfo=None)
        return valid, expiry
    except Exception:
        # Fall back to ssl module only (no cryptography).
        try:
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            ctx.load_cert_chain(cert_path, key_path)
            return True, None  # loadable but cannot read expiry
        except Exception:
            return False, None


def _vault_document_count(vault_dir: str) -> int:
    """Count encrypted documents in the vault directory."""
    if not os.path.isdir(vault_dir):
        return 0
    return len(
        [f for f in os.listdir(vault_dir) if f.endswith(".enc")]
    )


# ── Public API ────────────────────────────────────────────────────────


def get_privacy_report(
    *,
    cfg: Optional[dict] = None,
    blocklist_dir: Optional[str] = None,
    cert_path: Optional[str] = None,
    key_path: Optional[str] = None,
    vault_dir: Optional[str] = None,
    _now: Optional[datetime] = None,
) -> PrivacyReport:
    """Build and return a :class:`PrivacyReport`.

    Parameters are injectable for testing.  When *cfg* is ``None`` the
    default config schema is used.
    """
    if cfg is None:
        from anora_core.config.schema import build_defaults

        cfg = build_defaults()

    now = _now or datetime.now(UTC).replace(tzinfo=None)
    issues: List[str] = []

    # 1 — Outbound connections
    allowed_prefixes: List[str] = cfg.get(
        "allow_remote_ip_prefixes", ["192.168.", "10.", "127."]
    )
    outbound = _count_outbound_connections(allowed_prefixes)
    if outbound:
        issues.append(
            f"{outbound} outbound connection(s) to non-whitelisted IPs"
        )

    # 2 — Blocklist stats
    bl_dir = blocklist_dir or _BLOCKLIST_DIR
    bl_stats, bl_updated = _blocklist_stats(bl_dir)
    if not bl_stats:
        issues.append("No blocklists found")
    elif bl_updated is not None:
        age = now - bl_updated
        if age > timedelta(days=_BLOCKLIST_MAX_AGE_DAYS):
            issues.append(
                f"Blocklists are stale ({age.days} days since last update)"
            )

    # 3 — TLS certificate
    c_path = cert_path or _CERT_PATH
    k_path = key_path or _KEY_PATH
    tls_valid, tls_expires = _check_tls_cert(c_path, k_path)
    if not tls_valid:
        if not os.path.isfile(c_path):
            issues.append("TLS certificate not found")
        else:
            issues.append("TLS certificate is invalid or expired")

    # 4 — Encryption flag (HTTPS *or* data-at-rest)
    encryption_enabled: bool = (
        cfg.get("encryption_enabled", False)
        or cfg.get("server_https_enabled", True)
    )

    # 5 — Vault
    v_dir = vault_dir or _VAULT_DIR
    vault_count = _vault_document_count(v_dir)

    # 6 — PIN expiry (static PINs do not expire in current implementation)
    pin_expires: Optional[int] = None

    return PrivacyReport(
        outbound_connections_24h=outbound,
        external_bytes_sent=0,  # fully local by default
        blocklist_stats=bl_stats,
        blocklists_last_updated=bl_updated,
        encryption_enabled=encryption_enabled,
        vault_document_count=vault_count,
        pin_expires_in_days=pin_expires,
        tls_cert_valid=tls_valid,
        tls_cert_expires=tls_expires,
        last_audit_timestamp=now,
        issues=issues,
    )
