"""Tests for skills/privacy.py — privacy status and privacy audit."""

import sys
import types
import unittest
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.CFG = {
    "server_https_enabled": True,
    "allow_remote_ip_prefixes": ["192.168.", "10.", "127."],
}

_fake_core = types.ModuleType("anora_core")

_fake_privacy = types.ModuleType("anora_core.privacy")
_fake_privacy_dashboard = types.ModuleType("anora_core.privacy.dashboard")
_fake_privacy_vault = types.ModuleType("anora_core.privacy.vault")
_fake_privacy_vault.DigitalVault = MagicMock
_fake_privacy_vault.VALID_CATEGORIES = ("insurance", "medical", "identity", "financial", "legal", "other")


@dataclass
class FakePrivacyReport:
    outbound_connections_24h: int = 0
    external_bytes_sent: int = 0
    blocklist_stats: Dict[str, int] = field(default_factory=dict)
    blocklists_last_updated: Optional[datetime] = None
    encryption_enabled: bool = True
    vault_document_count: int = 0
    pin_expires_in_days: Optional[int] = None
    tls_cert_valid: bool = True
    tls_cert_expires: Optional[datetime] = None
    last_audit_timestamp: datetime = field(default_factory=datetime.now)
    issues: List[str] = field(default_factory=list)


_default_report = FakePrivacyReport(
    blocklist_stats={"ads": 500, "trackers": 300},
    blocklists_last_updated=datetime(2026, 4, 1, 12, 0),
    tls_cert_expires=datetime(2027, 1, 1),
)

_fake_privacy_dashboard.get_privacy_report = MagicMock(return_value=_default_report)

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_core,
    "anora_core.privacy": _fake_privacy,
    "anora_core.privacy.dashboard": _fake_privacy_dashboard,
    "anora_core.privacy.vault": _fake_privacy_vault,
}

_SKILL_REBINDS = {
    "skills.privacy": ["skill_privacy_status", "skill_privacy_audit"],
}

# Placeholders — conftest re-imports skill modules and binds these names.
skill_privacy_status = skill_privacy_audit = None

_speaker = MagicMock()


# =========================================================================
# skill_privacy_status
# =========================================================================

class TestSkillPrivacyStatus(unittest.TestCase):
    def setUp(self):
        _fake_privacy_dashboard.get_privacy_report.reset_mock()
        _fake_privacy_dashboard.get_privacy_report.return_value = _default_report

    def test_returns_ok(self):
        result = skill_privacy_status("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_contains_bytes_sent(self):
        result = skill_privacy_status("", _speaker)
        self.assertIn("0 bytes sent externally", result.message)

    def test_contains_encryption_on(self):
        result = skill_privacy_status("", _speaker)
        self.assertIn("Encryption: on", result.message)

    def test_encryption_off(self):
        report = FakePrivacyReport(encryption_enabled=False)
        _fake_privacy_dashboard.get_privacy_report.return_value = report
        result = skill_privacy_status("", _speaker)
        self.assertIn("Encryption: off", result.message)

    def test_blocklists_current(self):
        result = skill_privacy_status("", _speaker)
        self.assertIn("Blocklists current", result.message)

    def test_blocklists_stale(self):
        report = FakePrivacyReport(issues=["Blocklists are stale (45 days since last update)"])
        _fake_privacy_dashboard.get_privacy_report.return_value = report
        result = skill_privacy_status("", _speaker)
        self.assertIn("Blocklists stale", result.message)

    def test_dashboard_error(self):
        _fake_privacy_dashboard.get_privacy_report.side_effect = RuntimeError("boom")
        result = skill_privacy_status("", _speaker)
        self.assertFalse(result.ok)
        self.assertIn("unavailable", result.message)
        _fake_privacy_dashboard.get_privacy_report.side_effect = None


# =========================================================================
# skill_privacy_audit
# =========================================================================

class TestSkillPrivacyAudit(unittest.TestCase):
    def setUp(self):
        _fake_privacy_dashboard.get_privacy_report.reset_mock()
        _fake_privacy_dashboard.get_privacy_report.return_value = _default_report

    def test_returns_ok(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertTrue(result.ok)

    def test_contains_header(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("Privacy Audit Report", result.message)

    def test_contains_outbound(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("Outbound connections", result.message)
        self.assertIn("0", result.message)

    def test_contains_blocklist_info(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("2 lists", result.message)
        self.assertIn("800 domains", result.message)

    def test_contains_encryption_enabled(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("enabled", result.message)

    def test_tls_valid(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("valid", result.message)

    def test_tls_invalid(self):
        report = FakePrivacyReport(tls_cert_valid=False)
        _fake_privacy_dashboard.get_privacy_report.return_value = report
        result = skill_privacy_audit("", _speaker)
        self.assertIn("INVALID", result.message)

    def test_no_issues(self):
        result = skill_privacy_audit("", _speaker)
        self.assertIn("No issues found", result.message)

    def test_issues_listed(self):
        report = FakePrivacyReport(issues=["TLS certificate is invalid or expired", "No blocklists found"])
        _fake_privacy_dashboard.get_privacy_report.return_value = report
        result = skill_privacy_audit("", _speaker)
        self.assertIn("Issues found: 2", result.message)
        self.assertIn("TLS certificate is invalid", result.message)
        self.assertIn("No blocklists found", result.message)

    def test_no_blocklists(self):
        report = FakePrivacyReport(blocklist_stats={})
        _fake_privacy_dashboard.get_privacy_report.return_value = report
        result = skill_privacy_audit("", _speaker)
        self.assertIn("none found", result.message)

    def test_dashboard_error(self):
        _fake_privacy_dashboard.get_privacy_report.side_effect = RuntimeError("fail")
        result = skill_privacy_audit("", _speaker)
        self.assertFalse(result.ok)
        self.assertIn("failed", result.message.lower())
        _fake_privacy_dashboard.get_privacy_report.side_effect = None


# =========================================================================
# SKILLS list
# =========================================================================

class TestSkillsList(unittest.TestCase):
    def test_skills_exported(self):
        from skills.privacy import SKILLS
        self.assertIsInstance(SKILLS, list)
        self.assertEqual(len(SKILLS), 6)

    def test_skill_names(self):
        from skills.privacy import SKILLS
        names = {s["name"] for s in SKILLS}
        self.assertEqual(names, {"privacy_status", "privacy_audit",
                                  "vault_store", "vault_find",
                                  "vault_list", "vault_delete"})

    def test_aliases_include_trilingual(self):
        from skills.privacy import SKILLS
        all_aliases = []
        for s in SKILLS:
            all_aliases.extend(s["aliases"])
        # EN
        self.assertIn("privacy status", all_aliases)
        self.assertIn("how private am I", all_aliases)
        self.assertIn("privacy audit", all_aliases)
        # NL
        self.assertIn("hoe privé ben ik", all_aliases)
        self.assertIn("privacy controle", all_aliases)
        # FR
        self.assertIn("statut de confidentialité", all_aliases)
        self.assertIn("audit de confidentialité", all_aliases)

    def test_each_skill_has_callable_fn(self):
        from skills.privacy import SKILLS
        for s in SKILLS:
            self.assertTrue(callable(s["fn"]), f"{s['name']} fn is not callable")


if __name__ == "__main__":
    unittest.main()
