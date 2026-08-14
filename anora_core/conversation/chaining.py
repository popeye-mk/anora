"""Multi-action query detection, splitting, and sequential execution (Milestones F1/F2).

Detects queries that contain multiple chained actions separated by
conjunctions like "and then", "and save", "and remind me", "after that",
and splits them into an ordered action list.  Provides sequential execution
with context passing between skills.

Public API:
    detect_multi_action(text) -> list[str]
        Returns a list of action strings.  Single-action queries return
        a one-element list.  Empty/blank input returns an empty list.
    execute_skill_chain(actions, dispatch_fn) -> ChainResult
        Runs each action through *dispatch_fn* sequentially, passing the
        previous result as context to the next action.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, List, Optional


# ---------------------------------------------------------------------------
# Splitting patterns — ordered from most specific to least specific
# ---------------------------------------------------------------------------
# Each pattern is a compiled regex that matches a *boundary* between two
# independent actions.  We split on the boundary and keep both sides.

_SPLIT_PATTERNS: List[re.Pattern[str]] = [
    # English
    re.compile(
        r"\s+and\s+then\s+",
        re.I,
    ),
    re.compile(
        r"\s+after\s+that[,]?\s+",
        re.I,
    ),
    re.compile(
        r"\s+then\s+(?=\w)",
        re.I,
    ),
    # "... and save/remind/send/set/add/create/delete/remove/play/open/search ..."
    re.compile(
        r"\s+and\s+(?=(?:save|remind|send|set|add|create|delete|remove|play|open|search|find|show|tell|list|check|start|stop|note)\b)",
        re.I,
    ),
    # "... also save/remind/... ..."
    re.compile(
        r"\s+also\s+(?=(?:save|remind|send|set|add|create|delete|remove|play|open|search|find|show|tell|list|check|start|stop|note)\b)",
        re.I,
    ),
    # Dutch
    re.compile(
        r"\s+en\s+dan\s+",
        re.I,
    ),
    re.compile(
        r"\s+daarna[,]?\s+",
        re.I,
    ),
    re.compile(
        r"\s+en\s+(?=(?:sla|bewaar|herinner|stuur|zoek|open|verwijder|maak|speel|toon|noteer)\b)",
        re.I,
    ),
    # French
    re.compile(
        r"\s+et\s+(?:puis|ensuite)\s+",
        re.I,
    ),
    re.compile(
        r"\s+après\s+(?:ça|cela)[,]?\s+",
        re.I,
    ),
    re.compile(
        r"\s+et\s+(?=(?:sauvegarde|rappelle|envoie|cherche|ouvre|supprime|crée|joue|montre|note)\b)",
        re.I,
    ),
]

# ---------------------------------------------------------------------------
# Guard patterns — contexts where "and then" etc. are NOT action boundaries
# ---------------------------------------------------------------------------
# Quoted strings, conditional clauses, definitions — splitting here would
# break the user's intent.

_GUARD_PATTERNS: List[re.Pattern[str]] = [
    # Inside quotes
    re.compile(r'"[^"]*"'),
    re.compile(r"'[^']*'"),
    # "if ... and then ..." is a conditional, not a chain
    re.compile(r"\bif\b.+\band\s+then\b", re.I),
]


def _is_guarded(text: str) -> bool:
    """Return True if the text contains structures that should block splitting."""
    for pat in _GUARD_PATTERNS:
        if pat.search(text):
            return True
    return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def detect_multi_action(text: str) -> List[str]:
    """Split a user query into individual action strings.

    Returns
    -------
    list[str]
        A list of trimmed, non-empty action strings in execution order.
        - If the query contains no chaining pattern, returns ``[text]``.
        - If the input is blank/empty, returns ``[]``.

    Examples
    --------
    >>> detect_multi_action("search Belgian electricity prices and save a note about cheapest")
    ['search Belgian electricity prices', 'save a note about cheapest']

    >>> detect_multi_action("set a timer for 5 minutes and then remind me to check the oven")
    ['set a timer for 5 minutes', 'remind me to check the oven']

    >>> detect_multi_action("what time is it")
    ['what time is it']
    """
    if not text or not text.strip():
        return []

    cleaned = text.strip()

    # Do not split if guarded (quotes, conditionals).
    if _is_guarded(cleaned):
        return [cleaned]

    # Try each pattern; use the first one that produces a split.
    for pattern in _SPLIT_PATTERNS:
        parts = pattern.split(cleaned)
        if len(parts) > 1:
            actions = [p.strip() for p in parts if p and p.strip()]
            if len(actions) > 1:
                return actions

    return [cleaned]


# ---------------------------------------------------------------------------
# F2 — Sequential skill execution with context passing
# ---------------------------------------------------------------------------

@dataclass
class ChainResult:
    """Aggregated result of a sequential skill chain.

    Attributes
    ----------
    ok : bool
        True if *all* steps succeeded; False if any step failed.
    message : str
        Combined output from all steps, separated by newlines.
    steps : list[dict]
        Per-step detail: ``{"action": str, "ok": bool, "message": str}``.
    """

    ok: bool = True
    message: str = ""
    steps: list = field(default_factory=list)


# Sentinel context key injected into *dispatch_fn* kwargs so the skill
# dispatch layer can forward prior-step output to the next skill.
CHAIN_CONTEXT_KEY = "_chain_prior_result"


def execute_skill_chain(
    actions: List[str],
    dispatch_fn: Callable[..., Any],
) -> ChainResult:
    """Run *actions* sequentially, passing each result as context to the next.

    Parameters
    ----------
    actions : list[str]
        Ordered list of action strings (from :func:`detect_multi_action`).
    dispatch_fn : callable
        ``dispatch_fn(action_text, **kwargs)`` — a function that dispatches a
        single action and returns an object with ``.ok`` and ``.message``
        attributes (typically ``CommandResult``).  On the second step and
        beyond, ``dispatch_fn`` is called with the extra keyword argument
        ``_chain_prior_result`` containing the previous step's ``.message``.

    Returns
    -------
    ChainResult
        Aggregated result.  ``ok`` is True only when every step succeeds.
        ``message`` is the concatenation of all step outputs.  ``steps``
        contains per-step details for observability.
    """
    chain = ChainResult()
    prior_message: Optional[str] = None

    for action in actions:
        kwargs: dict = {}
        if prior_message is not None:
            kwargs[CHAIN_CONTEXT_KEY] = prior_message

        try:
            result = dispatch_fn(action, **kwargs)
        except Exception as exc:
            result_ok = False
            result_msg = f"Error executing '{action}': {exc}"
        else:
            result_ok = getattr(result, "ok", True)
            result_msg = getattr(result, "message", "") or ""

        chain.steps.append({"action": action, "ok": result_ok, "message": result_msg})

        if not result_ok:
            chain.ok = False

        prior_message = result_msg

    chain.message = "\n".join(s["message"] for s in chain.steps if s["message"])
    return chain
