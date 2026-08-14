"""
anora_core/safety/scam_analyzer — Scam & fraud text analysis engine.

Classes:
    ScamResult      Dataclass with analysis verdict.
    ScamAnalyzer    Pattern-based scam/phishing detector (Belgian focus).

Integrations:
    E++4.1  Safeonweb.be alert feed cross-referencing (optional).
"""

import json
import logging
import os
import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

_log = logging.getLogger(__name__)


@dataclass
class ScamResult:
    """Result of a scam analysis."""

    is_scam: bool
    confidence: float          # 0.0 – 1.0
    reason: str
    matched_categories: List[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# URL extraction regex
# ---------------------------------------------------------------------------
_URL_RE = re.compile(
    r"https?://[^\s\"'<>]+|(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:com|net|org|be|nl|fr|eu|de|uk|ly|xyz|top|click|link|info|tk|ml|ga|cf|gq|buzz|fun|work|monster)\b",
    re.IGNORECASE,
)

# ---------------------------------------------------------------------------
# LLM scam-classification prompt
# ---------------------------------------------------------------------------
_LLM_SCAM_PROMPT = (
    "You are a scam-detection system. Analyse the following message and decide "
    "whether it is a scam, phishing, or fraud attempt.\n"
    "Reply ONLY with a JSON object: "
    '{{"is_scam": true/false, "confidence": 0.0-1.0, "reason": "short explanation"}}\n'
    "Do NOT include anything outside the JSON.\n\n"
    "Message:\n{text}"
)

# Confidence threshold below which the LLM is consulted
_LLM_CONSULT_THRESHOLD = 0.6


class ScamAnalyzer:
    """Pattern-based scam / phishing text analyser.

    Parameters
    ----------
    patterns_path : str
        Path to the JSON file containing scam detection patterns.
    """

    def __init__(self, patterns_path: str) -> None:
        self._patterns_path = patterns_path
        self._patterns: Dict[str, Any] = self._load_patterns(patterns_path)

    # ------------------------------------------------------------------
    # Pattern loading
    # ------------------------------------------------------------------

    @staticmethod
    def _load_patterns(path: str) -> Dict[str, Any]:
        if not os.path.exists(path):
            return {}
        try:
            with open(path, "r", encoding="utf-8-sig") as fh:
                return json.load(fh)
        except (json.JSONDecodeError, OSError):
            return {}

    def reload_patterns(self) -> None:
        """Reload patterns from disk."""
        self._patterns = self._load_patterns(self._patterns_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def analyze_text(self, text: str, safeonweb_feed=None) -> ScamResult:
        """Analyse *text* for scam/phishing indicators.

        Returns a :class:`ScamResult` with a combined confidence score
        derived from multiple pattern categories.

        Parameters
        ----------
        text : str
            The message to analyse.
        safeonweb_feed : SafeonwebFeed, optional
            If provided, cross-references text against cached Safeonweb.be
            alerts for additional signal (E++4.1).
        """
        if not text or not text.strip():
            return ScamResult(is_scam=False, confidence=0.0, reason="Empty text")

        text_lower = text.lower()
        matched_categories: List[str] = []
        reasons: List[str] = []
        scores: List[float] = []

        # 1. Urgency language ------------------------------------------------
        urgency = self._check_urgency(text_lower)
        if urgency:
            matched_categories.append("urgency")
            reasons.append(f"Urgency language detected: {urgency}")
            scores.append(0.25)

        # 2. Fake bank domains ------------------------------------------------
        bank = self._check_fake_bank_domains(text_lower)
        if bank:
            matched_categories.append("fake_bank")
            reasons.append(f"Fake bank domain detected: {bank}")
            scores.append(0.45)

        # 3. Belgian-specific scam patterns -----------------------------------
        belgian = self._check_belgian_patterns(text_lower)
        if belgian:
            matched_categories.append("belgian_scam")
            reasons.append(f"Belgian scam pattern detected: {belgian}")
            scores.append(0.30)

        # 4. Suspicious URLs --------------------------------------------------
        urls = self._check_suspicious_urls(text)
        if urls:
            matched_categories.append("suspicious_url")
            reasons.append(f"Suspicious URL detected: {urls}")
            scores.append(0.35)

        # 5. Prize / lottery scams -------------------------------------------
        prize = self._check_prize_scam(text_lower)
        if prize:
            matched_categories.append("prize_scam")
            reasons.append(f"Prize/lottery scam language: {prize}")
            scores.append(0.40)

        # 6. Fake delivery notifications -------------------------------------
        delivery = self._check_fake_delivery(text_lower)
        if delivery:
            matched_categories.append("fake_delivery")
            reasons.append(f"Fake delivery notification: {delivery}")
            scores.append(0.30)

        # 7. Safeonweb.be alert cross-reference (E++4.1) ---------------------
        if safeonweb_feed is not None:
            safeonweb_match = self._check_safeonweb(text, safeonweb_feed)
            if safeonweb_match:
                matched_categories.append("safeonweb_alert")
                reasons.append(safeonweb_match)
                scores.append(0.35)

        # Combine scores ------------------------------------------------------
        if not scores:
            return ScamResult(
                is_scam=False,
                confidence=0.0,
                reason="No scam indicators detected",
            )

        # Cap at 1.0 — each additional category strengthens confidence
        combined = min(1.0, sum(scores))

        # Consider scam when confidence ≥ 0.4 (two weak signals or one strong)
        is_scam = combined >= 0.4

        reason_text = "; ".join(reasons)

        return ScamResult(
            is_scam=is_scam,
            confidence=round(combined, 2),
            reason=reason_text,
            matched_categories=matched_categories,
        )

    # ------------------------------------------------------------------
    # Detection helpers
    # ------------------------------------------------------------------

    def _check_urgency(self, text: str) -> Optional[str]:
        for phrase in self._patterns.get("urgency_phrases", []):
            if phrase.lower() in text:
                return phrase
        return None

    def _check_fake_bank_domains(self, text: str) -> Optional[str]:
        for pattern in self._patterns.get("fake_bank_domains", []):
            if pattern.lower() in text:
                return pattern
        return None

    def _check_belgian_patterns(self, text: str) -> Optional[str]:
        """Check for Belgian-specific scam impersonation.

        Only flags when a Belgian institution name appears together with
        a suspicious URL or urgency language — standalone mentions of
        *itsme*, *FOD*, etc. are normal in Belgian life.
        """
        has_url = bool(_URL_RE.search(text))
        has_urgency = self._check_urgency(text) is not None

        if not (has_url or has_urgency):
            return None

        for pattern in self._patterns.get("belgian_scam_patterns", []):
            if pattern.lower() in text:
                return pattern
        return None

    def _check_suspicious_urls(self, text: str) -> Optional[str]:
        urls = _URL_RE.findall(text)
        if not urls:
            return None

        suspicious_tlds = self._patterns.get("suspicious_url_patterns", [])
        for url in urls:
            url_lower = url.lower()
            for pattern in suspicious_tlds:
                if pattern.lower() in url_lower:
                    return url
        return None

    def _check_prize_scam(self, text: str) -> Optional[str]:
        for phrase in self._patterns.get("prize_scam_phrases", []):
            if phrase.lower() in text:
                return phrase
        return None

    def _check_fake_delivery(self, text: str) -> Optional[str]:
        """Check for fake delivery scams.

        Only flags when a delivery brand name appears together with a
        suspicious URL or urgency language — people talk about bpost / DHL
        in normal conversation.
        """
        has_url = bool(_URL_RE.search(text))
        has_urgency = self._check_urgency(text) is not None

        if not (has_url or has_urgency):
            return None

        for phrase in self._patterns.get("fake_delivery_phrases", []):
            if phrase.lower() in text:
                return phrase
        return None

    @staticmethod
    def _check_safeonweb(text: str, safeonweb_feed) -> Optional[str]:
        """Cross-reference text against cached Safeonweb.be alerts (E++4.1).

        Returns a reason string if a match is found, else None.
        """
        try:
            match = safeonweb_feed.match_text(text)
            if match.matched and match.alert:
                return (
                    f"Matches Safeonweb.be alert: \"{match.alert.title}\" "
                    f"(score {match.score:.0%})"
                )
        except Exception:
            pass
        return None

    # ------------------------------------------------------------------
    # LLM-assisted analysis
    # ------------------------------------------------------------------

    def analyze_text_with_llm(
        self,
        text: str,
        llm_callable: Callable[[str], Optional[str]],
    ) -> ScamResult:
        """Analyse *text* using patterns first, then LLM if confidence is low.

        Parameters
        ----------
        text : str
            The message to analyse.
        llm_callable : callable
            ``llm_callable(prompt) -> Optional[str]``  — sends a prompt to
            the local LLM and returns the raw reply text, or ``None`` when
            the LLM is unavailable.

        If the pattern-based confidence is already ≥ 0.6 the LLM is
        **not** consulted (fast path).  Otherwise the LLM is asked and
        its score is combined with the pattern score.  If the LLM is
        unavailable the pattern-only result is returned (fallback).
        """
        pattern_result = self.analyze_text(text)

        # Empty or whitespace-only text — nothing to classify
        if not text or not text.strip():
            return pattern_result

        # Fast path — patterns are confident enough
        if pattern_result.confidence >= _LLM_CONSULT_THRESHOLD:
            return pattern_result

        # Ask the LLM
        llm_score, llm_reason = self._query_llm(text, llm_callable)

        if llm_score is None:
            # LLM unavailable — fall back to pattern-only result
            return pattern_result

        return self._combine_scores(pattern_result, llm_score, llm_reason)

    # ------------------------------------------------------------------

    def _query_llm(
        self,
        text: str,
        llm_callable: Callable[[str], Optional[str]],
    ) -> tuple:
        """Call *llm_callable* and parse the JSON response.

        Returns ``(score, reason)`` or ``(None, None)`` on failure.
        """
        prompt = _LLM_SCAM_PROMPT.format(text=text[:2000])
        try:
            raw = llm_callable(prompt)
        except Exception:
            _log.debug("LLM callable raised — falling back to patterns")
            return None, None

        if not raw:
            return None, None

        return self._parse_llm_response(raw)

    @staticmethod
    def _parse_llm_response(raw: str) -> tuple:
        """Extract ``(confidence, reason)`` from the LLM JSON reply.

        Returns ``(None, None)`` when parsing fails.
        """
        # Strip markdown fences if present
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
            cleaned = re.sub(r"\s*```$", "", cleaned)

        # Find the first JSON object in the response
        match = re.search(r"\{[^{}]*\}", cleaned, re.DOTALL)
        if not match:
            return None, None

        try:
            data = json.loads(match.group())
        except (json.JSONDecodeError, ValueError):
            return None, None

        try:
            confidence = float(data.get("confidence", 0.0))
        except (TypeError, ValueError):
            return None, None

        confidence = max(0.0, min(1.0, confidence))
        reason = str(data.get("reason", ""))
        return confidence, reason

    @staticmethod
    def _combine_scores(
        pattern_result: ScamResult,
        llm_score: float,
        llm_reason: str,
    ) -> ScamResult:
        """Merge the pattern result with the LLM score.

        Weighting: 40 % pattern + 60 % LLM (LLM has richer context).
        """
        combined = 0.4 * pattern_result.confidence + 0.6 * llm_score
        combined = round(min(1.0, combined), 2)

        reasons: list[str] = []
        if pattern_result.reason and pattern_result.reason != "No scam indicators detected":
            reasons.append(pattern_result.reason)
        if llm_reason:
            reasons.append(f"LLM: {llm_reason}")
        reason_text = "; ".join(reasons) if reasons else "No scam indicators detected"

        categories = list(pattern_result.matched_categories)
        if llm_score >= 0.5 and "llm_analysis" not in categories:
            categories.append("llm_analysis")

        is_scam = combined >= 0.4

        return ScamResult(
            is_scam=is_scam,
            confidence=combined,
            reason=reason_text,
            matched_categories=categories,
        )
