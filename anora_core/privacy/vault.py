"""Digital document vault with Fernet encryption at rest.

Stores sensitive documents (insurance, medical, identity, etc.) in an
encrypted vault directory.  Each document is encrypted individually and
tracked via a JSON index file.

Emergency family access is supported via a vault-specific PUK (separate
from the authentication PUK).  The PUK is stored as a bcrypt hash; every
access through this mechanism is fully audit-logged.
"""

from __future__ import annotations

import json
import logging
import os
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
UTC = timezone.utc  # Python 3.10 compat (datetime.UTC is 3.11+)
from typing import Dict, List, Optional

import bcrypt

from anora_core.privacy.encryption import decrypt_data, encrypt_data

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("insurance", "medical", "identity", "financial", "legal", "other")


@dataclass
class VaultEntry:
    """Metadata for a single vault document."""

    name: str
    category: str
    file_id: str  # UUID used as filename in vault dir
    stored_at: str  # ISO timestamp
    original_size: int  # bytes before encryption


class DigitalVault:
    """Encrypted document vault.

    Parameters
    ----------
    vault_dir:
        Directory where encrypted ``.enc`` files are stored.
    encryption_key:
        Fernet key (bytes) used for encrypt / decrypt.
    """

    def __init__(self, vault_dir: str, encryption_key: bytes) -> None:
        self.vault_dir = vault_dir
        self.key = encryption_key
        self._index_path = os.path.join(vault_dir, "vault_index.json")
        os.makedirs(vault_dir, exist_ok=True)
        self._index: Dict[str, dict] = self._load_index()

    # ── persistence ───────────────────────────────────────────────

    def _load_index(self) -> Dict[str, dict]:
        if not os.path.exists(self._index_path):
            return {}
        try:
            with open(self._index_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            return {e["name"]: e for e in data.get("documents", [])}
        except Exception:
            logger.warning("Failed to load vault index; starting empty.")
            return {}

    def _save_index(self) -> None:
        payload = {"documents": list(self._index.values())}
        tmp = self._index_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self._index_path)

    # ── public API ────────────────────────────────────────────────

    def store_document(self, name: str, category: str, source_filepath: str) -> VaultEntry:
        """Encrypt and store a document.

        Raises
        ------
        ValueError
            If *name* already exists or *category* is invalid.
        FileNotFoundError
            If *source_filepath* does not exist.
        """
        if name in self._index:
            raise ValueError(f"Document '{name}' already exists in the vault.")
        if category not in VALID_CATEGORIES:
            raise ValueError(
                f"Invalid category '{category}'. Must be one of: {', '.join(VALID_CATEGORIES)}"
            )
        if not os.path.isfile(source_filepath):
            raise FileNotFoundError(f"Source file not found: {source_filepath}")

        with open(source_filepath, "rb") as fh:
            plaintext = fh.read()

        file_id = uuid.uuid4().hex
        encrypted = encrypt_data(plaintext, self.key)
        enc_path = os.path.join(self.vault_dir, f"{file_id}.enc")
        with open(enc_path, "wb") as fh:
            fh.write(encrypted)

        entry = VaultEntry(
            name=name,
            category=category,
            file_id=file_id,
            stored_at=datetime.now(UTC).isoformat(),
            original_size=len(plaintext),
        )
        self._index[name] = asdict(entry)
        self._save_index()
        return entry

    def retrieve(self, name: str) -> bytes:
        """Return decrypted document bytes.

        Raises
        ------
        KeyError
            If no document with *name* exists.
        """
        if name not in self._index:
            raise KeyError(f"Document '{name}' not found in the vault.")
        meta = self._index[name]
        enc_path = os.path.join(self.vault_dir, f"{meta['file_id']}.enc")
        with open(enc_path, "rb") as fh:
            encrypted = fh.read()
        return decrypt_data(encrypted, self.key)

    def list_documents(self, category: Optional[str] = None) -> List[dict]:
        """Return metadata dicts, optionally filtered by *category*."""
        docs = list(self._index.values())
        if category is not None:
            docs = [d for d in docs if d["category"] == category]
        return docs

    def delete_document(self, name: str) -> None:
        """Remove a document from the vault (file + index entry).

        Raises
        ------
        KeyError
            If no document with *name* exists.
        """
        if name not in self._index:
            raise KeyError(f"Document '{name}' not found in the vault.")
        meta = self._index.pop(name)
        enc_path = os.path.join(self.vault_dir, f"{meta['file_id']}.enc")
        if os.path.exists(enc_path):
            os.remove(enc_path)
        self._save_index()

    def search(self, query: str) -> List[dict]:
        """Search documents by name or category substring (case-insensitive)."""
        q = query.lower()
        return [
            d for d in self._index.values()
            if q in d["name"].lower() or q in d["category"].lower()
        ]

    # ── legacy / emergency family access ──────────────────────────

    def _load_vault_config(self) -> dict:
        """Load ``vault_config.json`` from the vault directory."""
        path = os.path.join(self.vault_dir, "vault_config.json")
        if not os.path.exists(path):
            return {}
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _save_vault_config(self, config: dict) -> None:
        path = os.path.join(self.vault_dir, "vault_config.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    def _load_audit_log(self) -> list:
        path = os.path.join(self.vault_dir, "vault_audit.json")
        if not os.path.exists(path):
            return []
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)

    def _append_audit(self, entry: dict) -> None:
        log = self._load_audit_log()
        log.append(entry)
        path = os.path.join(self.vault_dir, "vault_audit.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(log, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)

    def set_legacy_contact(self, name: str, puk: str) -> None:
        """Designate a legacy contact and set their vault-access PUK.

        The PUK is stored as a bcrypt hash — never in plaintext.

        Parameters
        ----------
        name:
            Human-readable name for the legacy contact.
        puk:
            The vault-access PUK (plaintext).  Will be hashed before storage.
        """
        if not puk:
            raise ValueError("PUK must not be empty.")
        puk_hash = bcrypt.hashpw(puk.encode("utf-8"), bcrypt.gensalt()).decode("ascii")
        config = self._load_vault_config()
        config["legacy_contact"] = {"name": name, "puk_hash": puk_hash}
        self._save_vault_config(config)

    def get_legacy_contact(self) -> Optional[dict]:
        """Return legacy contact info (name + hashed PUK), or ``None``."""
        config = self._load_vault_config()
        return config.get("legacy_contact")

    def verify_vault_access(self, puk: str) -> bool:
        """Verify a vault-access PUK against the stored bcrypt hash.

        Returns ``True`` if the PUK matches, ``False`` otherwise.
        Always logs the access attempt to the audit log.
        """
        config = self._load_vault_config()
        contact = config.get("legacy_contact")
        if not contact:
            self._append_audit({
                "timestamp": datetime.now(UTC).isoformat(),
                "event": "vault_access_attempt",
                "success": False,
                "reason": "no legacy contact configured",
            })
            return False

        stored_hash = contact["puk_hash"].encode("ascii")
        valid = bcrypt.checkpw(puk.encode("utf-8"), stored_hash)

        self._append_audit({
            "timestamp": datetime.now(UTC).isoformat(),
            "event": "vault_access_attempt",
            "contact_name": contact["name"],
            "success": valid,
            "reason": "puk_valid" if valid else "puk_invalid",
        })
        return valid

    def legacy_retrieve(self, puk: str, name: str) -> bytes:
        """Retrieve a document via emergency family access.

        Verifies the PUK first, then returns decrypted bytes.
        Every access (success or failure) is fully audit-logged.

        Raises
        ------
        PermissionError
            If the PUK is invalid or no legacy contact is configured.
        KeyError
            If no document with *name* exists.
        """
        if not self.verify_vault_access(puk):
            raise PermissionError("Vault access denied: invalid PUK.")

        if name not in self._index:
            raise KeyError(f"Document '{name}' not found in the vault.")

        data = self.retrieve(name)

        # Log what was accessed
        self._append_audit({
            "timestamp": datetime.now(UTC).isoformat(),
            "event": "vault_document_accessed",
            "contact_name": self.get_legacy_contact()["name"],  # type: ignore[index]
            "document": name,
        })
        return data

    def get_vault_audit_log(self) -> list:
        """Return the full vault audit log."""
        return self._load_audit_log()
