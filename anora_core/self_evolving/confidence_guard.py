"""Confidence Guard — prevents hallucination by checking answer grounding.

The single biggest source of hallucination in Anora is when the LLM generates
a plausible-sounding answer with no retrieval backing (RAGAS faith score = 0).
This module gates every LLM-generated response through a confidence check.

If the answer is not grounded in retrieved context, Anora says she doesn't
know rather than making something up — and offers to help find the answer.

Example::

    guard = ConfidenceGuard(threshold=0.3)
    result = guard.check(
        query="What is the capital of Belgium?",
        answer="The capital of Belgium is Brussels.",
        retrieved_context=["Brussels is the capital city of Belgium."],
    )
    assert result.is_grounded
    assert result.score > 0.3

    # Ungrounded answer:
    result = guard.check(
        query="What is quantum entanglement?",
        answer="Quantum entanglement is when particles are linked.",
        retrieved_context=[],  # no context retrieved
    )
    assert not result.is_grounded
    assert "don't have reliable information" in result.safe_answer

Config keys (anora_config.json):
    confidence_guard_enabled        – bool, default True
    confidence_guard_threshold      – float, default 0.3
    confidence_guard_log_failures   – bool, default True
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------


@dataclass
class ConfidenceResult:
    """Result of a confidence/grounding check on an LLM response."""

    is_grounded: bool
    score: float  # 0.0–1.0
    reason: str
    safe_answer: str  # the answer to use (original if grounded, fallback if not)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ConfidenceFailureRecord:
    """A logged confidence failure for later analysis."""

    timestamp: str = ""
    query: str = ""
    original_answer: str = ""
    score: float = 0.0
    reason: str = ""
    safe_answer: str = ""

    def __post_init__(self):
        if not self.timestamp:
            self.timestamp = datetime.now(timezone.utc).isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ---------------------------------------------------------------------------
# Honest response templates (trilingual)
# ---------------------------------------------------------------------------

_HONEST_RESPONSES = {
    "en": (
        "I don't have reliable information about that. "
        "Want me to search for it or build a skill for it?"
    ),
    "nl": (
        "Ik heb daar geen betrouwbare informatie over. "
        "Wil je dat ik het opzoek of er een skill voor maak?"
    ),
    "fr": (
        "Je n'ai pas d'information fiable là-dessus. "
        "Veux-tu que je cherche ou que je crée une compétence?"
    ),
}

_HONEST_RESPONSES_WITH_TOPIC = {
    "en": (
        "I don't have reliable information about {topic}. "
        "Want me to search for it or build a skill for it?"
    ),
    "nl": (
        "Ik heb geen betrouwbare informatie over {topic}. "
        "Wil je dat ik het opzoek of er een skill voor maak?"
    ),
    "fr": (
        "Je n'ai pas d'information fiable sur {topic}. "
        "Veux-tu que je cherche ou que je crée une compétence?"
    ),
}


# ---------------------------------------------------------------------------
# ConfidenceGuard
# ---------------------------------------------------------------------------


class ConfidenceGuard:
    """Prevents hallucination by checking if an answer is grounded
    in retrieved context.

    If not grounded, forces Anora to say she doesn't know rather than
    make something up. Never says "I don't know" rudely — offers to
    help find the answer.

    Args:
        threshold: Minimum grounding score (0.0–1.0) to consider an
            answer grounded. Default 0.3.
        enabled: Whether the guard is active. When disabled, all
            answers pass through unchanged.
        log_failures: Whether to log confidence failures to disk.
        log_path: Path to the confidence failure log file.
        language: Default language for honest responses (en/nl/fr).
    """

    def __init__(
        self,
        threshold: float = 0.3,
        enabled: bool = True,
        log_failures: bool = True,
        log_path: str = "data/self_evolving/confidence_failures.json",
        language: str = "en",
    ):
        self._threshold = max(0.0, min(1.0, threshold))
        self._enabled = enabled
        self._log_failures = log_failures
        self._log_path = log_path
        self._language = language if language in ("en", "nl", "fr") else "en"

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    @classmethod
    def from_config(cls, config: Dict[str, Any], **overrides) -> "ConfidenceGuard":
        """Create a ConfidenceGuard from anora_config.json settings.

        Args:
            config: The loaded anora_config.json dict.
            **overrides: Override any parameter.

        Returns:
            Configured ConfidenceGuard instance.
        """
        return cls(
            threshold=overrides.get(
                "threshold",
                config.get("confidence_guard_threshold", 0.3),
            ),
            enabled=overrides.get(
                "enabled",
                config.get("confidence_guard_enabled", True),
            ),
            log_failures=overrides.get(
                "log_failures",
                config.get("confidence_guard_log_failures", True),
            ),
            log_path=overrides.get(
                "log_path",
                config.get(
                    "confidence_guard_log_path",
                    "data/self_evolving/confidence_failures.json",
                ),
            ),
            language=overrides.get(
                "language",
                config.get("language", "en"),
            ),
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, value: bool) -> None:
        self._enabled = value

    @property
    def threshold(self) -> float:
        return self._threshold

    @threshold.setter
    def threshold(self, value: float) -> None:
        self._threshold = max(0.0, min(1.0, value))

    @property
    def language(self) -> str:
        return self._language

    @language.setter
    def language(self, value: str) -> None:
        self._language = value if value in ("en", "nl", "fr") else "en"

    # ------------------------------------------------------------------
    # Main API
    # ------------------------------------------------------------------

    def check(
        self,
        query: str,
        answer: str,
        retrieved_context: List[str],
        language: Optional[str] = None,
    ) -> ConfidenceResult:
        """Check if an LLM-generated answer is grounded in retrieved context.

        Args:
            query: The user's original question.
            answer: The LLM-generated answer to check.
            retrieved_context: List of retrieved text chunks that should
                support the answer.
            language: Override language for the safe answer (en/nl/fr).

        Returns:
            ConfidenceResult with grounding status, score, and safe answer.
        """
        lang = language or self._language

        # If guard is disabled, pass everything through
        if not self._enabled:
            return ConfidenceResult(
                is_grounded=True,
                score=1.0,
                reason="confidence guard disabled",
                safe_answer=answer,
            )

        # Empty answer is always ungrounded
        if not answer or not answer.strip():
            return self._not_grounded(
                query, "empty answer", lang,
            )

        # No context retrieved → always ungrounded
        if not retrieved_context:
            result = self._not_grounded(
                query, "no context retrieved", lang,
            )
            if self._log_failures:
                self._log_failure(query, answer, result)
            return result

        # Filter out empty context strings
        valid_context = [c for c in retrieved_context if c and c.strip()]
        if not valid_context:
            result = self._not_grounded(
                query, "all context chunks empty", lang,
            )
            if self._log_failures:
                self._log_failure(query, answer, result)
            return result

        # Compute grounding score
        score = self._compute_grounding_score(answer, valid_context)

        if score < self._threshold:
            result = self._not_grounded(
                query, f"score={score:.2f} below threshold={self._threshold:.2f}",
                lang,
            )
            if self._log_failures:
                self._log_failure(query, answer, result)
            return result

        return ConfidenceResult(
            is_grounded=True,
            score=score,
            reason="answer supported by retrieved context",
            safe_answer=answer,
        )

    # ------------------------------------------------------------------
    # Grounding score computation
    # ------------------------------------------------------------------

    def _compute_grounding_score(
        self,
        answer: str,
        context_chunks: List[str],
    ) -> float:
        """Compute how well the answer is grounded in the retrieved context.

        Uses a fast, local method combining:
        1. Keyword overlap (what fraction of answer keywords appear in context)
        2. N-gram overlap (bigram/trigram matching for phrase-level grounding)
        3. Sentence coverage (what fraction of answer sentences have support)

        Returns:
            Float between 0.0 and 1.0.
        """
        if not answer.strip() or not context_chunks:
            return 0.0

        # Combine all context into one text for matching
        combined_context = " ".join(context_chunks).lower()
        answer_lower = answer.lower()

        # 1. Keyword overlap (weight: 0.4)
        keyword_score = self._keyword_overlap(answer_lower, combined_context)

        # 2. N-gram overlap (weight: 0.3)
        ngram_score = self._ngram_overlap(answer_lower, combined_context)

        # 3. Sentence coverage (weight: 0.3)
        sentence_score = self._sentence_coverage(answer_lower, combined_context)

        # Weighted combination
        score = (
            0.4 * keyword_score
            + 0.3 * ngram_score
            + 0.3 * sentence_score
        )

        return round(min(1.0, max(0.0, score)), 4)

    def _keyword_overlap(self, answer: str, context: str) -> float:
        """Fraction of meaningful answer words found in context."""
        answer_words = self._extract_keywords(answer)
        if not answer_words:
            return 0.0

        context_words = set(self._tokenize(context))
        matched = sum(1 for w in answer_words if w in context_words)
        return matched / len(answer_words)

    def _ngram_overlap(self, answer: str, context: str, n: int = 3) -> float:
        """Fraction of answer n-grams found in context."""
        answer_tokens = self._tokenize(answer)
        if len(answer_tokens) < n:
            # Fall back to unigram overlap for very short answers
            return self._keyword_overlap(answer, context)

        context_tokens = self._tokenize(context)
        answer_ngrams = set(
            tuple(answer_tokens[i : i + n])
            for i in range(len(answer_tokens) - n + 1)
        )
        if not answer_ngrams:
            return 0.0

        context_ngrams = set(
            tuple(context_tokens[i : i + n])
            for i in range(len(context_tokens) - n + 1)
        )
        matched = len(answer_ngrams & context_ngrams)
        return matched / len(answer_ngrams)

    def _sentence_coverage(self, answer: str, context: str) -> float:
        """Fraction of answer sentences that have keyword support in context."""
        sentences = self._split_sentences(answer)
        if not sentences:
            return 0.0

        supported = 0
        for sentence in sentences:
            keywords = self._extract_keywords(sentence)
            if not keywords:
                supported += 1  # trivial sentence (e.g., "Yes.")
                continue
            context_words = set(self._tokenize(context))
            overlap = sum(1 for w in keywords if w in context_words)
            # A sentence is "supported" if >= 50% of its keywords are in context
            if overlap / len(keywords) >= 0.5:
                supported += 1

        return supported / len(sentences)

    # ------------------------------------------------------------------
    # Text processing helpers
    # ------------------------------------------------------------------

    # Common stop words to exclude from keyword matching
    _STOP_WORDS = frozenset({
        "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "shall", "can", "need", "dare", "ought",
        "used", "to", "of", "in", "for", "on", "with", "at", "by", "from",
        "as", "into", "through", "during", "before", "after", "above",
        "below", "between", "out", "off", "over", "under", "again",
        "further", "then", "once", "here", "there", "when", "where", "why",
        "how", "all", "both", "each", "few", "more", "most", "other",
        "some", "such", "no", "nor", "not", "only", "own", "same", "so",
        "than", "too", "very", "just", "because", "but", "and", "or", "if",
        "while", "about", "up", "it", "its", "this", "that", "these",
        "those", "i", "me", "my", "we", "our", "you", "your", "he", "him",
        "his", "she", "her", "they", "them", "their", "what", "which",
        "who", "whom", "also", "still", "already", "yet", "even",
        # Dutch stop words
        "de", "het", "een", "en", "van", "ik", "te", "dat", "die", "in",
        "op", "hij", "zij", "ze", "er", "maar", "niet", "ook", "met",
        "voor", "aan", "om", "dan", "nog", "al", "wel", "geen", "ja",
        "nee", "wat", "wie", "waar", "hoe", "wanneer",
        # French stop words
        "le", "la", "les", "un", "une", "des", "du", "de", "et", "est",
        "en", "que", "qui", "dans", "ce", "il", "ne", "sur", "se", "pas",
        "plus", "par", "je", "avec", "tout", "faire", "son", "mais",
        "comme", "on", "peut", "nous", "vous", "ou", "si", "leur",
    })

    @classmethod
    def _tokenize(cls, text: str) -> List[str]:
        """Split text into lowercase word tokens."""
        return re.findall(r"[a-zA-ZÀ-ÿ0-9]+", text.lower())

    @classmethod
    def _extract_keywords(cls, text: str) -> List[str]:
        """Extract meaningful keywords (excluding stop words)."""
        tokens = cls._tokenize(text)
        return [t for t in tokens if t not in cls._STOP_WORDS and len(t) > 1]

    @staticmethod
    def _split_sentences(text: str) -> List[str]:
        """Split text into sentences."""
        # Simple sentence splitting on . ! ? followed by space or end
        sentences = re.split(r"[.!?]+(?:\s|$)", text)
        return [s.strip() for s in sentences if s.strip()]

    # ------------------------------------------------------------------
    # Honest response generation
    # ------------------------------------------------------------------

    def _not_grounded(
        self,
        query: str,
        reason: str,
        language: str,
    ) -> ConfidenceResult:
        """Return a safe 'I don't know' response."""
        safe = self._generate_honest_response(query, language)
        return ConfidenceResult(
            is_grounded=False,
            score=0.0,
            reason=reason,
            safe_answer=safe,
        )

    def _generate_honest_response(
        self,
        query: str,
        language: str,
    ) -> str:
        """Generate an honest 'I don't know' response.

        Never says 'I don't know' rudely — offers to help find the answer.
        Supports EN, NL, FR.
        """
        lang = language if language in ("en", "nl", "fr") else "en"

        # Try to extract a topic from the query for a more specific response
        topic = self._extract_topic(query)
        if topic:
            template = _HONEST_RESPONSES_WITH_TOPIC.get(lang, _HONEST_RESPONSES_WITH_TOPIC["en"])
            return template.format(topic=topic)

        return _HONEST_RESPONSES.get(lang, _HONEST_RESPONSES["en"])

    @staticmethod
    def _extract_topic(query: str) -> str:
        """Try to extract the main topic from a query for a specific response."""
        # Remove common question prefixes
        cleaned = query.strip().rstrip("?").strip()
        prefixes = [
            "what is", "what are", "who is", "who are",
            "where is", "where are", "when is", "when was",
            "how do", "how does", "how is", "how are",
            "tell me about", "explain", "describe",
            "wat is", "wat zijn", "wie is", "waar is",
            "vertel me over", "leg uit",
            "qu'est-ce que", "qui est", "où est",
            "dis-moi", "explique",
        ]
        lower = cleaned.lower()
        for prefix in prefixes:
            if lower.startswith(prefix):
                topic = cleaned[len(prefix):].strip()
                if topic and len(topic) < 100:
                    return topic
        return ""

    # ------------------------------------------------------------------
    # Failure logging
    # ------------------------------------------------------------------

    def _log_failure(
        self,
        query: str,
        original_answer: str,
        result: ConfidenceResult,
    ) -> None:
        """Log a confidence failure to disk for later analysis."""
        if not self._log_failures:
            return

        record = ConfidenceFailureRecord(
            query=query[:500],  # truncate long queries
            original_answer=original_answer[:1000],  # truncate long answers
            score=result.score,
            reason=result.reason,
            safe_answer=result.safe_answer[:500],
        )

        try:
            os.makedirs(os.path.dirname(self._log_path), exist_ok=True)

            # Load existing log
            entries: List[Dict[str, Any]] = []
            if os.path.isfile(self._log_path):
                with open(self._log_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if isinstance(data, list):
                        entries = data

            # Append new record
            entries.append(record.to_dict())

            # Keep last 1000 entries to prevent unbounded growth
            if len(entries) > 1000:
                entries = entries[-1000:]

            # Write back
            with open(self._log_path, "w", encoding="utf-8") as f:
                json.dump(entries, f, indent=2, ensure_ascii=False)

        except Exception as exc:
            _log.warning("Failed to log confidence failure: %s", exc)

    def get_failure_log(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Read recent confidence failures from the log.

        Args:
            limit: Maximum number of entries to return.

        Returns:
            List of failure records, most recent first.
        """
        try:
            if not os.path.isfile(self._log_path):
                return []
            with open(self._log_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return list(reversed(data[-limit:]))
            return []
        except Exception:
            return []

    def get_failure_stats(self) -> Dict[str, Any]:
        """Get summary statistics from the confidence failure log.

        Returns:
            Dict with total_failures, avg_score, common_reasons, etc.
        """
        entries = self.get_failure_log(limit=1000)
        if not entries:
            return {
                "total_failures": 0,
                "avg_score": 0.0,
                "common_reasons": {},
            }

        scores = [e.get("score", 0.0) for e in entries]
        reasons: Dict[str, int] = {}
        for e in entries:
            reason = e.get("reason", "unknown")
            # Normalize reason (remove score values)
            if "score=" in reason:
                reason = "low_grounding_score"
            reasons[reason] = reasons.get(reason, 0) + 1

        return {
            "total_failures": len(entries),
            "avg_score": sum(scores) / len(scores) if scores else 0.0,
            "common_reasons": dict(
                sorted(reasons.items(), key=lambda x: -x[1])[:10]
            ),
        }
