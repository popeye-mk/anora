"""
Anora Memory Operations Module
==============================

Three-tier memory architecture:
  - **Semantic**:   facts, preferences, knowledge ("what I know")
  - **Episodic**:   timestamped events & conversations ("what happened")
  - **Procedural**: learned workflows & how-to sequences ("how to do things")

Legacy callers (memory_all / memory_get / memory_set) operate on the
*semantic* store, preserving full backward compatibility.
"""

import json
import os
import threading
from typing import Any, Dict, List, Optional, Tuple

from languages.profiles import SUPPORTED_SPEECH_LANGUAGES

from anora_core.memory.learning import list_pending

try:
    from anora_services.memory_semantic import semantic_search_memory as _svc_semantic_search_memory
    _SEMANTIC_MEMORY_AVAILABLE = True
except ImportError:
    _SEMANTIC_MEMORY_AVAILABLE = False
    _svc_semantic_search_memory = None

try:
    from anora_services.memory_semantic import semantic_search_memory_with_persistence as _svc_semantic_search_memory_with_persistence
    from anora_services.memory_semantic import batch_embed_and_save_memory as _svc_batch_embed_and_save_memory
    from anora_services.memory_semantic import validate_persisted_memory_index as _svc_validate_persisted_memory_index
    from anora_services.memory_semantic import warmup_embedding_model as _svc_warmup_embedding_model
    _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE = True
except ImportError:
    _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE = False
    _svc_semantic_search_memory_with_persistence = None
    _svc_batch_embed_and_save_memory = None
    _svc_validate_persisted_memory_index = None
    _svc_warmup_embedding_model = None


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


def memory_all() -> dict:
    """Return the full semantic memory store (backward-compatible)."""
    state, deps = _runtime()
    return deps["load_json"](state["CFG"]["memory_file"], {})


# -- Episodic memory (delegated to episodic_store.py) -------------------------
from anora_core.memory.episodic_store import (  # noqa: E402, F401
    episodic_all,
    episodic_add,
    episodic_search,
    episodic_recent,
)

# -- Procedural memory (delegated to procedural_store.py) ---------------------
from anora_core.memory.procedural_store import (  # noqa: E402, F401
    procedural_all,
    procedural_get,
    procedural_set,
    procedural_delete,
    procedural_search,
)

# â”€â”€ Unified memory query â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€

def memory_query_all_stores(query: str, top_k: int = 5) -> Dict[str, list]:
    """Search across all three memory stores. Returns dict with keys
    'semantic', 'episodic', 'procedural' each containing matching results."""
    return {
        "semantic": memory_semantic_search(query, top_k=top_k),
        "episodic": episodic_search(query, limit=top_k),
        "procedural": procedural_search(query, limit=top_k),
    }


def ensure_default_memory_facts() -> None:
    state, deps = _runtime()
    memory = memory_all()
    changed = False
    for key, value in state["DEFAULT_MEMORY_FACTS"].items():
        if key not in memory:
            memory[key] = value
            changed = True
    if changed:
        deps["save_json"](state["CFG"]["memory_file"], memory)
        refresh_semantic_memory_index(triggered_by="memory_seeded")
        deps["audit"]({"type": "memory_seeded", "count": len(state["DEFAULT_MEMORY_FACTS"])})


def load_language_preference() -> None:
    """Restore speech and typed language preferences from memory on startup."""
    state, _ = _runtime()
    memory = memory_all()
    speech_lang = memory.get("preferred_speech_language")
    typed_lang = memory.get("preferred_typed_language")
    if speech_lang and speech_lang in SUPPORTED_SPEECH_LANGUAGES:
        state["CFG"]["speech_language"] = speech_lang
    if typed_lang and typed_lang in SUPPORTED_SPEECH_LANGUAGES:
        state["CFG"]["typed_language"] = typed_lang


def memory_get(key: str):
    return memory_all().get(key)


def memory_set(
    key: str,
    value: Any,
    triggered_by: str = "manual",
    refresh_semantic_index: bool = True,
    user_confirmed: bool = False,
) -> Tuple[Any, Any]:
    state, deps = _runtime()
    cfg = state["CFG"]
    memory = memory_all()
    previous = memory.get(key)
    memory[key] = value
    deps["save_json"](cfg["memory_file"], memory)
    # Log the diff for memory write protection (Step 3.3).
    try:
        from anora_core.memory.write_protection import log_memory_diff
        log_memory_diff(key, previous, value, user_confirmed=user_confirmed, cfg=cfg)
    except Exception:
        pass  # diff logging must never block memory writes
    # Auto-tag the fact with entity tags.
    try:
        from anora_core.memory.entity_tags import tag_memory_fact
        tag_memory_fact(key, value)
    except Exception:
        pass  # tagging must never block memory writes
    if refresh_semantic_index:
        refresh_semantic_memory_index(triggered_by=triggered_by)
    return previous, value


def memory_set_many(
    updates: Dict[str, Any],
    triggered_by: str = "manual",
    refresh_semantic_index: bool = True,
    user_confirmed: bool = False,
) -> Dict[str, Any]:
    state, deps = _runtime()
    cfg = state["CFG"]
    memory = memory_all()
    previous = {key: memory.get(key) for key in updates}
    memory.update(updates)
    deps["save_json"](cfg["memory_file"], memory)
    # Log diffs for memory write protection (Step 3.3).
    try:
        from anora_core.memory.write_protection import log_memory_diff
        for k, v in updates.items():
            log_memory_diff(k, previous.get(k), v, user_confirmed=user_confirmed, cfg=cfg)
    except Exception:
        pass  # diff logging must never block memory writes
    # Auto-tag all updated facts.
    try:
        from anora_core.memory.entity_tags import tag_memory_fact
        for k, v in updates.items():
            tag_memory_fact(k, v)
    except Exception:
        pass  # tagging must never block memory writes
    if refresh_semantic_index:
        refresh_semantic_memory_index(triggered_by=triggered_by)
    return previous


def clear_memory_store(triggered_by: str = "manual") -> None:
    state, deps = _runtime()
    deps["save_json"](state["CFG"]["memory_file"], {})
    refresh_semantic_memory_index(triggered_by=triggered_by)


# -- Validation (delegated to validation.py) -----------------------------------
from anora_core.memory.validation import (  # noqa: E402, F401
    _validate_memory_json_file,
    validate_critical_memory_files,
)


def refresh_semantic_memory_index(triggered_by: str = "manual") -> bool:
    state, deps = _runtime()
    cfg = state["CFG"]
    if not cfg.get("semantic_memory_enabled", True):
        return False
    if not _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE or _svc_batch_embed_and_save_memory is None:
        return False

    index_path = str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss"))
    model_name = str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2"))

    try:
        success = bool(
            _svc_batch_embed_and_save_memory(
                memory_all(),
                model_name=model_name,
                index_path=index_path,
            )
        )
        deps["audit"](
            {
                "type": "semantic_memory_index_refresh",
                "triggered_by": triggered_by,
                "index_path": index_path,
                "success": success,
            }
        )
        return success
    except Exception as exc:
        deps["audit"](
            {
                "type": "semantic_memory_index_refresh_error",
                "triggered_by": triggered_by,
                "index_path": index_path,
                "error": str(exc),
            }
        )
        return False


def initialize_semantic_memory_index() -> None:
    state, _ = _runtime()
    cfg = state["CFG"]
    if not cfg.get("semantic_memory_enabled", True):
        return
    if not _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE:
        return

    # Eagerly warm up the embedding model in a background thread so the
    # first user query doesn't pay the full model-load penalty (~5-15 s).
    model_name = str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2"))
    if _svc_warmup_embedding_model is not None:
        threading.Thread(
            target=_svc_warmup_embedding_model,
            args=(model_name,),
            daemon=True,
        ).start()

    index_path = str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss"))
    if os.path.exists(index_path):
        return

    # Build in background so startup is not blocked.
    threading.Thread(
        target=refresh_semantic_memory_index,
        kwargs={"triggered_by": "startup"},
        daemon=True,
    ).start()


def memory_semantic_search(query: str, top_k: Optional[int] = None) -> List[Dict[str, Any]]:
    state, _ = _runtime()
    cfg = state["CFG"]
    if not cfg.get("semantic_memory_enabled", True):
        return []
    if not _SEMANTIC_MEMORY_AVAILABLE and not _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE:
        return []

    try:
        limit = int(top_k or cfg.get("semantic_memory_top_k", 3))
    except Exception:
        limit = 3
    limit = max(1, limit)

    if _PERSISTENT_SEMANTIC_MEMORY_AVAILABLE and _svc_semantic_search_memory_with_persistence is not None:
        return _svc_semantic_search_memory_with_persistence(
            memory_all(),
            query,
            top_k=limit,
            model_name=str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2")),
            index_path=str(cfg.get("semantic_memory_index_path", "data/memory/memory_index.faiss")),
            auto_save=bool(cfg.get("semantic_memory_auto_save", False)),
        )

    if _svc_semantic_search_memory is None:
        return []

    return _svc_semantic_search_memory(
        memory_all(),
        query,
        top_k=limit,
        model_name=str(cfg.get("embedding_model", "paraphrase-multilingual-MiniLM-L12-v2")),
    )


def is_location_access_enabled() -> bool:
    value = memory_get("location_access_approved")
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "enabled")
    return False


def set_location_access_enabled(enabled: bool) -> bool:
    previous, _ = memory_set(
        "location_access_approved",
        bool(enabled),
        triggered_by="location_access_updated",
    )
    state, deps = _runtime()
    deps["audit"](
        {
            "type": "location_access_updated",
            "approved": bool(enabled),
            "previous": previous,
        }
    )
    return bool(enabled)


def get_location_for_personalization() -> str:
    if not is_location_access_enabled():
        return ""
    memory = memory_all()
    location = memory.get("city") or memory.get("location") or ""
    return str(location).strip()


def memory_forget(key: str) -> Tuple[bool, str]:
    state, deps = _runtime()
    cfg = state["CFG"]
    memory = memory_all()
    if key not in memory:
        return False, "I don't have that in memory."

    old_value = memory[key]
    del memory[key]
    deps["save_json"](cfg["memory_file"], memory)
    # Remove entity tags for the forgotten key.
    try:
        from anora_core.memory.entity_tags import remove_tags
        remove_tags(key)
    except Exception:
        pass
    refresh_semantic_memory_index(triggered_by="memory_forget")
    deps["audit"]({"type": "memory_forget", "key": key, "old_value": old_value})
    return True, f"Forgot {key}."


def export_memory_text(path: str) -> Tuple[bool, str]:
    _, deps = _runtime()
    target = (path or "").strip() or "learned_memory.txt"
    if not target.lower().endswith(".txt"):
        target += ".txt"
    target = deps["data_path"](target)

    memory = memory_all()
    lines: List[str] = []
    lines.append("Anora Learned Memory")
    lines.append("=" * 24)
    lines.append(f"Exported: {deps['now_ts']()}")
    lines.append("")

    if not memory:
        lines.append("No approved memory entries yet.")
    else:
        for key, value in sorted(memory.items()):
            lines.append(f"- {key}: {value}")

    pending = list_pending()
    lines.append("")
    lines.append("Pending Facts")
    lines.append("=" * 13)
    if not pending:
        lines.append("No pending facts.")
    else:
        for item in pending:
            lines.append(f"- id {item.get('id')}: {item.get('key')} = {item.get('value')} ({item.get('source')})")

    try:
        with open(target, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        deps["audit"]({"type": "memory_export", "path": os.path.abspath(target), "items": len(memory)})
        return True, f"Exported memory to {os.path.abspath(target)}"
    except Exception as exc:
        return False, f"Export failed: {exc}"


__all__ = [
    "clear_memory_store",
    "ensure_default_memory_facts",
    "export_memory_text",
    "get_location_for_personalization",
    "initialize_semantic_memory_index",
    "is_location_access_enabled",
    "load_language_preference",
    "memory_all",
    "memory_forget",
    "memory_get",
    "memory_set",
    "memory_set_many",
    "memory_semantic_search",
    "refresh_semantic_memory_index",
    "set_location_access_enabled",
    "validate_critical_memory_files",
]