"""
Episodic Memory Store
=====================

Timestamped events: conversations, significant interactions, observations.
Extracted from ``store.py`` during Phase 2H-B1.
"""

import re
import time
from typing import Any, Dict, List, Optional


# Control characters (except \t \n \r) break JSON serialisation.
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _runtime():
    """Import runtime dependencies lazily (same as store._runtime)."""
    from anora_core.memory.store import _runtime
    return _runtime()


def episodic_all() -> List[Dict[str, Any]]:
    """Return all episodic memory entries (newest first)."""
    state, deps = _runtime()
    path = state["CFG"].get("memory_episodic_file", "data/memory/memory_episodic.json")
    data = deps["load_json"](path, [])
    if not isinstance(data, list):
        return []
    return data


def episodic_add(
    event_type: str,
    summary: str,
    *,
    details: Optional[Dict[str, Any]] = None,
    tags: Optional[List[str]] = None,
    triggered_by: str = "system",
) -> Dict[str, Any]:
    """Append a new episode to episodic memory."""
    state, deps = _runtime()
    path = state["CFG"].get("memory_episodic_file", "data/memory/memory_episodic.json")
    episodes = episodic_all()

    episode = {
        "id": f"ep_{int(time.time() * 1000)}",
        "timestamp": deps["now_ts"](),
        "type": event_type,
        "summary": summary,
        "details": details or {},
        "tags": tags or [],
    }

    # E4: cross-reference episodic entry with semantic memory entities.
    try:
        from anora_core.memory.entity_tags import link_episode_to_semantic, save_episodic_links
        linked = link_episode_to_semantic(summary, tags)
        if linked:
            episode["details"]["linked_entities"] = [
                {
                    "key": lnk["key"],
                    "value": _CONTROL_CHAR_RE.sub("", str(lnk["value"]))[:500],
                    "tags": lnk["tags"],
                }
                for lnk in linked
            ]
            save_episodic_links(episode["id"], [lnk["key"] for lnk in linked])
    except Exception:
        pass  # fire-and-forget: linking must not block episode storage

    episodes.insert(0, episode)
    try:
        deps["save_json"](path, episodes)
    except Exception:
        pass  # fire-and-forget: don't crash background threads on I/O errors
    try:
        deps["audit"]({"type": "episodic_add", "event_type": event_type, "triggered_by": triggered_by})
    except Exception:
        pass  # fire-and-forget: audit failures must not propagate
    return episode


def episodic_search(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    """Simple keyword search over episodic summaries."""
    episodes = episodic_all()
    query_lower = query.lower()
    tokens = query_lower.split()
    results = []
    for ep in episodes:
        text = f"{ep.get('summary', '')} {' '.join(ep.get('tags', []))}".lower()
        if any(tok in text for tok in tokens):
            results.append(ep)
        if len(results) >= limit:
            break
    return results


def episodic_recent(limit: int = 20) -> List[Dict[str, Any]]:
    """Return the most recent N episodes."""
    return episodic_all()[:limit]
