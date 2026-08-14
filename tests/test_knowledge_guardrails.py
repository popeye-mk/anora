"""
Tests for Knowledge Guardrails (Step 3.2)
==========================================

10 tests verifying:
- Source confidence scoring (match_score × recency_weight × source_reliability)
- Stale result detection and note appending
- KB fallback chain (no KB → web search → "I don't know")
- Prompt guardrail enforcement
"""

from __future__ import annotations

import time
from datetime import datetime, timezone, timedelta

import pytest

from anora_core.knowledge.source_scoring import (
    SourceConfidence,
    compute_source_confidence,
    is_stale_result,
    STALE_NOTES,
    NO_KB_MATCH_MESSAGES,
    _compute_recency_weight,
)
from anora_core.knowledge.guardrails import (
    GuardrailResult,
    KBResult,
    apply_knowledge_guardrails,
    build_kb_fallback_answer,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(**overrides):
    """Build a minimal config dict for testing."""
    base = {
        "strict_factual_mode": True,
        "knowledge_guardrails_enabled": True,
        "internet_fallback_enabled": True,
        "kb_fresh_days": 30,
        "kb_stale_days": 365,
        "kb_min_source_confidence": 0.15,
        "no_answer_phrase": "I don't have reliable information on that.",
    }
    base.update(overrides)
    return base


def _recent_iso() -> str:
    """Return an ISO timestamp from 5 days ago (fresh)."""
    dt = datetime.now(timezone.utc) - timedelta(days=5)
    return dt.isoformat()


def _old_iso() -> str:
    """Return an ISO timestamp from 2 years ago (stale)."""
    dt = datetime.now(timezone.utc) - timedelta(days=730)
    return dt.isoformat()


def _medium_iso() -> str:
    """Return an ISO timestamp from 6 months ago (not stale, not fresh)."""
    dt = datetime.now(timezone.utc) - timedelta(days=180)
    return dt.isoformat()


# ===================================================================
# TEST 1: Source confidence — fresh official Belgian source scores high
# ===================================================================

def test_source_confidence_fresh_official_source():
    """A fresh result from belgium.be with high match score should have
    a high composite confidence."""
    sc = compute_source_confidence(
        match_score=0.9,
        updated_at=_recent_iso(),
        source_url="https://www.belgium.be/en/taxes",
        cfg=_cfg(),
        language="english",
    )
    assert isinstance(sc, SourceConfidence)
    assert sc.match_score == 0.9
    assert sc.recency_weight == 1.0  # fresh (< 30 days)
    assert sc.source_reliability >= 0.90  # belgium.be is trusted
    assert sc.composite_score >= 0.80  # 0.9 * 1.0 * 0.95 ≈ 0.855
    assert sc.is_stale is False
    assert sc.stale_note == ""


# ===================================================================
# TEST 2: Source confidence — stale result gets low recency weight
# ===================================================================

def test_source_confidence_stale_result():
    """A result older than 1 year should have low recency weight and
    be flagged as stale."""
    sc = compute_source_confidence(
        match_score=0.8,
        updated_at=_old_iso(),
        source_url="https://www.belgium.be/en/taxes",
        cfg=_cfg(),
        language="english",
    )
    assert sc.recency_weight <= 0.5  # very old → low recency
    assert sc.is_stale is True
    assert "outdated" in sc.stale_note.lower()


# ===================================================================
# TEST 3: Source confidence — unknown source gets default reliability
# ===================================================================

def test_source_confidence_unknown_source():
    """A result from an unknown domain should get default reliability (0.5)."""
    sc = compute_source_confidence(
        match_score=0.7,
        updated_at=_recent_iso(),
        source_url="https://random-blog.example.com/article",
        cfg=_cfg(),
        language="english",
    )
    assert sc.source_reliability <= 0.55  # default or low
    # Composite should be lower than official source
    assert sc.composite_score < 0.7  # 0.7 * 1.0 * 0.5 = 0.35


# ===================================================================
# TEST 4: Source confidence — no timestamp gets neutral recency
# ===================================================================

def test_source_confidence_no_timestamp():
    """When no timestamp is provided, recency weight should be neutral (0.6)."""
    sc = compute_source_confidence(
        match_score=0.8,
        updated_at=None,
        source_url="https://www.belgium.be/en/taxes",
        cfg=_cfg(),
        language="english",
    )
    assert sc.recency_weight == 0.6
    assert sc.is_stale is False


# ===================================================================
# TEST 5: Guardrails — no KB results triggers fallback to "I don't know"
# ===================================================================

def test_knowledge_guardrail_no_kb_results_no_web():
    """When no KB results are found and web search returns nothing,
    the guardrail should return 'I don't know'."""
    cfg = _cfg()
    result = apply_knowledge_guardrails(
        answer="Some LLM-generated answer",
        query="What is the capital of Mars?",
        cfg=cfg,
        kb_results=[],
        language="english",
        web_search_fn=lambda q: None,  # web search returns nothing
    )
    assert isinstance(result, GuardrailResult)
    assert result.was_modified is True
    assert result.action == "no_answer"
    assert "reliable" in result.final_answer.lower() or "don't" in result.final_answer.lower()


# ===================================================================
# TEST 6: Guardrails — no KB results but web search provides answer
# ===================================================================

def test_knowledge_guardrail_no_kb_web_fallback():
    """When no KB results are found but web search returns a good answer,
    the guardrail should use the web answer."""
    web_answer = "Mars is the fourth planet from the Sun in our solar system."

    result = apply_knowledge_guardrails(
        answer="Some LLM-generated answer",
        query="What is Mars?",
        cfg=_cfg(),
        kb_results=[],
        language="english",
        web_search_fn=lambda q: web_answer,
    )
    assert result.was_modified is True
    assert result.action == "web_fallback"
    assert result.final_answer == web_answer


# ===================================================================
# TEST 7: Guardrails — stale KB result appends staleness note
# ===================================================================

def test_knowledge_guardrail_stale_result_note():
    """When the best KB result is stale (> 1 year old), the guardrail
    should append a staleness note to the answer."""
    kb = [KBResult(
        text="Belgian tax deadline is June 30.",
        match_score=0.85,
        updated_at=_old_iso(),
        source_url="https://www.belgium.be/en/taxes",
        source_label="belgium-kb",
    )]

    result = apply_knowledge_guardrails(
        answer="The Belgian tax deadline is June 30.",
        query="When is the Belgian tax deadline?",
        cfg=_cfg(),
        kb_results=kb,
        language="english",
    )
    assert result.was_modified is True
    assert result.action == "stale_note"
    assert "outdated" in result.final_answer.lower() or "may be" in result.final_answer.lower()
    # Original answer should still be present
    assert "June 30" in result.final_answer


# ===================================================================
# TEST 8: Guardrails — fresh high-confidence result passes through
# ===================================================================

def test_knowledge_guardrail_fresh_result_passes():
    """A fresh, high-confidence KB result should pass through unchanged."""
    kb = [KBResult(
        text="Belgian public holidays include July 21 (National Day).",
        match_score=0.9,
        updated_at=_recent_iso(),
        source_url="https://www.belgium.be/en/holidays",
        source_label="belgium-kb",
    )]

    result = apply_knowledge_guardrails(
        answer="Belgian public holidays include July 21 (National Day).",
        query="What are Belgian public holidays?",
        cfg=_cfg(),
        kb_results=kb,
        language="english",
    )
    assert result.was_modified is False
    assert result.action == "pass"
    assert result.final_answer == "Belgian public holidays include July 21 (National Day)."
    assert result.best_score > 0.5


# ===================================================================
# TEST 9: KB fallback — web search disabled returns "I don't know"
# ===================================================================

def test_kb_fallback_web_disabled():
    """When web search is disabled, the fallback should return the
    no_answer_phrase from config."""
    cfg = _cfg(internet_fallback_enabled=False)
    answer = build_kb_fallback_answer(
        query="What is quantum computing?",
        cfg=cfg,
        language="english",
        web_search_fn=lambda q: "Quantum computing uses qubits.",
    )
    # Web search should NOT be called because internet_fallback_enabled=False
    assert "reliable" in answer.lower() or "don't" in answer.lower()


# ===================================================================
# TEST 10: KB fallback — trilingual "I don't know" messages
# ===================================================================

def test_kb_fallback_trilingual():
    """The fallback 'I don't know' message should be in the correct language."""
    cfg = _cfg(internet_fallback_enabled=False)

    # English
    en = build_kb_fallback_answer("test", cfg, "english")
    assert "reliable" in en.lower() or "don't" in en.lower()

    # Dutch
    nl = build_kb_fallback_answer("test", cfg, "dutch")
    assert "betrouwbare" in nl.lower() or "niet" in nl.lower()

    # French
    fr = build_kb_fallback_answer("test", cfg, "french")
    assert "fiable" in fr.lower() or "pas" in fr.lower()
