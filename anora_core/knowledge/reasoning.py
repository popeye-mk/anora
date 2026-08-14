"""
Anora Multi-Step Reasoning Module
==================================

Chain-of-thought planning — detects complex queries that benefit from
decomposition, breaks them into sub-steps, executes each step (web search,
memory lookup, LLM generation), and combines results into a final answer.

Example:
    "Compare electricity prices in Belgium" →
        Step 1: Search for current electricity prices in Belgium
        Step 2: Search for electricity price comparison methods
        Step 3: Synthesise findings into a structured comparison

Public API:
    - needs_multistep(text, cfg) -> bool
    - execute_multistep(text, cfg, ...) -> Optional[str]
    - confirm_pending_reasoning_chain() -> None
    - discard_pending_reasoning_chain() -> None
    - has_pending_reasoning_chain() -> bool
"""

import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from anora_core.prompts import DECOMPOSE_SYSTEM, SYNTHESIS_INSTRUCTION


# ---------------------------------------------------------------------------
# Structured chain-of-thought tracking (5B.1)
# ---------------------------------------------------------------------------

@dataclass
class ReasoningStep:
    """A single step in a chain-of-thought reasoning trace."""

    number: int
    goal: str
    query: str = ""
    status: str = "pending"        # pending | running | completed | failed
    source: str = ""               # e.g. "web_search", "memory", "cached_chain"
    source_urls: List[str] = field(default_factory=list)
    findings: str = ""
    elapsed_seconds: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ReasoningTrace:
    """Full chain-of-thought trace for a multi-step query."""

    query: str
    steps: List[ReasoningStep] = field(default_factory=list)
    answer: str = ""
    total_elapsed_seconds: float = 0.0
    from_cache: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def summary(self) -> str:
        """Human-readable summary of the reasoning chain."""
        lines = [f"Query: {self.query}"]
        for s in self.steps:
            status_icon = {"completed": "+", "failed": "!", "pending": "?"}.get(s.status, "-")
            line = f"  [{status_icon}] Step {s.number}: {s.goal}"
            if s.source:
                line += f"  (source: {s.source})"
            lines.append(line)
        if self.answer:
            lines.append(f"Answer: {self.answer[:200]}...")
        lines.append(f"Total time: {self.total_elapsed_seconds:.2f}s")
        return "\n".join(lines)


# Last completed trace — retained for "why?" explanations (5B.3).
_last_trace: Optional[ReasoningTrace] = None
_trace_lock = __import__("threading").Lock()


def get_last_reasoning_trace() -> Optional[ReasoningTrace]:
    """Return the most recent ``ReasoningTrace``, or ``None``."""
    with _trace_lock:
        return _last_trace


def _set_last_trace(trace: ReasoningTrace) -> None:
    global _last_trace
    with _trace_lock:
        _last_trace = trace

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Complexity detection — decide whether a query benefits from decomposition
# ---------------------------------------------------------------------------

# Patterns that signal multi-faceted or comparative queries
_COMPLEX_SIGNALS = re.compile(
    r"(?:"
    # Explicit comparison / multi-entity
    r"\b(?:compare|comparison|difference between|vs\.?|versus|pros and cons|advantages and disadvantages)\b"
    r"|"
    # Multi-part connectors
    r"\b(?:and also|and then|first .{3,30} then|step by step)\b"
    r"|"
    # Aggregation / research requests
    r"\b(?:summarize|summarise|overview of|analyze|analyse|research|investigate|evaluate|review)\b"
    r"|"
    # Dutch equivalents
    r"\b(?:vergelijk|verschil tussen|voor- en nadelen|overzicht van|analyseer|onderzoek)\b"
    r"|"
    # French equivalents
    r"\b(?:comparer|comparaison|différence entre|avantages et inconvénients|résumé de|analyser)\b"
    r")",
    re.I,
)

# Queries that are too short or simple should not be decomposed
_MIN_COMPLEXITY_LENGTH = 25

# Sub-intents that benefit from multi-step handling
_DECOMPOSABLE_INTENTS = frozenset({
    "comparison", "procedural", "troubleshoot", "explanation",
})


def needs_multistep(
    text: str,
    cfg: Dict[str, Any],
    sub_intent: str = "",
    intent_confidence: float = 0.0,
) -> bool:
    """Return True if *text* is complex enough to benefit from decomposition."""
    if not cfg.get("multistep_reasoning_enabled", True):
        return False
    if not cfg.get("local_llm_enabled", False):
        return False

    cleaned = (text or "").strip()
    if len(cleaned) < _MIN_COMPLEXITY_LENGTH:
        return False

    # Only trigger multi-step for sufficiently long queries with high-confidence intent
    if len(cleaned) <= 60:
        return False

    # Check structural complexity signals
    if _COMPLEX_SIGNALS.search(cleaned):
        return True

    # Check sub-intent hint from classifier — require high confidence
    if sub_intent in _DECOMPOSABLE_INTENTS and intent_confidence >= 0.7:
        return True

    return False


# ---------------------------------------------------------------------------
# Plan decomposition — ask the LLM to break a query into sub-steps
# ---------------------------------------------------------------------------

# _DECOMPOSE_SYSTEM imported from anora_core.prompts as DECOMPOSE_SYSTEM
_DECOMPOSE_SYSTEM = DECOMPOSE_SYSTEM


def _decompose_query(
    text: str,
    cfg: Dict[str, Any],
    audit_cb: Callable[[dict], None],
) -> Optional[List[Dict[str, str]]]:
    """Ask the LLM to decompose *text* into sub-steps.

    Returns a list of step dicts with 'query' and 'goal' keys, or None on failure.
    """
    model = str(cfg.get("intent_classifier_model", "")).strip()
    if not model:
        fallbacks = cfg.get("ollama_fallback_models", [])
        if fallbacks:
            model = str(fallbacks[0]).strip()
    if not model:
        model = str(cfg.get("ollama_model", "llama3.2:3b")).strip()

    timeout = int(cfg.get("multistep_decompose_timeout_seconds", 10))
    url = cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat")

    try:
        response = requests.post(
            url,
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": _DECOMPOSE_SYSTEM},
                    {"role": "user", "content": text[:500]},
                ],
                "stream": False,
                "keep_alive": cfg.get("ollama_keep_alive", "5m"),
                "options": {
                    "temperature": 0.1,
                    "num_ctx": 1024,
                    "num_predict": 300,
                },
            },
            timeout=timeout,
        )
        if response.status_code != 200:
            audit_cb({"type": "multistep_decompose_error", "status": response.status_code})
            return None

        raw = (response.json().get("message", {}).get("content", "") or "").strip()

        # Extract JSON from possibly markdown-wrapped response
        parsed = _extract_json(raw)
        if not parsed or "steps" not in parsed:
            audit_cb({"type": "multistep_decompose_parse_failed", "raw": raw[:300]})
            return None

        steps = parsed["steps"]
        if not isinstance(steps, list) or len(steps) < 2:
            audit_cb({"type": "multistep_decompose_too_few_steps"})
            return None

        # Cap at 5 steps to prevent runaway plans
        steps = steps[:5]

        # Validate structure
        valid_steps = []
        for s in steps:
            if isinstance(s, dict) and "goal" in s:
                valid_steps.append({
                    "query": str(s.get("query", "")).strip(),
                    "goal": str(s["goal"]).strip(),
                })

        if len(valid_steps) < 2:
            return None

        audit_cb({
            "type": "multistep_decomposed",
            "num_steps": len(valid_steps),
            "steps": [s["goal"][:80] for s in valid_steps],
        })
        return valid_steps

    except requests.exceptions.ConnectionError:
        audit_cb({"type": "multistep_decompose_unavailable"})
        return None
    except requests.exceptions.Timeout:
        audit_cb({"type": "multistep_decompose_timeout"})
        return None
    except Exception as exc:
        audit_cb({"type": "multistep_decompose_exception", "error": str(exc)})
        return None


def _extract_json(text: str) -> Optional[dict]:
    """Extract the first JSON object from *text*, handling markdown fences."""
    # Strip markdown code fences
    cleaned = re.sub(r"```(?:json)?\s*", "", text)
    cleaned = cleaned.replace("```", "")

    # Find the first { ... } block
    start = cleaned.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(cleaned)):
        if cleaned[i] == "{":
            depth += 1
        elif cleaned[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(cleaned[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


# ---------------------------------------------------------------------------
# Step execution — run web searches and gather context per sub-step
# ---------------------------------------------------------------------------

def _execute_search_step(
    step: Dict[str, str],
    web_search_fn: Callable[..., str],
) -> Dict[str, str]:
    """Execute a single research step by running a web search.

    Returns the step dict augmented with 'findings' and 'source' keys.
    """
    query = step.get("query", "").strip()
    goal = step.get("goal", "")

    if not query:
        # Synthesis step — no search needed
        return {**step, "findings": "", "source": "synthesis"}

    t0 = time.monotonic()
    try:
        context = web_search_fn(query, max_results=3, scrape=True)
        elapsed = time.monotonic() - t0
        return {
            **step,
            "findings": context or "No results found.",
            "source": "web_search",
            "elapsed": elapsed,
        }
    except Exception as exc:
        elapsed = time.monotonic() - t0
        _log.debug("Search step failed for %r: %s", query, exc)
        return {
            **step,
            "findings": f"Search failed: {exc}",
            "source": "web_search",
            "elapsed": elapsed,
            "failed": True,
        }


# ---------------------------------------------------------------------------
# Synthesis — combine step results into a final LLM-grounded answer
# ---------------------------------------------------------------------------

# _SYNTHESIS_INSTRUCTION imported from anora_core.prompts as SYNTHESIS_INSTRUCTION
_SYNTHESIS_INSTRUCTION = SYNTHESIS_INSTRUCTION


def execute_multistep(
    text: str,
    cfg: Dict[str, Any],
    conversation: list,
    load_json_cb: Callable,
    audit_cb: Callable[[dict], None],
    response_language: str = "english",
    generate_reply_fn: Optional[Callable] = None,
    web_search_fn: Optional[Callable] = None,
    on_chunk: Optional[Callable[[str], None]] = None,
) -> Optional[str]:
    """Decompose *text* into sub-steps, execute each, and synthesise a final answer.

    Builds a ``ReasoningTrace`` with per-step status, timing, and source
    citation.  The trace is stored for later retrieval via
    ``get_last_reasoning_trace()``.

    Returns the synthesised answer string, or None if decomposition/synthesis fails
    (caller should fall back to standard single-shot flow).
    """
    overall_timeout = float(cfg.get("multistep_overall_timeout_seconds", 15))
    t0 = time.monotonic()
    trace = ReasoningTrace(query=text)

    # --- Step 0 (B5): Check procedural memory for a cached chain ---
    cached_steps = lookup_cached_chain(text, cfg)
    if cached_steps:
        audit_cb({"type": "reasoning_chain_cache_hit", "query": text[:200], "num_steps": len(cached_steps)})
        steps = cached_steps
        trace.from_cache = True
    else:
        # --- Step 1: Decompose ---
        steps = _decompose_query(text, cfg, audit_cb)
    if not steps:
        return None

    # Build initial ReasoningStep objects for the trace
    reasoning_steps: List[ReasoningStep] = []
    for i, s in enumerate(steps, 1):
        reasoning_steps.append(ReasoningStep(
            number=i,
            goal=s.get("goal", ""),
            query=s.get("query", ""),
            source="cached_chain" if trace.from_cache else "",
        ))
    trace.steps = reasoning_steps

    # --- Step 2: Execute research steps in parallel ---
    if web_search_fn is None:
        try:
            from anora_core.knowledge.web import gather_web_context
            web_search_fn = gather_web_context
        except ImportError:
            audit_cb({"type": "multistep_no_web_search"})
            return None

    research_steps = [s for s in steps if s.get("query")]
    synthesis_steps = [s for s in steps if not s.get("query")]

    # Map step dicts back to their ReasoningStep by index
    research_rs = [rs for rs in reasoning_steps if rs.query]
    synthesis_rs = [rs for rs in reasoning_steps if not rs.query]

    executed: List[Dict[str, str]] = []
    if research_steps:
        # Mark research steps as running
        for rs in research_rs:
            rs.status = "running"

        max_workers = min(len(research_steps), 3)
        with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="anora-mstep") as pool:
            futures = {
                pool.submit(_execute_search_step, step, web_search_fn): i
                for i, step in enumerate(research_steps)
            }
            results_by_idx: Dict[int, Dict[str, str]] = {}
            remaining_budget = max(0.0, overall_timeout - (time.monotonic() - t0))
            try:
                for future in as_completed(futures, timeout=remaining_budget or None):
                    idx = futures[future]
                    try:
                        result = future.result()
                        results_by_idx[idx] = result
                        # Update the corresponding ReasoningStep
                        rs = research_rs[idx]
                        rs.findings = result.get("findings", "")
                        rs.source = result.get("source", "web_search")
                        rs.elapsed_seconds = result.get("elapsed", 0.0)
                        rs.status = "failed" if result.get("failed") else "completed"
                    except Exception:
                        results_by_idx[idx] = {**research_steps[idx], "findings": "Step failed."}
                        research_rs[idx].status = "failed"
                        research_rs[idx].findings = "Step failed."
            except TimeoutError:
                _log.info("Multi-step research timed out after %.1fs; using partial results.", time.monotonic() - t0)
                # Mark timed-out steps
                for idx, rs in enumerate(research_rs):
                    if rs.status == "running":
                        rs.status = "failed"
                        rs.findings = "Timed out."

            # Preserve original order
            for i in range(len(research_steps)):
                executed.append(results_by_idx.get(i, {**research_steps[i], "findings": ""}))

    # Check overall timeout before synthesis
    if (time.monotonic() - t0) >= overall_timeout:
        _log.info("Multi-step reasoning exceeded %.1fs timeout after research; falling back.", overall_timeout)
        audit_cb({"type": "multistep_timeout", "elapsed_seconds": round(time.monotonic() - t0, 2)})
        trace.total_elapsed_seconds = time.monotonic() - t0
        _set_last_trace(trace)
        return None

    # Add synthesis goal(s) at the end
    executed.extend(synthesis_steps)
    for rs in synthesis_rs:
        rs.source = "synthesis"
        rs.status = "completed"

    # --- Step 3: Build combined context and synthesise ---
    combined_context = _SYNTHESIS_INSTRUCTION
    for i, step in enumerate(executed, 1):
        goal = step.get("goal", "")
        query = step.get("query", "")
        findings = step.get("findings", "")

        combined_context += f"\n--- Step {i}: {goal} ---\n"
        if query:
            combined_context += f"Search query: {query}\n"
        # Include source citation per step
        source = step.get("source", "")
        if source and source != "synthesis":
            combined_context += f"Source: {source}\n"
        if findings:
            combined_context += f"{findings}\n"
        else:
            combined_context += "(Synthesis step — combine above results.)\n"

    # --- Step 4: Generate final answer using the LLM with combined context ---
    if generate_reply_fn is None:
        try:
            from anora_services.ollama_service import generate_local_reply
            generate_reply_fn = generate_local_reply
        except ImportError:
            audit_cb({"type": "multistep_no_llm"})
            return None

    answer = generate_reply_fn(
        text,
        cfg,
        conversation,
        load_json_cb,
        audit_cb,
        response_language=response_language,
        web_context=combined_context,
        llm_sub_intent="comparison",  # Use comparison-style for structured synthesis
    )

    elapsed = time.monotonic() - t0
    trace.answer = answer or ""
    trace.total_elapsed_seconds = elapsed
    _set_last_trace(trace)

    audit_cb({
        "type": "multistep_complete",
        "num_steps": len(steps),
        "elapsed_seconds": round(elapsed, 2),
        "success": bool(answer),
        "trace_steps": [s.to_dict() for s in trace.steps],
    })

    # Stash chain for deferred confirmation (B5)
    if answer and cfg.get("reasoning_chain_learning_enabled", True):
        _stash_pending_chain(text, steps, audit_cb)

    return answer


# ---------------------------------------------------------------------------
# B5: Reasoning chain learning — store & reuse successful decompositions
# ---------------------------------------------------------------------------

# Pending chain waiting for confirmation (next turn with no correction).
_pending_chain: Optional[Dict[str, Any]] = None
_pending_lock = __import__("threading").Lock()

# Correction signals — if the very next user message matches, discard chain
_CORRECTION_SIGNALS = re.compile(
    r"\b(?:no|actually|wrong|incorrect|that's wrong|not true|"
    r"i meant|correction|that is wrong|pas correct|fout|verkeerd|"
    r"non|c'est faux|inexact)\b",
    re.I,
)

_CHAIN_NAME_PREFIX = "reasoning_chain::"


def _normalise_chain_key(text: str) -> str:
    """Produce a stable procedural-memory key from a query."""
    return _CHAIN_NAME_PREFIX + re.sub(r"\s+", " ", text.strip().lower())[:120]


def _stash_pending_chain(
    query: str,
    steps: List[Dict[str, str]],
    audit_cb: Callable[[dict], None],
) -> None:
    """Save a reasoning chain as pending — will be confirmed on next turn."""
    global _pending_chain
    with _pending_lock:
        _pending_chain = {
            "query": query,
            "steps": steps,
            "stashed_at": time.time(),
        }
    audit_cb({"type": "reasoning_chain_stashed", "query": query[:200]})


def has_pending_reasoning_chain() -> bool:
    """Return True if a chain is awaiting confirmation."""
    with _pending_lock:
        return _pending_chain is not None


def discard_pending_reasoning_chain() -> None:
    """Discard the pending chain (user corrected the answer)."""
    global _pending_chain
    with _pending_lock:
        _pending_chain = None


def confirm_pending_reasoning_chain() -> None:
    """Persist the pending chain to procedural memory.

    Called when the next user message does NOT contain correction signals.
    """
    global _pending_chain
    with _pending_lock:
        chain = _pending_chain
        _pending_chain = None

    if not chain:
        return

    try:
        from anora_core.memory.store import procedural_set
        key = _normalise_chain_key(chain["query"])
        step_descriptions = [
            f"[{s.get('query', '')}] {s.get('goal', '')}" for s in chain["steps"]
        ]
        procedural_set(
            name=key,
            description=chain["query"][:300],
            steps=step_descriptions,
            source="reasoning_chain",
            triggered_by="auto_confirm",
        )
        _log.info("Reasoning chain persisted: %s (%d steps)", key[:60], len(step_descriptions))
    except Exception as exc:
        _log.debug("Failed to persist reasoning chain: %s", exc)


def is_correction(text: str) -> bool:
    """Return True if *text* looks like the user is correcting a previous answer."""
    return bool(_CORRECTION_SIGNALS.search((text or "").strip()))


def lookup_cached_chain(
    text: str,
    cfg: Dict[str, Any],
) -> Optional[List[Dict[str, str]]]:
    """Check procedural memory for a previously-successful reasoning chain.

    Returns the cached step list (compatible with ``_decompose_query`` output)
    or None if nothing matches.
    """
    if not cfg.get("reasoning_chain_learning_enabled", True):
        return None

    try:
        from anora_core.memory.store import procedural_search, procedural_get

        # Try exact-key lookup first
        exact = procedural_get(_normalise_chain_key(text))
        if exact and exact.get("source") == "reasoning_chain":
            return _chain_steps_from_proc(exact)

        # Fall back to keyword search over stored chains
        hits = procedural_search(text, limit=3)
        for hit in hits:
            if hit.get("source") != "reasoning_chain":
                continue
            # Require reasonable overlap between the stored description and query
            if _query_similarity(text, hit.get("description", "")) >= 0.5:
                return _chain_steps_from_proc(hit)
    except Exception as exc:
        _log.debug("Procedural chain lookup failed: %s", exc)

    return None


def _chain_steps_from_proc(proc: Dict[str, Any]) -> Optional[List[Dict[str, str]]]:
    """Convert a procedural entry back into decomposition steps."""
    raw_steps = proc.get("steps", [])
    if not raw_steps or len(raw_steps) < 2:
        return None
    parsed = []
    for s in raw_steps:
        # Format stored as "[query] goal"
        m = re.match(r"^\[([^\]]*)\]\s*(.+)$", s)
        if m:
            parsed.append({"query": m.group(1).strip(), "goal": m.group(2).strip()})
        else:
            parsed.append({"query": "", "goal": s.strip()})
    return parsed if len(parsed) >= 2 else None


def _query_similarity(a_text: str, b_text: str) -> float:
    """Cheap token-overlap similarity (Jaccard) between two strings."""
    a_toks = set(re.findall(r"\w{3,}", a_text.lower()))
    b_toks = set(re.findall(r"\w{3,}", b_text.lower()))
    if not a_toks or not b_toks:
        return 0.0
    return len(a_toks & b_toks) / len(a_toks | b_toks)
