"""Tests for anora_core.privacy.dashboard — privacy self-audit."""

from __future__ import annotations

import os
import tempfile
import textwrap
from datetime import datetime, timedelta, timezone
UTC = timezone.utc  # Python 3.10 compat (datetime.UTC is 3.11+)
from unittest.mock import patch

import pytest

from anora_core.privacy.dashboard import (
    PrivacyReport,
    _BLOCKLIST_MAX_AGE_DAYS,
    _blocklist_stats,
    _vault_document_count,
    get_privacy_report,
)

# ── Helpers ───────────────────────────────────────────────────────────


def _write_blocklist(directory: str, name: str, lines: int, age_days: int = 0):
    """Write a fake blocklist with *lines* domains, optionally back-dated."""
    path = os.path.join(directory, f"{name}.txt")
    with open(path, "w", encoding="utf-8") as fh:
        for i in range(lines):
            fh.write(f"example{i}.com\n")
    if age_days:
        import time

        old = time.time() - age_days * 86400
        os.utime(path, (old, old))
    return path


def _make_cert_pair(directory: str):
    """Generate a minimal self-signed cert + key via the ``cryptography`` lib.

    Falls back to writing dummy PEM-shaped files if the library is
    unavailable (the dashboard should still detect "loadable" vs "missing").
    """
    cert_path = os.path.join(directory, "cert.pem")
    key_path = os.path.join(directory, "key.pem")
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.x509.oid import NameOID

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name(
            [x509.NameAttribute(NameOID.COMMON_NAME, "test")]
        )
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(UTC))
            .not_valid_after(datetime.now(UTC) + timedelta(days=365))
            .sign(key, hashes.SHA256())
        )
        with open(cert_path, "wb") as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(key_path, "wb") as f:
            f.write(
                key.private_bytes(
                    serialization.Encoding.PEM,
                    serialization.PrivateFormat.TraditionalOpenSSL,
                    serialization.NoEncryption(),
                )
            )
    except ImportError:
        pytest.skip("cryptography package not installed")
    return cert_path, key_path


# ── Tests ─────────────────────────────────────────────────────────────


class TestReportPopulatesAllFields:
    """get_privacy_report() returns a PrivacyReport with every field set."""

    def test_report_populates_all_fields(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 5)
        _write_blocklist(bl_dir, "malware", 3)

        cert_path, key_path = _make_cert_pair(str(tmp_path))
        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)

        now = datetime(2026, 4, 8, 12, 0, 0)

        with patch(
            "anora_core.privacy.dashboard._count_outbound_connections",
            return_value=0,
        ):
            report = get_privacy_report(
                cfg={
                    "server_https_enabled": True,
                    "allow_remote_ip_prefixes": ["192.168."],
                },
                blocklist_dir=bl_dir,
                cert_path=cert_path,
                key_path=key_path,
                vault_dir=vault_dir,
                _now=now,
            )

        assert isinstance(report, PrivacyReport)
        assert report.outbound_connections_24h == 0
        assert report.external_bytes_sent == 0
        assert report.blocklist_stats == {"ads": 5, "malware": 3}
        assert report.blocklists_last_updated is not None
        assert report.encryption_enabled is True
        assert report.vault_document_count == 0
        assert report.pin_expires_in_days is None
        assert report.tls_cert_valid is True
        assert report.tls_cert_expires is not None
        assert report.last_audit_timestamp == now
        assert isinstance(report.issues, list)


class TestDetectsStaleBLocklists:
    """Blocklists older than 30 days should produce an issue."""

    def test_detects_stale_blocklists(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 10, age_days=45)

        # Use current time so the 45-day-old file is always detected as stale
        # regardless of when the test runs (the file mtime is relative to now).
        now = datetime.now()

        with patch(
            "anora_core.privacy.dashboard._count_outbound_connections",
            return_value=0,
        ):
            report = get_privacy_report(
                cfg={"server_https_enabled": True, "allow_remote_ip_prefixes": []},
                blocklist_dir=bl_dir,
                cert_path="nonexistent.pem",
                key_path="nonexistent.key",
                vault_dir=str(tmp_path / "vault"),
                _now=now,
            )

        stale_issues = [i for i in report.issues if "stale" in i.lower()]
        assert stale_issues, f"Expected stale blocklist issue, got {report.issues}"


class TestDetectsMissingTlsCert:
    """A missing TLS certificate should flag an issue."""

    def test_detects_missing_tls_cert(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 1)

        now = datetime(2026, 4, 8, 12, 0, 0)

        with patch(
            "anora_core.privacy.dashboard._count_outbound_connections",
            return_value=0,
        ):
            report = get_privacy_report(
                cfg={"server_https_enabled": True, "allow_remote_ip_prefixes": []},
                blocklist_dir=bl_dir,
                cert_path=str(tmp_path / "missing_cert.pem"),
                key_path=str(tmp_path / "missing_key.pem"),
                vault_dir=str(tmp_path / "vault"),
                _now=now,
            )

        assert report.tls_cert_valid is False
        tls_issues = [i for i in report.issues if "tls" in i.lower() or "cert" in i.lower()]
        assert tls_issues, f"Expected TLS issue, got {report.issues}"


class TestCleanSystemZeroIssues:
    """A fully-configured clean system should report zero issues."""

    def test_clean_system_has_zero_issues(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 5)
        _write_blocklist(bl_dir, "malware", 3)

        cert_path, key_path = _make_cert_pair(str(tmp_path))
        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)

        now = datetime(2026, 4, 8, 12, 0, 0)

        with patch(
            "anora_core.privacy.dashboard._count_outbound_connections",
            return_value=0,
        ):
            report = get_privacy_report(
                cfg={
                    "server_https_enabled": True,
                    "allow_remote_ip_prefixes": ["192.168."],
                },
                blocklist_dir=bl_dir,
                cert_path=cert_path,
                key_path=key_path,
                vault_dir=vault_dir,
                _now=now,
            )

        assert report.issues == [], f"Expected zero issues, got {report.issues}"
