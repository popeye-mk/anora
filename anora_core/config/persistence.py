"""
Anora Config Persistence Module
================================

Load, save, and expose configuration from data/anora_config.json.

Public API:
- load_persisted_config(cfg, config_file, protected_keys, save_json_fn, audit_fn)
- save_config_to_file(updates, cfg, config_file, protected_keys, save_json_fn, audit_fn)
- get_config_for_gui(cfg, protected_keys)
"""

import json
import logging
import os
from typing import Any, Callable, Dict, Tuple

from anora_core.config.schema import CONFIG_SCHEMA, validate_key

_log = logging.getLogger(__name__)


def load_persisted_config(
    cfg: dict,
    config_file: str,
    protected_keys: set,
    audit_fn: Callable,
) -> None:
    """Load configuration from data/anora_config.json if it exists."""
    if not os.path.isfile(config_file):
        return

    try:
        with open(config_file, "r", encoding="utf-8") as f:
            saved = json.load(f)

        # Merge saved config, skipping protected keys
        invalid_keys: list = []
        for key, value in saved.items():
            if key in protected_keys:
                continue
            ok, reason = validate_key(key, value)
            if not ok:
                _log.warning("Config validation: %s — using schema default", reason)
                schema_entry = CONFIG_SCHEMA.get(key)
                if schema_entry is not None:
                    cfg[key] = schema_entry["default"]
                invalid_keys.append(key)
            else:
                cfg[key] = value

        audit_fn({
            "type": "config_loaded_from_file",
            "file": config_file,
            "loaded_keys": len([k for k in saved.keys() if k not in protected_keys]),
            **({"invalid_keys": invalid_keys} if invalid_keys else {}),
        })
    except Exception as exc:
        audit_fn({"type": "config_load_error", "file": config_file, "error": str(exc)})


def save_config_to_file(
    updates: Dict[str, Any],
    cfg: dict,
    config_file: str,
    protected_keys: set,
    save_json_fn: Callable,
    audit_fn: Callable,
) -> Tuple[bool, str]:
    """Save configuration updates to data/anora_config.json.
    Only allows non-protected keys. Returns (success, message)."""

    invalid_keys = [k for k in updates.keys() if k in protected_keys]
    if invalid_keys:
        return False, f"Cannot modify protected keys: {', '.join(invalid_keys)}"

    # Validate every update against the schema before persisting
    rejected: list = []
    clean_updates: Dict[str, Any] = {}
    for key, value in updates.items():
        ok, reason = validate_key(key, value)
        if ok:
            clean_updates[key] = value
        else:
            _log.warning("Config save rejected: %s", reason)
            rejected.append(key)
    if rejected:
        audit_fn({"type": "config_save_rejected_keys", "keys": rejected})
    if not clean_updates:
        return False, f"All values failed validation: {', '.join(rejected)}"

    try:
        # Load existing config file if it exists
        existing: dict = {}
        if os.path.isfile(config_file):
            try:
                with open(config_file, "r", encoding="utf-8") as f:
                    existing = json.load(f) or {}
            except Exception:
                pass

        # Merge validated updates only
        existing.update(clean_updates)

        # Save back to file via the shared persistence layer so ownership rules stay centralized.
        save_json_fn(config_file, existing)

        # Apply to current CFG
        for key, value in clean_updates.items():
            cfg[key] = value

        audit_fn({
            "type": "config_saved_to_file",
            "file": config_file,
            "updated_keys": len(clean_updates),
            **({"rejected_keys": rejected} if rejected else {}),
            "keys": list(updates.keys()),
        })

        return True, "Configuration updated successfully"
    except Exception as exc:
        error_msg = f"Failed to save config: {str(exc)}"
        audit_fn({"type": "config_save_error", "file": config_file, "error": str(exc)})
        return False, error_msg


def get_config_for_gui(cfg: dict, protected_keys: set) -> Dict[str, Any]:
    """Return non-sensitive configuration keys suitable for GUI display."""
    sensitive_keys = protected_keys | {
        "remote_token_enabled", "remote_token_ttl_seconds",
        "require_pin_for_high_risk", "high_risk_actions",
        "high_risk_target_keywords",
        # Infrastructure paths / URLs — never expose to GUI clients
        "ollama_url", "ollama_model", "ollama_fallback_models",
        "piper_executable_path", "piper_model_nl_be_path", "piper_model_fr_be_path",
        "safe_folder", "semantic_memory_index_path", "knowledge_cache_file",
        "security_test_state_file",
        "stt_provider_order", "stt_multilingual_fallback_candidates",
        "remote_allowed_origins", "remote_auth_fail_limit",
        "remote_auth_fail_window_seconds", "remote_block_duration_seconds",
        "remote_allow_pin_fallback",
        "shutdown_on_remote_bruteforce", "shutdown_on_remote_bruteforce_delay_seconds",
        "embedding_model",
    }

    return {
        k: v for k, v in cfg.items()
        if k not in sensitive_keys and not str(k).startswith("_")
    }
