"""Deep privacy & security audit.

Performs a comprehensive pass/fail audit of the Anora instance covering
PII exposure, outbound connections, blocklist freshness, TLS certificate
health, vault encryption integrity, debug settings, audit logging, and
PIN expiry.

Public API:
    run_full_audit(...)  →  AuditReport (list of AuditCheck results)
"""

from __future__ import annotations

import glob
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
UTC = timezone.utc  # Python 3.10 compat (datetime.UTC is 3.11+)
from typing import List, Optional

logger = logging.getLogger(__name__)

# ── Paths (relative to project root) ─────────────────────────────────

_PROJECT_ROOT = os.path.normpath(
    os.path.join(os.path.dirname(__file__), os.pardir, os.pardir)
)
_DATA_DIR = os.path.join(_PROJECT_ROOT, "data")
_BLOCKLIST_DIR = os.path.join(_DATA_DIR, "runtime", "blocklists")
_CERT_PATH = os.path.join(_DATA_DIR, "security", "cert.pem")
_KEY_PATH = os.path.join(_DATA_DIR, "security", "key.pem")
_VAULT_DIR = os.path.join(_DATA_DIR, "vault")
_AUDIT_LOG = os.path.join(_DATA_DIR, "logs", "anora_audit.log")

# Thresholds
_BLOCKLIST_MAX_AGE_DAYS = 30
_PIN_MAX_AGE_DAYS = 90

# PII patterns — kept intentionally simple (email addresses only).
_EMAIL_RE = re.compile(
    r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z]{2,}",
)

# Files to scan for unencrypted PII (relative to project root).
_PII_SCAN_FILES = (
    "data/memory/memory.json",
    "data/runtime/tasks.json",
    "data/runtime/notes.json",
    "data/runtime/reminders.json",
    "data/users/users.json",
)


# ── Dataclasses ───────────────────────────────────────────────────────


@dataclass
class AuditCheck:
    """Single audit check result."""

    name: str
    passed: bool
    detail: str


@dataclass
class AuditReport:
    """Aggregate result of :func:`run_full_audit`."""

    checks: List[AuditCheck] = field(default_factory=list)
    timestamp: Optional[datetime] = None

    # Convenience helpers ------------------------------------------------

    @property
    def passed(self) -> bool:
        return all(c.passed for c in self.checks)

    @property
    def failed_checks(self) -> List[AuditCheck]:
        return [c for c in self.checks if not c.passed]


# ── Individual check implementations ─────────────────────────────────


def _check_pii_in_data_files(
    base_dir: str,
    files: tuple[str, ...] = _PII_SCAN_FILES,
) -> AuditCheck:
    """Check 1 — scan data files for unencrypted email-address patterns."""
    from anora_core.privacy.encryption import _ENC_HEADER

    hits: list[str] = []
    for rel in files:
        path = os.path.join(base_dir, rel)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, "rb") as fh:
                head = fh.read(len(_ENC_HEADER))
            if head == _ENC_HEADER:
                continue  # encrypted — no PII exposure
            with open(path, encoding="utf-8", errors="replace") as fh:
                content = fh.read()
            if _EMAIL_RE.search(content):
                hits.append(rel)
        except OSError:
            continue

    if hits:
        return AuditCheck(
            name="no_unencrypted_pii",
            passed=False,
            detail=f"Email patterns found in: {', '.join(hits)}",
        )
    return AuditCheck(
        name="no_unencrypted_pii",
        passed=True,
        detail="No unencrypted PII detected in data files",
    )


def _check_outbound_connections(
    allowed_prefixes: list[str],
) -> AuditCheck:
    """Check 2 — no unexpected outbound connections."""
    try:
        from anora_core.network.traffic_monitor import get_active_connections
    except Exception:
        return AuditCheck(
            name="no_unexpected_outbound",
            passed=True,
            detail="traffic_monitor unavailable; skipped",
        )

    try:
        connections = get_active_connections()
    except RuntimeError:
        return AuditCheck(
            name="no_unexpected_outbound",
            passed=True,
            detail="Could not retrieve connections; skipped",
        )

    unexpected = []
    for conn in connections:
        remote = conn.remote_ip
        if remote.startswith("127.") or remote in ("0.0.0.0", "::1", "::"):
            continue
        if not any(remote.startswith(p) for p in allowed_prefixes):
            unexpected.append(f"{remote}:{conn.remote_port}")

    if unexpected:
        sample = unexpected[:5]
        return AuditCheck(
            name="no_unexpected_outbound",
            passed=False,
            detail=f"{len(unexpected)} unexpected outbound connection(s): {', '.join(sample)}",
        )
    return AuditCheck(
        name="no_unexpected_outbound",
        passed=True,
        detail="No unexpected outbound connections",
    )


def _check_blocklists(
    blocklist_dir: str,
    now: datetime,
) -> AuditCheck:
    """Check 3 — blocklists exist and are < 30 days old."""
    if not os.path.isdir(blocklist_dir):
        return AuditCheck(
            name="blocklists_current",
            passed=False,
            detail="Blocklist directory not found",
        )

    txt_files = sorted(glob.glob(os.path.join(blocklist_dir, "*.txt")))
    if not txt_files:
        return AuditCheck(
            name="blocklists_current",
            passed=False,
            detail="No blocklist files found",
        )

    latest_mtime: Optional[float] = None
    for path in txt_files:
        try:
            mtime = os.path.getmtime(path)
            if latest_mtime is None or mtime > latest_mtime:
                latest_mtime = mtime
        except OSError:
            continue

    if latest_mtime is None:
        return AuditCheck(
            name="blocklists_current",
            passed=False,
            detail="Could not read blocklist modification times",
        )

    last_updated = datetime.fromtimestamp(latest_mtime)
    age = now - last_updated
    if age > timedelta(days=_BLOCKLIST_MAX_AGE_DAYS):
        return AuditCheck(
            name="blocklists_current",
            passed=False,
            detail=f"Blocklists are stale ({age.days} days since last update)",
        )
    return AuditCheck(
        name="blocklists_current",
        passed=True,
        detail=f"Blocklists updated {age.days} day(s) ago",
    )


def _check_tls_cert(
    cert_path: str,
    key_path: str,
) -> AuditCheck:
    """Check 4 — TLS certificate exists and is valid."""
    if not os.path.isfile(cert_path) or not os.path.isfile(key_path):
        return AuditCheck(
            name="tls_certificate_valid",
            passed=False,
            detail="TLS certificate or key file not found",
        )
    try:
        import ssl

        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.load_cert_chain(cert_path, key_path)

        from cryptography import x509
        from cryptography.hazmat.backends import default_backend

        with open(cert_path, "rb") as fh:
            cert = x509.load_pem_x509_certificate(fh.read(), default_backend())
        expiry = cert.not_valid_after_utc.replace(tzinfo=None)
        now_utc = datetime.now(UTC).replace(tzinfo=None)
        if expiry <= now_utc:
            return AuditCheck(
                name="tls_certificate_valid",
                passed=False,
                detail=f"TLS certificate expired on {expiry.isoformat()}",
            )
        return AuditCheck(
            name="tls_certificate_valid",
            passed=True,
            detail=f"TLS certificate valid until {expiry.isoformat()}",
        )
    except Exception as exc:
        return AuditCheck(
            name="tls_certificate_valid",
            passed=False,
            detail=f"TLS certificate check failed: {exc}",
        )


def _check_vault_encryption(
    vault_dir: str,
    encryption_key: Optional[bytes] = None,
) -> AuditCheck:
    """Check 5 — vault encryption intact (can decrypt test document)."""
    index_path = os.path.join(vault_dir, "vault_index.json")
    if not os.path.isfile(index_path):
        return AuditCheck(
            name="vault_encryption_intact",
            passed=True,
            detail="No vault index found (vault unused or empty)",
        )

    import json

    try:
        with open(index_path, encoding="utf-8") as fh:
            index = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        return AuditCheck(
            name="vault_encryption_intact",
            passed=False,
            detail=f"Cannot read vault index: {exc}",
        )

    docs = index.get("documents", [])
    if not docs:
        return AuditCheck(
            name="vault_encryption_intact",
            passed=True,
            detail="Vault is empty; nothing to verify",
        )

    # Try to decrypt the first document as a sanity check.
    if encryption_key is None:
        return AuditCheck(
            name="vault_encryption_intact",
            passed=True,
            detail=f"Vault has {len(docs)} document(s); no key supplied to verify decryption",
        )

    first = docs[0]
    enc_file = os.path.join(vault_dir, f"{first.get('file_id', first.get('id', ''))}.enc")
    if not os.path.isfile(enc_file):
        return AuditCheck(
            name="vault_encryption_intact",
            passed=False,
            detail=f"Encrypted file missing for document '{first.get('name', '?')}'",
        )

    try:
        from anora_core.privacy.encryption import decrypt_data

        with open(enc_file, "rb") as fh:
            ciphertext = fh.read()
        decrypt_data(ciphertext, encryption_key)
    except Exception as exc:
        return AuditCheck(
            name="vault_encryption_intact",
            passed=False,
            detail=f"Vault decryption test failed: {exc}",
        )

    return AuditCheck(
        name="vault_encryption_intact",
        passed=True,
        detail=f"Successfully decrypted test document from vault ({len(docs)} total)",
    )


def _check_debug_settings(cfg: dict) -> AuditCheck:
    """Check 6 — no debug/dev settings left on."""
    problems: list[str] = []

    if cfg.get("remote_gui_test_no_auth"):
        problems.append("remote_gui_test_no_auth is enabled")

    if os.environ.get("ANORA_ENV", "").lower() == "development":
        problems.append("ANORA_ENV is set to 'development'")

    if problems:
        return AuditCheck(
            name="no_debug_settings",
            passed=False,
            detail="; ".join(problems),
        )
    return AuditCheck(
        name="no_debug_settings",
        passed=True,
        detail="No debug/dev settings detected",
    )


def _check_audit_logging(
    audit_log_path: str,
) -> AuditCheck:
    """Check 7 — audit logging is enabled and the log file exists."""
    if not audit_log_path:
        return AuditCheck(
            name="audit_logging_enabled",
            passed=False,
            detail="Audit log path is not configured",
        )
    if not os.path.isfile(audit_log_path):
        return AuditCheck(
            name="audit_logging_enabled",
            passed=False,
            detail=f"Audit log file does not exist: {audit_log_path}",
        )
    try:
        size = os.path.getsize(audit_log_path)
    except OSError:
        size = 0
    if size == 0:
        return AuditCheck(
            name="audit_logging_enabled",
            passed=False,
            detail="Audit log file is empty (logging may not be active)",
        )
    return AuditCheck(
        name="audit_logging_enabled",
        passed=True,
        detail=f"Audit log active ({size:,} bytes)",
    )


def _check_pin_expiry(
    cfg: dict,
    now: datetime,
) -> AuditCheck:
    """Check 8 — PIN not expired (if auth is enabled).

    Uses ``pin_set_at`` (ISO-8601 string) from config when available.
    If no PIN is configured the check passes (auth not enabled).
    """
    pin = cfg.get("pin", "")
    if not pin:
        return AuditCheck(
            name="pin_not_expired",
            passed=True,
            detail="No PIN configured (auth not enabled)",
        )

    pin_set_at_str = cfg.get("pin_set_at")
    if not pin_set_at_str:
        return AuditCheck(
            name="pin_not_expired",
            passed=True,
            detail="PIN is set but no pin_set_at recorded; cannot determine age",
        )

    try:
        pin_set_at = datetime.fromisoformat(pin_set_at_str)
    except (ValueError, TypeError):
        return AuditCheck(
            name="pin_not_expired",
            passed=False,
            detail=f"Invalid pin_set_at value: {pin_set_at_str!r}",
        )

    max_age = cfg.get("pin_max_age_days", _PIN_MAX_AGE_DAYS)
    age = now - pin_set_at
    if age > timedelta(days=max_age):
        return AuditCheck(
            name="pin_not_expired",
            passed=False,
            detail=f"PIN is {age.days} days old (max {max_age}); please rotate",
        )
    return AuditCheck(
        name="pin_not_expired",
        passed=True,
        detail=f"PIN age: {age.days} day(s) (max {max_age})",
    )


# ── Public API ────────────────────────────────────────────────────────


def run_full_audit(
    *,
    cfg: Optional[dict] = None,
    base_dir: Optional[str] = None,
    blocklist_dir: Optional[str] = None,
    cert_path: Optional[str] = None,
    key_path: Optional[str] = None,
    vault_dir: Optional[str] = None,
    audit_log_path: Optional[str] = None,
    encryption_key: Optional[bytes] = None,
    _now: Optional[datetime] = None,
) -> AuditReport:
    """Run all audit checks and return an :class:`AuditReport`.

    All path parameters are injectable for testing.  When *cfg* is
    ``None`` the default config schema is used.
    """
    if cfg is None:
        from anora_core.config.schema import build_defaults

        cfg = build_defaults()

    now = _now or datetime.now(UTC).replace(tzinfo=None)
    bd = base_dir or _PROJECT_ROOT
    report = AuditReport(timestamp=now)

    # 1 — PII scan
    report.checks.append(_check_pii_in_data_files(bd))

    # 2 — Outbound connections
    allowed = cfg.get(
        "allow_remote_ip_prefixes", ["192.168.", "10.", "127."]
    )
    report.checks.append(_check_outbound_connections(allowed))

    # 3 — Blocklists freshness
    report.checks.append(
        _check_blocklists(blocklist_dir or _BLOCKLIST_DIR, now)
    )

    # 4 — TLS certificate
    report.checks.append(
        _check_tls_cert(cert_path or _CERT_PATH, key_path or _KEY_PATH)
    )

    # 5 — Vault encryption integrity
    report.checks.append(
        _check_vault_encryption(vault_dir or _VAULT_DIR, encryption_key)
    )

    # 6 — Debug / dev settings
    report.checks.append(_check_debug_settings(cfg))

    # 7 — Audit logging
    log_path = audit_log_path
    if log_path is None:
        log_path = os.path.join(bd, cfg.get("audit_log", "data/logs/anora_audit.log"))
    report.checks.append(_check_audit_logging(log_path))

    # 8 — PIN expiry
    report.checks.append(_check_pin_expiry(cfg, now))

    return report
