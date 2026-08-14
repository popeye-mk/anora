from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import logging
import math
import os
import re
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

_logger = logging.getLogger(__name__)

try:
    import numpy as np
except Exception:  # pragma: no cover
    np = None

try:
    import faiss
    try:
        # Memory datasets are small (rarely > 200 entries); single-threaded FAISS avoids
        # OpenMP thread-spin overhead that makes tiny searches slower on multi-core machines.
        faiss.omp_set_num_threads(1)
    except AttributeError:
        pass
except Exception:  # pragma: no cover
    faiss = None

try:
    from sentence_transformers import SentenceTransformer as _SentenceTransformer
    _ST_AVAILABLE = True
except Exception:  # pragma: no cover
    _SentenceTransformer = None
    _ST_AVAILABLE = False

# Default offline-friendly multilingual model (~120 MB, no internet needed after first download).
DEFAULT_EMBEDDING_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

# Dimension for the hash-based fallback vectors (used when sentence-transformers unavailable).
_FALLBACK_DIM = 256

_TOKEN_RE = re.compile(r"[a-z0-9]+")

# Module-level cache so the model is loaded at most once per process.
_model_cache: Dict[str, Any] = {}

# Cache for in-memory embedding matrix, keyed by "model_name|fingerprint".
# Avoids re-encoding all memory entries on every semantic_search_memory call when memory
# content hasn't changed (which is the common case between saves).
_EMBED_MATRIX_CACHE: "OrderedDict[str, Any]" = OrderedDict()
_EMBED_MATRIX_CACHE_MAX = 4  # keep last 4 unique memory states

# Cache for the loaded persistent FAISS index object, keyed by "index_path|model_name".
# Avoids repeated read_index() disk I/O across consecutive unique queries.
# Stores (fingerprint, index_obj, metadata_list).
_PERSISTENT_INDEX_CACHE: Dict[str, Tuple[str, Any, List[Dict[str, str]]]] = {}

# Cache for index state file reads, keyed by state-file path -> (mtime, state_dict).
# Avoids re-reading the tiny JSON state file on every search call (single-user process).
_INDEX_STATE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

# --- FAISS index type auto-selection thresholds ---
# IndexFlatIP  : exact brute-force, O(N) scan â€” ideal for N < 5 000 (Anora's normal range)
# IndexHNSWFlat: graph-based ANN, ~99% recall, no training step, fast at N >= 5 000
#   â€¢ HNSW uses L2 distance internally; since vectors are L2-normalised (unit vectors),
#     L2 rankings are identical to inner-product rankings â€” no accuracy loss.
#   â€¢ M=32 (graph degree): good recall vs. RAM tradeoff
#   â€¢ efSearch=64: search beam width; higher = better recall, slightly slower
_FAISS_HNSW_THRESHOLD = 5_000
_FAISS_HNSW_M = 32
_FAISS_HNSW_EF_SEARCH = 64

# Lightweight FAISS search latency tracking for rollout Step 1.
_FAISS_SEARCH_COUNT = 0
_FAISS_SEARCH_TOTAL_MS = 0.0
_FAISS_LATENCY_LOG_EVERY = 20
_SEARCH_CACHE_MAX = 256
_SEARCH_CACHE: "OrderedDict[str, List[Dict[str, Any]]]" = OrderedDict()
_FOLLOWUP_CONTEXT = ""
_FOLLOWUP_MAX_WORDS = 12
_FOLLOWUP_SHORT_QUERY_WORDS = 3

# Guard: only one background rebuild at a time.
_REBUILD_LOCK = threading.Lock()
_REBUILD_IN_PROGRESS = False


def _console_safe_text(message: Any) -> str:
    """Return text that can be printed safely on Windows consoles."""
    text = str(message)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return text
    except Exception:
        return text.encode("ascii", "replace").decode("ascii")


def _log(message: Any) -> None:
    """Print status messages without crashing on limited console encodings."""
    print(_console_safe_text(message))


def _record_faiss_latency(elapsed_ms: float, source: str) -> None:
    """Record FAISS search latency and log rolling averages every N searches."""
    global _FAISS_SEARCH_COUNT, _FAISS_SEARCH_TOTAL_MS
    _FAISS_SEARCH_COUNT += 1
    _FAISS_SEARCH_TOTAL_MS += float(elapsed_ms)

    if _FAISS_SEARCH_COUNT % _FAISS_LATENCY_LOG_EVERY == 0:
        avg_ms = _FAISS_SEARCH_TOTAL_MS / max(1, _FAISS_SEARCH_COUNT)
        _log(
            f"ðŸ“ˆ FAISS latency ({source}): "
            f"avg={avg_ms:.2f}ms over {_FAISS_SEARCH_COUNT} searches "
            f"(latest={elapsed_ms:.2f}ms)"
        )


def _normalize_query(query: str) -> str:
    """Normalize user queries for consistent semantic matching."""
    return " ".join(str(query or "").strip().lower().split())


def _cache_get(cache_key: str) -> Optional[List[Dict[str, Any]]]:
    """Get cached semantic search results and refresh recency order."""
    cached = _SEARCH_CACHE.get(cache_key)
    if cached is None:
        return None
    _SEARCH_CACHE.move_to_end(cache_key)
    return [dict(item) for item in cached]


def _cache_set(cache_key: str, results: List[Dict[str, Any]]) -> None:
    """Store semantic search results in bounded LRU cache."""
    _SEARCH_CACHE[cache_key] = [dict(item) for item in results]
    _SEARCH_CACHE.move_to_end(cache_key)
    while len(_SEARCH_CACHE) > _SEARCH_CACHE_MAX:
        _SEARCH_CACHE.popitem(last=False)


def _apply_adaptive_threshold(results: List[Dict[str, Any]], top_k: int) -> List[Dict[str, Any]]:
    """Filter low-confidence matches using a dynamic threshold from top score."""
    if not results:
        return []

    ordered = sorted(results, key=lambda item: float(item.get("score", 0.0)), reverse=True)
    top_score = float(ordered[0].get("score", 0.0))

    if top_score >= 0.95:
        threshold = 0.80
    elif top_score >= 0.85:
        threshold = 0.70
    else:
        threshold = 0.60

    filtered = [item for item in ordered if float(item.get("score", 0.0)) >= threshold]
    if not filtered:
        return ordered[:1]
    return filtered[:max(1, int(top_k or 1))]


def _expand_query_with_context(query: str) -> str:
    """Expand short follow-up queries with recent topic context."""
    global _FOLLOWUP_CONTEXT
    query_text = _normalize_query(query)
    if not query_text:
        return query_text

    word_count = len(query_text.split())
    if word_count <= _FOLLOWUP_SHORT_QUERY_WORDS and _FOLLOWUP_CONTEXT:
        return f"{query_text} about {_FOLLOWUP_CONTEXT}"
    return query_text


def _update_followup_context(query_text: str, results: Optional[List[Dict[str, Any]]] = None) -> None:
    """Store recent topic context from latest query or top result for follow-ups."""
    global _FOLLOWUP_CONTEXT

    base = query_text
    if results:
        top = results[0] if results else {}
        key_part = _normalize_query(str(top.get("key", "")))
        value_part = _normalize_query(str(top.get("value", "")))
        merged = " ".join([p for p in [key_part, value_part] if p]).strip()
        if merged:
            base = merged

    words = base.split()
    if not words:
        return
    _FOLLOWUP_CONTEXT = " ".join(words[:_FOLLOWUP_MAX_WORDS])


def _index_state_path(index_path: str) -> str:
    return index_path.replace(".faiss", "_state.json")


def _memory_fingerprint(memory: Dict[str, Any]) -> str:
    """Stable fingerprint for detecting stale persisted indexes."""
    try:
        payload = json.dumps(memory, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    except Exception:
        # Last-resort stable-ish fallback for unexpected non-JSON-serializable values.
        payload = json.dumps({str(k): str(v) for k, v in memory.items()}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_index_state(index_path: str) -> Dict[str, Any]:
    path = _index_state_path(index_path)
    if not os.path.exists(path):
        return {}
    try:
        mtime = os.path.getmtime(path)
        hit = _INDEX_STATE_CACHE.get(path)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        state = data if isinstance(data, dict) else {}
        _INDEX_STATE_CACHE[path] = (mtime, state)
        return state
    except Exception:
        return {}


def _save_index_state(index_path: str, state: Dict[str, Any]) -> bool:
    path = _index_state_path(index_path)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        # Bust mtime cache so the next _load_index_state picks up the new file.
        _INDEX_STATE_CACHE.pop(path, None)
        return True
    except Exception:
        _logger.warning("Failed to save FAISS index state to %s", path, exc_info=True)
        return False


def validate_persisted_memory_index(
    memory: Dict[str, Any],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory/memory_index.faiss",
) -> Tuple[bool, str]:
    """Validate the persisted FAISS index, metadata, and state against current memory."""
    if not os.path.exists(index_path):
        return False, "missing_index"

    meta_path = index_path.replace(".faiss", "_metadata.json")
    if not os.path.exists(meta_path):
        return False, "missing_metadata"

    state = _load_index_state(index_path)
    if not state:
        return False, "missing_state"

    # --- Cheap state-file checks first (avoid loading the heavy FAISS binary) ---
    expected_count = len(memory)
    if str(state.get("embedding_model", "")) != str(model_name):
        return False, "model_mismatch"
    if str(state.get("memory_fingerprint", "")) != _memory_fingerprint(memory):
        return False, "fingerprint_mismatch"
    if int(state.get("entry_count", -1)) != expected_count:
        return False, "state_count_mismatch"

    # --- State looks good; verify the actual index file is loadable ---
    index, metadata = load_faiss_index(index_path)
    if index is None:
        return False, "index_load_failed"
    if not isinstance(metadata, list):
        return False, "invalid_metadata"
    if len(metadata) != expected_count:
        return False, "metadata_count_mismatch"

    return True, "ok"


_model_load_lock = threading.Lock()


def _get_model(model_name: str) -> Optional[Any]:
    """Return a cached SentenceTransformer instance, or None on failure.

    Thread-safe: the startup warmup thread and request threads used to
    race into SentenceTransformer() simultaneously — concurrent loads
    can collide on the HuggingFace file cache and raise transiently.

    Failures are retried on the next call rather than cached forever:
    a single transient load error used to poison the cache with None
    permanently, silently degrading every later embedding user.
    """
    if not _ST_AVAILABLE or _SentenceTransformer is None:
        return None
    if _model_cache.get(model_name) is None:
        with _model_load_lock:
            # Re-check under the lock — another thread may have loaded it.
            if _model_cache.get(model_name) is None:
                try:
                    _model_cache[model_name] = _SentenceTransformer(model_name)
                except Exception as exc:  # pragma: no cover
                    _log(f"[embeddings] model load failed (will retry next call): {exc}")
                    _model_cache[model_name] = None
    return _model_cache.get(model_name)


def warmup_embedding_model(model_name: str = DEFAULT_EMBEDDING_MODEL) -> bool:
    """Pre-load the embedding model into cache so the first query isn't slow.

    Safe to call from a background thread â€” ``_get_model`` will store the result
    in ``_model_cache`` so subsequent calls return instantly.
    """
    model = _get_model(model_name)
    if model is not None:
        _log(f"[warmup] Embedding model ready: {model_name}")
        return True
    _log(f"[warmup] Embedding model failed to load: {model_name}")
    return False


def _tokenize(text: str) -> List[str]:
    return _TOKEN_RE.findall((text or "").lower())


def _hashed_embedding(text: str, dim: int = _FALLBACK_DIM):
    """Deterministic bag-of-words embedding used as a fallback when no model is available."""
    if np is None:
        return None
    vec = np.zeros((dim,), dtype="float32")
    for token in _tokenize(text):
        idx = int(hashlib.md5(token.encode("utf-8")).hexdigest(), 16) % dim
        vec[idx] += 1.0
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


def _fallback_overlap_score(query: str, candidate: str) -> float:
    q = set(_tokenize(query))
    c = set(_tokenize(candidate))
    if not q or not c:
        return 0.0
    overlap = len(q.intersection(c))
    return float(overlap) / math.sqrt(float(len(q) * len(c)))


def _build_faiss_index(embed_dim: int, n_vectors: int) -> Any:
    """Return the best FAISS index for the given dataset size.

    - N <  5 000 â†’ IndexFlatIP  (exact, zero build overhead at this scale)
    - N >= 5 000 â†’ IndexHNSWFlat (graph ANN, ~99% recall, no training needed)
    """
    if n_vectors >= _FAISS_HNSW_THRESHOLD:
        index = faiss.IndexHNSWFlat(embed_dim, _FAISS_HNSW_M)
        index.hnsw.efSearch = _FAISS_HNSW_EF_SEARCH
        return index
    return faiss.IndexFlatIP(embed_dim)


def _faiss_search(matrix, qvec, entries: List[Dict[str, str]], embed_dim: int, top_k: int) -> List[Dict[str, Any]]:
    """Run an inner-product FAISS search and return result dicts."""
    # Ephemeral in-memory index: always FlatIP (HNSW build cost exceeds search savings here).
    index = faiss.IndexFlatIP(embed_dim)
    index.add(matrix.astype("float32"))
    t0 = time.perf_counter()
    distances, indices = index.search(qvec.astype("float32").reshape(1, -1), min(top_k, len(entries)))
    _record_faiss_latency((time.perf_counter() - t0) * 1000.0, "in-memory")
    results: List[Dict[str, Any]] = []
    for score, idx in zip(distances[0], indices[0]):
        if idx < 0:
            continue
        match = entries[int(idx)]
        results.append({"key": match["key"], "value": match["value"], "score": float(score)})
    return results


def _numpy_search(matrix, qvec, entries: List[Dict[str, str]], top_k: int) -> List[Dict[str, Any]]:
    """Run a NumPy cosine similarity search when FAISS is unavailable."""
    if np is None:
        return []

    try:
        matrix_f = matrix.astype("float32")
        qvec_f = qvec.astype("float32").reshape(-1)
        scores = np.dot(matrix_f, qvec_f)

        k = min(top_k, len(entries))
        if k <= 0:
            return []

        if len(scores) <= k:
            top_indices = np.argsort(-scores)
        else:
            top_indices = np.argpartition(-scores, k - 1)[:k]
            top_indices = top_indices[np.argsort(-scores[top_indices])]

        results: List[Dict[str, Any]] = []
        for idx in top_indices:
            match = entries[int(idx)]
            results.append({
                "key": match["key"],
                "value": match["value"],
                "score": float(scores[int(idx)]),
            })
        return results
    except Exception:
        _logger.warning("Semantic search failed; returning no results", exc_info=True)
        return []


def semantic_search_memory(
    memory: Dict[str, Any],
    query: str,
    top_k: int = 3,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
) -> List[Dict[str, Any]]:
    """Return top-k semantic matches from memory entries.

    Tier 1 â€” sentence-transformers + FAISS: real multilingual sentence embeddings
              (e.g. "where do I live" finds city = Brussels).
    Tier 2 â€” sentence-transformers + NumPy: cosine fallback when FAISS unavailable.
    Tier 3 â€” hash-BoW + FAISS/NumPy: deterministic fallback when model unavailable.
    Tier 4 â€” token-overlap: pure-Python fallback when numpy unavailable.
    """
    query_text = _expand_query_with_context(query)
    if not query_text:
        return []

    entries: List[Dict[str, str]] = []
    for key, value in memory.items():
        key_text = str(key or "").strip()
        if not key_text:
            continue
        value_text = str(value)
        # "key: value" format gives the model useful context on both sides.
        entries.append({"key": key_text, "value": value_text, "text": f"{key_text}: {value_text}"})

    if not entries:
        return []

    top_k = max(1, int(top_k or 3))

    _mem_fingerprint = _memory_fingerprint(memory)

    # --- Tier 1/2: sentence-transformers + FAISS/NumPy ---
    if np is not None:
        model = _get_model(model_name)
        if model is not None:
            try:
                texts = [item["text"] for item in entries]
                # Re-use the cached matrix when memory content hasn't changed.
                _ec_key = f"{model_name}|{_mem_fingerprint}"
                _ec_hit = _EMBED_MATRIX_CACHE.get(_ec_key)
                if _ec_hit is not None:
                    matrix = _ec_hit
                    _EMBED_MATRIX_CACHE.move_to_end(_ec_key)
                else:
                    matrix = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True, batch_size=64)
                    _EMBED_MATRIX_CACHE[_ec_key] = matrix
                    _EMBED_MATRIX_CACHE.move_to_end(_ec_key)
                    while len(_EMBED_MATRIX_CACHE) > _EMBED_MATRIX_CACHE_MAX:
                        _EMBED_MATRIX_CACHE.popitem(last=False)
                qvec = model.encode([query_text], convert_to_numpy=True, normalize_embeddings=True)
                if faiss is not None:
                    faiss_results = _faiss_search(matrix, qvec, entries, matrix.shape[1], top_k)
                    filtered = _apply_adaptive_threshold(faiss_results, top_k)
                    _update_followup_context(query_text, filtered)
                    return filtered
                numpy_results = _numpy_search(matrix, qvec, entries, top_k)
                if numpy_results:
                    filtered = _apply_adaptive_threshold(numpy_results, top_k)
                    _update_followup_context(query_text, filtered)
                    return filtered
            except Exception as exc:
                _logger.debug("Tier 1/2 semantic search failed, degrading to tier 3: %s", exc)

        # --- Tier 3: hash-BoW + FAISS/NumPy ---
        vectors = []
        for item in entries:
            vec = _hashed_embedding(item["text"])
            if vec is None:
                break
            vectors.append(vec)

        if len(vectors) == len(entries):
            matrix = np.vstack(vectors).astype("float32")
            qvec = _hashed_embedding(query_text)
            if qvec is not None:
                if faiss is not None:
                    faiss_results = _faiss_search(matrix, qvec, entries, _FALLBACK_DIM, top_k)
                    filtered = _apply_adaptive_threshold(faiss_results, top_k)
                    _update_followup_context(query_text, filtered)
                    return filtered
                numpy_results = _numpy_search(matrix, qvec, entries, top_k)
                if numpy_results:
                    filtered = _apply_adaptive_threshold(numpy_results, top_k)
                    _update_followup_context(query_text, filtered)
                    return filtered

    # --- Tier 4: pure token-overlap ---
    scored: List[Dict[str, Any]] = []
    for item in entries:
        score = _fallback_overlap_score(query_text, item["text"])
        if score <= 0:
            continue
        scored.append({"key": item["key"], "value": item["value"], "score": float(score)})
    scored.sort(key=lambda r: r["score"], reverse=True)
    filtered = _apply_adaptive_threshold(scored, top_k)
    _update_followup_context(query_text, filtered)
    return filtered


def save_faiss_index(
    vectors: Any,
    metadata: List[Dict[str, str]],
    index_path: str = "data/memory/memory_index.faiss",
) -> bool:
    """Save FAISS index and metadata to disk for persistent memory.
    
    Args:
        vectors: numpy array of embeddings (N, D)
        metadata: list of dicts with keys: {"key", "value", "text"}
        index_path: path to save .faiss file (metadata saved as .json)
    
    Returns:
        True on success, False on failure
    """
    if faiss is None or np is None:
        _log("âš ï¸ FAISS persistence: faiss or numpy not available")
        return False
    
    try:
        os.makedirs(os.path.dirname(index_path) or ".", exist_ok=True)
        
        # Normalize vectors for inner-product search (same as semantic_search_memory)
        vectors_normalized = vectors.astype("float32")
        if len(vectors_normalized.shape) == 2:
            norms = np.linalg.norm(vectors_normalized, axis=1, keepdims=True)
            norms[norms == 0] = 1  # avoid division by zero
            vectors_normalized = vectors_normalized / norms
        
        # Create and save FAISS index â€” type auto-selected by dataset size.
        embed_dim = vectors_normalized.shape[1] if len(vectors_normalized.shape) > 1 else vectors_normalized.shape[0]
        n_vecs = len(vectors_normalized)
        index = _build_faiss_index(embed_dim, n_vecs)
        index.add(vectors_normalized)
        faiss.write_index(index, index_path)
        index_type = "HNSWFlat" if n_vecs >= _FAISS_HNSW_THRESHOLD else "FlatIP"
        
        # Save metadata as JSON
        meta_path = index_path.replace(".faiss", "_metadata.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)
        
        _log(f"âœ… FAISS index saved: {index_path} ({len(metadata)} entries, {index_type})")
        return True
    
    except PermissionError as e:
        _log(f"\u274c Permission denied saving FAISS index: {e}")
        return False
    except OSError as e:
        _log(f"\u274c OS error saving FAISS index (disk full?): {e}")
        return False
    except Exception as e:
        _log(f"\u274c Failed to save FAISS index: {e}")
        return False


def load_faiss_index(
    index_path: str = "data/memory/memory_index.faiss",
) -> Tuple[Optional[Any], List[Dict[str, str]]]:
    """Load persisted FAISS index and metadata from disk.
    
    Args:
        index_path: path to .faiss file (metadata should be .json with same name)
    
    Returns:
        Tuple of (faiss_index, metadata_list) or (None, []) on failure
    """
    if faiss is None:
        _log("âš ï¸ FAISS persistence: faiss not available")
        return None, []
    
    try:
        if not os.path.exists(index_path):
            _log(f"â„¹ï¸ No persisted FAISS index at {index_path}")
            return None, []
        
        # Load FAISS index
        index = faiss.read_index(index_path)
        
        # Load metadata
        meta_path = index_path.replace(".faiss", "_metadata.json")
        metadata = []
        if os.path.exists(meta_path):
            with open(meta_path, "r", encoding="utf-8") as f:
                metadata = json.load(f)
        
        _log(f"âœ… FAISS index loaded: {index_path} ({len(metadata)} entries)")
        return index, metadata
    
    except (OSError, json.JSONDecodeError) as e:
        _log(f"\u274c Failed to load FAISS index (corrupted?): {e}")
        return None, []
    except Exception as e:
        _log(f"\u274c Failed to load FAISS index: {e}")
        return None, []


def _schedule_background_rebuild(
    memory: Dict[str, Any],
    model_name: str,
    index_path: str,
) -> None:
    """Kick off a FAISS index rebuild in a daemon thread (at most one at a time)."""
    global _REBUILD_IN_PROGRESS
    with _REBUILD_LOCK:
        if _REBUILD_IN_PROGRESS:
            return
        _REBUILD_IN_PROGRESS = True

    def _do_rebuild() -> None:
        global _REBUILD_IN_PROGRESS
        try:
            _log("ðŸ”„ Background FAISS rebuild started â€¦")
            ok = batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)
            if ok:
                _log("âœ… Background FAISS rebuild complete.")
            else:
                _log("âš ï¸ Background FAISS rebuild failed.")
        finally:
            with _REBUILD_LOCK:
                _REBUILD_IN_PROGRESS = False

    threading.Thread(target=_do_rebuild, daemon=True).start()


def semantic_search_memory_with_persistence(
    memory: Dict[str, Any],
    query: str,
    top_k: int = 3,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory/memory_index.faiss",
    auto_save: bool = True,
) -> List[Dict[str, Any]]:
    """Enhanced semantic search that uses persistent FAISS index when available.
    
    Falls back to in-memory search if no persistent index exists.
    Can optionally auto-save the index after each search.
    
    Args:
        memory: dictionary of key-value memory entries
        query: search query string
        top_k: number of top results to return
        model_name: embedding model name
        index_path: path to persistent FAISS index
        auto_save: whether to save updated index to disk
    
    Returns:
        List of top-k matching memory entries with scores
    """
    query_text = _expand_query_with_context(query)
    if not query_text:
        return []

    memory_fingerprint = _memory_fingerprint(memory)
    cache_key = "|".join([
        "persistent",
        str(model_name),
        str(index_path),
        str(int(top_k or 3)),
        memory_fingerprint,
        query_text,
    ])
    cached = _cache_get(cache_key)
    if cached is not None:
        _update_followup_context(query_text, cached)
        return cached

    # Try to use persistent index first
    if os.path.exists(index_path):
        try:
            # Guard against stale index/metadata mismatch with current memory content.
            expected_state = {
                "memory_fingerprint": memory_fingerprint,
                "embedding_model": str(model_name),
            }
            persisted_state = _load_index_state(index_path)
            is_fresh = (
                persisted_state.get("memory_fingerprint") == expected_state["memory_fingerprint"]
                and persisted_state.get("embedding_model") == expected_state["embedding_model"]
            )

            _pidx_key = f"{index_path}|{model_name}"

            if not is_fresh:
                # Invalidate stale cached index before rebuild.
                _PERSISTENT_INDEX_CACHE.pop(_pidx_key, None)
                # Kick off rebuild in the background so this query isn't blocked
                # for 10-30 s.  Fall back to in-memory search for this request.
                _schedule_background_rebuild(memory, model_name, index_path)
                fallback = semantic_search_memory(memory, query_text, top_k, model_name)
                _cache_set(cache_key, fallback)
                _update_followup_context(query_text, fallback)
                return fallback

            # Use in-process index cache to avoid repeated read_index() disk I/O.
            _pidx_cached = _PERSISTENT_INDEX_CACHE.get(_pidx_key)
            if _pidx_cached is not None and _pidx_cached[0] == memory_fingerprint:
                index, metadata = _pidx_cached[1], _pidx_cached[2]
            else:
                index, metadata = load_faiss_index(index_path)
                if index is not None:
                    _PERSISTENT_INDEX_CACHE[_pidx_key] = (memory_fingerprint, index, metadata)

            if index is not None and metadata:
                model = _get_model(model_name)
                if model is not None:
                    qvec = model.encode([query_text], convert_to_numpy=True, normalize_embeddings=True)
                    t0 = time.perf_counter()
                    distances, indices = index.search(qvec.astype("float32"), min(top_k, len(metadata)))
                    _record_faiss_latency((time.perf_counter() - t0) * 1000.0, "persistent")

                    results = []
                    for score, idx in zip(distances[0], indices[0]):
                        if idx < 0:
                            continue
                        match = metadata[int(idx)]
                        results.append({
                            "key": match.get("key", ""),
                            "value": match.get("value", ""),
                            "score": float(score)
                        })
                    filtered_results = _apply_adaptive_threshold(results, top_k)
                    _cache_set(cache_key, filtered_results)
                    _update_followup_context(query_text, filtered_results)
                    return filtered_results
        except Exception as e:
            _log(f"âš ï¸ Persistent search failed: {e}, falling back to in-memory search")
    
    # Fall back to standard in-memory semantic search
    fallback_results = semantic_search_memory(memory, query_text, top_k, model_name)
    _cache_set(cache_key, fallback_results)
    _update_followup_context(query_text, fallback_results)
    return fallback_results


def batch_embed_and_save_memory(
    memory: Dict[str, Any],
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory/memory_index.faiss",
) -> bool:
    """Pre-compute and save embeddings for all memory entries to persistent FAISS index.
    
    Call this periodically to optimize search performance.
    
    Args:
        memory: dictionary of key-value memory entries
        model_name: embedding model name
        index_path: path to save FAISS index
    
    Returns:
        True on success, False on failure
    """
    if faiss is None or np is None:
        _log("âŒ FAISS batch embedding: faiss or numpy not available")
        return False
    
    model = _get_model(model_name)
    if model is None:
        _log(f"âŒ Failed to load embedding model: {model_name}")
        return False
    
    try:
        entries: List[Dict[str, str]] = []
        for key, value in memory.items():
            key_text = str(key or "").strip()
            if not key_text:
                continue
            value_text = str(value)
            entries.append({
                "key": key_text,
                "value": value_text,
                "text": f"{key_text}: {value_text}"
            })
        
        if not entries:
            _log("â„¹ï¸ No memory entries to embed")
            return False
        
        # Encode all texts
        texts = [item["text"] for item in entries]
        _log(f"ðŸ”„ Encoding {len(texts)} memory entries...")
        vectors = model.encode(texts, convert_to_numpy=True, normalize_embeddings=True, batch_size=64)

        # ------------------------------------------------------------------
        # Preserve kb: and seed: entries from the existing index so that
        # a memory-only rebuild does not wipe knowledge content indexed by
        # scripts/index_kb_to_faiss.py (E+0.8a/b).
        # ------------------------------------------------------------------
        kb_seed_vectors = None
        kb_seed_meta: List[Dict[str, str]] = []
        meta_path = index_path.replace(".faiss", "_metadata.json")
        if os.path.exists(index_path) and os.path.exists(meta_path):
            try:
                existing_index, existing_meta = load_faiss_index(index_path)
                if existing_index is not None and existing_meta:
                    ks_indices = [
                        i for i, m in enumerate(existing_meta)
                        if m.get("key", "").startswith(("kb:", "seed:"))
                    ]
                    if ks_indices:
                        n = existing_index.ntotal
                        all_vecs = np.zeros((n, existing_index.d), dtype="float32")
                        for i in range(n):
                            all_vecs[i] = existing_index.reconstruct(i)
                        kb_seed_vectors = all_vecs[ks_indices]
                        kb_seed_meta = [existing_meta[i] for i in ks_indices]
                        _log(f"  Preserving {len(kb_seed_meta)} kb/seed entries from existing index")
            except Exception as exc:
                _log(f"  ⚠️ Could not load existing kb/seed entries: {exc}")

        # Merge: personal memory vectors + preserved kb/seed vectors
        if kb_seed_vectors is not None and len(kb_seed_vectors) > 0:
            combined_vectors = np.vstack([vectors, kb_seed_vectors]).astype("float32")
            combined_entries = entries + kb_seed_meta
        else:
            combined_vectors = vectors
            combined_entries = entries

        # Save to persistent index
        saved = save_faiss_index(combined_vectors, combined_entries, index_path)
        if not saved:
            return False

        _save_index_state(
            index_path,
            {
                "memory_fingerprint": _memory_fingerprint(memory),
                "embedding_model": str(model_name),
                "entry_count": len(combined_entries),
                "kb_seed_entry_count": len(kb_seed_meta),
            },
        )
        # Invalidate the persistent index in-process cache so the next search reloads
        # from the freshly written file rather than using stale vectors.
        _pidx_key = f"{index_path}|{model_name}"
        _PERSISTENT_INDEX_CACHE.pop(_pidx_key, None)
        return True
    
    except Exception as e:
        _log(f"âŒ Failed to batch embed memory: {e}")
        return False


def incremental_update_memory_item(
    memory: Dict[str, Any],
    key: str,
    value: Any,
    model_name: str = DEFAULT_EMBEDDING_MODEL,
    index_path: str = "data/memory/memory_index.faiss",
) -> bool:
    """Safely add one new memory item to an existing FAISS index.

    Falls back to full rebuild if the persisted index/state is missing or stale,
    or if the key already exists in metadata (updates are handled by rebuild).
    """
    if faiss is None or np is None:
        _log("âŒ Incremental update: faiss or numpy not available")
        return False

    key_text = str(key or "").strip()
    if not key_text:
        _log("âŒ Incremental update: key is empty")
        return False

    # If index files are missing, do a safe full rebuild.
    meta_path = index_path.replace(".faiss", "_metadata.json")
    if not (os.path.exists(index_path) and os.path.exists(meta_path)):
        _log("â„¹ï¸ Incremental update: index/metadata missing, rebuilding full index")
        return batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)

    model = _get_model(model_name)
    if model is None:
        _log(f"âŒ Incremental update: failed to load embedding model: {model_name}")
        return False

    # Ensure persisted state still reflects the current memory before adding one item.
    base_memory = dict(memory)
    if key_text in base_memory:
        del base_memory[key_text]

    persisted_state = _load_index_state(index_path)
    expected_base_fingerprint = _memory_fingerprint(base_memory)
    is_state_fresh = (
        persisted_state.get("memory_fingerprint") == expected_base_fingerprint
        and persisted_state.get("embedding_model") == str(model_name)
    )
    if not is_state_fresh:
        _log("â„¹ï¸ Incremental update: stale index state detected, rebuilding full index")
        return batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)

    _pidx_key = f"{index_path}|{model_name}"
    try:
        # Use the in-process cache to avoid a redundant read_index() disk read when
        # the same index was already loaded for a recent search (single-user process).
        _pidx_cached = _PERSISTENT_INDEX_CACHE.get(_pidx_key)
        if _pidx_cached is not None and _pidx_cached[0] == expected_base_fingerprint:
            index, metadata = _pidx_cached[1], list(_pidx_cached[2])
        else:
            index, metadata = load_faiss_index(index_path)
            if index is None:
                _log("â„¹ï¸ Incremental update: failed to load index, rebuilding full index")
                return batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)

        if any(str(item.get("key", "")).strip() == key_text for item in metadata):
            _log("â„¹ï¸ Incremental update: key already exists, rebuilding full index for consistency")
            return batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)

        value_text = str(value)
        new_text = f"{key_text}: {value_text}"
        vector = model.encode([new_text], convert_to_numpy=True, normalize_embeddings=True).astype("float32")
        index.add(vector)

        metadata.append({"key": key_text, "value": value_text, "text": new_text})

        faiss.write_index(index, index_path)
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(metadata, f, ensure_ascii=False, indent=2)

        new_fingerprint = _memory_fingerprint(memory)
        _save_index_state(
            index_path,
            {
                "memory_fingerprint": new_fingerprint,
                "embedding_model": str(model_name),
                "entry_count": len(metadata),
            },
        )

        # Repopulate persistent index cache with the updated index so the next
        # search can reuse it without another read_index() disk call.
        _PERSISTENT_INDEX_CACHE[_pidx_key] = (new_fingerprint, index, metadata)

        # Search cache depends on memory fingerprint; clear to avoid stale reuse.
        _SEARCH_CACHE.clear()

        _log(f"âœ… Incremental update saved: {key_text}")
        return True
    except Exception as e:
        _log(f"âš ï¸ Incremental update failed ({e}); rebuilding full index")
        return batch_embed_and_save_memory(memory, model_name=model_name, index_path=index_path)
