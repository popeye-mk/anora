"""Step 1.1 — ConfidenceGuard verification tests.

5 LOW-CONFIDENCE path tests:
  - Questions with no memory context and no KB match
  - Questions with ambiguous or conflicting intent
  - Verify Anora asks the user for clarification instead of guessing

5 HALLUCINATION-RISK path tests:
  - Questions about specific Belgian facts Anora cannot verify
  - Questions about people or events not in KB
  - Verify Anora says "I don't know" or asks for clarification
"""

from __future__ import annotations

import pytest

from anora_core.self_evolving.confidence_guard import (
    ConfidenceGuard,
    ConfidenceResult,
)
from anora_core.runtime.post_dispatch import finalize_response
from anora_core.knowledge.web import CommandResult


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_guard(threshold: float = 0.3, language: str = "en") -> ConfidenceGuard:
    """Create a ConfidenceGuard with logging disabled for tests."""
    return ConfidenceGuard(threshold=threshold, log_failures=False, language=language)


def _finalize_with_guard(
    answer: str,
    query: str,
    retrieved_context: list[str] | None = None,
    language: str = "en",
    confidence_guard_enabled: bool = True,
) -> CommandResult:
    """Run finalize_response with ConfidenceGuard enabled and given context.

    This exercises the real K5.2 wiring path in post_dispatch.
    """
    cfg = {
        "confidence_guard_enabled": confidence_guard_enabled,
        "confidence_guard_threshold": 0.3,
        "answer_enrichment_enabled": False,
        "quality_tracker_enabled": False,
    }
    enrichment_context = {}
    if retrieved_context is not None:
        enrichment_context["retrieved_context"] = retrieved_context

    result = CommandResult(True, answer, agent_id="knowledge")
    return finalize_response(
        result=result,
        text=query,
        intent="question",
        response_language=language,
        last_bot_reply=[""],
        resolve_language_name_fn=lambda lang: {"en": "english", "nl": "dutch", "fr": "french"}.get(lang, "english"),
        cfg=cfg,
        enrichment_context=enrichment_context if enrichment_context else None,
    )


# ===========================================================================
# LOW-CONFIDENCE PATH TESTS (5 tests)
# ===========================================================================


class TestLowConfidenceNoContext:
    """LC-1: Question with zero retrieved context → guard blocks answer."""

    def test_no_context_blocks_llm_answer(self):
        """When no context is retrieved at all, the guard must block the
        LLM-generated answer and return an honest fallback."""
        guard = _make_guard()
        result = guard.check(
            query="What is the population of Leuven?",
            answer="The population of Leuven is approximately 102,000.",
            retrieved_context=[],
            language="en",
        )
        assert not result.is_grounded, "Answer with no context must be ungrounded"
        assert result.score == 0.0
        assert "reliable" in result.safe_answer.lower() or "search" in result.safe_answer.lower()


class TestLowConfidenceEmptyContext:
    """LC-2: Question with only empty/whitespace context chunks → guard blocks."""

    def test_whitespace_only_context_blocks(self):
        """Context list containing only whitespace strings should be treated
        as no context — the guard must block the answer."""
        guard = _make_guard()
        result = guard.check(
            query="How many communes does Belgium have?",
            answer="Belgium has 581 communes.",
            retrieved_context=["", "   ", "\n\t"],
            language="en",
        )
        assert not result.is_grounded
        assert "empty" in result.reason.lower()


class TestLowConfidenceIrrelevantContext:
    """LC-3: Question with context that is completely unrelated → low score."""

    def test_irrelevant_context_scores_below_threshold(self):
        """When retrieved context is about a completely different topic,
        the grounding score must fall below threshold."""
        guard = _make_guard(threshold=0.3)
        result = guard.check(
            query="What is the deepest ocean trench?",
            answer="The Mariana Trench is the deepest ocean trench at about 11,034 meters.",
            retrieved_context=[
                "Belgian waffles are a popular street food.",
                "The Atomium was built for the 1958 World Expo.",
            ],
            language="en",
        )
        assert not result.is_grounded, "Irrelevant context must not ground the answer"
        assert result.score < 0.3


class TestLowConfidenceAmbiguousIntent:
    """LC-4: Ambiguous query with partial context overlap → asks clarification."""

    def test_ambiguous_query_partial_overlap_not_grounded(self):
        """When the query is ambiguous and context only partially overlaps,
        the guard should not consider the answer grounded — forcing the
        system to ask for clarification instead of guessing."""
        guard = _make_guard(threshold=0.3)
        result = guard.check(
            query="Tell me about the bank",
            answer="A bank is a financial institution that accepts deposits and makes loans. "
                   "The river bank is the land alongside a river.",
            retrieved_context=[
                "The National Bank of Belgium was founded in 1850.",
            ],
            language="en",
        )
        # The answer covers two meanings but context only supports one;
        # the "river bank" part is ungrounded.  Score should be low enough
        # that the system would ask for clarification.
        assert result.score < 0.5, (
            f"Ambiguous answer should score low (got {result.score})"
        )


class TestLowConfidenceFinalizeBlocks:
    """LC-5: End-to-end through finalize_response — guard replaces answer."""

    def test_finalize_replaces_ungrounded_answer(self):
        """When finalize_response runs with retrieved_context provided and
        the answer is ungrounded, the output message must be the safe
        fallback, not the original LLM answer."""
        original_answer = "Jupiter has 95 known moons."
        result = _finalize_with_guard(
            answer=original_answer,
            query="How many moons does Jupiter have?",
            retrieved_context=[
                "Belgium is a federal state in Western Europe.",
            ],
            language="en",
        )
        # The original answer about Jupiter should be replaced because
        # the context is about Belgium — completely unrelated.
        assert original_answer not in result.message, (
            "Ungrounded answer must be replaced by safe fallback"
        )
        # Any honest safe-fallback phrasing counts (see the hallucinated-
        # history test below): "can't verify" template or clarification.
        _msg = result.message.lower()
        assert (
            "reliable" in _msg or "search" in _msg or "accurate" in _msg
            or "not sure" in _msg or "not certain" in _msg
        ), f"Expected a safe-fallback phrasing, got: {result.message!r}"


# ===========================================================================
# HALLUCINATION-RISK PATH TESTS (5 tests)
# ===========================================================================


class TestHallucinationBelgianFact:
    """HR-1: Specific Belgian fact that cannot be verified from context."""

    def test_unverifiable_belgian_fact_blocked(self):
        """When asked about a specific Belgian fact and the context does
        not contain the answer, the guard must block the LLM's guess."""
        guard = _make_guard()
        result = guard.check(
            query="What is the exact population of Knokke-Heist?",
            answer="The population of Knokke-Heist is 33,876 as of 2024.",
            retrieved_context=[
                "Knokke-Heist is a municipality in West Flanders.",
                "It is known for its beaches and casino.",
            ],
            language="en",
        )
        # Context mentions Knokke-Heist but NOT the population figure.
        # The specific number "33,876" is fabricated — guard should catch this.
        assert not result.is_grounded or result.score < 0.5, (
            "Specific unverifiable number should not be considered grounded"
        )


class TestHallucinationUnknownPerson:
    """HR-2: Question about a person not in KB → must say "I don't know"."""

    def test_unknown_person_blocked(self):
        """When asked about a person not present in any retrieved context,
        the guard must block the fabricated biography."""
        guard = _make_guard()
        result = guard.check(
            query="Who is Jan Peeters from Mechelen?",
            answer="Jan Peeters is a renowned Belgian architect who designed "
                   "the new Mechelen city hall in 2019.",
            retrieved_context=[
                "Mechelen is a city in the province of Antwerp.",
                "The city has a population of about 87,000.",
            ],
            language="en",
        )
        assert not result.is_grounded, (
            "Fabricated person biography must be blocked"
        )
        assert "reliable" in result.safe_answer.lower() or "search" in result.safe_answer.lower()


class TestHallucinationFutureEvent:
    """HR-3: Question about a future event not in KB → must not fabricate."""

    def test_future_event_not_in_kb_blocked(self):
        """When asked about a future event that has no context backing,
        the guard must prevent the LLM from inventing details."""
        guard = _make_guard()
        result = guard.check(
            query="When is the next Belgian general election?",
            answer="The next Belgian general election is scheduled for June 2029.",
            retrieved_context=[
                "Belgium held federal elections in June 2024.",
                "The Belgian parliament has 150 seats.",
            ],
            language="en",
        )
        # "June 2029" is not in context — this is a hallucinated date.
        assert not result.is_grounded, (
            "Fabricated future date must be blocked"
        )


class TestHallucinationSafeAnswerTrilingual:
    """HR-4: Safe answer must be in the correct language (NL/FR)."""

    def test_dutch_safe_answer_on_hallucination(self):
        """When a Dutch user gets a hallucinated answer blocked, the safe
        fallback must be in Dutch."""
        guard = _make_guard(language="nl")
        result = guard.check(
            query="Wie is de burgemeester van Gent?",
            answer="De burgemeester van Gent is Mathias De Clercq sinds 2018.",
            retrieved_context=[],
            language="nl",
        )
        assert not result.is_grounded
        assert "betrouwbare informatie" in result.safe_answer, (
            "Dutch safe answer must contain 'betrouwbare informatie'"
        )

    def test_french_safe_answer_on_hallucination(self):
        """When a French user gets a hallucinated answer blocked, the safe
        fallback must be in French."""
        guard = _make_guard(language="fr")
        result = guard.check(
            query="Qui est le bourgmestre de Liège?",
            answer="Le bourgmestre de Liège est Willy Demeyer depuis 2006.",
            retrieved_context=[],
            language="fr",
        )
        assert not result.is_grounded
        assert "fiable" in result.safe_answer, (
            "French safe answer must contain 'fiable'"
        )


class TestHallucinationFinalizeEndToEnd:
    """HR-5: End-to-end finalize_response blocks hallucinated answer."""

    def test_finalize_blocks_hallucinated_belgian_history(self):
        """Full pipeline: a hallucinated Belgian history fact with
        irrelevant context must be replaced by the safe fallback."""
        hallucinated = (
            "The Battle of the Golden Spurs took place on July 11, 1302, "
            "when 5,000 Flemish militia defeated 8,000 French knights."
        )
        result = _finalize_with_guard(
            answer=hallucinated,
            query="Tell me about the Battle of the Golden Spurs",
            retrieved_context=[
                "Belgium became independent in 1830.",
                "The Belgian flag is black, yellow, and red.",
            ],
            language="en",
        )
        # The specific numbers (5,000 / 8,000) are not in context.
        # The guard should block this hallucinated detail.
        assert hallucinated not in result.message, (
            "Hallucinated historical details must be replaced"
        )
        # Any honest safe-fallback phrasing is acceptable — the guard may
        # answer via the "can't verify" template ("reliable"/"accurate"/
        # "search") or the clarification template ("not sure"). What
        # matters is it refused to repeat the unverified claim.
        _msg = result.message.lower()
        assert (
            "reliable" in _msg or "search" in _msg or "accurate" in _msg
            or "not sure" in _msg or "not certain" in _msg
        ), f"Expected a safe-fallback phrasing, got: {result.message!r}"
