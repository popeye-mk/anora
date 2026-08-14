"""Question sub-classifier for finer answer-strategy routing.

Classifies a question into one of eight categories so the dispatcher can
choose the best retrieval strategy *before* calling the LLM:

- factual      → web-first, then LLM
- opinion       → LLM-first (no single correct answer)
- how_to        → procedural memory first, then LLM
- comparison    → LLM with structured prompt
- calculation   → math engine first
- personal      → user memory first
- location      → location/Belgium KB first, then web
- time_based    → time-aware context, calendar/deadline checks first
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

# ── categories ────────────────────────────────────────────────────────────

QUESTION_CATEGORIES = (
    "factual",
    "opinion",
    "how_to",
    "comparison",
    "calculation",
    "personal",
    "location",
    "time_based",
)

# ── answer-strategy mapping ──────────────────────────────────────────────

CATEGORY_STRATEGY = {
    "factual":    "web_first",
    "opinion":    "llm_first",
    "how_to":     "procedural_memory_first",
    "comparison": "llm_first",
    "calculation": "math_first",
    "personal":   "memory_first",
    "location":   "location_first",
    "time_based": "time_first",
}

# ── compiled regex patterns (order matters — first match wins) ────────

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # calculation — must come before factual ("how much" can be factual)
    ("calculation", re.compile(
        r"(?:calculate|compute|solve|convert|what is \d|how much is \d|\d\s*[\+\-\*/\^])",
        re.IGNORECASE,
    )),
    # opinion — subjective questions (must come before comparison to catch 'better' in opinion framing)
    ("opinion", re.compile(
        r"(?:(?:do you|what do you) think|\bopinion\b|should i\b|is it (?:worth|good|bad)\b|"
        r"\brecommend\b|\bsuggest\b|\badvice\b|\bprefer\b|"
        r"vind je|wat denk je|moet ik|raad je aan|"
        r"(?:tu penses|penses-tu|que penses|conseilles?|recommandes?))",
        re.IGNORECASE,
    )),
    # comparison
    ("comparison", re.compile(
        r"(?:compare\b|\bvs\.?\b|\bversus\b|difference between|\bpros and cons\b|"
        r"which (?:is|are) (?:better|faster|cheaper)|"
        r"vergelijk|verschil tussen|comparer|différence entre)",
        re.IGNORECASE,
    )),
    # how-to / procedural
    ("how_to", re.compile(
        r"(?:how (?:do|can|to|should)|step[- ]by[- ]step|guide|tutorial|instructions?|"
        r"hoe (?:kan|moet|doe)|stap voor stap|"
        r"comment (?:faire|puis)|étape par étape)",
        re.IGNORECASE,
    )),
    # personal — about the user
    ("personal", re.compile(
        r"(?:(?:about me|do you (?:know|remember)\b|what (?:do you|did i)\b|"
        r"you told me|i told you|i said|you said|my name|my city|my birthday|my age)|"
        r"(?:over mij|weet je nog|ken je mij|wat weet je over mij|mijn naam)|"
        r"(?:\u00e0 propos de moi|tu te souviens|tu sais sur moi|mon nom))",
        re.IGNORECASE,
    )),
    # time-based
    ("time_based", re.compile(
        r"(?:when (?:is|was|will|does|did)|what time|what date|deadline|"
        r"how long (?:until|ago|since)|schedule|tomorrow|yesterday|next week|"
        r"wanneer|hoe lang (?:tot|geleden)|morgen|gisteren|volgende week|"
        r"quand|à quelle heure|demain|hier|la semaine prochaine)",
        re.IGNORECASE,
    )),
    # location-based
    ("location", re.compile(
        r"(?:where (?:is|are|can|do)|nearest|closest|address|location|directions? to|"
        r"in (?:brussels|antwerp|ghent|bruges|liège|namur|leuven|charleroi|"
        r"belgium|flanders|wallonia|bruxelles)|"
        r"waar (?:is|zijn|kan|ligt)|dichtsbijzijnde|adres|"
        r"où (?:est|se trouve|sont)|le plus proche|adresse)",
        re.IGNORECASE,
    )),
    # factual — broad catch for information-seeking questions
    ("factual", re.compile(
        r"(?:what (?:is|are|was|were)|who (?:is|was|are)|which|"
        r"how (?:many|much|old|far|big|tall)|tell me about|explain|"
        r"wat (?:is|zijn|was)|wie (?:is|was|zijn)|hoeveel|vertel me over|"
        r"(?:qu'est-ce que|qui est|combien|parle-moi de|quel(?:le)?s?))",
        re.IGNORECASE,
    )),
]


@dataclass(frozen=True, slots=True)
class QuestionCategory:
    """Result of question sub-classification."""

    category: str          # one of QUESTION_CATEGORIES
    strategy: str          # corresponding answer strategy
    confidence: float      # 0.0–1.0 heuristic confidence


def classify_question(text: str, sub_intent: Optional[str] = None) -> QuestionCategory:
    """Classify a question into a fine-grained category.

    Uses the existing LLM *sub_intent* as a strong hint when available,
    then falls back to regex pattern matching.

    Parameters
    ----------
    text : str
        The raw user query.
    sub_intent : str | None
        The sub-intent already produced by the LLM intent classifier
        (e.g. ``"procedural"``, ``"personal"``, ``"comparison"``).

    Returns
    -------
    QuestionCategory
        Category, strategy, and confidence score.
    """
    # ── fast hint from existing LLM sub-intent ───────────────────────
    _SUB_INTENT_MAP = {
        "procedural":   "how_to",
        "comparison":   "comparison",
        "personal":     "personal",
        "troubleshoot": "how_to",
    }
    if sub_intent and sub_intent in _SUB_INTENT_MAP:
        cat = _SUB_INTENT_MAP[sub_intent]
        return QuestionCategory(
            category=cat,
            strategy=CATEGORY_STRATEGY[cat],
            confidence=0.85,
        )

    # ── regex pattern scan ───────────────────────────────────────────
    normalized = (text or "").strip()
    if not normalized:
        return QuestionCategory("factual", CATEGORY_STRATEGY["factual"], 0.3)

    for cat, pattern in _PATTERNS:
        if pattern.search(normalized):
            return QuestionCategory(
                category=cat,
                strategy=CATEGORY_STRATEGY[cat],
                confidence=0.75,
            )

    # ── default: factual ─────────────────────────────────────────────
    return QuestionCategory("factual", CATEGORY_STRATEGY["factual"], 0.4)
