"""
Anora Core Utilities Module
============================

File I/O, configuration management, and HTTP utilities.

Functions:
- load_json(): Load JSON data from file with fallback
- save_json(): Save data to JSON file with directory creation
- now_ts(): Get current timestamp formatted
- data_path(): Resolve data file path relative to base directory
- validate_config(): Validate required config keys and types
- request_with_retry(): HTTP GET with exponential backoff retry logic
- ensure_safe_folder(): Ensure safe folder exists
- migrate_legacy_data_files(): Migrate old file locations to new ones
- _redact_sensitive_audit_data(): Helper to redact sensitive data from events
"""

import atexit
import copy
import os
import tempfile
import time
import json
import shutil
import re
import inspect
import threading
from typing import Any, Dict, Optional, Tuple

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None  # type: ignore[assignment]

import requests

# This module's base directory (same as anora.py's BASE_DIR)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")

DATA_FILE_ALLOWED_WRITERS = {
    # Keyed by path relative to data/ (supports subdirectories)
    "runtime/approvals.json": ("anora_core/approval.py",),
    "anora_config.json": ("anora.py", "anora_core/runtime/app_facade.py"),
    "knowledge/knowledge_cache.json": ("anora.py", "anora_core/runtime/app_facade.py"),
    "memory/memory.json": ("anora_core/memory.py", "anora_core/memory/store.py", "scripts/faiss_memory_manager.py"),
    "runtime/notes.json": ("anora_core/notes.py",),
    "runtime/pending.json": ("anora_core/learning.py", "anora_core/memory/learning.py"),
    "runtime/reminders.json": ("anora_core/task_management.py",),
    "security/security_test_state.json": ("anora_core/skills_module.py", "skills/system_diag.py"),
    "runtime/tasks.json": ("anora_core/task_management.py",),
    # User management index
    "users/users.json": ("anora_core/users/user_manager.py",),
    # Legacy flat-path aliases (still accepted during migration window)
    "approvals.json": ("anora_core/approval.py",),
    "knowledge_cache.json": ("anora.py", "anora_core/runtime/app_facade.py"),
    "memory.json": ("anora_core/memory.py", "anora_core/memory/store.py", "scripts/faiss_memory_manager.py"),
    "notes.json": ("anora_core/notes.py",),
    "pending.json": ("anora_core/learning.py", "anora_core/memory/learning.py"),
    "reminders.json": ("anora_core/task_management.py",),
    "security_test_state.json": ("anora_core/skills_module.py", "skills/system_diag.py"),
    "tasks.json": ("anora_core/task_management.py",),
}


def now_ts() -> str:
    """Return current timestamp as formatted string: 'YYYY-MM-DD HH:MM:SS'"""
    return time.strftime("%Y-%m-%d %H:%M:%S")


def data_path(path: str) -> str:
    """
    Resolve a data file path relative to BASE_DIR.
    
    Args:
        path: Relative or absolute path. If empty, returns "data.json"
        
    Returns:
        Absolute path to data file
    """
    candidate = (path or "").strip()
    if not candidate:
        return os.path.join(BASE_DIR, "data.json")
    if os.path.isabs(candidate):
        return candidate
    return os.path.join(BASE_DIR, candidate)


def load_json(path: str, default: Any) -> Any:
    """
    Load JSON from file with fallback to default.
    
    Args:
        path: File path (relative to BASE_DIR or absolute)
        default: Value to return if file doesn't exist or can't be parsed
        
    Returns:
        Parsed JSON data or default value
    """
    resolved = data_path(path)
    if not os.path.exists(resolved):
        return default
    try:
        with open(resolved, "r", encoding="utf-8-sig") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        # "Extra data" means valid JSON followed by junk (concurrent-write race).
        # Try to recover the first valid JSON value from the file.
        try:
            with open(resolved, "r", encoding="utf-8-sig") as handle:
                raw = handle.read()
            decoder = json.JSONDecoder()
            obj, _ = decoder.raw_decode(raw.lstrip())
            print(f"[load_json] WARNING: recovered truncated JSON in {resolved}: {exc}")
            return obj
        except Exception:
            pass
        print(f"[load_json] WARNING: corrupt JSON in {resolved}: {exc}")
        return default
    except PermissionError as exc:
        print(f"[load_json] ERROR: permission denied reading {resolved}: {exc}")
        return default
    except OSError as exc:
        print(f"[load_json] ERROR: OS error reading {resolved}: {exc}")
        return default
    except Exception:
        return default


def _normalize_module_path(path: str) -> str:
    normalized = os.path.abspath(path).replace("\\", "/")
    base_normalized = BASE_DIR.replace("\\", "/") + "/"
    if normalized.startswith(base_normalized):
        return normalized[len(base_normalized):]
    return normalized


def assert_data_file_write_allowed(path: str) -> None:
    """Reject writes to owned data files from non-owner modules."""
    resolved = os.path.abspath(data_path(path))
    abs_data = os.path.abspath(DATA_DIR)
    # Only enforce for files under data/
    if not resolved.startswith(abs_data + os.sep) and os.path.dirname(resolved) != abs_data:
        return

    # Build relative key under data/ for ownership lookup
    rel_key = os.path.relpath(resolved, abs_data).replace("\\", "/")
    allowed_writers = DATA_FILE_ALLOWED_WRITERS.get(rel_key)
    if not allowed_writers:
        # Fallback: try basename only (legacy flat aliases)
        allowed_writers = DATA_FILE_ALLOWED_WRITERS.get(os.path.basename(resolved))
    if not allowed_writers:
        return

    for frame_info in inspect.stack()[1:]:
        caller = _normalize_module_path(frame_info.filename)
        if caller == "anora_core/utils.py":
            continue
        if any(caller.endswith(allowed) for allowed in allowed_writers):
            return

    raise PermissionError(
        f"Write denied for {resolved}: only {', '.join(allowed_writers)} may write this file"
    )


def _replace_with_retry(src: str, dst: str, *, attempts: int = 5,
                        delay: float = 0.05) -> None:
    """os.replace() with retry for Windows file-locking conflicts.

    On Windows another thread holding the target file open causes
    ``PermissionError``.  A short back-off retry usually succeeds once
    the concurrent reader releases the handle.
    """
    for i in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if i == attempts - 1:
                raise
            time.sleep(delay * (2 ** i))  # exponential back-off


def save_json(path: str, data: Any) -> None:
    """
    Save data to JSON file, creating directories as needed.
    
    Uses atomic write: data is written to a temporary file first,
    then moved into place with os.replace() to prevent corruption.
    
    Args:
        path: File path (relative to BASE_DIR or absolute)
        data: Data to serialize (must be JSON-serializable)
    """
    resolved = data_path(path)
    assert_data_file_write_allowed(resolved)
    target_dir = os.path.dirname(resolved)
    os.makedirs(target_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(dir=target_dir, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        _replace_with_retry(tmp_path, resolved)
    except BaseException:
        # Clean up the temp file on any failure.
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ---------------------------------------------------------------------------
# Write-behind buffer — batches hot-path JSON writes into a background thread
# so the response loop is never blocked by disk I/O.
# Ownership (assert_data_file_write_allowed) is enforced eagerly at enqueue
# time; the flush thread writes directly without re-checking.
# ---------------------------------------------------------------------------

_WRITE_FLUSH_INTERVAL: float = 3.0  # seconds between background flushes
_write_buffer: Dict[str, Any] = {}  # resolved path → latest data snapshot
_write_buffer_lock = threading.Lock()


def defer_json_write(path: str, data: Any) -> None:
    """Enqueue a JSON write to be flushed by the background thread.

    Ownership is validated immediately (at call time, with the correct call
    stack).  Only the latest value for each path is kept — intermediate
    writes between flushes are coalesced, which is safe for any file that
    is loaded-then-rewritten as a whole (caches, session history, etc.).
    """
    resolved = data_path(path)
    assert_data_file_write_allowed(resolved)  # caller-stack check happens here
    snapshot = copy.deepcopy(data)
    with _write_buffer_lock:
        _write_buffer[resolved] = snapshot


def flush_deferred_writes() -> None:
    """Synchronously write every pending deferred entry to disk.

    Called by the background flush thread every *_WRITE_FLUSH_INTERVAL*
    seconds, and also registered with `atexit` so no data is lost on a
    clean Python shutdown.
    """
    with _write_buffer_lock:
        snapshot = dict(_write_buffer)
        _write_buffer.clear()

    for resolved_path, data in snapshot.items():
        try:
            target_dir = os.path.dirname(resolved_path)
            os.makedirs(target_dir, exist_ok=True)
            fd, tmp_path = tempfile.mkstemp(dir=target_dir, suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(data, fh, indent=2, ensure_ascii=False)
                    fh.flush()
                    os.fsync(fh.fileno())
                _replace_with_retry(tmp_path, resolved_path)
            except BaseException:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
                raise
        except Exception as exc:
            print(f"[write-buffer] Flush error for {resolved_path}: {exc}")


def _write_flush_loop() -> None:
    """Entry point for the background write-flush daemon thread."""
    while True:
        time.sleep(_WRITE_FLUSH_INTERVAL)
        flush_deferred_writes()


_write_flush_thread = threading.Thread(
    target=_write_flush_loop, daemon=True, name="anora-write-flusher"
)
_write_flush_thread.start()
atexit.register(flush_deferred_writes)


# ---------------------------------------------------------------------------
# Critical file backup — copies key JSON files to data/backups/ with a
# timestamp suffix.  Keeps the last 3 backups per file and auto-deletes
# older ones.  Called from startup and a periodic timer (wired elsewhere).
# ---------------------------------------------------------------------------

_CRITICAL_FILES = (
    "data/memory/memory.json",
    "data/runtime/tasks.json",
    "data/runtime/reminders.json",
    "data/runtime/notes.json",
)
_BACKUP_KEEP = 3


def backup_critical_files() -> Dict[str, str]:
    """Copy critical JSON files to ``data/backups/`` with a timestamp suffix.

    Only files that actually exist on disk are copied.  For each file, at
    most *_BACKUP_KEEP* (3) timestamped copies are retained; older ones
    are deleted automatically.

    Returns:
        Dict mapping each backed-up basename to its backup path.
    """
    backup_dir = os.path.join(DATA_DIR, "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M%S")
    result: Dict[str, str] = {}

    for rel in _CRITICAL_FILES:
        src = os.path.join(BASE_DIR, rel)
        if not os.path.isfile(src):
            continue

        base = os.path.basename(rel)            # e.g. "memory.json"
        name, ext = os.path.splitext(base)       # "memory", ".json"
        dst = os.path.join(backup_dir, f"{name}_{stamp}{ext}")

        try:
            shutil.copy2(src, dst)
            result[base] = dst
        except OSError as exc:
            print(f"[backup] Could not copy {rel}: {exc}")
            continue

        # Prune old backups for this file (keep newest _BACKUP_KEEP)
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


def validate_config(config: Dict[str, Any]) -> Tuple[bool, str]:
    """
    Validate that config has all required keys and expected types.

    Args:
        config: Configuration dictionary to validate

    Returns:
        Tuple of (success, message)
    """
    required_keys = [
        "assistant_name", "wake_word_required", "tts_enabled", "voice_input_enabled",
        "installed", "pin", "remember_approvals", "approvals_file", "audit_log",
        "memory_file", "pending_file", "notes_file", "tasks_file", "reminders_file",
        "server_enabled", "server_port", "rate_limit_per_minute",
    ]
    missing = [key for key in required_keys if key not in config]
    if missing:
        return False, f"Config validation failed: missing keys {missing}"
    
    # Type checks
    if not isinstance(config.get("server_port"), int):
        return False, "Config error: server_port must be int"
    if not isinstance(config.get("rate_limit_per_minute"), int):
        return False, "Config error: rate_limit_per_minute must be int"
    if not isinstance(config.get("allow_remote_ip_prefixes"), list):
        return False, "Config error: allow_remote_ip_prefixes must be list"
    if not isinstance(config.get("remote_allowed_origins"), list):
        return False, "Config error: remote_allowed_origins must be list"
    
    return True, "Config OK"


def request_with_retry(
    url: str,
    max_retries: int = 2,
    timeout: float = 6,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[requests.Response]:
    """
    Make HTTP GET request with exponential backoff retry logic.
    
    Automatically retries on timeout or connection errors with exponential backoff:
    - Attempt 1: 0s delay
    - Attempt 2: 1s delay
    - Attempt 3: 2s delay
    - Attempt 4: 4s delay
    
    Args:
        url: URL to fetch
        max_retries: Maximum number of retry attempts (default: 2 = 3 total attempts)
        timeout: Request timeout in seconds
        headers: Optional HTTP headers (defaults to User-Agent)
        
    Returns:
        Response object if successful (status 200), None if all retries fail
    """
    # Suppress all outbound HTTP during eval runs
    try:
        from anora_core.knowledge.web import _is_eval_mode
        if _is_eval_mode():
            return None
    except Exception:
        pass

    if not headers:
        headers = {"User-Agent": "Anora/1.0"}
    
    for attempt in range(max_retries + 1):
        try:
            resp = requests.get(url, timeout=timeout, headers=headers)
            if resp.status_code == 200:
                return resp
            if attempt < max_retries:
                wait_time = 2 ** attempt  # exponential backoff: 1s, 2s, 4s
                time.sleep(wait_time)
                continue
        except requests.Timeout:
            if attempt < max_retries:
                wait_time = 2 ** attempt
                time.sleep(wait_time)
                continue
        except requests.RequestException:
            if attempt < max_retries:
                wait_time = 2 ** attempt
                time.sleep(wait_time)
                continue
        except Exception:
            break
    
    return None


def ensure_safe_folder(config: Dict[str, Any]) -> None:
    """
    Ensure safe folder exists and is properly configured.
    
    If safe_folder path is relative, converts it to absolute and updates config.
    
    Args:
        config: Configuration dictionary with 'safe_folder' key
    """
    safe_path = config.get("safe_folder", "JarvisSafe")
    if not os.path.isabs(safe_path):
        safe_path = os.path.join(BASE_DIR, safe_path)
        config["safe_folder"] = safe_path
    os.makedirs(safe_path, exist_ok=True)


def migrate_legacy_data_files(config: Dict[str, Any]) -> None:
    """
    Migrate data files from old root locations to new data/ subdirectory,
    then from flat data/ to grouped data/subdomain/ layout.
    
    Maps legacy filenames in root to current data/ paths defined in config.
    Skips if legacy file doesn't exist or target already exists (no overwrite).
    Successfully migrated files are auto-deleted from root.
    
    Args:
        config: Configuration dictionary with file path mappings
    """
    # --- Pass 1: root → data/ (original migration) ----------------------
    legacy_to_current = {
        "approvals.json": config.get("approvals_file", "data/runtime/approvals.json"),
        "anora_audit.log": config.get("audit_log", "data/logs/anora_audit.log"),
        "memory.json": config.get("memory_file", "data/memory/memory.json"),
        "pending.json": config.get("pending_file", "data/runtime/pending.json"),
        "notes.json": config.get("notes_file", "data/runtime/notes.json"),
        "tasks.json": config.get("tasks_file", "data/runtime/tasks.json"),
        "reminders.json": config.get("reminders_file", "data/runtime/reminders.json"),
        "knowledge_cache.json": config.get("knowledge_cache_file", "data/knowledge/knowledge_cache.json"),
    }

    for legacy_name, current_rel in legacy_to_current.items():
        legacy_abs = os.path.join(BASE_DIR, legacy_name)
        current_abs = data_path(current_rel)

        if not os.path.exists(legacy_abs):
            continue
        if os.path.exists(current_abs):
            try:
                os.remove(legacy_abs)
                print(f"[Migration] Removed redundant legacy file: {legacy_name}")
            except Exception as exc:
                print(f"[Migration warning] Could not delete redundant legacy file {legacy_name}: {exc}")
            continue

        os.makedirs(os.path.dirname(current_abs), exist_ok=True)
        try:
            shutil.move(legacy_abs, current_abs)
            print(f"[Migration] Moved {legacy_name} → {current_rel}")
        except Exception as exc:
            print(f"[Migration warning] Could not move {legacy_name} to {current_rel}: {exc}")

    # --- Pass 2: flat data/ → grouped data/subdomain/ --------------------
    _flat_to_grouped = {
        "data/approvals.json":           "data/runtime/approvals.json",
        "data/anora_audit.log":          "data/logs/anora_audit.log",
        "data/memory.json":              "data/memory/memory.json",
        "data/memory_episodic.json":     "data/memory/memory_episodic.json",
        "data/memory_procedural.json":   "data/memory/memory_procedural.json",
        "data/memory_index.faiss":       "data/memory/memory_index.faiss",
        "data/memory_index_metadata.json": "data/memory/memory_index_metadata.json",
        "data/memory_index_state.json":  "data/memory/memory_index_state.json",
        "data/pending.json":             "data/runtime/pending.json",
        "data/notes.json":               "data/runtime/notes.json",
        "data/tasks.json":               "data/runtime/tasks.json",
        "data/reminders.json":           "data/runtime/reminders.json",
        "data/knowledge_cache.json":     "data/knowledge/knowledge_cache.json",
        "data/knowledge_base.db":        "data/knowledge/knowledge_base.db",
        "data/security_test_state.json": "data/security/security_test_state.json",
        "data/download_ingested.json":   "data/runtime/download_ingested.json",
        "data/cert.pem":                 "data/security/cert.pem",
        "data/key.pem":                  "data/security/key.pem",
    }

    for flat_rel, grouped_rel in _flat_to_grouped.items():
        flat_abs = os.path.join(BASE_DIR, flat_rel)
        grouped_abs = os.path.join(BASE_DIR, grouped_rel)

        if not os.path.exists(flat_abs):
            continue
        if os.path.exists(grouped_abs):
            try:
                os.remove(flat_abs)
                print(f"[Migration] Removed redundant flat file: {flat_rel}")
            except Exception as exc:
                print(f"[Migration warning] Could not delete flat file {flat_rel}: {exc}")
            continue

        os.makedirs(os.path.dirname(grouped_abs), exist_ok=True)
        try:
            shutil.move(flat_abs, grouped_abs)
            print(f"[Migration] Grouped {flat_rel} → {grouped_rel}")
        except Exception as exc:
            print(f"[Migration warning] Could not move {flat_rel} to {grouped_rel}: {exc}")

    # Migrate session_memories directory
    old_session = os.path.join(BASE_DIR, "data", "session_memories")
    new_session = os.path.join(BASE_DIR, "data", "memory", "session_memories")
    if os.path.isdir(old_session) and not os.path.isdir(new_session):
        try:
            shutil.move(old_session, new_session)
            print("[Migration] Grouped data/session_memories → data/memory/session_memories")
        except Exception as exc:
            print(f"[Migration warning] Could not move session_memories: {exc}")


def periodic_housekeeping(config: Dict[str, Any], audit_cb=None) -> Dict[str, Any]:
    """
    Periodic cleanup of stale data files.  Run from the main background loop.

    Cleans:
    - Session memory files older than *session_memory_max_age_days* (default 30)
    - Completed tasks older than *task_done_max_age_days*            (default 7)
    - FAISS .backup files once originals are present and healthy
    - Stale __pycache__ .pyc for removed/renamed modules (root only)

    Returns a summary dict of what was removed.
    """
    summary: Dict[str, Any] = {"session_files": 0, "tasks": 0, "backup_files": 0, "pycache_files": 0}

    # --- 1. Session memory files older than N days -----------------------
    session_dir = os.path.join(BASE_DIR, "data", "memory", "session_memories")
    # Also check legacy flat location
    session_dir_legacy = os.path.join(BASE_DIR, "data", "session_memories")
    max_age_s = int(config.get("session_memory_max_age_days", 30)) * 86_400
    for _sd in (session_dir, session_dir_legacy):
        if os.path.isdir(_sd):
            cutoff = time.time() - max_age_s
            for name in os.listdir(_sd):
                fp = os.path.join(_sd, name)
                try:
                    if os.path.isfile(fp) and os.path.getmtime(fp) < cutoff:
                        os.remove(fp)
                        summary["session_files"] += 1
                except OSError:
                    pass

    # --- 2. Auto-prune completed tasks older than N days -----------------
    task_max_age_s = int(config.get("task_done_max_age_days", 7)) * 86_400
    tasks_file = data_path(config.get("tasks_file", "data/runtime/tasks.json"))
    if os.path.isfile(tasks_file):
        try:
            with open(tasks_file, "r", encoding="utf-8") as fh:
                tdata = json.load(fh)
            original_len = len(tdata.get("tasks", []))
            now_epoch = time.time()
            tdata["tasks"] = [
                t for t in tdata.get("tasks", [])
                if not t.get("done")
                or (now_epoch - (t.get("id", 0) / 1000)) < task_max_age_s
            ]
            removed = original_len - len(tdata["tasks"])
            if removed > 0:
                with open(tasks_file, "w", encoding="utf-8") as fh:
                    json.dump(tdata, fh, indent=2, ensure_ascii=False)
                summary["tasks"] = removed
        except (json.JSONDecodeError, OSError):
            pass

    # --- 3. Remove FAISS .backup files if originals are intact -----------
    for base_name in ("memory_index.faiss", "memory_index_metadata.json"):
        original = os.path.join(BASE_DIR, "data", "memory", base_name)
        # Also check legacy flat location
        if not os.path.isfile(original):
            original = os.path.join(BASE_DIR, "data", base_name)
        backup = original + ".backup"
        if os.path.isfile(backup) and os.path.isfile(original):
            try:
                if os.path.getsize(original) > 0:
                    os.remove(backup)
                    summary["backup_files"] += 1
            except OSError:
                pass

    # --- 4. Remove stale root __pycache__ entries ------------------------
    root_cache = os.path.join(BASE_DIR, "__pycache__")
    if os.path.isdir(root_cache):
        for name in os.listdir(root_cache):
            fp = os.path.join(root_cache, name)
            # remove .pyc that reference old module names (jarvis*) or test files
            if name.endswith(".pyc") and ("jarvis" in name or "test_" in name):
                try:
                    os.remove(fp)
                    summary["pycache_files"] += 1
                except OSError:
                    pass

    if audit_cb and any(v > 0 for v in summary.values()):
        audit_cb({"type": "periodic_housekeeping", **summary})
    return summary


def _redact_sensitive_audit_data(event: Dict[str, Any]) -> Dict[str, Any]:
    """
    Redact sensitive keywords from audit events.
    
    Redacts: passwords, tokens, pins, credentials, API keys, etc.
    
    Args:
        event: Audit event dictionary
        
    Returns:
        Dictionary with sensitive data redacted
    """
    redacted = {}
    sensitive_keys = {
        "password", "pwd", "pin", "token", "secret", "key", "credential", "apikey", 
        "auth", "oauth", "jwt", "bearer", "api_key", "access_token", "refresh_token"
    }
    sensitive_keywords = {
        "password", "pwd", "pin", "pass", "token", "secret", "key", "credential", 
        "apikey", "api_key", "bearer", "oauth", "jwt"
    }
    
    for k, v in event.items():
        # Redact if key name contains sensitive words
        if k.lower() in sensitive_keys:
            redacted[k] = "[REDACTED]"
        # Redact if value is a string containing sensitive keywords
        elif isinstance(v, str):
            v_lower = v.lower()
            # Check for sensitive keywords in the value
            if any(kw in v_lower for kw in sensitive_keywords):
                # Try to redact partial values (e.g., "password: xyz" -> "password: [REDACTED]")
                redacted_v = re.sub(
                    r'(password|pwd|pin|pass|token|secret|key|credential|apikey|api_key|bearer|oauth|jwt)\s*[=:]\s*[^\s]+',
                    r'\1=[REDACTED]',
                    v,
                    flags=re.IGNORECASE
                )
                redacted[k] = redacted_v if redacted_v != v else "[REDACTED]"
            else:
                redacted[k] = v
        else:
            redacted[k] = v
    
    return redacted
