"""
Memory Write Protection (Step 3.3)
===================================

Prevents accidental memory overwrites by checking for similar existing facts
before writing.  When a similar fact is detected (cosine similarity > 0.85),
the caller is informed so it can request user confirmation before proceeding.

Also provides a **memory diff log** that records every fact update with
old/new values and a user-confirmation flag.

Public API
----------
- ``check_overwrite_conflict(key, new_value, memory, cfg)``
    Check whether writing *new_value* for *key* would overwrite a
    semantically similar existing fact.  Returns a ``WriteConflict``
    or ``None``.

- ``log_memory_diff(key, old_value, new_value, user_confirmed, cfg)``
    Append a diff entry to ``data/memory/memory_diff_log.jsonl``.

- ``get_confirmation_prompt(conflict, language)``
    Return a trilingual confirmation prompt for the user.

- ``is_user_confirmation(text)``
    Check whether user text is an affirmative confirmation (EN/NL/FR).

Configuration (anora_config.json)
---------------------------------
- ``memory_write_protection_enabled`` : bool (default True)
- ``memory_overwrite_similarity_threshold`` : float (default 0.85)
- ``memory_diff_log_path`` : str (default "data/memory/memory_diff_log.jsonl")
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------
_DEFAULT_SIMILARITY_THRESHOLD = 0.85
_DEFAULT_DIFF_LOG_PATH = "data/memory/memory_diff_log.jsonl"

# ---------------------------------------------------------------------------
# Confirmation keywords — trilingual (EN / NL / FR)
# ---------------------------------------------------------------------------
_CONFIRM_YES: set[str] = {
    # English
    "yes", "y", "correct it", "update it", "overwrite", "replace",
    "confirm", "go ahead", "do it", "sure", "ok", "okay",
    # Dutch
    "ja", "j", "corrigeer het", "werk het bij", "overschrijf",
    "vervang", "bevestig", "doe het", "oké",
    # French
    "oui", "o", "corrige-le", "mets-le à jour", "remplace",
    "confirme", "vas-y", "fais-le", "d'accord",
}

_CONFIRM_NO: set[str] = {
    # English
    "no", "n", "cancel", "keep", "don't", "do not", "never mind", "stop",
    # Dutch
    "nee", "annuleer", "houd", "niet doen", "laat maar", "stop",
    # French
    "non", "annule", "garde", "ne fais pas", "laisse", "arrête",
}


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass
class WriteConflict:
    """Describes a conflict between a proposed write and an existing fact."""
    key: str
    existing_value: Any
    new_value: Any
    similarity: float          # cosine similarity between existing and new
    exact_key_match: bool      # True if the key already exists in memory


@dataclass
class MemoryDiffEntry:
    """A single entry in the memory diff log."""
    timestamp: str
    key: str
    old_fact: Optional[str]
    new_fact: str
    user_confirmed: bool


# ---------------------------------------------------------------------------
# Core functions
# ---------------------------------------------------------------------------

def _compute_text_similarity(text_a: str, text_b: str) -> float:
    """Compute cosine similarity between two text strings.

    Uses sentence-transformers if available, otherwise falls back to a
    simple token-overlap Jaccard coefficient (adequate for short facts).
    """
    if not text_a or not text_b:
        return 0.0

    # Try sentence-transformers for real cosine similarity
    try:
        from sentence_transformers import SentenceTransformer
        import numpy as np

        model_name = "paraphrase-multilingual-MiniLM-L12-v2"
        # Use the module-level cache from memory_semantic if available
        try:
            from anora_services.memory_semantic import _get_model
            model = _get_model(model_name)
        except (ImportError, Exception):
            model = SentenceTransformer(model_name)

        embeddings = model.encode([text_a, text_b], normalize_embeddings=True)
        similarity = float(np.dot(embeddings[0], embeddings[1]))
        return max(0.0, min(1.0, similarity))
    except Exception:
        pass

    # Fallback: Jaccard similarity on lowercased tokens
    tokens_a = set(text_a.lower().split())
    tokens_b = set(text_b.lower().split())
    if not tokens_a or not tokens_b:
        return 0.0
    intersection = tokens_a & tokens_b
    union = tokens_a | tokens_b
    return len(intersection) / len(union) if union else 0.0


def get_overwrite_threshold(cfg: Dict[str, Any]) -> float:
    """Return the memory overwrite similarity threshold from config."""
    try:
        val = float(cfg.get("memory_overwrite_similarity_threshold", _DEFAULT_SIMILARITY_THRESHOLD))
        return max(0.0, min(1.0, val))
    except (TypeError, ValueError):
        return _DEFAULT_SIMILARITY_THRESHOLD


def check_overwrite_conflict(
    key: str,
    new_value: Any,
    memory: Dict[str, Any],
    cfg: Dict[str, Any],
) -> Optional[WriteConflict]:
    """Check whether writing *new_value* for *key* conflicts with existing memory.

    Returns a ``WriteConflict`` if:
    1. The exact key already exists with a different value, OR
    2. A semantically similar fact exists (cosine similarity >= threshold).

    Returns ``None`` if no conflict is detected (safe to write).
    """
    if not cfg.get("memory_write_protection_enabled", True):
        return None

    threshold = get_overwrite_threshold(cfg)
    new_str = str(new_value).strip().lower()

    # --- 1. Exact key match with different value ---
    if key in memory:
        existing = memory[key]
        existing_str = str(existing).strip().lower()
        if existing_str == new_str:
            return None  # Same value — no conflict
        # Compute similarity for the conflict report
        similarity = _compute_text_similarity(existing_str, new_str)
        return WriteConflict(
            key=key,
            existing_value=existing,
            new_value=new_value,
            similarity=max(similarity, threshold),  # at least threshold since key matches
            exact_key_match=True,
        )

    # --- 2. Semantic similarity scan across all memory values ---
    # Build a combined text for the new fact
    new_fact_text = f"{key} {new_str}"

    for mem_key, mem_value in memory.items():
        mem_fact_text = f"{mem_key} {str(mem_value).strip().lower()}"
        similarity = _compute_text_similarity(new_fact_text, mem_fact_text)
        if similarity >= threshold:
            return WriteConflict(
                key=mem_key,
                existing_value=mem_value,
                new_value=new_value,
                similarity=similarity,
                exact_key_match=False,
            )

    return None


def get_confirmation_prompt(conflict: WriteConflict, language: str = "en") -> str:
    """Return a trilingual confirmation prompt for the user.

    Parameters
    ----------
    conflict : WriteConflict
        The detected conflict.
    language : str
        Language code: ``"en"``, ``"nl"``, or ``"fr"``.
    """
    existing = conflict.existing_value
    key_display = conflict.key.replace("_", " ")

    if language.startswith("nl"):
        return (
            f"Ik weet al dat {key_display} '{existing}' is. "
            f"Wil je dit bijwerken?"
        )
    elif language.startswith("fr"):
        return (
            f"Je sais déjà que {key_display} est '{existing}'. "
            f"Voulez-vous le mettre à jour ?"
        )
    else:
        return (
            f"I already know that {key_display} is '{existing}'. "
            f"Do you want to update it?"
        )


def is_user_confirmation(text: str) -> Optional[bool]:
    """Check whether user text is an affirmative or negative confirmation.

    Returns:
    - ``True`` if the user confirmed (yes/ja/oui/etc.)
    - ``False`` if the user declined (no/nee/non/etc.)
    - ``None`` if the text is ambiguous
    """
    if not text:
        return None
    normalized = text.strip().lower().rstrip(".!?")
    if normalized in _CONFIRM_YES:
        return True
    if normalized in _CONFIRM_NO:
        return False
    # Partial match for longer phrases
    for phrase in _CONFIRM_YES:
        if phrase in normalized:
            return True
    for phrase in _CONFIRM_NO:
        if phrase in normalized:
            return False
    return None


# ---------------------------------------------------------------------------
# Memory diff log
# ---------------------------------------------------------------------------

def _get_diff_log_path(cfg: Dict[str, Any]) -> str:
    """Return the absolute path for the memory diff log."""
    rel_path = str(cfg.get("memory_diff_log_path", _DEFAULT_DIFF_LOG_PATH))
    # If it's already absolute, use as-is
    if os.path.isabs(rel_path):
        return rel_path
    # Try to resolve via data_path helper
    try:
        from anora_core.utils import data_path
        return data_path(rel_path)
    except (ImportError, Exception):
        return rel_path


def log_memory_diff(
    key: str,
    old_value: Any,
    new_value: Any,
    user_confirmed: bool,
    cfg: Dict[str, Any],
) -> bool:
    """Append a diff entry to the memory diff log (JSONL format).

    Parameters
    ----------
    key : str
        The memory key being updated.
    old_value : Any
        Previous value (``None`` if new fact).
    new_value : Any
        New value being written.
    user_confirmed : bool
        Whether the user explicitly confirmed the overwrite.
    cfg : dict
        Anora configuration dict.

    Returns
    -------
    bool
        ``True`` if the entry was written successfully.
    """
    log_path = _get_diff_log_path(cfg)

    entry = MemoryDiffEntry(
        timestamp=datetime.now(timezone.utc).isoformat(),
        key=key,
        old_fact=str(old_value) if old_value is not None else None,
        new_fact=str(new_value),
        user_confirmed=user_confirmed,
    )

    try:
        os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry), ensure_ascii=False) + "\n")
        _log.debug("Memory diff logged: %s", key)
        return True
    except Exception as exc:
        _log.warning("Failed to write memory diff log: %s", exc)
        return False


def read_diff_log(cfg: Dict[str, Any], limit: int = 50) -> List[Dict[str, Any]]:
    """Read the last *limit* entries from the memory diff log.

    Returns a list of dicts, most recent last.
    """
    log_path = _get_diff_log_path(cfg)
    if not os.path.exists(log_path):
        return []

    entries: List[Dict[str, Any]] = []
    try:
        with open(log_path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except Exception as exc:
        _log.warning("Failed to read memory diff log: %s", exc)
        return []

    return entries[-limit:]
