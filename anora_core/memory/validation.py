"""
Memory file validation and recovery utilities.

Validates JSON memory files on startup:
  - Recovers corrupt files by renaming to `.corrupt` and reinitialising.
  - Ensures episodic and procedural store files exist.
  - Triggers semantic index rebuild when the persisted index is stale.
"""

import json
import os
import shutil
import threading
from typing import Any, Dict, Tuple


def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import CFG, DEFAULT_MEMORY_FACTS, audit, data_path, load_json, now_ts, save_json

    deps = {
        "audit": audit,
        "data_path": data_path,
        "load_json": load_json,
        "now_ts": now_ts,
        "save_json": save_json,
    }
    state = {
        "CFG": CFG,
        "DEFAULT_MEMORY_FACTS": DEFAULT_MEMORY_FACTS,
    }
    return state, deps


def _validate_memory_json_file(memory_path: str, audit_cb) -> dict:
    try:
        with open(memory_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if isinstance(data, dict):
            return data
        raise ValueError("memory.json must contain an object")
    except FileNotFoundError:
        with open(memory_path, "w", encoding="utf-8") as handle:
            json.dump({}, handle, indent=2, ensure_ascii=False)
        audit_cb({"type": "memory_file_initialized", "path": memory_path})
        return {}
    except Exception as exc:
        corrupt_path = f"{memory_path}.corrupt"
        try:
            if os.path.exists(corrupt_path):
                os.remove(corrupt_path)
            if os.path.exists(memory_path):
                shutil.move(memory_path, corrupt_path)
        except Exception:
            pass
        with open(memory_path, "w", encoding="utf-8") as handle:
            json.dump({}, handle, indent=2, ensure_ascii=False)
        audit_cb(
            {
                "type": "memory_file_reinitialized",
                "path": memory_path,
                "corrupt_path": corrupt_path,
                "error": str(exc),
            }
        )
        return {}


def validate_critical_memory_files() -> None:
    from anora_core.memory.store import (
        memory_all,
        refresh_semantic_memory_index,
        _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE,
        _svc_validate_persisted_memory_index,
    )

    state, deps = _runtime()
    cfg = state["CFG"]

    memory_path = deps["data_path"](cfg["memory_file"])
    index_path = deps["data_path"](str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss")))
    metadata_path = index_path.replace(".faiss", "_metadata.json")
    state_path = index_path.replace(".faiss", "_state.json")

    os.makedirs(os.path.dirname(memory_path) or ".", exist_ok=True)
    memory = _validate_memory_json_file(memory_path, deps["audit"])

    # Ensure episodic and procedural store files exist
    for store_key, default_val in [
        ("memory_episodic_file", []),
        ("memory_procedural_file", {}),
    ]:
        store_path = deps["data_path"](cfg.get(store_key, f"data/{store_key.replace('_file', '')}.json"))
        if not os.path.exists(store_path):
            os.makedirs(os.path.dirname(store_path) or ".", exist_ok=True)
            with open(store_path, "w", encoding="utf-8") as fh:
                json.dump(default_val, fh, indent=2, ensure_ascii=False)
            deps["audit"]({"type": "memory_store_initialized", "store": store_key, "path": store_path})

    if not cfg.get("semantic_memory_enabled", True):
        return
    if not _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE:
        deps["audit"](
            {
                "type": "semantic_memory_validation_skipped",
                "reason": "persistence_unavailable",
                "index_path": index_path,
            }
        )
        return
    if _svc_validate_persisted_memory_index is None:
        deps["audit"](
            {
                "type": "semantic_memory_validation_skipped",
                "reason": "validator_unavailable",
                "index_path": index_path,
            }
        )
        return

    valid, reason = _svc_validate_persisted_memory_index(
        memory,
        model_name=str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2")),
        index_path=index_path,
    )
    if valid:
        return

    deps["audit"](
        {
            "type": "semantic_memory_validation_failed",
            "reason": reason,
            "index_path": index_path,
            "metadata_path": metadata_path,
            "state_path": state_path,
        }
    )
    # Rebuild in background so startup is not blocked by model loading + encoding.
    threading.Thread(
        target=refresh_semantic_memory_index,
        kwargs={"triggered_by": f"startup_validation:{reason}"},
        daemon=True,
    ).start()
