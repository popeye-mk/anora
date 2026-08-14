import os
import json
import tempfile
import pytest
from cryptography.fernet import InvalidToken

from anora_core.privacy.encryption import (
    derive_key,
    encrypt_data,
    decrypt_data,
    encrypt_file,
    decrypt_file,
    get_or_generate_salt,
    save_json_encrypted,
    load_json_encrypted,
    migrate_to_encrypted,
    backup_critical_files_encrypted,
    restore_backup_encrypted,
    _ENC_HEADER,
    ENCRYPTABLE_FILES,
)


class TestEncryption:
    def test_encrypt_then_decrypt_round_trip(self):
        passphrase = "test_passphrase"
        salt = os.urandom(16)
        key = derive_key(passphrase, salt)
        data = b"Hello, World!"
        encrypted = encrypt_data(data, key)
        decrypted = decrypt_data(encrypted, key)
        assert decrypted == data

    def test_wrong_key_fails_gracefully(self):
        passphrase1 = "test_passphrase1"
        passphrase2 = "test_passphrase2"
        salt = os.urandom(16)
        key1 = derive_key(passphrase1, salt)
        key2 = derive_key(passphrase2, salt)
        data = b"Hello, World!"
        encrypted = encrypt_data(data, key1)
        with pytest.raises(InvalidToken):
            decrypt_data(encrypted, key2)

    def test_derive_key_deterministic_with_same_salt(self):
        passphrase = "test_passphrase"
        salt = os.urandom(16)
        key1 = derive_key(passphrase, salt)
        key2 = derive_key(passphrase, salt)
        assert key1 == key2

    def test_different_salt_different_key(self):
        passphrase = "test_passphrase"
        salt1 = os.urandom(16)
        salt2 = os.urandom(16)
        key1 = derive_key(passphrase, salt1)
        key2 = derive_key(passphrase, salt2)
        assert key1 != key2

    def test_encrypt_file_creates_enc_file(self):
        passphrase = "test_passphrase"
        salt = os.urandom(16)
        key = derive_key(passphrase, salt)
        data = b"Hello, World!"

        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(data)
            filepath = f.name

        enc_filepath = filepath + '.enc'
        try:
            encrypt_file(filepath, key)
            assert os.path.exists(enc_filepath)

            with open(enc_filepath, 'rb') as f:
                encrypted = f.read()
            decrypted = decrypt_data(encrypted, key)
            assert decrypted == data
        finally:
            if os.path.exists(filepath):
                os.unlink(filepath)
            if os.path.exists(enc_filepath):
                os.unlink(enc_filepath)

    def test_decrypt_file_restores_original(self):
        passphrase = "test_passphrase"
        salt = os.urandom(16)
        key = derive_key(passphrase, salt)
        data = b"Hello, World!"

        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(data)
            filepath = f.name

        encrypt_file(filepath, key)
        enc_filepath = filepath + '.enc'

        try:
            decrypt_file(enc_filepath, key)
            assert os.path.exists(filepath)

            with open(filepath, 'rb') as f:
                restored = f.read()
            assert restored == data
        finally:
            if os.path.exists(filepath):
                os.unlink(filepath)
            if os.path.exists(enc_filepath):
                os.unlink(enc_filepath)

    def test_empty_data_handled(self):
        passphrase = "test_passphrase"
        salt = os.urandom(16)
        key = derive_key(passphrase, salt)
        data = b""
        encrypted = encrypt_data(data, key)
        decrypted = decrypt_data(encrypted, key)
        assert decrypted == data

    def test_get_or_generate_salt(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            salt_path = os.path.join(tmpdir, 'salt.bin')
            salt1 = get_or_generate_salt(salt_path)
            assert os.path.exists(salt_path)
            salt2 = get_or_generate_salt(salt_path)
            assert salt1 == salt2


# ==========================================================================
#  D2.2 — Encrypted JSON wrappers
# ==========================================================================

class TestEncryptedJson:
    """Tests for save_json_encrypted / load_json_encrypted round-trip."""

    @pytest.fixture()
    def key(self):
        salt = os.urandom(16)
        return derive_key("testpin123", salt)

    @pytest.fixture()
    def basedir(self, tmp_path):
        """Create a temp base dir with the expected subdirectories."""
        (tmp_path / "data" / "memory").mkdir(parents=True)
        (tmp_path / "data" / "runtime").mkdir(parents=True)
        (tmp_path / "data" / "users").mkdir(parents=True)
        (tmp_path / "data" / "backups").mkdir(parents=True)
        return str(tmp_path)

    # -- round-trip ---------------------------------------------------------

    def test_encrypted_save_then_load_round_trip(self, key, basedir):
        data = {"facts": [{"key": "color", "value": "blue"}]}
        rel = "data/memory/memory.json"
        save_json_encrypted(rel, data, key, base_dir=basedir)
        loaded = load_json_encrypted(rel, {}, key, base_dir=basedir)
        assert loaded == data

    def test_round_trip_with_unicode(self, key, basedir):
        data = {"greeting": "Héllo wörld 日本語"}
        rel = "data/runtime/notes.json"
        save_json_encrypted(rel, data, key, base_dir=basedir)
        loaded = load_json_encrypted(rel, {}, key, base_dir=basedir)
        assert loaded == data

    def test_round_trip_empty_dict(self, key, basedir):
        rel = "data/runtime/tasks.json"
        save_json_encrypted(rel, {}, key, base_dir=basedir)
        loaded = load_json_encrypted(rel, {"x": 1}, key, base_dir=basedir)
        assert loaded == {}

    def test_round_trip_list(self, key, basedir):
        data = [1, 2, "three"]
        rel = "data/runtime/tasks.json"
        save_json_encrypted(rel, data, key, base_dir=basedir)
        loaded = load_json_encrypted(rel, [], key, base_dir=basedir)
        assert loaded == data

    # -- plaintext fallback ------------------------------------------------

    def test_unencrypted_files_still_work_when_disabled(self, key, basedir):
        """load_json_encrypted falls back to plain JSON when no header."""
        rel = "data/runtime/notes.json"
        resolved = os.path.join(basedir, rel)
        data = {"plain": True}
        with open(resolved, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        loaded = load_json_encrypted(rel, {}, key, base_dir=basedir)
        assert loaded == data

    def test_missing_file_returns_default(self, key, basedir):
        loaded = load_json_encrypted("data/runtime/nope.json", {"d": 1},
                                     key, base_dir=basedir)
        assert loaded == {"d": 1}

    def test_wrong_key_returns_default(self, basedir):
        salt = os.urandom(16)
        key1 = derive_key("correct", salt)
        key2 = derive_key("wrong", salt)
        rel = "data/runtime/notes.json"
        save_json_encrypted(rel, {"secret": 42}, key1, base_dir=basedir)
        loaded = load_json_encrypted(rel, "fallback", key2, base_dir=basedir)
        assert loaded == "fallback"

    def test_encrypted_file_has_header(self, key, basedir):
        rel = "data/runtime/tasks.json"
        save_json_encrypted(rel, [1], key, base_dir=basedir)
        resolved = os.path.join(basedir, rel)
        with open(resolved, "rb") as fh:
            raw = fh.read()
        assert raw.startswith(_ENC_HEADER)

    # -- migration ---------------------------------------------------------

    def test_migration_encrypts_existing_files(self, key, basedir):
        # Write plaintext files for ENCRYPTABLE_FILES that exist.
        written = []
        for rel in ENCRYPTABLE_FILES:
            resolved = os.path.join(basedir, rel)
            os.makedirs(os.path.dirname(resolved), exist_ok=True)
            with open(resolved, "w", encoding="utf-8") as fh:
                json.dump({"file": rel}, fh)
            written.append(rel)

        results = migrate_to_encrypted(key, base_dir=basedir)
        for rel in written:
            assert results[rel] == "encrypted"
            # Verify the file is now encrypted.
            resolved = os.path.join(basedir, rel)
            with open(resolved, "rb") as fh:
                raw = fh.read()
            assert raw.startswith(_ENC_HEADER)
            # Verify content round-trips.
            loaded = load_json_encrypted(rel, None, key, base_dir=basedir)
            assert loaded == {"file": rel}

    def test_migration_skips_already_encrypted(self, key, basedir):
        rel = "data/runtime/notes.json"
        save_json_encrypted(rel, {"enc": True}, key, base_dir=basedir)
        results = migrate_to_encrypted(key, base_dir=basedir,
                                       files=(rel,))
        assert results[rel] == "skipped"

    def test_migration_reports_missing_files(self, key, basedir):
        results = migrate_to_encrypted(key, base_dir=basedir,
                                       files=("data/runtime/nope.json",))
        assert results["data/runtime/nope.json"] == "missing"


# ==========================================================================
#  D2.3 — Encrypted backup / restore
# ==========================================================================

class TestEncryptedBackup:
    """Tests for backup_critical_files_encrypted / restore_backup_encrypted."""

    @pytest.fixture()
    def key(self):
        salt = os.urandom(16)
        return derive_key("backuppin", salt)

    @pytest.fixture()
    def basedir(self, tmp_path):
        (tmp_path / "data" / "memory").mkdir(parents=True)
        (tmp_path / "data" / "runtime").mkdir(parents=True)
        (tmp_path / "data" / "users").mkdir(parents=True)
        (tmp_path / "data" / "backups").mkdir(parents=True)
        return str(tmp_path)

    def test_backup_creates_encrypted_copies(self, key, basedir):
        rel = "data/runtime/tasks.json"
        resolved = os.path.join(basedir, rel)
        data = {"tasks": ["buy milk"]}
        with open(resolved, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

        result = backup_critical_files_encrypted(
            key, base_dir=basedir, files=(rel,)
        )
        assert "tasks.json" in result
        backup_path = result["tasks.json"]
        assert os.path.isfile(backup_path)
        # Verify the backup is encrypted.
        with open(backup_path, "rb") as fh:
            raw = fh.read()
        assert raw.startswith(_ENC_HEADER)

    def test_restore_decrypts_correctly(self, key, basedir):
        rel = "data/runtime/notes.json"
        resolved = os.path.join(basedir, rel)
        data = {"notes": ["remember to call"]}
        with open(resolved, "w", encoding="utf-8") as fh:
            json.dump(data, fh)

        result = backup_critical_files_encrypted(
            key, base_dir=basedir, files=(rel,)
        )
        backup_path = result["notes.json"]

        # Delete the original.
        os.remove(resolved)
        assert not os.path.exists(resolved)

        # Restore from backup.
        restore_backup_encrypted(backup_path, resolved, key)
        assert os.path.isfile(resolved)
        with open(resolved, "r", encoding="utf-8") as fh:
            restored = json.load(fh)
        assert restored == data

    def test_restore_rejects_non_encrypted(self, key, tmp_path):
        plain = tmp_path / "plain.json"
        plain.write_text('{"x": 1}')
        with pytest.raises(ValueError, match="not encrypted"):
            restore_backup_encrypted(str(plain), str(tmp_path / "out.json"), key)

    def test_backup_already_encrypted_source(self, key, basedir):
        """If the source file is already encrypted, backup copies as-is."""
        rel = "data/runtime/tasks.json"
        data = {"tasks": ["encrypted task"]}
        save_json_encrypted(rel, data, key, base_dir=basedir)

        result = backup_critical_files_encrypted(
            key, base_dir=basedir, files=(rel,)
        )
        backup_path = result["tasks.json"]
        with open(backup_path, "rb") as fh:
            raw = fh.read()
        assert raw.startswith(_ENC_HEADER)

        # Restoring from the backup should work.
        dest = os.path.join(basedir, "restored.json")
        restore_backup_encrypted(backup_path, dest, key)
        with open(dest, "r", encoding="utf-8") as fh:
            restored = json.load(fh)
        assert restored == data

    def test_backup_prunes_old_copies(self, key, basedir):
        """Only _BACKUP_KEEP (3) backups are retained per file."""
        rel = "data/runtime/notes.json"
        resolved = os.path.join(basedir, rel)
        for i in range(5):
            with open(resolved, "w", encoding="utf-8") as fh:
                json.dump({"v": i}, fh)
            backup_critical_files_encrypted(
                key, base_dir=basedir, files=(rel,)
            )

        backup_dir = os.path.join(basedir, "data", "backups")
        note_backups = [f for f in os.listdir(backup_dir)
                        if f.startswith("notes_") and f.endswith(".json")]
        assert len(note_backups) <= 3

    def test_backup_skips_missing_files(self, key, basedir):
        result = backup_critical_files_encrypted(
            key, base_dir=basedir, files=("data/runtime/nonexistent.json",)
        )
        assert result == {}