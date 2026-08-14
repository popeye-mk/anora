"""
Document Q&A — temporary in-memory RAG over a single document.

Public API:
    answer_from_document(filepath, question, cfg, try_local_llm_fn, top_k) -> str | None
"""

from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional


def answer_from_document(
    filepath: str,
    question: str,
    cfg: Optional[Dict[str, Any]] = None,
    try_local_llm_fn: Optional[Callable] = None,
    top_k: int = 3,
) -> Optional[str]:
    """Extract text from *filepath*, build a temporary FAISS index, and
    answer *question* using the most relevant chunks.

    Returns the LLM answer string, or ``None`` on failure.
    The in-memory index is discarded after the call (not persisted).
    """
    from anora_core.memory.ingest import extract_text, _chunk_text

    # 1. Extract & chunk
    text = extract_text(filepath)
    if not text or not text.strip():
        return None

    label = os.path.basename(filepath)
    chunks = _chunk_text(text, label)
    if not chunks:
        return None

    # 2. Embed chunks & question
    try:
        from anora_services.memory_semantic import (
            _get_model,
            DEFAULT_EMBEDDING_MODEL,
            faiss,
            np,
        )
    except Exception:
        return None

    if np is None:
        return None

    model_name = (cfg or {}).get("embedding_model", DEFAULT_EMBEDDING_MODEL)
    model = _get_model(model_name)
    if model is None:
        return None

    chunk_texts = [c["value"] for c in chunks]
    try:
        matrix = model.encode(
            chunk_texts, convert_to_numpy=True,
            normalize_embeddings=True, batch_size=64,
        )
        qvec = model.encode(
            [question], convert_to_numpy=True,
            normalize_embeddings=True,
        )
    except Exception:
        return None

    # 3. Search — temporary in-memory FAISS or NumPy fallback
    k = min(top_k, len(chunks))
    if faiss is not None:
        index = faiss.IndexFlatIP(matrix.shape[1])
        index.add(matrix.astype("float32"))
        distances, indices = index.search(qvec.astype("float32").reshape(1, -1), k)
        top_chunks = [chunk_texts[int(i)] for i in indices[0] if i >= 0]
    else:
        scores = np.dot(matrix.astype("float32"), qvec.astype("float32").reshape(-1))
        top_indices = np.argsort(-scores)[:k]
        top_chunks = [chunk_texts[int(i)] for i in top_indices]

    if not top_chunks:
        return None

    # 4. Build prompt & call LLM
    context = "\n\n".join(top_chunks)
    prompt = (
        f"Based on the following excerpts from '{label}', answer this question: "
        f"{question}\n\n---\n{context}\n---\n\n"
        "If the excerpts do not contain enough information, say so."
    )

    if try_local_llm_fn is not None:
        return try_local_llm_fn(prompt, llm_sub_intent="document_qa")
    return None
