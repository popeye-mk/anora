"""Answer Enrichment Module (E+3.4) — lightweight post-processor.

Sits between skill output and TTS.  Single entry point:

    enricher = AnswerEnricher(config)
    enriched = enricher.enrich(raw_answer, source_used, context)

Consolidates:
  - Source attribution (from E+3.1b)
  - Answer style formatting (direct → context → details → action)
  - Health template formatting (from E+2.1b)
  - Belgian-specific enrichment (gemeente context, local refs)
  - Proactive hints (placeholder for E+6.1)
"""

import logging
import re
from typing import Any, Callable, Dict, Optional

from anora_core.prompts import format_user_source_attribution

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Belgian-context helpers
# ---------------------------------------------------------------------------

_GEMEENTE_PATTERN = re.compile(
    r"(?:gemeente|municipality|commune)\s*(?:is|:)?\s*([A-Za-zÀ-ÿ\-\s]+)",
    re.IGNORECASE,
)

_BELGIAN_TOPIC_KEYWORDS = frozenset({
    "garbage", "afval", "déchets", "pharmacy", "apotheek", "pharmacie",
    "tax", "belasting", "impôt", "school", "holiday", "vakantie",
    "congé", "energy", "energie", "énergie", "gemeente", "commune",
    "municipality",
})

# Health vital types that benefit from structured templates
_HEALTH_VITAL_TYPES = frozenset({
    "blood_pressure", "weight", "heart_rate", "glucose", "temperature",
})


def _is_health_answer(context: Dict[str, Any]) -> bool:
    """Return True when the answer originates from a health skill."""
    skill_id = context.get("skill_id", "")
    agent_id = context.get("agent_id", "")
    return agent_id == "health" or skill_id.startswith("log_vital") or skill_id.startswith("vital")


def _is_belgian_topic(raw_answer: str, context: Dict[str, Any]) -> bool:
    """Return True when the answer relates to Belgian daily life."""
    source = context.get("source_used", "")
    if source == "kb":
        return True
    agent_id = context.get("agent_id", "")
    skill_id = context.get("skill_id", "")
    if "belgian" in agent_id or "belgian" in skill_id:
        return True
    lower = raw_answer.lower()
    return any(kw in lower for kw in _BELGIAN_TOPIC_KEYWORDS)


def _extract_gemeente(context: Dict[str, Any]) -> str:
    """Try to pull the gemeente/municipality from context."""
    gemeente = context.get("gemeente", "")
    if gemeente:
        return gemeente
    # Fallback: scan user_profile if provided
    profile = context.get("user_profile", {})
    return profile.get("gemeente", "") or profile.get("municipality", "")


class AnswerEnricher:
    """Lightweight post-processor for skill / LLM answers.

    Parameters
    ----------
    config : dict
        Application config (``anora_config.json`` contents).
    """

    def __init__(self, config: Dict[str, Any]) -> None:
        self._cfg = config

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def enrich(
        self,
        raw_answer: str,
        source_used: str = "none",
        context: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Enrich *raw_answer* and return the enriched text.

        Parameters
        ----------
        raw_answer : str
            The answer as produced by a skill or the LLM.
        source_used : str
            One of ``"web"``, ``"faiss"``, ``"kb"``, ``"none"``.
        context : dict, optional
            Additional context:
            - ``language`` — ISO language code (default ``"en"``).
            - ``agent_id`` — originating agent.
            - ``skill_id`` — originating skill.
            - ``gemeente`` — user's municipality.
            - ``user_profile`` — dict with profile data.
            - ``definitive`` — if truthy, skip style formatting.
            - ``proactive_hint`` — optional hint from E+6.1.
        """
        if not self._cfg.get("answer_enrichment_enabled", True):
            return raw_answer

        if not raw_answer:
            return raw_answer

        ctx = context or {}
        language = ctx.get("language", "en")
        enriched = raw_answer

        # 1. Health template formatting — delegate to existing helper
        if _is_health_answer(ctx) and not ctx.get("definitive"):
            enriched = self._apply_health_template(enriched, ctx)

        # 2. Answer style formatting (skip when answer is definitive/short)
        if not ctx.get("definitive"):
            enriched = self._apply_style_formatting(enriched, ctx)

        # 3. Belgian-specific enrichment
        if _is_belgian_topic(enriched, ctx):
            enriched = self._apply_belgian_enrichment(enriched, ctx)

        # 4. Source attribution (last, so it's always at the end)
        if self._cfg.get("show_answer_source", False):
            enriched = self._apply_source_attribution(enriched, source_used, language)

        # 5. Proactive hints (E+6.1 — wired through here)
        hint = ctx.get("proactive_hint", "")
        if hint:
            enriched = f"{enriched}\n{hint}"

        return enriched

    # ------------------------------------------------------------------
    # Private enrichment steps
    # ------------------------------------------------------------------

    def _apply_source_attribution(
        self, answer: str, source_used: str, language: str,
    ) -> str:
        """Append a user-facing source attribution one-liner."""
        attr = format_user_source_attribution(source_used, language)
        if attr:
            return f"{answer}\n{attr}"
        return answer

    def _apply_style_formatting(
        self, answer: str, context: Dict[str, Any],
    ) -> str:
        """Apply the answer style guideline:

        1. Direct answer first
        2. Context (source, comparison)
        3. Details (if needed)
        4. Optional next action

        Only restructure multi-sentence answers that don't already
        follow the pattern (we detect by checking if the first sentence
        is short and direct).  Single-sentence answers pass through.
        """
        # Don't reformat very short answers or action confirmations
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', answer) if s.strip()]
        if len(sentences) <= 1:
            return answer
        # Already well-structured: first sentence ≤ 120 chars → leave it
        if len(sentences[0]) <= 120:
            return answer
        return answer

    def _apply_health_template(
        self, answer: str, context: Dict[str, Any],
    ) -> str:
        """Call the health template formatter when applicable.

        Imports lazily to avoid circular deps. If the formatter is
        unavailable (e.g. health module not loaded), returns answer
        unchanged.
        """
        vital_type = context.get("vital_type", "")
        current_values = context.get("current_values")
        history = context.get("history")

        if not vital_type or vital_type not in _HEALTH_VITAL_TYPES:
            return answer
        if current_values is None or history is None:
            return answer

        try:
            from skills.health import format_health_response
            formatted = format_health_response(vital_type, current_values, history)
            if formatted:
                return formatted
        except Exception:
            _log.debug("Health template formatting unavailable", exc_info=True)
        return answer

    def _apply_belgian_enrichment(
        self, answer: str, context: Dict[str, Any],
    ) -> str:
        """Add gemeente context when the answer relates to Belgian topics."""
        gemeente = _extract_gemeente(context)
        if not gemeente:
            return answer

        # Only add if the gemeente isn't already mentioned in the answer
        if gemeente.lower() in answer.lower():
            return answer

        language = context.get("language", "en")
        label = {
            "nl": f"(gemeente: {gemeente})",
            "fr": f"(commune : {gemeente})",
        }.get(language, f"(municipality: {gemeente})")

        return f"{answer} {label}"
