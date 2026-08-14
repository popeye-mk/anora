"""
Anora Confidence Scoring Module
===============================

Answer quality / confidence scoring for LLM-generated replies.

Public API:
- clamp_confidence(value, default)
- extract_confidence_from_text(raw)
- heuristic_confidence_fallback(answer)
- score_generated_reply_confidence(question, answer, cfg, ...)
- verify_answer_against_sources(answer, sources) -> VerifiedAnswer
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple

import requests

from anora_core.prompts import CONFIDENCE_SYSTEM


def clamp_confidence(value: Any, default: float = 0.5) -> float:
    """Return a bounded confidence score in [0.0, 1.0]."""
    try:
        parsed = float(value)
    except Exception:
        return default
    if parsed < 0.0:
        return 0.0
    if parsed > 1.0:
        return 1.0
    return parsed


def extract_confidence_from_text(raw: str) -> Optional[float]:
    """Parse a confidence float from JSON or plain numeric text."""
    text = (raw or "").strip()
    if not text:
        return None

    # 1) Direct JSON parse
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict) and "confidence" in parsed:
            return clamp_confidence(parsed.get("confidence"), default=0.5)
        if isinstance(parsed, (int, float)):
            return clamp_confidence(parsed, default=0.5)
    except Exception:
        pass

    # 2) Extract first JSON object from noisy text
    match = re.search(r"\{[\s\S]*\}", text)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict) and "confidence" in parsed:
                return clamp_confidence(parsed.get("confidence"), default=0.5)
        except Exception:
            pass

    # 3) Fallback: first number in the string
    num_match = re.search(r"-?\d+(?:\.\d+)?", text)
    if num_match:
        try:
            return clamp_confidence(float(num_match.group(0)), default=0.5)
        except Exception:
            return None

    return None


def heuristic_confidence_fallback(answer: str) -> float:
    """Cheap fallback confidence when self-rating call fails."""
    lowered = (answer or "").strip().lower()
    if not lowered:
        return 0.2
    uncertainty_markers = (
        "i'm not sure", "i am not sure", "not sure", "i think", "maybe", "might", "possibly",
        "uncertain", "cannot confirm", "can't confirm",
    )
    if any(marker in lowered for marker in uncertainty_markers):
        return 0.35
    if len(lowered) < 40:
        return 0.55
    return 0.7


def score_generated_reply_confidence(
    question: str,
    answer: str,
    cfg: dict,
    resolve_language_name_fn,
    current_response_language_fn,
    audit_fn=None,
    response_language: Optional[str] = None,
    had_web_context: bool = False,
) -> float:
    """Have the local model self-rate answer confidence on a 0.0-1.0 scale."""
    if not cfg.get("answer_confidence_scoring_enabled", True):
        return 1.0
    if not cfg.get("local_llm_enabled", False):
        return heuristic_confidence_fallback(answer)

    model_name = str(cfg.get("ollama_fast_model", "")).strip() or str(cfg.get("ollama_model", "llama3.2:3b")).strip()
    timeout_s = max(4, min(20, int(cfg.get("ollama_timeout_seconds", 120))))
    lang = resolve_language_name_fn(response_language or current_response_language_fn()) or "english"

    system_prompt = CONFIDENCE_SYSTEM
    user_prompt = (
        f"Language: {lang}\n"
        f"Used_live_web_context: {'yes' if had_web_context else 'no'}\n"
        "Question:\n"
        f"{(question or '').strip()}\n\n"
        "Answer:\n"
        f"{(answer or '').strip()}\n"
    )

    try:
        response = requests.post(
            cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat"),
            json={
                "model": model_name,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "options": {
                    "temperature": 0.0,
                    "top_p": 0.9,
                    "num_ctx": 2048,
                    "num_predict": 64,
                },
            },
            timeout=timeout_s,
        )
        if response.status_code == 200:
            raw = str(response.json().get("message", {}).get("content", "") or "").strip()
            parsed = extract_confidence_from_text(raw)
            if parsed is not None:
                return parsed
    except Exception:
        pass

    return heuristic_confidence_fallback(answer)


def generate_clarification_question(
    question: str,
    draft_answer: str,
    cfg: dict,
    resolve_language_name_fn=None,
    current_response_language_fn=None,
    response_language: str | None = None,
) -> str | None:
    """Ask the LLM to produce a clarifying question for a low-confidence answer.

    Returns the clarification string, or ``None`` if the LLM is unavailable
    or fails (caller should fall back to the static "I'm not sure" prefix).
    """
    from anora_core.prompts import (
        CONFIDENCE_CLARIFICATION_SYSTEM,
        CONFIDENCE_CLARIFICATION_USER_TEMPLATE,
    )

    if not cfg.get("local_llm_enabled", False):
        return None

    model_name = (
        str(cfg.get("ollama_fast_model", "")).strip()
        or str(cfg.get("ollama_model", "llama3.2:3b")).strip()
    )
    timeout_s = max(4, min(20, int(cfg.get("ollama_timeout_seconds", 120))))

    user_prompt = CONFIDENCE_CLARIFICATION_USER_TEMPLATE.format(
        question=(question or "").strip(),
        draft_answer=(draft_answer or "").strip(),
    )

    try:
        response = requests.post(
            cfg.get("ollama_url", "http://127.0.0.1:11434/api/chat"),
            json={
                "model": model_name,
                "messages": [
                    {"role": "system", "content": CONFIDENCE_CLARIFICATION_SYSTEM},
                    {"role": "user", "content": user_prompt},
                ],
                "stream": False,
                "options": {
                    "temperature": 0.7,
                    "top_p": 0.9,
                    "num_ctx": 2048,
                    "num_predict": 128,
                },
            },
            timeout=timeout_s,
        )
        if response.status_code == 200:
            raw = str(
                response.json().get("message", {}).get("content", "") or ""
            ).strip()
            if raw:
                return raw
    except Exception:
        pass

    return None


# ---------------------------------------------------------------------------
# Composite knowledge confidence scoring  (Step 1.2)
# ---------------------------------------------------------------------------

# Localised "not fully certain" notes (internal — prepended to answer text)
KNOWLEDGE_UNCERTAIN_NOTES: dict[str, str] = {
    "english": "I'm not fully certain about this.",
    "dutch": "Ik ben hier niet helemaal zeker van.",
    "french": "Je ne suis pas tout à fait certain(e) de cela.",
}

# Localised clarification requests
KNOWLEDGE_CLARIFICATION_REQUESTS: dict[str, str] = {
    "english": "I don't have enough context to answer confidently. Could you provide more details?",
    "dutch": "Ik heb niet genoeg context om zeker te antwoorden. Kun je meer details geven?",
    "french": "Je n'ai pas assez de contexte pour répondre avec certitude. Pourriez-vous donner plus de détails ?",
}

# Localised conflicting-sources message template
KNOWLEDGE_CONFLICTING_SOURCES: dict[str, str] = {
    "english": "I found conflicting information on this topic. {side_a} However, {side_b} I'd recommend verifying this yourself.",
    "dutch": "Ik heb tegenstrijdige informatie gevonden over dit onderwerp. {side_a} Echter, {side_b} Ik raad aan dit zelf te verifiëren.",
    "french": "J'ai trouvé des informations contradictoires sur ce sujet. {side_a} Cependant, {side_b} Je vous recommande de vérifier par vous-même.",
}


def compute_composite_confidence(
    *,
    kb_match_score: float = 0.0,
    source_count: int = 0,
    has_contradiction: bool = False,
    llm_self_score: float = 0.5,
) -> float:
    """Compute a composite confidence score (0.0–1.0) for a knowledge answer.

    The score blends three signals:
    - **KB match quality** (0.0–1.0): how well the answer matched a KB entry.
      Normalised from the Belgium KB scoring scale (0–100 → 0.0–1.0).
    - **Source count**: more independent sources increase confidence.
    - **Contradiction check**: if conflicting sources are detected, confidence
      is penalised heavily.

    The LLM self-rated confidence is used as a baseline that the other
    signals adjust.

    Formula:
        base = llm_self_score * 0.4 + kb_quality * 0.3 + source_bonus * 0.3
        if contradiction: base *= 0.5

    Parameters
    ----------
    kb_match_score : float
        KB match quality in [0.0, 1.0].  Pass 0.0 if no KB match.
    source_count : int
        Number of independent sources that contributed to the answer
        (KB, web, memory, etc.).
    has_contradiction : bool
        Whether conflicting information was detected among sources.
    llm_self_score : float
        The LLM's self-rated confidence (from ``score_generated_reply_confidence``).

    Returns
    -------
    float
        Composite confidence in [0.0, 1.0].
    """
    # Clamp inputs
    kb_quality = max(0.0, min(1.0, kb_match_score))
    llm_score = max(0.0, min(1.0, llm_self_score))

    # Source bonus: 0 sources → 0.0, 1 → 0.5, 2 → 0.75, 3+ → 1.0
    if source_count <= 0:
        source_bonus = 0.0
    elif source_count == 1:
        source_bonus = 0.5
    elif source_count == 2:
        source_bonus = 0.75
    else:
        source_bonus = 1.0

    # Weighted blend
    composite = llm_score * 0.4 + kb_quality * 0.3 + source_bonus * 0.3

    # Contradiction penalty
    if has_contradiction:
        composite *= 0.5

    return max(0.0, min(1.0, round(composite, 4)))


def detect_source_contradiction(sources: list[dict]) -> tuple[bool, str, str]:
    """Detect whether sources contain contradictory information.

    Uses a simple heuristic: if two source texts share significant topic
    overlap but contain negation markers relative to each other, flag as
    contradictory.

    Parameters
    ----------
    sources : list[dict]
        Source dicts with ``text``, ``content``, ``value``, or ``snippet`` keys.

    Returns
    -------
    tuple[bool, str, str]
        ``(has_contradiction, side_a_text, side_b_text)``
        If no contradiction, side_a and side_b are empty strings.
    """
    if len(sources) < 2:
        return False, "", ""

    # Extract text from each source
    texts: list[str] = []
    for src in sources:
        if isinstance(src, str):
            texts.append(src)
            continue
        for key in ("text", "content", "value", "snippet", "answer"):
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                texts.append(val.strip())
                break

    if len(texts) < 2:
        return False, "", ""

    # Simple negation-based contradiction detection
    _NEGATION_MARKERS = {
        "not", "no", "never", "neither", "nor", "isn't", "aren't",
        "wasn't", "weren't", "won't", "don't", "doesn't", "didn't",
        "can't", "cannot", "shouldn't", "wouldn't", "couldn't",
        "false", "incorrect", "wrong", "untrue",
        "niet", "geen", "nooit",  # Dutch
        "ne", "pas", "jamais", "aucun",  # French
    }

    for i in range(len(texts)):
        words_i = set(texts[i].lower().split())
        for j in range(i + 1, len(texts)):
            words_j = set(texts[j].lower().split())
            # Check topic overlap (at least 3 shared content words)
            shared = words_i & words_j
            content_shared = {w for w in shared if len(w) > 3}
            if len(content_shared) < 3:
                continue
            # Check if one has negation markers the other doesn't
            neg_i = words_i & _NEGATION_MARKERS
            neg_j = words_j & _NEGATION_MARKERS
            if neg_i != neg_j and (neg_i or neg_j):
                return True, texts[i], texts[j]

    return False, "", ""


# ---------------------------------------------------------------------------
# Answer verification against sources  (Milestone 3B.1)
# ---------------------------------------------------------------------------

@dataclass
class VerifiedAnswer:
    """Result of verifying an LLM answer against its source material."""

    original_answer: str
    """The raw LLM-generated answer."""

    verified_answer: str
    """The answer after stripping or flagging unsupported claims."""

    supported_claims: List[str] = field(default_factory=list)
    """Claims that were found in at least one source."""

    unsupported_claims: List[str] = field(default_factory=list)
    """Claims that could not be matched against any source."""

    confidence_modifier: float = 0.0
    """Adjustment to apply to the confidence score (-1.0 to +0.2)."""

    is_fully_supported: bool = True
    """True when every extracted claim has source backing."""


# Regex patterns for splitting an answer into individual claim sentences.
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")

# Trivial / filler sentences that should not count as claims.
_FILLER_PATTERNS = re.compile(
    r"^("
    r"(sure|okay|of course|great question|certainly|here'?s?|let me)[,!.]?"
    r"|i('?m| am) (happy|glad) to help"
    r"|that'?s? a (good|great|interesting) question"
    r"|here (is|are) (what|some|the)"
    r"|in (summary|conclusion|short)"
    r"|hope (this|that) helps"
    r"|let me know if"
    r"|feel free to"
    r"|you'?re welcome"
    r").*$",
    re.I,
)

# Minimum token count for a sentence to be considered a substantive claim.
_MIN_CLAIM_TOKENS = 4

# Threshold: what fraction of claim tokens must appear in sources to
# consider the claim "supported".
_SUPPORT_TOKEN_RATIO = 0.40

# Numeric pattern for extracting numbers that should match exactly.
_NUMBER_RE = re.compile(r"\b\d[\d,.]*\b")


def _normalise_for_comparison(text: str) -> str:
    """Lowercase, strip punctuation (except digits), collapse whitespace."""
    lowered = text.lower()
    lowered = re.sub(r"[^a-z0-9\s]", " ", lowered)
    return re.sub(r"\s+", " ", lowered).strip()


def _extract_claims(answer: str) -> List[str]:
    """Split an answer into individual claim sentences.

    Filters out filler / salutation sentences and very short fragments.
    """
    sentences = _SENTENCE_SPLIT.split(answer.strip())
    claims: List[str] = []
    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue
        if _FILLER_PATTERNS.match(sent):
            continue
        tokens = sent.split()
        if len(tokens) < _MIN_CLAIM_TOKENS:
            continue
        claims.append(sent)
    return claims


def _build_source_blob(sources: List[Dict[str, Any]]) -> str:
    """Concatenate all source texts into a single normalised search blob."""
    parts: List[str] = []
    for src in sources:
        # Support various source shapes:
        #   {"text": "..."}, {"content": "..."}, {"value": "..."},
        #   {"snippet": "..."}, plain str, {"key": ..., "value": ...}
        if isinstance(src, str):
            parts.append(src)
            continue
        for key in ("text", "content", "value", "snippet", "summary", "answer"):
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
        # Also include the source key / title if present
        for key in ("key", "title", "url"):
            val = src.get(key)
            if isinstance(val, str) and val.strip():
                parts.append(val)
    return _normalise_for_comparison(" ".join(parts))


def _extract_source_tokens(source_blob: str) -> Set[str]:
    """Build a set of meaningful tokens from the source blob."""
    # Simple tokenisation; stop-word removal is intentionally skipped
    # so that specific factual tokens (names, numbers, places) match.
    return set(source_blob.split())


def _claim_is_supported(
    claim: str,
    source_blob: str,
    source_tokens: Set[str],
) -> bool:
    """Check whether a claim has sufficient backing in the sources.

    Uses two complementary strategies:
    1. Token overlap ratio — what fraction of claim tokens appear in sources.
    2. Number verification — any number in the claim must appear in sources.
    """
    norm_claim = _normalise_for_comparison(claim)
    claim_tokens = [t for t in norm_claim.split() if len(t) > 1]

    if not claim_tokens:
        return True  # trivial claim

    # --- Number check: exact numeric values must be present ----------------
    numbers_in_claim = _NUMBER_RE.findall(claim)
    for num in numbers_in_claim:
        # Compare with multiple formats: raw, no-separator, space-separated
        num_plain = num.replace(",", "").replace(".", "")
        num_spaced = num.replace(",", " ").replace(".", " ")
        if not (num in source_blob or num_plain in source_blob
                or num_spaced in source_blob):
            return False

    # --- Token overlap ratio -----------------------------------------------
    matched = sum(1 for t in claim_tokens if t in source_tokens)
    ratio = matched / len(claim_tokens)
    return ratio >= _SUPPORT_TOKEN_RATIO


def _flag_unsupported_sentence(sentence: str) -> str:
    """Wrap an unsupported sentence with a disclaimer marker."""
    return f"[unverified] {sentence}"


def verify_answer_against_sources(
    answer: str,
    sources: List[Dict[str, Any]],
    *,
    strip_unsupported: bool = False,
) -> VerifiedAnswer:
    """Verify an LLM-generated answer against the provided sources.

    Parameters
    ----------
    answer:
        The raw LLM-generated answer text.
    sources:
        A list of source dicts (web snippets, KB entries, memory facts).
        Each dict may contain ``text``, ``content``, ``value``, ``snippet``,
        or be a plain ``str``.
    strip_unsupported:
        If ``True``, unsupported claims are removed from the verified answer.
        If ``False`` (default), they are flagged with ``[unverified]``.

    Returns
    -------
    VerifiedAnswer
        Detailed verification result with supported / unsupported claims,
        the cleaned answer, and a confidence modifier.
    """
    if not answer or not answer.strip():
        return VerifiedAnswer(
            original_answer=answer or "",
            verified_answer=answer or "",
            is_fully_supported=True,
        )

    claims = _extract_claims(answer)

    # No substantive claims → nothing to verify
    if not claims:
        return VerifiedAnswer(
            original_answer=answer,
            verified_answer=answer,
            is_fully_supported=True,
        )

    # No sources → everything is unsupported
    if not sources:
        return VerifiedAnswer(
            original_answer=answer,
            verified_answer=answer,
            supported_claims=[],
            unsupported_claims=claims,
            confidence_modifier=-0.3,
            is_fully_supported=False,
        )

    source_blob = _build_source_blob(sources)
    source_tokens = _extract_source_tokens(source_blob)

    supported: List[str] = []
    unsupported: List[str] = []

    for claim in claims:
        if _claim_is_supported(claim, source_blob, source_tokens):
            supported.append(claim)
        else:
            unsupported.append(claim)

    # Build the verified answer text
    if unsupported:
        if strip_unsupported:
            # Keep only supported claims, preserve non-claim filler
            unsupported_norm = {_normalise_for_comparison(c) for c in unsupported}
            output_sentences: List[str] = []
            for sent in _SENTENCE_SPLIT.split(answer.strip()):
                sent = sent.strip()
                if not sent:
                    continue
                if _normalise_for_comparison(sent) in unsupported_norm:
                    continue
                output_sentences.append(sent)
            verified_text = " ".join(output_sentences) if output_sentences else answer
        else:
            # Flag unsupported claims inline
            unsupported_norm = {_normalise_for_comparison(c) for c in unsupported}
            output_sentences = []
            for sent in _SENTENCE_SPLIT.split(answer.strip()):
                sent = sent.strip()
                if not sent:
                    continue
                if _normalise_for_comparison(sent) in unsupported_norm:
                    output_sentences.append(_flag_unsupported_sentence(sent))
                else:
                    output_sentences.append(sent)
            verified_text = " ".join(output_sentences)
    else:
        verified_text = answer

    # Confidence modifier: penalise proportionally to unsupported fraction
    total = len(supported) + len(unsupported)
    unsupported_ratio = len(unsupported) / total if total else 0.0
    if unsupported_ratio == 0.0:
        conf_mod = 0.1  # small boost for fully supported
    elif unsupported_ratio <= 0.25:
        conf_mod = -0.1
    elif unsupported_ratio <= 0.5:
        conf_mod = -0.2
    else:
        conf_mod = -0.4

    return VerifiedAnswer(
        original_answer=answer,
        verified_answer=verified_text,
        supported_claims=supported,
        unsupported_claims=unsupported,
        confidence_modifier=conf_mod,
        is_fully_supported=len(unsupported) == 0,
    )


# ============================================================================
# ANSWER FEEDBACK LOOP (3C.2)
# ============================================================================

_FEEDBACK_FILE_KEY = "answer_feedback_file"
_FEEDBACK_DEFAULT_PATH = "data/memory/answer_feedback.json"
_BOOST_THRESHOLD = 5        # accepted answers needed before boosting
_BOOST_AMOUNT = 0.10        # confidence boost per qualifying topic


@dataclass
class FeedbackRecord:
    """Single feedback event for an answer."""
    topic: str
    accepted: bool
    confidence: float
    timestamp: str


def _load_feedback() -> Dict[str, Any]:
    """Load the feedback store from disk."""
    from anora import CFG as GLOBAL_CFG, load_json
    path = GLOBAL_CFG.get(_FEEDBACK_FILE_KEY, _FEEDBACK_DEFAULT_PATH)
    return load_json(path, {"topics": {}})


def _save_feedback(data: Dict[str, Any]) -> None:
    """Persist the feedback store to disk."""
    from anora import CFG as GLOBAL_CFG, save_json
    path = GLOBAL_CFG.get(_FEEDBACK_FILE_KEY, _FEEDBACK_DEFAULT_PATH)
    save_json(path, data)


def _extract_topic(query: str) -> str:
    """Derive a normalised topic key from a user query."""
    from anora_core.knowledge.query import extract_subject_from_prompt
    topic = extract_subject_from_prompt(query or "").strip().lower()
    return topic if topic else (query or "").strip().lower()[:80]


def record_answer_feedback(
    query: str,
    answer: str,
    accepted: bool,
) -> FeedbackRecord:
    """Record whether the user accepted or rejected an answer.

    Stores the event in episodic memory and updates the per-topic
    feedback tally.  When a topic accumulates ``_BOOST_THRESHOLD``
    or more accepted answers the confidence boost becomes available
    via ``get_topic_confidence_boost()``.

    Args:
        query: The user's original question.
        answer: The assistant's response.
        accepted: ``True`` if the user continued (accepted), ``False``
            if the user corrected or re-asked (rejected).

    Returns:
        The ``FeedbackRecord`` that was persisted.
    """
    from anora import audit, now_ts
    from anora_core.memory.episodic_store import episodic_add

    topic = _extract_topic(query)
    ts = now_ts()

    # --- Episodic memory entry ---
    event_type = "answer_accepted" if accepted else "answer_rejected"
    conf = clamp_confidence(
        heuristic_confidence_fallback(answer), default=0.5,
    )
    episodic_add(
        event_type,
        f"{'Accepted' if accepted else 'Rejected'} answer on topic: {topic}",
        details={
            "topic": topic,
            "confidence": round(conf, 3),
            "query_preview": (query or "")[:120],
            "answer_preview": (answer or "")[:120],
        },
        tags=[topic, event_type],
        triggered_by="answer_feedback",
    )

    # --- Per-topic tally ---
    store = _load_feedback()
    topics = store.setdefault("topics", {})
    entry = topics.setdefault(topic, {"accepted": 0, "rejected": 0})
    if accepted:
        entry["accepted"] = entry.get("accepted", 0) + 1
    else:
        entry["rejected"] = entry.get("rejected", 0) + 1
    entry["last_feedback"] = ts
    _save_feedback(store)

    audit({
        "type": "answer_feedback",
        "topic": topic,
        "accepted": accepted,
        "accepted_total": entry["accepted"],
        "rejected_total": entry["rejected"],
    })

    return FeedbackRecord(
        topic=topic,
        accepted=accepted,
        confidence=round(conf, 3),
        timestamp=ts,
    )


def get_topic_confidence_boost(topic: str) -> float:
    """Return the confidence boost earned for *topic*.

    Returns ``_BOOST_AMOUNT`` (0.10) if the topic has at least
    ``_BOOST_THRESHOLD`` accepted answers, otherwise ``0.0``.
    """
    normalised = topic.strip().lower() if topic else ""
    if not normalised:
        return 0.0

    store = _load_feedback()
    entry = store.get("topics", {}).get(normalised)
    if not entry:
        return 0.0

    if entry.get("accepted", 0) >= _BOOST_THRESHOLD:
        return _BOOST_AMOUNT
    return 0.0
