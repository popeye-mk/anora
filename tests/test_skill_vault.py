"""Tests for vault skills in skills/privacy.py (D3.2).

Tests: skill_vault_store, skill_vault_find, skill_vault_list, skill_vault_delete,
SKILLS list integration, trilingual aliases, and auto_discover compatibility.
"""

import sys
import types
import unittest
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, List, Optional
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs (same pattern as test_skill_privacy.py)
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


_fake_privacy_dashboard.get_privacy_report = MagicMock(
    return_value=FakePrivacyReport()
)

_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": _fake_core,
    "anora_core.privacy": _fake_privacy,
    "anora_core.privacy.dashboard": _fake_privacy_dashboard,
}

_SKILL_REBINDS = {
    "skills.privacy": [
        "skill_vault_store",
        "skill_vault_find",
        "skill_vault_list",
        "skill_vault_delete",
        "set_vault",
    ],
}

# Placeholders — conftest re-imports and binds these names.
skill_vault_store = None
skill_vault_find = None
skill_vault_list = None
skill_vault_delete = None
set_vault = None

_speaker = MagicMock()


# ---------------------------------------------------------------------------
# Helpers — build a real DigitalVault backed by a temp directory
# ---------------------------------------------------------------------------

import os
import tempfile

from anora_core.privacy.encryption import derive_key
from anora_core.privacy.vault import DigitalVault, VALID_CATEGORIES


def _make_vault(tmp_dir: str):
    """Create a DigitalVault in *tmp_dir* with a test key."""
    vault_dir = os.path.join(tmp_dir, "vault")
    salt = os.urandom(16)
    key = derive_key("test-passphrase", salt)
    return DigitalVault(vault_dir, key)


def _make_sample_file(tmp_dir: str, name: str = "sample.pdf") -> str:
    """Create a small sample file and return its path."""
    path = os.path.join(tmp_dir, name)
    with open(path, "wb") as fh:
        fh.write(b"%PDF-1.4 fake document content for testing")
    return path


# =========================================================================
# skill_vault_store
# =========================================================================


class TestSkillVaultStore(unittest.TestCase):
    def test_no_vault_returns_error(self):
        set_vault(None)
        result = skill_vault_store("store my fire insurance", _speaker)
        self.assertIsInstance(result, CommandResult)
        self.assertFalse(result.ok)
        self.assertIn("not configured", result.message)

    def test_empty_name_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("", _speaker)
            self.assertFalse(result.ok)
            self.assertIn("specify a document name", result.message)

    def test_store_prompts_for_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my fire insurance", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("fire insurance", result.message)
            self.assertIn("insurance", result.message)
            self.assertIn("file path", result.message)

    def test_category_detected_insurance(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my fire insurance", _speaker)
            self.assertIn("insurance", result.message)

    def test_category_detected_medical(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my blood test results", _speaker)
            self.assertIn("medical", result.message)

    def test_category_detected_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my passport", _speaker)
            self.assertIn("identity", result.message)

    def test_category_fallback_other(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my random thing", _speaker)
            self.assertIn("other", result.message)

    def test_strips_store_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_store("store my tax form", _speaker)
            self.assertIn("tax form", result.message)
            # Should NOT have "store my" in the document name
            self.assertNotIn("store my tax form", result.message.split("'")[1]
                             if "'" in result.message else "")


# =========================================================================
# skill_vault_find
# =========================================================================


class TestSkillVaultFind(unittest.TestCase):
    def test_no_vault_returns_error(self):
        set_vault(None)
        result = skill_vault_find("find my insurance", _speaker)
        self.assertFalse(result.ok)
        self.assertIn("not configured", result.message)

    def test_empty_query_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_find("", _speaker)
            self.assertFalse(result.ok)
            self.assertIn("specify what to search", result.message)

    def test_no_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_find("find my xyz_nothing", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("No document found", result.message)

    def test_finds_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance", "insurance", src)
            set_vault(vault)
            result = skill_vault_find("find my fire insurance", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("fire insurance", result.message)
            self.assertIn("insurance", result.message)
            self.assertIn("1 document", result.message)

    def test_finds_multiple(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance 2025", "insurance", src)
            vault.store_document("fire insurance 2026", "insurance", src)
            set_vault(vault)
            result = skill_vault_find("search fire", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("2 document", result.message)

    def test_strips_search_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("passport", "identity", src)
            set_vault(vault)
            result = skill_vault_find("where's my passport", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("passport", result.message)

    def test_strips_nl_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("verzekering auto", "insurance", src)
            set_vault(vault)
            result = skill_vault_find("waar is mijn verzekering auto", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("verzekering auto", result.message)


# =========================================================================
# skill_vault_list
# =========================================================================


class TestSkillVaultList(unittest.TestCase):
    def test_no_vault_returns_error(self):
        set_vault(None)
        result = skill_vault_list("", _speaker)
        self.assertFalse(result.ok)
        self.assertIn("not configured", result.message)

    def test_empty_vault(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_list("", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("empty", result.message)

    def test_lists_documents_grouped_by_category(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance", "insurance", src)
            vault.store_document("car insurance", "insurance", src)
            vault.store_document("blood test", "medical", src)
            set_vault(vault)
            result = skill_vault_list("", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("3 document(s)", result.message)
            self.assertIn("INSURANCE", result.message)
            self.assertIn("MEDICAL", result.message)
            self.assertIn("fire insurance", result.message)
            self.assertIn("car insurance", result.message)
            self.assertIn("blood test", result.message)

    def test_single_document(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("passport", "identity", src)
            set_vault(vault)
            result = skill_vault_list("", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("1 document(s)", result.message)
            self.assertIn("IDENTITY", result.message)


# =========================================================================
# skill_vault_delete
# =========================================================================


class TestSkillVaultDelete(unittest.TestCase):
    def test_no_vault_returns_error(self):
        set_vault(None)
        result = skill_vault_delete("delete my insurance", _speaker)
        self.assertFalse(result.ok)
        self.assertIn("not configured", result.message)

    def test_empty_name_returns_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_delete("", _speaker)
            self.assertFalse(result.ok)
            self.assertIn("specify which document", result.message)

    def test_delete_exact_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance", "insurance", src)
            set_vault(vault)
            result = skill_vault_delete("delete my fire insurance", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("Deleted", result.message)
            self.assertIn("fire insurance", result.message)
            # Verify actually deleted
            self.assertEqual(len(vault.list_documents()), 0)

    def test_delete_by_search(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance 2025", "insurance", src)
            set_vault(vault)
            result = skill_vault_delete("delete fire insurance 2025", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("Deleted", result.message)

    def test_delete_not_found(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            set_vault(vault)
            result = skill_vault_delete("delete my nonexistent", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("No document matching", result.message)

    def test_delete_ambiguous_multiple_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("fire insurance 2025", "insurance", src)
            vault.store_document("fire insurance 2026", "insurance", src)
            set_vault(vault)
            result = skill_vault_delete("delete fire insurance", _speaker)
            self.assertTrue(result.ok)
            self.assertIn("Multiple documents", result.message)
            self.assertIn("fire insurance 2025", result.message)
            self.assertIn("fire insurance 2026", result.message)
            # Neither should be deleted
            self.assertEqual(len(vault.list_documents()), 2)

    def test_strips_delete_prefix_and_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("old insurance", "insurance", src)
            set_vault(vault)
            result = skill_vault_delete(
                "delete my old insurance document", _speaker
            )
            self.assertTrue(result.ok)
            self.assertIn("Deleted", result.message)

    def test_strips_nl_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("verzekering", "insurance", src)
            set_vault(vault)
            result = skill_vault_delete(
                "verwijder mijn verzekering", _speaker
            )
            self.assertTrue(result.ok)
            self.assertIn("Deleted", result.message)

    def test_delete_does_not_affect_others(self):
        with tempfile.TemporaryDirectory() as tmp:
            vault = _make_vault(tmp)
            src = _make_sample_file(tmp)
            vault.store_document("keep this", "medical", src)
            vault.store_document("remove this", "insurance", src)
            set_vault(vault)
            skill_vault_delete("delete remove this", _speaker)
            docs = vault.list_documents()
            self.assertEqual(len(docs), 1)
            self.assertEqual(docs[0]["name"], "keep this")


# =========================================================================
# SKILLS list integration
# =========================================================================


class TestVaultSkillsList(unittest.TestCase):
    def test_skills_contains_vault_entries(self):
        from skills.privacy import SKILLS
        names = {s["name"] for s in SKILLS}
        self.assertIn("vault_store", names)
        self.assertIn("vault_find", names)
        self.assertIn("vault_list", names)
        self.assertIn("vault_delete", names)

    def test_total_skill_count(self):
        from skills.privacy import SKILLS
        # 2 original privacy skills + 4 vault skills = 6
        self.assertEqual(len(SKILLS), 6)

    def test_vault_skills_have_callable_fn(self):
        from skills.privacy import SKILLS
        vault_skills = [s for s in SKILLS if s["name"].startswith("vault_")]
        self.assertEqual(len(vault_skills), 4)
        for s in vault_skills:
            self.assertTrue(callable(s["fn"]), f"{s['name']} fn not callable")

    def test_vault_store_aliases_trilingual(self):
        from skills.privacy import SKILLS
        store = next(s for s in SKILLS if s["name"] == "vault_store")
        aliases = store["aliases"]
        # EN
        self.assertTrue(any("store" in a for a in aliases))
        # NL
        self.assertTrue(any("bewaar" in a for a in aliases))
        # FR
        self.assertTrue(any("stocker" in a for a in aliases))

    def test_vault_find_aliases_trilingual(self):
        from skills.privacy import SKILLS
        find = next(s for s in SKILLS if s["name"] == "vault_find")
        aliases = find["aliases"]
        # EN
        self.assertTrue(any("find" in a or "where" in a for a in aliases))
        # NL
        self.assertTrue(any("zoek" in a or "waar" in a for a in aliases))
        # FR
        self.assertTrue(any("chercher" in a or "où" in a for a in aliases))

    def test_vault_list_aliases_trilingual(self):
        from skills.privacy import SKILLS
        lst = next(s for s in SKILLS if s["name"] == "vault_list")
        aliases = lst["aliases"]
        # EN
        self.assertTrue(any("documents" in a for a in aliases))
        # NL
        self.assertTrue(any("documenten" in a or "kluis" in a for a in aliases))
        # FR
        self.assertTrue(any("documents" in a or "coffre" in a for a in aliases))

    def test_vault_delete_aliases_trilingual(self):
        from skills.privacy import SKILLS
        delete = next(s for s in SKILLS if s["name"] == "vault_delete")
        aliases = delete["aliases"]
        # EN
        self.assertTrue(any("delete" in a or "remove" in a for a in aliases))
        # NL
        self.assertTrue(any("verwijder" in a for a in aliases))
        # FR
        self.assertTrue(any("supprimer" in a for a in aliases))

    def test_no_duplicate_aliases_across_all_skills(self):
        from skills.privacy import SKILLS
        all_aliases = []
        for s in SKILLS:
            all_aliases.extend(s["aliases"])
        seen = set()
        duplicates = []
        for a in all_aliases:
            normalized = a.lower()
            if normalized in seen:
                duplicates.append(a)
            seen.add(normalized)
        self.assertEqual(duplicates, [], f"Duplicate aliases: {duplicates}")


# =========================================================================
# Category detection
# =========================================================================


class TestCategoryDetection(unittest.TestCase):
    """Test the _parse_category helper via skill_vault_store output."""

    def setUp(self):
        self._tmp = tempfile.mkdtemp()
        self._vault = _make_vault(self._tmp)
        set_vault(self._vault)

    def tearDown(self):
        import shutil
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _category_in_response(self, text: str) -> str:
        result = skill_vault_store(f"store my {text}", _speaker)
        # Extract category from "(category: XYZ)"
        msg = result.message
        import re
        m = re.search(r"category:\s*(\w+)", msg)
        return m.group(1) if m else ""

    def test_insurance_keyword(self):
        self.assertEqual(self._category_in_response("fire insurance"), "insurance")

    def test_medical_keyword(self):
        self.assertEqual(self._category_in_response("blood test"), "medical")

    def test_identity_keyword(self):
        self.assertEqual(self._category_in_response("passport copy"), "identity")

    def test_financial_keyword(self):
        self.assertEqual(self._category_in_response("tax return"), "financial")

    def test_legal_keyword(self):
        self.assertEqual(self._category_in_response("rental contract"), "legal")

    def test_nl_verzekering(self):
        self.assertEqual(self._category_in_response("brandverzekering"), "insurance")

    def test_fr_assurance(self):
        self.assertEqual(self._category_in_response("assurance habitation"), "insurance")

    def test_unknown_defaults_other(self):
        self.assertEqual(self._category_in_response("random document"), "other")


if __name__ == "__main__":
    unittest.main()
