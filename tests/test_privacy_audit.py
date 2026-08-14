"""Tests for anora_core.privacy.audit_report — deep privacy audit."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
UTC = timezone.utc  # Python 3.10 compat (datetime.UTC is 3.11+)
from unittest.mock import patch

import pytest

from anora_core.privacy.audit_report import (
    AuditCheck,
    AuditReport,
    _check_audit_logging,
    _check_blocklists,
    _check_debug_settings,
    _check_outbound_connections,
    _check_pii_in_data_files,
    _check_pin_expiry,
    _check_tls_cert,
    _check_vault_encryption,
    run_full_audit,
)

# ── Helpers ───────────────────────────────────────────────────────────

NOW = datetime(2026, 4, 9, 12, 0, 0)


def _write_blocklist(directory: str, name: str, lines: int, age_days: int = 0):
    """Write a fake blocklist with *lines* domains, optionally back-dated."""
    path = os.path.join(directory, f"{name}.txt")
    with open(path, "w", encoding="utf-8") as fh:
        for i in range(lines):
            fh.write(f"example{i}.com\n")
    if age_days:
        old = NOW.timestamp() - age_days * 86400
        os.utime(path, (old, old))
    return path


def _make_cert_pair(directory: str):
    """Generate a self-signed cert + key for testing."""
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


def _make_clean_base(tmp_path):
    """Set up a clean base directory that passes all file-based checks."""
    base = str(tmp_path / "project")
    os.makedirs(base)

    # Blocklists (fresh)
    bl_dir = os.path.join(base, "data", "runtime", "blocklists")
    os.makedirs(bl_dir)
    _write_blocklist(bl_dir, "ads", 5)
    _write_blocklist(bl_dir, "malware", 3)

    # TLS
    sec_dir = os.path.join(base, "data", "security")
    os.makedirs(sec_dir)
    cert_path, key_path = _make_cert_pair(sec_dir)

    # Empty vault
    vault_dir = os.path.join(base, "data", "vault")
    os.makedirs(vault_dir)

    # Audit log with content
    log_dir = os.path.join(base, "data", "logs")
    os.makedirs(log_dir)
    audit_log = os.path.join(log_dir, "anora_audit.log")
    with open(audit_log, "w", encoding="utf-8") as fh:
        fh.write("2026-04-09T12:00:00 {\"event\": \"startup\"}\n")

    return base, bl_dir, cert_path, key_path, vault_dir, audit_log


# ── Test: all checks pass on clean system ─────────────────────────────


class TestAllChecksPassClean:
    """A fully configured clean system should pass every audit check."""

    def test_all_pass(self, tmp_path):
        base, bl_dir, cert_path, key_path, vault_dir, audit_log = (
            _make_clean_base(tmp_path)
        )
        cfg = {
            "allow_remote_ip_prefixes": ["192.168.", "10.", "127."],
            "remote_gui_test_no_auth": False,
            "audit_log": "data/logs/anora_audit.log",
            "pin": "",
        }

        with patch(
            "anora_core.privacy.audit_report._check_outbound_connections",
            return_value=AuditCheck(
                name="no_unexpected_outbound",
                passed=True,
                detail="No unexpected outbound connections",
            ),
        ):
            report = run_full_audit(
                cfg=cfg,
                base_dir=base,
                blocklist_dir=bl_dir,
                cert_path=cert_path,
                key_path=key_path,
                vault_dir=vault_dir,
                audit_log_path=audit_log,
                _now=NOW,
            )

        assert isinstance(report, AuditReport)
        assert report.timestamp == NOW
        assert len(report.checks) == 8
        for check in report.checks:
            assert check.passed, f"{check.name} failed: {check.detail}"
        assert report.passed is True
        assert report.failed_checks == []


# ── Test: detects stale blocklists ────────────────────────────────────


class TestDetectsStaleBLocklists:
    """Blocklists older than 30 days should fail the audit check."""

    def test_stale_blocklists_detected(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 5, age_days=45)

        check = _check_blocklists(bl_dir, NOW)

        assert check.passed is False
        assert "stale" in check.detail.lower()

    def test_fresh_blocklists_pass(self, tmp_path):
        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir)
        _write_blocklist(bl_dir, "ads", 5)

        check = _check_blocklists(bl_dir, NOW)

        assert check.passed is True

    def test_missing_blocklist_dir_fails(self, tmp_path):
        check = _check_blocklists(str(tmp_path / "nonexistent"), NOW)
        assert check.passed is False

    def test_empty_blocklist_dir_fails(self, tmp_path):
        bl_dir = str(tmp_path / "empty_bl")
        os.makedirs(bl_dir)
        check = _check_blocklists(bl_dir, NOW)
        assert check.passed is False


# ── Test: detects debug mode ──────────────────────────────────────────


class TestDetectsDebugMode:
    """Debug/dev settings left on should fail the audit check."""

    def test_gui_test_no_auth_detected(self):
        cfg = {"remote_gui_test_no_auth": True}
        check = _check_debug_settings(cfg)
        assert check.passed is False
        assert "remote_gui_test_no_auth" in check.detail

    def test_dev_env_detected(self):
        cfg = {"remote_gui_test_no_auth": False}
        with patch.dict(os.environ, {"ANORA_ENV": "development"}):
            check = _check_debug_settings(cfg)
        assert check.passed is False
        assert "development" in check.detail.lower()

    def test_clean_config_passes(self):
        cfg = {"remote_gui_test_no_auth": False}
        with patch.dict(os.environ, {}, clear=False):
            # Ensure ANORA_ENV is not set to development
            env = os.environ.copy()
            env.pop("ANORA_ENV", None)
            with patch.dict(os.environ, env, clear=True):
                check = _check_debug_settings(cfg)
        assert check.passed is True

    def test_both_debug_flags(self):
        cfg = {"remote_gui_test_no_auth": True}
        with patch.dict(os.environ, {"ANORA_ENV": "development"}):
            check = _check_debug_settings(cfg)
        assert check.passed is False
        assert "remote_gui_test_no_auth" in check.detail
        assert "development" in check.detail.lower()


# ── Test: detects expired PIN ─────────────────────────────────────────


class TestDetectsExpiredPin:
    """PIN older than max age should fail the audit check."""

    def test_expired_pin_detected(self):
        cfg = {
            "pin": "abc123",
            "pin_set_at": "2026-01-01T00:00:00",
            "pin_max_age_days": 90,
        }
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is False
        assert "rotate" in check.detail.lower()

    def test_fresh_pin_passes(self):
        cfg = {
            "pin": "abc123",
            "pin_set_at": "2026-04-01T00:00:00",
            "pin_max_age_days": 90,
        }
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is True

    def test_no_pin_passes(self):
        cfg = {"pin": ""}
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is True
        assert "not enabled" in check.detail.lower()

    def test_no_pin_set_at_passes(self):
        cfg = {"pin": "abc123"}
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is True
        assert "cannot determine" in check.detail.lower()

    def test_invalid_pin_set_at_fails(self):
        cfg = {"pin": "abc123", "pin_set_at": "not-a-date"}
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is False
        assert "invalid" in check.detail.lower()

    def test_default_max_age_used(self):
        """Without pin_max_age_days in config, default 90 days is used."""
        cfg = {
            "pin": "abc123",
            "pin_set_at": "2026-04-01T00:00:00",
        }
        check = _check_pin_expiry(cfg, NOW)
        assert check.passed is True


# ── Test: PII scan ────────────────────────────────────────────────────


class TestPiiScan:
    """Check 1 — detect unencrypted PII in data files."""

    def test_detects_email_in_plain_file(self, tmp_path):
        base = str(tmp_path)
        mem_dir = os.path.join(base, "data", "memory")
        os.makedirs(mem_dir)
        path = os.path.join(mem_dir, "memory.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"facts": [{"text": "email is user@example.com"}]}, fh)

        check = _check_pii_in_data_files(
            base, files=("data/memory/memory.json",)
        )
        assert check.passed is False
        assert "memory.json" in check.detail

    def test_no_pii_passes(self, tmp_path):
        base = str(tmp_path)
        mem_dir = os.path.join(base, "data", "memory")
        os.makedirs(mem_dir)
        path = os.path.join(mem_dir, "memory.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"facts": []}, fh)

        check = _check_pii_in_data_files(
            base, files=("data/memory/memory.json",)
        )
        assert check.passed is True

    def test_encrypted_file_skipped(self, tmp_path):
        from anora_core.privacy.encryption import _ENC_HEADER

        base = str(tmp_path)
        mem_dir = os.path.join(base, "data", "memory")
        os.makedirs(mem_dir)
        path = os.path.join(mem_dir, "memory.json")
        with open(path, "wb") as fh:
            fh.write(_ENC_HEADER + b"encrypted-content-user@example.com")

        check = _check_pii_in_data_files(
            base, files=("data/memory/memory.json",)
        )
        assert check.passed is True

    def test_missing_file_skipped(self, tmp_path):
        check = _check_pii_in_data_files(
            str(tmp_path), files=("data/memory/memory.json",)
        )
        assert check.passed is True


# ── Test: TLS certificate ─────────────────────────────────────────────


class TestTlsCert:
    """Check 4 — TLS certificate validation."""

    def test_valid_cert_passes(self, tmp_path):
        cert_path, key_path = _make_cert_pair(str(tmp_path))
        check = _check_tls_cert(cert_path, key_path)
        assert check.passed is True

    def test_missing_cert_fails(self, tmp_path):
        check = _check_tls_cert(
            str(tmp_path / "missing.pem"), str(tmp_path / "missing.key")
        )
        assert check.passed is False
        assert "not found" in check.detail.lower()


# ── Test: vault encryption ────────────────────────────────────────────


class TestVaultEncryption:
    """Check 5 — vault encryption integrity."""

    def test_empty_vault_passes(self, tmp_path):
        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)
        check = _check_vault_encryption(vault_dir)
        assert check.passed is True

    def test_no_vault_passes(self, tmp_path):
        check = _check_vault_encryption(str(tmp_path / "nonexistent"))
        assert check.passed is True

    def test_vault_with_docs_no_key_passes(self, tmp_path):
        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)
        index = {"documents": [{"name": "test", "file_id": "abc123"}]}
        with open(os.path.join(vault_dir, "vault_index.json"), "w") as fh:
            json.dump(index, fh)

        check = _check_vault_encryption(vault_dir, encryption_key=None)
        assert check.passed is True
        assert "no key supplied" in check.detail.lower()

    def test_vault_decrypt_success(self, tmp_path):
        from anora_core.privacy.encryption import derive_key, encrypt_data

        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)

        salt = b"test-salt-16bytes"
        key = derive_key("test-pass", salt)
        ciphertext = encrypt_data(b"secret document", key)

        file_id = "doc001"
        with open(os.path.join(vault_dir, f"{file_id}.enc"), "wb") as fh:
            fh.write(ciphertext)

        index = {"documents": [{"name": "insurance", "file_id": file_id}]}
        with open(os.path.join(vault_dir, "vault_index.json"), "w") as fh:
            json.dump(index, fh)

        check = _check_vault_encryption(vault_dir, encryption_key=key)
        assert check.passed is True

    def test_vault_decrypt_failure(self, tmp_path):
        vault_dir = str(tmp_path / "vault")
        os.makedirs(vault_dir)

        file_id = "doc001"
        with open(os.path.join(vault_dir, f"{file_id}.enc"), "wb") as fh:
            fh.write(b"not-valid-ciphertext")

        index = {"documents": [{"name": "insurance", "file_id": file_id}]}
        with open(os.path.join(vault_dir, "vault_index.json"), "w") as fh:
            json.dump(index, fh)

        from anora_core.privacy.encryption import derive_key

        key = derive_key("wrong-key", b"test-salt-16bytes")
        check = _check_vault_encryption(vault_dir, encryption_key=key)
        assert check.passed is False
        assert "failed" in check.detail.lower()


# ── Test: audit logging ──────────────────────────────────────────────


class TestAuditLogging:
    """Check 7 — audit logging enabled."""

    def test_active_log_passes(self, tmp_path):
        log = str(tmp_path / "audit.log")
        with open(log, "w") as fh:
            fh.write("2026-04-09 {}\n")
        check = _check_audit_logging(log)
        assert check.passed is True

    def test_missing_log_fails(self, tmp_path):
        check = _check_audit_logging(str(tmp_path / "missing.log"))
        assert check.passed is False

    def test_empty_log_fails(self, tmp_path):
        log = str(tmp_path / "audit.log")
        with open(log, "w") as fh:
            pass
        check = _check_audit_logging(log)
        assert check.passed is False

    def test_no_path_fails(self):
        check = _check_audit_logging("")
        assert check.passed is False


# ── Test: outbound connections ────────────────────────────────────────


class TestOutboundConnections:
    """Check 2 — no unexpected outbound connections."""

    def test_no_connections_passes(self):
        with patch(
            "anora_core.network.traffic_monitor.get_active_connections",
            return_value=[],
        ):
            check = _check_outbound_connections(["192.168."])
        assert check.passed is True

    def test_unexpected_connection_fails(self):
        from dataclasses import dataclass as _dc

        @_dc
        class FakeConn:
            remote_ip: str = "8.8.8.8"
            remote_port: int = 443
            local_ip: str = "192.168.1.10"
            local_port: int = 54321
            pid: int = 1234
            process_name: str = "unknown"
            state: str = "ESTABLISHED"

        with patch(
            "anora_core.network.traffic_monitor.get_active_connections",
            return_value=[FakeConn()],
        ):
            check = _check_outbound_connections(["192.168."])
        assert check.passed is False
        assert "8.8.8.8" in check.detail

    def test_loopback_ignored(self):
        from dataclasses import dataclass as _dc

        @_dc
        class FakeConn:
            remote_ip: str = "127.0.0.1"
            remote_port: int = 80
            local_ip: str = "127.0.0.1"
            local_port: int = 54321
            pid: int = 1
            process_name: str = "local"
            state: str = "ESTABLISHED"

        with patch(
            "anora_core.network.traffic_monitor.get_active_connections",
            return_value=[FakeConn()],
        ):
            check = _check_outbound_connections([])
        assert check.passed is True


# ── Test: run_full_audit integration ──────────────────────────────────


class TestRunFullAuditIntegration:
    """Integration: run_full_audit returns properly structured report."""

    def test_report_structure(self, tmp_path):
        base, bl_dir, cert_path, key_path, vault_dir, audit_log = (
            _make_clean_base(tmp_path)
        )
        cfg = {
            "allow_remote_ip_prefixes": ["192.168.", "10.", "127."],
            "remote_gui_test_no_auth": False,
            "audit_log": "data/logs/anora_audit.log",
            "pin": "",
        }

        with patch(
            "anora_core.privacy.audit_report._check_outbound_connections",
            return_value=AuditCheck(
                name="no_unexpected_outbound",
                passed=True,
                detail="Mocked clean",
            ),
        ):
            report = run_full_audit(
                cfg=cfg,
                base_dir=base,
                blocklist_dir=bl_dir,
                cert_path=cert_path,
                key_path=key_path,
                vault_dir=vault_dir,
                audit_log_path=audit_log,
                _now=NOW,
            )

        check_names = [c.name for c in report.checks]
        assert "no_unencrypted_pii" in check_names
        assert "no_unexpected_outbound" in check_names
        assert "blocklists_current" in check_names
        assert "tls_certificate_valid" in check_names
        assert "vault_encryption_intact" in check_names
        assert "no_debug_settings" in check_names
        assert "audit_logging_enabled" in check_names
        assert "pin_not_expired" in check_names

    def test_stale_blocklists_in_full_audit(self, tmp_path):
        base, _, cert_path, key_path, vault_dir, audit_log = (
            _make_clean_base(tmp_path)
        )
        # Replace blocklists with stale ones
        stale_bl = str(tmp_path / "stale_bl")
        os.makedirs(stale_bl)
        _write_blocklist(stale_bl, "ads", 5, age_days=45)

        cfg = {
            "allow_remote_ip_prefixes": ["192.168."],
            "remote_gui_test_no_auth": False,
            "audit_log": "data/logs/anora_audit.log",
            "pin": "",
        }

        with patch(
            "anora_core.privacy.audit_report._check_outbound_connections",
            return_value=AuditCheck(
                name="no_unexpected_outbound",
                passed=True,
                detail="Mocked",
            ),
        ):
            report = run_full_audit(
                cfg=cfg,
                base_dir=base,
                blocklist_dir=stale_bl,
                cert_path=cert_path,
                key_path=key_path,
                vault_dir=vault_dir,
                audit_log_path=audit_log,
                _now=NOW,
            )

        assert report.passed is False
        bl_check = next(c for c in report.checks if c.name == "blocklists_current")
        assert bl_check.passed is False
        assert "stale" in bl_check.detail.lower()
