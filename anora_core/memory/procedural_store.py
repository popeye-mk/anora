"""
Procedural Memory Store
=======================

Named workflows, recipes, and learned how-to sequences.
"""

from typing import Any, Dict, List, Optional


def _runtime():
    from anora_core.memory.store import _runtime as _store_runtime
    return _store_runtime()


def procedural_all() -> Dict[str, Dict[str, Any]]:
    """Return all procedural memory entries."""
    state, deps = _runtime()
    path = state["CFG"].get("memory_procedural_file", "data/memory/memory_procedural.json")
    data = deps["load_json"](path, {})
    if not isinstance(data, dict):
        return {}
    return data


def procedural_get(name: str) -> Optional[Dict[str, Any]]:
    """Retrieve a specific procedure by name."""
    return procedural_all().get(name)


def procedural_set(
    name: str,
    description: str,
    steps: List[str],
    *,
    source: str = "learned",
    triggered_by: str = "manual",
) -> Dict[str, Any]:
    """Create or update a named procedure."""
    state, deps = _runtime()
    path = state["CFG"].get("memory_procedural_file", "data/memory/memory_procedural.json")
    procs = procedural_all()

    ts = deps["now_ts"]()
    existing = procs.get(name)
    proc = {
        "name": name,
        "description": description,
        "steps": steps,
        "source": source,
        "created": existing["created"] if existing else ts,
        "updated": ts,
    }
    procs[name] = proc
    deps["save_json"](path, procs)
    deps["audit"]({"type": "procedural_set", "name": name, "triggered_by": triggered_by})
    return proc


def procedural_delete(name: str) -> bool:
    """Remove a procedure by name."""
    state, deps = _runtime()
    path = state["CFG"].get("memory_procedural_file", "data/memory/memory_procedural.json")
    procs = procedural_all()
    if name not in procs:
        return False
    del procs[name]
    deps["save_json"](path, procs)
    deps["audit"]({"type": "procedural_delete", "name": name})
    return True


def procedural_search(query: str, limit: int = 5) -> List[Dict[str, Any]]:
    """Simple keyword search over procedure names and descriptions."""
    procs = procedural_all()
    query_lower = query.lower()
    tokens = query_lower.split()
    results = []
    for proc in procs.values():
        text = f"{proc.get('name', '')} {proc.get('description', '')}".lower()
        if any(tok in text for tok in tokens):
            results.append(proc)
        if len(results) >= limit:
            break
    return results
