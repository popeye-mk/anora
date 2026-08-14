"""Disambiguation prompts for ambiguous queries (E+3.3).

Detects when the intent classifier is uncertain (low confidence or
close tie between top-2 skill candidates) and generates a clarification
question in the user's language (EN/NL/FR).
"""

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

_log = logging.getLogger(__name__)

# Thresholds -------------------------------------------------------------------
CONFIDENCE_THRESHOLD = 0.4
"""Ask disambiguation when LLM classifier confidence is below this."""

CLOSE_TIE_MARGIN = 0.05
"""Ask disambiguation when the top-2 skill scores are within this margin."""


def needs_disambiguation(
    llm_confidence: float,
    top_candidates: List[Tuple[str, float]],
    *,
    cfg: Optional[Dict[str, Any]] = None,
    eval_mode: bool = False,
) -> bool:
    """Return *True* when the query is ambiguous and needs clarification.

    Disambiguation is triggered when:
    - ``llm_confidence`` < ``CONFIDENCE_THRESHOLD`` (0.4), **or**
    - ``top_candidates`` has 2+ entries and the score gap between
      the first and second is <= ``CLOSE_TIE_MARGIN`` (0.05).

    Always returns *False* when:
    - ``disambiguation_enabled`` is *False* in *cfg*
    - ``eval_mode`` is *True* (auto-pick top match in eval)
    """
    if eval_mode:
        return False

    if cfg and not cfg.get("disambiguation_enabled", True):
        return False

    # Low overall confidence from the LLM classifier.
    if llm_confidence < CONFIDENCE_THRESHOLD:
        return True

    # Close tie between top-2 skill candidates.
    if len(top_candidates) >= 2:
        gap = abs(top_candidates[0][1] - top_candidates[1][1])
        if gap <= CLOSE_TIE_MARGIN:
            return True

    return False


def build_disambiguation_prompt(
    top_candidates: List[Tuple[str, float]],
    response_language: str,
    localized_text_fn: Callable[..., str],
) -> str:
    """Build a user-facing disambiguation question.

    When two candidate skills exist, asks "Did you mean X or Y?" in the
    user's language.  When no candidates exist (pure low confidence),
    asks a generic rephrase prompt.
    """
    if len(top_candidates) >= 2:
        option_a = _friendly_skill_name(top_candidates[0][0])
        option_b = _friendly_skill_name(top_candidates[1][0])
        return localized_text_fn(
            "disambiguation_prompt",
            language_name=response_language,
            option_a=option_a,
            option_b=option_b,
        )

    return localized_text_fn(
        "disambiguation_low_confidence",
        language_name=response_language,
    )


def _friendly_skill_name(skill_name: str) -> str:
    """Turn an internal skill name into a human-readable label.

    ``"garbage_schedule"`` → ``"garbage schedule"``,
    ``"log_vital"`` → ``"log vital"``.
    """
    return skill_name.replace("_", " ")
