"""
Anora Learning & Pending Facts Module
=======================================

Pending fact management and approval workflows for learning.

This module handles:
- Pending fact management and validation
- User approval/rejection workflows for learning
- Duplicate detection and cleanup

Fact extraction patterns and noise filtering live in
``anora_core.memory.fact_extraction``.

Key Functions:
- add_pending_fact(): Add a fact to pending review queue
- list_pending(): Get current pending facts after cleanup
- approve_pending(): Learn an approved fact into memory
- reject_pending(): Discard a pending fact
- clean_pending_facts(): Remove invalid or duplicate pending items

Dependencies:
- MUST import: CFG, refresh_semantic_memory_index, audit from anora
- OPTIONAL: load_json/save_json can come from anora_core.utils or anora
"""

import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Any

# Circular import avoidance: these get injected by anora.py at module load
# or we import them directly if available
try:
    from anora_core.utils import load_json, save_json, now_ts
except ImportError:
    # Fallback: will be provided by anora module
    load_json = None
    save_json = None
    now_ts = None

# Re-export constants and helpers from the new fact_extraction module so
# existing ``from anora_core.memory.learning import FACT_PATTERNS`` etc.
# keeps working.
from anora_core.memory.fact_extraction import (  # noqa: F401
    FACT_PATTERNS,
    SENSITIVE_HINTS,
    _LEARN_NOISE_PHRASES,
    normalize_learning_value as _normalize_learning_value,
    is_learning_value_noisy as _is_learning_value_noisy,
    propose_facts_from_text,
)

# Placeholder for global config - will be set by anora module
CFG: Dict[str, Any] = {}


# ============================================================================
# CORE LEARNING FUNCTIONS
# ============================================================================

def _setup_utils():
    """Inject utilities from anora module if not yet loaded."""
    global load_json, save_json, now_ts
    if load_json is None:
        from anora import load_json as _load_json, save_json as _save_json, now_ts as _now_ts
        load_json = _load_json
        save_json = _save_json
        now_ts = _now_ts


def _store_learned_fact(
    key: str,
    value: str,
    *,
    source: str,
    confidence: float,
    rule_id: str,
    evidence_text: str,
    triggered_by: str,
    audit_type: str,
    item_id: Optional[int] = None,
) -> str:
    """Persist a learnable fact directly to memory without using the pending queue."""
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG
    from anora_core.memory.store import memory_set

    memory = load_json(GLOBAL_CFG["memory_file"], {})
    existing_value = _normalize_learning_value(str(memory.get(key, ""))) if key in memory else ""

    if existing_value and existing_value.lower() != value.lower():
        audit(
            {
                "type": f"{audit_type}_conflict",
                "id": item_id,
                "key": key,
                "current": existing_value,
                "proposed": value,
                "source": source,
                "confidence": round(confidence, 3),
                "rule_id": rule_id,
            }
        )
        return "conflict_with_memory"

    if existing_value and existing_value.lower() == value.lower():
        audit(
            {
                "type": f"{audit_type}_duplicate",
                "id": item_id,
                "key": key,
                "value": value,
                "source": source,
                "confidence": round(confidence, 3),
                "rule_id": rule_id,
            }
        )
        return "already_saved"

    memory_set(key, value, triggered_by=triggered_by)
    audit(
        {
            "type": audit_type,
            "id": item_id,
            "key": key,
            "value": value,
            "source": source,
            "confidence": round(confidence, 3),
            "rule_id": rule_id,
            "evidence_text": (evidence_text or "")[:200],
        }
    )
    return "approved"


def add_pending_fact(
    key: str,
    value: str,
    source: str = "auto",
    confidence: float = 0.5,
    evidence_text: str = "",
    rule_id: str = "",
) -> str:
    """
    Add a fact to the pending review queue.
    
    Args:
        key: Fact key (e.g., "name", "age")
        value: Fact value
        source: Source of fact ("auto", "user", "correction", etc.)
        confidence: Confidence score 0.0-1.0
        evidence_text: Text that triggered this fact
        rule_id: Regex pattern that matched this fact
    """
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG
    
    key = key.strip().lower().replace(" ", "_")
    value = _normalize_learning_value(value)
    if not key or not value:
        return "ignored_invalid"

    if _is_learning_value_noisy(key, value):
        audit({"type": "learn_filtered_noise", "key": key, "value": value, "source": source})
        return "ignored_noise"

    max_len = int(GLOBAL_CFG.get("learn_max_value_length", 200))
    if len(value) > max_len:
        value = value[:max_len] + "..."

    confidence = max(0.0, min(1.0, float(confidence)))
    min_auto_conf = float(GLOBAL_CFG.get("learn_auto_min_confidence", 0.55))
    if source == "auto" and confidence < min_auto_conf:
        audit(
            {
                "type": "learn_filtered_confidence",
                "key": key,
                "value": value,
                "source": source,
                "confidence": confidence,
                "min_required": min_auto_conf,
            }
        )
        return "ignored_low_confidence"

    pending = load_json(GLOBAL_CFG["pending_file"], {"items": []})
    memory = load_json(GLOBAL_CFG["memory_file"], {})
    existing_value = _normalize_learning_value(str(memory.get(key, ""))) if key in memory else ""
    conflict_with_current = bool(existing_value and existing_value.lower() != value.lower())

    # De-duplicate: skip if same key+value already pending
    if GLOBAL_CFG.get("learn_deduplicate"):
        for item in pending["items"]:
            if item["key"].lower() == key.lower() and str(item["value"]).lower() == value.lower():
                return "duplicate_pending"

    # High-confidence identity facts should persist immediately for natural UX.
    if source == "auto" and key in ("name", "firstname", "lastname") and confidence >= 0.85:
        return _store_learned_fact(
            key,
            value,
            source=source,
            confidence=confidence,
            rule_id=rule_id,
            evidence_text=evidence_text,
            triggered_by="learn_identity_auto_approved",
            audit_type="learn_identity_auto_approved",
        )

    if GLOBAL_CFG.get("learn_auto_approve_enabled", False):
        return _store_learned_fact(
            key,
            value,
            source=source,
            confidence=confidence,
            rule_id=rule_id,
            evidence_text=evidence_text,
            triggered_by="learn_auto_approved",
            audit_type="learn_auto_approved",
        )

    pending["items"].append(
        {
            "id": int(time.time() * 1000),
            "key": key,
            "value": value,
            "source": source,
            "confidence": round(confidence, 3),
            "rule_id": rule_id,
            "evidence_text": (evidence_text or "")[:200],
            "conflict_with_current": conflict_with_current,
            "ts": now_ts(),
        }
    )
    save_json(GLOBAL_CFG["pending_file"], pending)
    audit(
        {
            "type": "learn_pending",
            "key": key,
            "value": value,
            "source": source,
            "confidence": round(confidence, 3),
            "rule_id": rule_id,
            "conflict_with_current": conflict_with_current,
        }
    )
    return "pending"


def list_pending() -> List[dict]:
    """Return current list of pending facts after cleanup."""
    _setup_utils()
    from anora import CFG as GLOBAL_CFG
    
    clean_pending_facts(triggered_by="list_pending")
    return load_json(GLOBAL_CFG["pending_file"], {"items": []}).get("items", [])


def _pending_cleanup_reason(
    item: dict,
    memory: dict,
    seen_pairs: set,
) -> Optional[str]:
    """
    Determine if a pending fact should be removed and return the reason.
    
    Returns:
        Reason string if item should be removed, None if valid
    """
    _setup_utils()
    from anora import CFG as GLOBAL_CFG
    
    key = str(item.get("key", "")).strip().lower()
    value = _normalize_learning_value(str(item.get("value", "")))
    source = str(item.get("source", "auto")).strip().lower()
    confidence = item.get("confidence")

    if not key or not value:
        return "invalid_entry"

    if not re.fullmatch(r"[a-z0-9_]{1,64}", key):
        return "invalid_key"

    if _is_learning_value_noisy(key, value):
        return "noisy_value"

    if len(value) > int(GLOBAL_CFG.get("learn_max_value_length", 200)):
        return "value_too_long"

    min_auto_conf = float(GLOBAL_CFG.get("learn_auto_min_confidence", 0.55))
    if source == "auto":
        try:
            conf = float(confidence)
        except Exception:
            conf = 0.0
        if conf < min_auto_conf:
            return "low_confidence"

    pair = (key, value.lower())
    if pair in seen_pairs:
        return "duplicate"
    seen_pairs.add(pair)

    sensitive_key_tokens = (
        "password",
        "passcode",
        "pin",
        "otp",
        "cvv",
        "token",
        "secret",
        "private_key",
        "api_key",
    )
    if any(token in key for token in sensitive_key_tokens):
        return "sensitive_key"

    sensitive_value_hints = tuple(sorted(set(SENSITIVE_HINTS)))
    value_lowered = value.lower()
    if any(hint in value_lowered for hint in sensitive_value_hints):
        return "sensitive_value"

    credential_like = [
        r"\bsk-[a-z0-9]{16,}\b",
        r"\bghp_[a-z0-9]{20,}\b",
        r"\b(?:\d[ -]?){13,19}\b",  # card-like number sequence
        r"\b\d{3,4}\b\s*(?:cvv|cvc)\b",
    ]
    if any(re.search(pattern, value, re.I) for pattern in credential_like):
        return "credential_like_value"

    existing_value = _normalize_learning_value(str(memory.get(key, ""))) if key in memory else ""
    if source == "auto" and existing_value and existing_value.lower() != value.lower():
        return "auto_conflict_with_memory"

    return None


def clean_pending_facts(
    dry_run: bool = False,
    triggered_by: str = "manual",
) -> Tuple[int, str]:
    """
    Remove invalid, duplicate, or conflicting pending facts.
    
    Args:
        dry_run: If True, don't actually remove items
        triggered_by: Source of cleanup request (for audit log)
        
    Returns:
        Tuple of (count_removed, message)
    """
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG
    
    pending = load_json(GLOBAL_CFG["pending_file"], {"items": []})
    memory = load_json(GLOBAL_CFG["memory_file"], {})
    items = list(pending.get("items", []))
    if not items:
        return 0, "No pending items to clean."

    seen_pairs: set = set()
    kept: List[dict] = []
    removed: List[dict] = []
    reason_counts: Dict[str, int] = {}

    for item in items:
        reason = _pending_cleanup_reason(item, memory, seen_pairs)
        if reason:
            removed_item = dict(item)
            removed_item["cleanup_reason"] = reason
            removed.append(removed_item)
            reason_counts[reason] = reason_counts.get(reason, 0) + 1
        else:
            kept.append(item)

    if not removed:
        return 0, "No pending items needed cleanup."

    if not dry_run:
        pending["items"] = kept
        save_json(GLOBAL_CFG["pending_file"], pending)

    for item in removed:
        audit(
            {
                "type": "learn_pending_removed",
                "triggered_by": triggered_by,
                "dry_run": dry_run,
                "id": item.get("id"),
                "key": item.get("key"),
                "source": item.get("source"),
                "reason": item.get("cleanup_reason"),
            }
        )

    audit(
        {
            "type": "learn_pending_cleanup_summary",
            "triggered_by": triggered_by,
            "dry_run": dry_run,
            "before": len(items),
            "after": len(kept),
            "removed": len(removed),
            "reasons": reason_counts,
        }
    )

    reason_text = ", ".join(f"{k}={v}" for k, v in sorted(reason_counts.items()))
    action = "Would remove" if dry_run else "Removed"
    return len(removed), f"{action} {len(removed)} pending item(s): {reason_text}."


def approve_pending(item_id: int) -> Tuple[bool, str]:
    """
    Accept a pending fact and merge it into main memory.
    
    Args:
        item_id: ID of pending fact to approve
        
    Returns:
        Tuple of (success, message)
    """
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG
    from anora_core.memory.store import memory_set
    
    pending = load_json(GLOBAL_CFG["pending_file"], {"items": []})
    memory = load_json(GLOBAL_CFG["memory_file"], {})

    kept = []
    chosen = None
    for item in pending["items"]:
        if int(item["id"]) == int(item_id):
            chosen = item
        else:
            kept.append(item)

    if not chosen:
        return False, "Not found."

    status = _store_learned_fact(
        chosen["key"],
        str(chosen["value"]),
        source=str(chosen.get("source", "manual")),
        confidence=float(chosen.get("confidence", 1.0) or 1.0),
        rule_id=str(chosen.get("rule_id", "")),
        evidence_text=str(chosen.get("evidence_text", "")),
        triggered_by="learn_approved",
        audit_type="learn_approved",
        item_id=int(item_id),
    )
    if status == "conflict_with_memory":
        current = memory.get(chosen["key"])
        return (
            False,
            f"Conflict for {chosen['key']}: current='{current}' proposed='{chosen['value']}'. Use 'correct {chosen['key']}={chosen['value']}' if this should replace current memory.",
        )

    pending["items"] = kept
    save_json(GLOBAL_CFG["pending_file"], pending)
    if status == "already_saved":
        return True, f"Already saved: {chosen['key']} = {chosen['value']}"
    return True, f"Saved: {chosen['key']} = {chosen['value']}"


def reject_pending(item_id: int) -> Tuple[bool, str]:
    """
    Discard a pending fact without learning it.
    
    Args:
        item_id: ID of pending fact to reject
        
    Returns:
        Tuple of (removed, message)
    """
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG
    
    pending = load_json(GLOBAL_CFG["pending_file"], {"items": []})
    before = len(pending["items"])
    pending["items"] = [item for item in pending["items"] if int(item["id"]) != int(item_id)]
    save_json(GLOBAL_CFG["pending_file"], pending)

    removed = before - len(pending["items"])
    audit({"type": "learn_rejected", "id": item_id, "removed": removed})
    return removed > 0, "Rejected." if removed > 0 else "Not found."


def clear_pending_facts(triggered_by: str = "manual") -> None:
    """Clear all pending items through the pending owner module."""
    _setup_utils()
    from anora import audit, CFG as GLOBAL_CFG

    save_json(GLOBAL_CFG["pending_file"], {"items": []})
    audit({"type": "pending_cleared", "triggered_by": triggered_by})


# ============================================================================
# CORRECTION LEARNING (3C.1)
# ============================================================================

@dataclass
class CorrectionResult:
    """Result of a user-initiated correction."""
    corrected_key: str
    old_value: Optional[str]
    new_value: str
    language: str          # "en", "nl", "fr"
    confidence: float
    stored: bool           # True if written to memory


# Patterns that detect a user correcting Anora's previous answer.
# Each tuple: (compiled_regex, language_code).  Group 1 captures the
# correction payload (the new value the user wants remembered).
_CORRECTION_PATTERNS = [
    # English
    (re.compile(r"^no[,.]?\s+(?:it(?:'|\u2019)?s|it is)\s+(.+)$", re.I), "en"),
    (re.compile(r"^that(?:'|\u2019)?s not right[,.]?\s*(?:it(?:'|\u2019)?s|it is)?\s*(.+)$", re.I), "en"),
    (re.compile(r"^actually[,.]?\s+(?:it(?:'|\u2019)?s|it is)\s+(.+)$", re.I), "en"),
    (re.compile(r"^actually[,.]?\s+(.+)$", re.I), "en"),
    (re.compile(r"^no[,.]?\s+that(?:'|\u2019)?s wrong[,.]?\s*(?:it(?:'|\u2019)?s|it is)?\s*(.+)$", re.I), "en"),
    (re.compile(r"^wrong[,.]?\s+(?:it(?:'|\u2019)?s|it is)\s+(.+)$", re.I), "en"),
    # Dutch
    (re.compile(r"^nee[,.]?\s+het is\s+(.+)$", re.I), "nl"),
    (re.compile(r"^dat klopt niet[,.]?\s*(?:het is)?\s*(.+)$", re.I), "nl"),
    (re.compile(r"^eigenlijk[,.]?\s+(?:het is\s+)?(.+)$", re.I), "nl"),
    (re.compile(r"^fout[,.]?\s+(?:het is\s+)?(.+)$", re.I), "nl"),
    # French
    (re.compile(r"^non[,.]?\s+c(?:'|\u2019)est\s+(.+)$", re.I), "fr"),
    (re.compile(r"^ce n(?:'|\u2019)est pas (?:correct|juste|vrai)[,.]?\s*(?:c(?:'|\u2019)est)?\s*(.+)$", re.I), "fr"),
    (re.compile(r"^en fait[,.]?\s+(?:c(?:'|\u2019)est\s+)?(.+)$", re.I), "fr"),
]


def _extract_correction_key(last_answer: str) -> str:
    """Best-effort extraction of a memory key from the last assistant answer.

    Heuristic: look for ``key = value`` or ``key is value`` patterns that
    Anora typically uses when recalling a fact.  Falls back to a generic
    ``"correction"`` key so the fact always gets stored.
    """
    if not last_answer:
        return "correction"

    # "Your name is Stefan" → "name"
    m = re.search(r"\byour\s+(\w[\w ]{0,30}?)\s+is\b", last_answer, re.I)
    if m:
        return m.group(1).strip().lower().replace(" ", "_")

    # "name = Stefan" or "name: Stefan"
    m = re.search(r"\b(\w[\w ]{0,30}?)\s*[=:]\s*", last_answer, re.I)
    if m:
        return m.group(1).strip().lower().replace(" ", "_")

    return "correction"


def detect_and_apply_correction(
    text: str,
    last_answer: str,
) -> Optional[CorrectionResult]:
    """Detect if the user is correcting a previous answer and store the fix.

    Args:
        text: Current user utterance.
        last_answer: The assistant reply the user is (possibly) correcting.

    Returns:
        ``CorrectionResult`` if a correction was detected and applied,
        ``None`` otherwise.
    """
    if not text or not text.strip():
        return None

    text_stripped = text.strip()

    for pattern, lang in _CORRECTION_PATTERNS:
        m = pattern.match(text_stripped)
        if not m:
            continue

        new_value = m.group(1).strip().rstrip(".!?")
        if not new_value:
            continue

        key = _extract_correction_key(last_answer or "")

        # Store via the standard learning pipeline with high trust weight.
        _setup_utils()
        from anora import audit

        from anora_core.memory.store import memory_get, memory_set

        old_value = memory_get(key)
        memory_set(key, new_value, triggered_by="correction_learning")

        audit(
            {
                "type": "correction_applied",
                "key": key,
                "old_value": old_value,
                "new_value": new_value,
                "language": lang,
                "evidence_text": text_stripped[:200],
            }
        )

        return CorrectionResult(
            corrected_key=key,
            old_value=str(old_value) if old_value is not None else None,
            new_value=new_value,
            language=lang,
            confidence=0.95,
            stored=True,
        )

    return None
