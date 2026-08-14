import json
import os
import time
import base64
from typing import Any, Optional

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def derive_key(passphrase: str, salt: bytes) -> bytes:
    """Derive a Fernet key from passphrase and salt using PBKDF2."""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=480000,
    )
    key = kdf.derive(passphrase.encode())
    return base64.urlsafe_b64encode(key)


def encrypt_data(data_bytes: bytes, key: bytes) -> bytes:
    """Encrypt data bytes using Fernet."""
    f = Fernet(key)
    return f.encrypt(data_bytes)


def decrypt_data(data_bytes: bytes, key: bytes) -> bytes:
    """Decrypt data bytes using Fernet."""
    f = Fernet(key)
    return f.decrypt(data_bytes)


def encrypt_file(filepath: str, key: bytes):
    """Encrypt a file and write to filepath.enc."""
    with open(filepath, 'rb') as f:
        data = f.read()
    encrypted = encrypt_data(data, key)
    with open(filepath + '.enc', 'wb') as f:
        f.write(encrypted)


def decrypt_file(filepath: str, key: bytes):
    """Decrypt a .enc file and write to original filepath."""
    with open(filepath, 'rb') as f:
        data = f.read()
    decrypted = decrypt_data(data, key)
    original_path = filepath[:-4]  # remove .enc
    with open(original_path, 'wb') as f:
        f.write(decrypted)


def get_or_generate_salt(salt_path: str = 'data/runtime/encryption_salt.bin') -> bytes:
    """Get existing salt or generate and save a new one."""
    if os.path.exists(salt_path):
        with open(salt_path, 'rb') as f:
            return f.read()
    else:
        salt = os.urandom(16)
        os.makedirs(os.path.dirname(salt_path), exist_ok=True)
        with open(salt_path, 'wb') as f:
            f.write(salt)
        return salt


# ---------------------------------------------------------------------------
# Encrypted JSON wrappers  (D2.2)
# ---------------------------------------------------------------------------

#: Header written at the start of every encrypted JSON file so that
#: ``load_json_encrypted`` can distinguish encrypted from plain files.
_ENC_HEADER = b"ANORA_ENC_V1\n"

#: Files eligible for at-rest encryption.
ENCRYPTABLE_FILES = (
    "data/memory/memory.json",
    "data/runtime/tasks.json",
    "data/runtime/notes.json",
    "data/runtime/reminders.json",
    "data/users/users.json",
)


def _resolve(path: str, base_dir: Optional[str] = None) -> str:
    """Resolve *path* relative to *base_dir* (project root)."""
    if os.path.isabs(path):
        return path
    if base_dir is None:
        base_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, os.pardir)
        )
    return os.path.join(base_dir, path)


def save_json_encrypted(path: str, data: Any, key: bytes,
                        base_dir: Optional[str] = None) -> None:
    """Atomically write *data* as Fernet-encrypted JSON.

    The file is prefixed with :data:`_ENC_HEADER` so readers can detect
    encrypted vs. plaintext files.
    """
    resolved = _resolve(path, base_dir)
    os.makedirs(os.path.dirname(resolved), exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8")
    encrypted = encrypt_data(payload, key)
    tmp_path = resolved + ".tmp"
    with open(tmp_path, "wb") as fh:
        fh.write(_ENC_HEADER)
        fh.write(encrypted)
        fh.flush()
        os.fsync(fh.fileno())
    # Atomic replace (matches utils.save_json strategy)
    os.replace(tmp_path, resolved)


def load_json_encrypted(path: str, default: Any, key: bytes,
                        base_dir: Optional[str] = None) -> Any:
    """Load a JSON file that may be encrypted or plain.

    * If the file starts with :data:`_ENC_HEADER` → decrypt then parse.
    * Otherwise fall back to normal JSON parsing (unencrypted file).
    * On any error return *default*.
    """
    resolved = _resolve(path, base_dir)
    if not os.path.exists(resolved):
        return default
    try:
        with open(resolved, "rb") as fh:
            raw = fh.read()
        if raw.startswith(_ENC_HEADER):
            encrypted_blob = raw[len(_ENC_HEADER):]
            decrypted = decrypt_data(encrypted_blob, key)
            return json.loads(decrypted.decode("utf-8"))
        # Plaintext file — fall through to normal JSON parse.
        return json.loads(raw.decode("utf-8-sig"))
    except Exception:
        return default


def migrate_to_encrypted(key: bytes,
                         base_dir: Optional[str] = None,
                         files: Optional[tuple] = None) -> dict:
    """Encrypt all existing plaintext JSON files in-place.

    Called once when ``encryption_enabled`` is first set to ``true``.

    Returns a dict mapping each relative path to ``"encrypted"`` or
    ``"skipped"`` (already encrypted or missing).
    """
    targets = files or ENCRYPTABLE_FILES
    results: dict = {}
    for rel in targets:
        resolved = _resolve(rel, base_dir)
        if not os.path.isfile(resolved):
            results[rel] = "missing"
            continue
        with open(resolved, "rb") as fh:
            raw = fh.read()
        if raw.startswith(_ENC_HEADER):
            results[rel] = "skipped"
            continue
        # Parse then re-write encrypted.
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except Exception:
            results[rel] = "parse_error"
            continue
        save_json_encrypted(rel, data, key, base_dir)
        results[rel] = "encrypted"
    return results


# ---------------------------------------------------------------------------
# Encrypted backup / restore  (D2.3)
# ---------------------------------------------------------------------------

_BACKUP_KEEP = 3

def backup_critical_files_encrypted(
    key: bytes,
    base_dir: Optional[str] = None,
    files: Optional[tuple] = None,
) -> dict:
    """Back up critical JSON files as encrypted copies.

    Each source file is read (plain or already encrypted on disk),
    its content is encrypted with *key*, and written to
    ``data/backups/<name>_<timestamp>.json`` with the standard
    ``_ENC_HEADER`` prefix.  At most :data:`_BACKUP_KEEP` backups
    per file are retained.

    Returns a dict mapping each source basename to its backup path.
    """
    if base_dir is None:
        base_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, os.pardir)
        )
    targets = files or ENCRYPTABLE_FILES
    backup_dir = os.path.join(base_dir, "data", "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    result: dict = {}

    for rel in targets:
        src = _resolve(rel, base_dir)
        if not os.path.isfile(src):
            continue

        base = os.path.basename(rel)
        name, ext = os.path.splitext(base)
        dst = os.path.join(backup_dir, f"{name}_{stamp}{ext}")

        # Read raw content — may be plaintext or encrypted already.
        with open(src, "rb") as fh:
            raw = fh.read()

        # Ensure the backup is encrypted regardless of source state.
        if raw.startswith(_ENC_HEADER):
            # Already encrypted — copy as-is.
            payload = raw
        else:
            payload = _ENC_HEADER + encrypt_data(raw, key)

        with open(dst, "wb") as fh:
            fh.write(payload)

        result[base] = dst

        # Prune old backups (keep newest _BACKUP_KEEP).
        prefix = name + "_"
        existing = sorted(
            (f for f in os.listdir(backup_dir)
             if f.startswith(prefix) and f.endswith(ext)),
            reverse=True,
        )
        for old in existing[_BACKUP_KEEP:]:
            try:
                os.remove(os.path.join(backup_dir, old))
            except OSError:
                pass

    return result


def restore_backup_encrypted(
    backup_path: str,
    dest_path: str,
    key: bytes,
) -> None:
    """Restore a single encrypted backup to *dest_path* as plain JSON.

    The backup file must start with :data:`_ENC_HEADER`.  The restored
    file is written as normal (pretty-printed) JSON so that
    ``load_json`` / ``load_json_encrypted`` can both read it.
    """
    with open(backup_path, "rb") as fh:
        raw = fh.read()
    if not raw.startswith(_ENC_HEADER):
        raise ValueError("Backup file is not encrypted (missing header)")
    decrypted = decrypt_data(raw[len(_ENC_HEADER):], key)
    data = json.loads(decrypted.decode("utf-8"))
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    tmp = dest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, dest_path)