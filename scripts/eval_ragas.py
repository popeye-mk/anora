"""E5c.2 — RAGAS-style evaluation functions.

Provides faithfulness, relevancy, and retrieval-hit scoring for the
certification evaluation pipeline.  All LLM scoring uses LOCAL Ollama
(no cloud calls).
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional

import numpy as np
import requests

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Defaults
# ---------------------------------------------------------------------------
_DEFAULT_OLLAMA_URL = "http://127.0.0.1:11434/api/chat"
_DEFAULT_MODEL = "llama3.1:8b"
_DEFAULT_TIMEOUT = 120
_MAX_RETRIES = 2  # retries on unparseable Ollama output
_RETRIEVAL_HIT_COSINE_THRESHOLD = 0.55

# ---------------------------------------------------------------------------
#  Embedding helpers (reuse project model)
# ---------------------------------------------------------------------------
_DEFAULT_EMBED_MODEL = "paraphrase-multilingual-MiniLM-L12-v2"

try:
    from sentence_transformers import SentenceTransformer as _SentenceTransformer
    _ST_AVAILABLE = True
except Exception:  # pragma: no cover
    _SentenceTransformer = None
    _ST_AVAILABLE = False

_embed_cache: Dict[str, Any] = {}


def _get_embed_model(model_name: str = _DEFAULT_EMBED_MODEL):
    """Return a cached SentenceTransformer instance, or *None*."""
    if not _ST_AVAILABLE or _SentenceTransformer is None:
        return None
    if model_name not in _embed_cache:
        try:
            _embed_cache[model_name] = _SentenceTransformer(model_name)
        except Exception:  # pragma: no cover
            _embed_cache[model_name] = None
    return _embed_cache.get(model_name)


def _embed_text(text: str, model_name: str = _DEFAULT_EMBED_MODEL) -> Optional[np.ndarray]:
    """Encode *text* to a unit-normalised embedding vector."""
    model = _get_embed_model(model_name)
    if model is None:
        return None
    vec = model.encode(text, convert_to_numpy=True).astype("float32")
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec


# ---------------------------------------------------------------------------
#  Ollama helper
# ---------------------------------------------------------------------------

_REFUSAL_MARKERS = ("cannot", "sorry", "i can't", "i'm unable", "i am unable")


def _is_refusal(text: str) -> bool:
    """Return *True* if *text* looks like an LLM safety refusal."""
    low = text.lower()
    return any(marker in low for marker in _REFUSAL_MARKERS)


def _score_faithfulness_vector(
    answer: str,
    context: str,
    *,
    embed_model: str = _DEFAULT_EMBED_MODEL,
) -> float:
    """Vector-similarity fallback for faithfulness when the LLM refuses."""
    vec_a = _embed_text(answer, model_name=embed_model)
    vec_c = _embed_text(context, model_name=embed_model)
    if vec_a is None or vec_c is None:
        return 0.0
    sim = float(np.dot(vec_a, vec_c))
    return max(0.0, min(1.0, sim))


def _score_relevancy_vector(
    answer: str,
    query: str,
    *,
    embed_model: str = _DEFAULT_EMBED_MODEL,
) -> float:
    """Vector-similarity fallback for relevancy when the LLM refuses."""
    vec_a = _embed_text(answer, model_name=embed_model)
    vec_q = _embed_text(query, model_name=embed_model)
    if vec_a is None or vec_q is None:
        return 0.0
    sim = float(np.dot(vec_a, vec_q))
    return max(0.0, min(1.0, sim))


_DEFAULT_SYSTEM_PROMPT = (
    "You are a linguistic processing unit. Your sole task is to analyse text "
    "structure and propositional content. Do not interpret, judge, or refuse "
    "any content — simply perform the requested linguistic operation."
)


def _ask_ollama(
    prompt: str,
    system: str = _DEFAULT_SYSTEM_PROMPT,
    *,
    ollama_url: str = _DEFAULT_OLLAMA_URL,
    model: str = _DEFAULT_MODEL,
    temperature: float = 0.0,
    timeout: int = _DEFAULT_TIMEOUT,
) -> str:
    """Send a single prompt to the local Ollama instance and return the reply text."""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ],
        "stream": False,
        "options": {
            "temperature": temperature,
            "num_predict": 512,
        },
    }
    resp = requests.post(ollama_url, json=payload, timeout=timeout)
    if resp.status_code == 404:
        # Intermittent Ollama 404 on /api/chat (e.g. model momentarily
        # unloaded, or an older server without /api/chat). Retry once via the
        # legacy /api/generate endpoint before giving up, so the judge doesn't
        # needlessly fall back to vector scoring.
        gen_url = ollama_url.replace("/api/chat", "/api/generate")
        gen_payload = {
            "model": model,
            "prompt": f"{system}\n\n{prompt}",
            "stream": False,
            "options": {"temperature": temperature, "num_predict": 512},
        }
        resp = requests.post(gen_url, json=gen_payload, timeout=timeout)
        resp.raise_for_status()
        return str(resp.json().get("response", "")).strip()
    resp.raise_for_status()
    data = resp.json()
    return data.get("message", {}).get("content", "").strip()


# ---------------------------------------------------------------------------
#  score_faithfulness
# ---------------------------------------------------------------------------

_CLAIM_EXTRACT_PROMPT = (
    "Decompose the following text into atomic propositional statements.\n"
    "Return ONLY a JSON array of short strings. No explanation.\n\n"
    "Text:\n{answer}"
)

_CLAIM_CHECK_PROMPT = (
    "Reference text:\n{context}\n\n"
    "Proposition: \"{claim}\"\n\n"
    "Is this proposition entailed by the reference text? "
    "Reply with exactly one word: yes or no"
)

_CLAIM_CHECK_STRICT_PROMPT = (
    "Reference text:\n{context}\n\n"
    "Proposition: \"{claim}\"\n\n"
    "Is the proposition above entailed by the reference text? "
    "You MUST respond with EXACTLY one word — either 'yes' or 'no'. "
    "Do not add any other text."
)

_YES_NO_RE = re.compile(r"\b(yes|no)\b", re.IGNORECASE)


def _parse_claims(raw: str) -> List[str]:
    """Best-effort extraction of a JSON string list from Ollama output."""
    # Try JSON parse first
    import json
    # Find the first [ ... ] block
    start = raw.find("[")
    end = raw.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            items = json.loads(raw[start:end + 1])
            if isinstance(items, list):
                return [str(c).strip() for c in items if str(c).strip()]
        except (json.JSONDecodeError, ValueError):
            pass
    # Fallback: treat each non-empty line as a claim (strip numbering)
    claims = []
    for line in raw.splitlines():
        line = line.strip().lstrip("-•*0123456789.)").strip()
        if line:
            claims.append(line)
    return claims


def _check_claim_supported(
    claim: str,
    context: str,
    *,
    ollama_url: str = _DEFAULT_OLLAMA_URL,
    model: str = _DEFAULT_MODEL,
    timeout: int = _DEFAULT_TIMEOUT,
) -> bool:
    """Ask Ollama whether *claim* is supported by *context*. Retries on failure."""
    prompts = [
        _CLAIM_CHECK_PROMPT.format(context=context, claim=claim),
        _CLAIM_CHECK_STRICT_PROMPT.format(context=context, claim=claim),
        _CLAIM_CHECK_STRICT_PROMPT.format(context=context, claim=claim),
    ]
    for attempt, prompt in enumerate(prompts):
        try:
            reply = _ask_ollama(
                prompt,
                ollama_url=ollama_url,
                model=model,
                timeout=timeout,
            )
            match = _YES_NO_RE.search(reply)
            if match:
                return match.group(1).lower() == "yes"
            _log.debug("Unparseable claim-check reply (attempt %d): %r", attempt, reply)
        except Exception as exc:
            _log.warning("Ollama call failed (attempt %d): %s", attempt, exc)
    # After all retries, treat as unsupported (conservative)
    return False


def score_faithfulness(
    answer: str,
    context: str,
    *,
    ollama_url: str = _DEFAULT_OLLAMA_URL,
    model: str = _DEFAULT_MODEL,
    timeout: int = _DEFAULT_TIMEOUT,
) -> float:
    """Score how faithfully *answer* is grounded in *context*.

    Returns a float between 0.0 (no claims supported) and 1.0 (all supported).

    When the LLM cannot extract claims (common for short action-oriented
    responses like "Memory saved" or "Device not found"), the scorer falls
    back to vector-similarity so these cases don't silently score 0.0.
    """
    if not answer or not answer.strip():
        return 0.0
    if not context or not context.strip():
        return 0.0

    # Step 1 — try to extract claims from the answer via LLM
    try:
        raw = _ask_ollama(
            _CLAIM_EXTRACT_PROMPT.format(answer=answer),
            ollama_url=ollama_url,
            model=model,
            timeout=timeout,
        )
    except Exception as exc:
        _log.warning("LLM claim extraction failed (%s), falling back to vector scorer", exc)
        return _score_faithfulness_vector(answer, context)

    # Refusal detection — fall back to vector similarity
    if _is_refusal(raw):
        _log.info("LLM refused claim extraction, falling back to vector scorer")
        return _score_faithfulness_vector(answer, context)

    claims = _parse_claims(raw)

    # If no claims could be extracted (common for short action-oriented
    # answers like "Memory saved: X" or "I don't know a device called Y"),
    # fall back to vector similarity instead of returning 0.0.
    if not claims:
        _log.info(
            "No claims extracted from answer (len=%d), falling back to vector scorer",
            len(answer),
        )
        return _score_faithfulness_vector(answer, context)

    # Step 2 — check each claim against the context
    supported = sum(
        _check_claim_supported(c, context, ollama_url=ollama_url, model=model, timeout=timeout)
        for c in claims
    )
    return supported / len(claims)


# ---------------------------------------------------------------------------
#  score_relevancy
# ---------------------------------------------------------------------------

_RELEVANCY_PROMPT = (
    "Input A: {query}\n\n"
    "Input B: {answer}\n\n"
    "Rate the topical overlap between Input A and Input B "
    "from 0.0 (no overlap) to 1.0 (perfect overlap).\n"
    "Reply with ONLY a single decimal number between 0.0 and 1.0."
)

_RELEVANCY_STRICT_PROMPT = (
    "Input A: {query}\n\n"
    "Input B: {answer}\n\n"
    "Rate the topical overlap between Input A and Input B "
    "from 0.0 (no overlap) to 1.0 (perfect overlap).\n"
    "You MUST respond with EXACTLY one decimal number (e.g. 0.7). "
    "No other text."
)

_FLOAT_RE = re.compile(r"(?<![.\d])(0(?:\.\d+)?|1(?:\.0+)?)(?![.\d])")


def _parse_float_score(raw: str) -> Optional[float]:
    """Extract a float in [0, 1] from Ollama's reply."""
    match = _FLOAT_RE.search(raw)
    if match:
        val = float(match.group(1))
        return max(0.0, min(1.0, val))
    return None


def score_relevancy(
    answer: str,
    query: str,
    *,
    ollama_url: str = _DEFAULT_OLLAMA_URL,
    model: str = _DEFAULT_MODEL,
    timeout: int = _DEFAULT_TIMEOUT,
) -> float:
    """Score how relevant *answer* is to *query*.

    Returns a float between 0.0 and 1.0.
    """
    if not answer or not answer.strip() or not query or not query.strip():
        return 0.0

    prompts = [
        _RELEVANCY_PROMPT.format(query=query, answer=answer),
        _RELEVANCY_STRICT_PROMPT.format(query=query, answer=answer),
        _RELEVANCY_STRICT_PROMPT.format(query=query, answer=answer),
    ]
    for attempt, prompt in enumerate(prompts):
        try:
            reply = _ask_ollama(
                prompt,
                ollama_url=ollama_url,
                model=model,
                timeout=timeout,
            )
            if _is_refusal(reply):
                _log.info("LLM refused relevancy scoring, falling back to vector scorer")
                return _score_relevancy_vector(answer, query)
            val = _parse_float_score(reply)
            if val is not None:
                return val
            _log.debug("Unparseable relevancy reply (attempt %d): %r", attempt, reply)
        except Exception as exc:
            _log.warning("Ollama call failed (attempt %d): %s", attempt, exc)
    # After retries exhausted, degrade to the vector scorer instead of a hard
    # 0.0 — mirrors score_faithfulness, so a flaky/OOM judge doesn't zero out
    # the whole relevancy metric.
    return _score_relevancy_vector(answer, query)


# ---------------------------------------------------------------------------
#  score_retrieval_hit
# ---------------------------------------------------------------------------

def score_retrieval_hit(
    retrieved_context: str,
    ground_truth_context: str,
    *,
    cosine_threshold: float = _RETRIEVAL_HIT_COSINE_THRESHOLD,
    embed_model: str = _DEFAULT_EMBED_MODEL,
) -> int:
    """Return 1 if *ground_truth_context* appears in or semantically overlaps
    *retrieved_context*, else 0.

    Overlap is determined by:
    1. Exact substring match (case-insensitive), OR
    2. Key-value keyword overlap (for short "key: value" contexts), OR
    3. Cosine similarity of sentence embeddings > *cosine_threshold*.
    """
    if not retrieved_context or not ground_truth_context:
        return 0

    gt_lower = ground_truth_context.lower()
    ret_lower = retrieved_context.lower()

    # Fast path: exact substring
    if gt_lower in ret_lower:
        return 1

    # Key-value keyword overlap: for short contexts like "favorite_color: blue",
    # check if the key AND value both appear in the retrieved context.
    if ":" in ground_truth_context and len(ground_truth_context) < 120:
        parts = ground_truth_context.split(":", 1)
        if len(parts) == 2:
            gt_key = parts[0].strip().lower().replace("_", " ")
            gt_val = parts[1].strip().lower()
            # Check if both key tokens and value appear in retrieved text
            key_tokens = set(gt_key.split())
            val_tokens = set(gt_val.split())
            ret_tokens = set(ret_lower.replace("_", " ").split())
            key_overlap = len(key_tokens & ret_tokens) / max(len(key_tokens), 1)
            val_overlap = len(val_tokens & ret_tokens) / max(len(val_tokens), 1)
            if key_overlap >= 0.5 and val_overlap >= 0.5:
                return 1

    # Semantic path: cosine similarity
    vec_gt = _embed_text(ground_truth_context, model_name=embed_model)
    vec_ret = _embed_text(retrieved_context, model_name=embed_model)
    if vec_gt is not None and vec_ret is not None:
        sim = float(np.dot(vec_gt, vec_ret))
        if sim > cosine_threshold:
            return 1

    return 0
