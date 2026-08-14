import json
import os
import tempfile

import pytest

from anora_core.privacy.encryption import derive_key
from anora_core.privacy.vault import DigitalVault, VALID_CATEGORIES


@pytest.fixture()
def vault_env(tmp_path):
    """Provide a DigitalVault wired to a temporary directory."""
    vault_dir = str(tmp_path / "vault")
    salt = os.urandom(16)
    key = derive_key("test-passphrase", salt)

    # Create a sample source file to store
    src = tmp_path / "sample.pdf"
    src.write_bytes(b"%PDF-1.4 fake document content for testing")

    return {
        "vault": DigitalVault(vault_dir, key),
        "vault_dir": vault_dir,
        "key": key,
        "src": str(src),
        "tmp_path": tmp_path,
    }


class TestStoreAndRetrieveRoundTrip:
    def test_store_and_retrieve_returns_identical_bytes(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        original = open(vault_env["src"], "rb").read()

        vault.store_document("fire insurance", "insurance", vault_env["src"])
        retrieved = vault.retrieve("fire insurance")

        assert retrieved == original

    def test_encrypted_file_created_on_disk(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        entry = vault.store_document("id card", "identity", vault_env["src"])

        enc_path = os.path.join(vault_env["vault_dir"], f"{entry.file_id}.enc")
        assert os.path.isfile(enc_path)

        # Encrypted content must differ from plaintext
        with open(enc_path, "rb") as fh:
            encrypted_bytes = fh.read()
        original = open(vault_env["src"], "rb").read()
        assert encrypted_bytes != original

    def test_index_file_created(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("tax form", "financial", vault_env["src"])

        index_path = os.path.join(vault_env["vault_dir"], "vault_index.json")
        assert os.path.isfile(index_path)
        with open(index_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        assert len(data["documents"]) == 1
        assert data["documents"][0]["name"] == "tax form"

    def test_multiple_documents_independent(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        tmp = vault_env["tmp_path"]

        src2 = tmp / "other.txt"
        src2.write_bytes(b"second document content")

        vault.store_document("doc1", "medical", vault_env["src"])
        vault.store_document("doc2", "legal", str(src2))

        assert vault.retrieve("doc1") == open(vault_env["src"], "rb").read()
        assert vault.retrieve("doc2") == b"second document content"


class TestListByCategory:
    def test_list_all(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("a", "insurance", vault_env["src"])
        vault.store_document("b", "medical", vault_env["src"])

        docs = vault.list_documents()
        assert len(docs) == 2

    def test_list_filtered(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("ins1", "insurance", vault_env["src"])
        vault.store_document("med1", "medical", vault_env["src"])
        vault.store_document("ins2", "insurance", vault_env["src"])

        ins_docs = vault.list_documents(category="insurance")
        assert len(ins_docs) == 2
        assert all(d["category"] == "insurance" for d in ins_docs)

    def test_list_empty_category(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("a", "insurance", vault_env["src"])

        assert vault.list_documents(category="legal") == []


class TestSearchByNameSubstring:
    def test_search_by_name(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("fire insurance 2026", "insurance", vault_env["src"])
        vault.store_document("blood test results", "medical", vault_env["src"])

        results = vault.search("fire")
        assert len(results) == 1
        assert results[0]["name"] == "fire insurance 2026"

    def test_search_by_category(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("policy A", "insurance", vault_env["src"])
        vault.store_document("passport", "identity", vault_env["src"])

        results = vault.search("insurance")
        assert len(results) == 1
        assert results[0]["name"] == "policy A"

    def test_search_case_insensitive(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("My Passport", "identity", vault_env["src"])

        assert len(vault.search("my passport")) == 1
        assert len(vault.search("MY PASSPORT")) == 1

    def test_search_no_match(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("tax form", "financial", vault_env["src"])

        assert vault.search("xyz_no_match") == []


class TestDeleteDocument:
    def test_delete_removes_file_and_index_entry(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        entry = vault.store_document("to delete", "other", vault_env["src"])

        enc_path = os.path.join(vault_env["vault_dir"], f"{entry.file_id}.enc")
        assert os.path.isfile(enc_path)

        vault.delete_document("to delete")

        assert not os.path.isfile(enc_path)
        assert vault.list_documents() == []

    def test_delete_unknown_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        with pytest.raises(KeyError, match="not found"):
            vault.delete_document("nonexistent")

    def test_delete_does_not_affect_other_documents(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("keep", "insurance", vault_env["src"])
        vault.store_document("remove", "medical", vault_env["src"])

        vault.delete_document("remove")
        assert len(vault.list_documents()) == 1
        assert vault.retrieve("keep") == open(vault_env["src"], "rb").read()


class TestDuplicateNameRejected:
    def test_duplicate_name_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("unique", "insurance", vault_env["src"])

        with pytest.raises(ValueError, match="already exists"):
            vault.store_document("unique", "medical", vault_env["src"])

    def test_reuse_name_after_delete(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("reuse me", "insurance", vault_env["src"])
        vault.delete_document("reuse me")
        # Should succeed now
        vault.store_document("reuse me", "medical", vault_env["src"])
        assert vault.retrieve("reuse me") == open(vault_env["src"], "rb").read()


class TestUnknownDocumentReturnsError:
    def test_retrieve_unknown_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        with pytest.raises(KeyError, match="not found"):
            vault.retrieve("does not exist")


class TestInvalidCategory:
    def test_invalid_category_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        with pytest.raises(ValueError, match="Invalid category"):
            vault.store_document("bad cat", "nonexistent_category", vault_env["src"])

    def test_all_valid_categories_accepted(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        for i, cat in enumerate(VALID_CATEGORIES):
            vault.store_document(f"doc_{cat}", cat, vault_env["src"])
        assert len(vault.list_documents()) == len(VALID_CATEGORIES)


# ── D3.3  Emergency family access (legacy contact + PUK) ─────────


class TestLegacyContactSetup:
    def test_set_legacy_contact_persists(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "my-secret-puk")

        contact = vault.get_legacy_contact()
        assert contact is not None
        assert contact["name"] == "Jan"
        assert "puk_hash" in contact

    def test_puk_hash_stored_not_plaintext(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        puk = "super-secret-123"
        vault.set_legacy_contact("Jan", puk)

        contact = vault.get_legacy_contact()
        assert contact["puk_hash"] != puk
        assert contact["puk_hash"].startswith("$2")

    def test_empty_puk_rejected(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        with pytest.raises(ValueError, match="must not be empty"):
            vault.set_legacy_contact("Jan", "")

    def test_overwrite_legacy_contact(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "puk-1")
        vault.set_legacy_contact("Marie", "puk-2")

        contact = vault.get_legacy_contact()
        assert contact["name"] == "Marie"

    def test_no_legacy_contact_returns_none(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        assert vault.get_legacy_contact() is None


class TestVerifyVaultAccess:
    def test_valid_puk_grants_access(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "correct-puk")
        assert vault.verify_vault_access("correct-puk") is True

    def test_invalid_puk_denied(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "correct-puk")
        assert vault.verify_vault_access("wrong-puk") is False

    def test_no_legacy_contact_denies(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        assert vault.verify_vault_access("any-puk") is False


class TestLegacyAccessAuditLog:
    def test_successful_access_logged(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "puk-123")
        vault.verify_vault_access("puk-123")

        log = vault.get_vault_audit_log()
        assert len(log) == 1
        assert log[0]["event"] == "vault_access_attempt"
        assert log[0]["success"] is True
        assert log[0]["contact_name"] == "Jan"
        assert "timestamp" in log[0]

    def test_failed_access_logged(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "puk-123")
        vault.verify_vault_access("wrong-puk")

        log = vault.get_vault_audit_log()
        assert len(log) == 1
        assert log[0]["success"] is False
        assert log[0]["reason"] == "puk_invalid"

    def test_no_contact_access_logged(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.verify_vault_access("some-puk")

        log = vault.get_vault_audit_log()
        assert len(log) == 1
        assert log[0]["success"] is False
        assert log[0]["reason"] == "no legacy contact configured"

    def test_multiple_attempts_logged(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "puk-123")
        vault.verify_vault_access("wrong")
        vault.verify_vault_access("puk-123")

        log = vault.get_vault_audit_log()
        assert len(log) == 2
        assert log[0]["success"] is False
        assert log[1]["success"] is True


class TestLegacyRetrieve:
    def test_legacy_retrieve_with_valid_puk(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        original = open(vault_env["src"], "rb").read()
        vault.store_document("insurance policy", "insurance", vault_env["src"])
        vault.set_legacy_contact("Jan", "family-puk")

        retrieved = vault.legacy_retrieve("family-puk", "insurance policy")
        assert retrieved == original

    def test_legacy_retrieve_logs_document_accessed(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("insurance policy", "insurance", vault_env["src"])
        vault.set_legacy_contact("Jan", "family-puk")

        vault.legacy_retrieve("family-puk", "insurance policy")

        log = vault.get_vault_audit_log()
        # verify_vault_access logs once, then legacy_retrieve logs document access
        doc_entries = [e for e in log if e["event"] == "vault_document_accessed"]
        assert len(doc_entries) == 1
        assert doc_entries[0]["contact_name"] == "Jan"
        assert doc_entries[0]["document"] == "insurance policy"

    def test_legacy_retrieve_invalid_puk_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("insurance policy", "insurance", vault_env["src"])
        vault.set_legacy_contact("Jan", "family-puk")

        with pytest.raises(PermissionError, match="invalid PUK"):
            vault.legacy_retrieve("wrong-puk", "insurance policy")

    def test_legacy_retrieve_unknown_document_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.set_legacy_contact("Jan", "family-puk")

        with pytest.raises(KeyError, match="not found"):
            vault.legacy_retrieve("family-puk", "nonexistent")


class TestSourceFileMissing:
    def test_missing_source_raises(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        with pytest.raises(FileNotFoundError):
            vault.store_document("ghost", "other", "/nonexistent/path.pdf")


class TestPersistenceAcrossInstances:
    def test_new_instance_loads_existing_index(self, vault_env):
        vault: DigitalVault = vault_env["vault"]
        vault.store_document("persist me", "legal", vault_env["src"])

        # Create a fresh instance pointing to the same directory
        vault2 = DigitalVault(vault_env["vault_dir"], vault_env["key"])
        docs = vault2.list_documents()
        assert len(docs) == 1
        assert docs[0]["name"] == "persist me"
        assert vault2.retrieve("persist me") == open(vault_env["src"], "rb").read()
