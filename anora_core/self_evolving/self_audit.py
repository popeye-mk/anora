"""
Self-Audit & Self-Correction Loop (Steps 1.4 + 3.5).

After the dispatcher generates an answer, this module performs a second-pass
audit that checks:

1. **Memory contradiction** (CHECK 1): Does the answer contradict any known
   memory fact?
2. **Session contradiction** (CHECK 1b): Does the answer contradict anything
   said earlier in this session?
3. **Hallucination** (CHECK 2): Does the answer contain unverifiable claims
   not backed by KB or memory?
4. **Missing context** (CHECK 3): Is there a memory fact that was NOT used
   but would have improved this answer?
5. **Completeness** (CHECK 4): Does the answer address the full question?

If any check FAILS:
  - Regenerate the answer once with the failed check as additional constraint.
  - If CHECK 3 fires (missing context): inject the missing memory fact and retry.
  - If regenerated answer passes all checks → send it.
  - If regenerated answer still fails → output safe fallback.
  - This loop runs ONCE maximum per answer (no infinite loops).

Config keys (anora_config.json):
    self_audit_enabled          – bool, default True
    self_audit_max_retries      – int,  default 1
    self_audit_log_enabled      – bool, default True
    self_correction_loop_enabled – bool, default True

Public API:
    audit_answer(query, answer, memory_facts, session_history, cfg, ...)
        -> SelfAuditResult
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Set

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class AuditCheck:
    """Result of a single audit check."""
    name: str           # "memory_contradiction" | "session_contradiction" | "unverifiable_claim" | "missing_context" | "completeness"
    passed: bool
    details: str = ""
    missing_facts: Optional[List[str]] = None  # For missing_context check: facts that should have been used


@dataclass
class SelfAuditResult:
    """Aggregate result of the self-audit pass."""
    original_answer: str
    final_answer: str
    checks: List[AuditCheck] = field(default_factory=list)
    was_regenerated: bool = False
    regeneration_helped: bool = False
    used_fallback: bool = False
    missing_context_injected: bool = False  # Step 3.5: missing memory fact was injected

    @property
    def all_passed(self) -> bool:
        return all(c.passed for c in self.checks)

    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["all_passed"] = self.all_passed
        return d


# ---------------------------------------------------------------------------
# Trilingual safe fallback messages
# ---------------------------------------------------------------------------

_SAFE_FALLBACKS: Dict[str, str] = {
    "en": (
        "I want to make sure I give you accurate information — "
        "can you clarify what you'd like to know?"
    ),
    "nl": (
        "Ik wil er zeker van zijn dat ik je correcte informatie geef — "
        "kun je verduidelijken wat je wilt weten?"
    ),
    "fr": (
        "Je veux m'assurer de vous donner des informations exactes — "
        "pourriez-vous préciser ce que vous souhaitez savoir ?"
    ),
}

_UNCERTAIN_NOTES: Dict[str, str] = {
    "en": "I'm not fully certain about this, but here's what I found: ",
    "nl": "Ik ben hier niet helemaal zeker van, maar dit is wat ik vond: ",
    "fr": "Je ne suis pas tout à fait certain(e) de cela, mais voici ce que j'ai trouvé : ",
}


def _get_language_key(language: str) -> str:
    """Normalise a language string to 'en', 'nl', or 'fr'."""
    if not language:
        return "en"
    lang = language.lower().strip()
    if lang in ("nl", "dutch", "nederlands"):
        return "nl"
    if lang in ("fr", "french", "français", "francais"):
        return "fr"
    return "en"


# ---------------------------------------------------------------------------
# Text analysis helpers
# ---------------------------------------------------------------------------

# Stop words excluded from keyword extraction (trilingual).
_STOP_WORDS: frozenset = frozenset({
    # English
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could",
    "should", "may", "might", "shall", "can", "to", "of", "in", "for",
    "on", "with", "at", "by", "from", "as", "into", "through", "during",
    "before", "after", "above", "below", "between", "out", "off", "over",
    "under", "again", "further", "then", "once", "here", "there", "when",
    "where", "why", "how", "all", "both", "each", "few", "more", "most",
    "other", "some", "such", "no", "nor", "not", "only", "own", "same",
    "so", "than", "too", "very", "just", "because", "but", "and", "or",
    "if", "while", "about", "up", "it", "its", "this", "that", "these",
    "those", "i", "me", "my", "we", "our", "you", "your", "he", "him",
    "his", "she", "her", "they", "them", "their", "what", "which", "who",
    "whom", "also", "still", "already", "yet", "even",
    # Dutch
    "de", "het", "een", "en", "van", "ik", "te", "dat", "die", "op",
    "hij", "zij", "ze", "er", "maar", "niet", "ook", "met", "voor",
    "aan", "om", "dan", "nog", "al", "wel", "geen", "ja", "nee",
    # French
    "le", "la", "les", "un", "une", "des", "du", "et", "est", "en",
    "que", "qui", "dans", "ce", "il", "ne", "sur", "se", "pas", "plus",
    "par", "je", "avec", "tout", "faire", "son", "mais", "comme", "on",
    "peut", "nous", "vous", "ou", "si", "leur",
})

_NEGATION_MARKERS: frozenset = frozenset({
    "not", "no", "never", "neither", "nor", "isn't", "aren't",
    "wasn't", "weren't", "won't", "don't", "doesn't", "didn't",
    "can't", "cannot", "shouldn't", "wouldn't", "couldn't",
    # Apostrophe-less typo forms ("dont live in antwerp"): the
    # tokenizer strips punctuation, so these are what typed
    # contractions without apostrophes look like.
    "dont", "doesnt", "didnt", "isnt", "arent", "wasnt", "werent",
    "wont", "cant", "shouldnt", "wouldnt", "couldnt",
    "false", "incorrect", "wrong", "untrue",
    "niet", "geen", "nooit",  # Dutch
    "ne", "pas", "jamais", "aucun",  # French
})


def _tokenize(text: str) -> List[str]:
    """Split text into lowercase word tokens.

    English "n't" contractions are expanded to "not" BEFORE splitting:
    the token regex strips apostrophes, which used to shatter "don't"
    into ["don", "t"] — neither of which is in _NEGATION_MARKERS — so
    every contracted English negation was invisible to the
    contradiction check ("You don't live in Antwerp" vs "I live in
    Antwerp" was not flagged).
    """
    lowered = text.lower().replace("won't", "will not").replace("can't", "can not")
    lowered = re.sub(r"n't\b", " not", lowered)
    return re.findall(r"[a-zA-ZÀ-ÿ0-9]+", lowered)


def _extract_keywords(text: str) -> Set[str]:
    """Extract meaningful keywords (excluding stop words)."""
    return {t for t in _tokenize(text) if t not in _STOP_WORDS and len(t) > 1}


def _extract_topic_keywords(text: str) -> Set[str]:
    """Like _extract_keywords, but also excludes pure numbers.

    Used only for contradiction/topic-overlap checks, where numeric
    tokens (e.g. IP-range digits like 192/168/16) frequently cause
    coincidental overlap between unrelated texts. NOT used for
    unverifiable-claim checking, which relies on numbers being
    counted as keywords (a fabricated number with zero context
    support is exactly the kind of claim that check needs to catch).
    """
    return {t for t in _tokenize(text) if t not in _STOP_WORDS and len(t) > 1 and not t.isdigit()}


# Negation scoping (Finding #4).
#
# A negation marker scopes primarily *forward* over the words it modifies
# ("not allergic", "cannot eat", "sluit niet ..."), and to a lesser extent
# backward for postposed negation (Dutch "sluit niet"). Crucially, the scope
# stops at a clause boundary (a conjunction/connector) or another negation
# marker, so a negation in one clause does not leak onto keywords in a
# neighbouring clause.
#
# This is what an earlier fixed *symmetric* window could not do: in "allergic
# to peanuts and cannot eat them", a symmetric window let "cannot" reach back
# over "and" and wrongly mark "allergic"/"peanuts" as negated, making that
# fact look identical to the answer "not allergic to peanuts" — so the real
# contradiction was missed. Clause-bounded directional scoping keeps "cannot"
# attached to "eat" only, exposing the asymmetry.
_NEGATION_FWD_WINDOW = 5   # tokens scanned forward from a negation marker
_NEGATION_BACK_WINDOW = 2  # tokens scanned backward (postposed negation)

# Conjunctions / connectors that terminate a negation's scope (trilingual).
_CLAUSE_BOUNDARIES: frozenset = frozenset({
    # English
    "and", "but", "or", "because", "however", "although", "though",
    "while", "whereas", "yet", "so", "then",
    # Dutch
    "en", "maar", "of", "omdat", "want", "terwijl", "dus",
    # French
    "et", "mais", "ou", "car", "parce", "tandis", "donc",
})


def _negated_keywords(tokens: List[str], keywords: Set[str]) -> Set[str]:
    """Return the subset of `keywords` that fall within the *scope* of a
    negation marker in `tokens`.

    Scope is directional and clause-bounded rather than a symmetric fixed
    window: scanning stops at a clause boundary (see ``_CLAUSE_BOUNDARIES``)
    or another negation marker. This identifies which specific keyword a
    negation actually modifies — e.g. in "allergic to peanuts and cannot eat
    them" the negation "cannot" scopes only over "eat" (blocked from
    "allergic"/"peanuts" by "and"), whereas in "not allergic to peanuts" it
    scopes over "allergic" and "peanuts". Comparing the scoped-negation sets
    of two texts on their shared keywords therefore detects paraphrased
    contradictions a whole-text or symmetric-window check would miss.
    """
    if not keywords:
        return set()
    negated: Set[str] = set()
    n = len(tokens)
    for idx, tok in enumerate(tokens):
        if tok not in _NEGATION_MARKERS:
            continue
        # Forward scope (primary): "not X", "cannot Y", "geen Z".
        for j in range(idx + 1, min(n, idx + 1 + _NEGATION_FWD_WINDOW)):
            t = tokens[j]
            if t in _CLAUSE_BOUNDARIES or t in _NEGATION_MARKERS:
                break
            if t in keywords:
                negated.add(t)
        # Backward scope (secondary): postposed negation, e.g. Dutch
        # "sluit niet". Kept small and clause-bounded so it cannot leak
        # across "and" onto a previous clause's keywords.
        for j in range(idx - 1, max(-1, idx - 1 - _NEGATION_BACK_WINDOW), -1):
            t = tokens[j]
            if t in _CLAUSE_BOUNDARIES or t in _NEGATION_MARKERS:
                break
            if t in keywords:
                negated.add(t)
    return negated


# ---------------------------------------------------------------------------
# Optional dependency-parse negation scope (spaCy) — Finding #4 follow-up.
#
# The heuristic above is clause-bounded but still word-distance based. A true
# dependency parse resolves exactly which token a negation grammatically
# modifies, which matters most for the safety-relevant contradiction check
# (allergy / medication / emergency facts). This backend is OPT-IN via config
# (``self_audit_negation_use_dependency_parse``) and degrades gracefully to the
# heuristic whenever spaCy or its model is not installed — so the default
# behaviour is unchanged and no new hard dependency is introduced.
# ---------------------------------------------------------------------------

_SPACY_CACHE: Dict[str, Any] = {}  # model_name -> nlp | None (None = load failed)


def _load_spacy(model_name: str):
    """Lazy-load and cache a spaCy pipeline.

    Returns the nlp object, or None if spaCy or the model is unavailable — in
    which case the caller falls back to the heuristic. The result (including
    None) is cached so a missing install is only probed once.
    """
    if model_name in _SPACY_CACHE:
        return _SPACY_CACHE[model_name]
    nlp = None
    try:
        import spacy  # type: ignore
        try:
            # Only the parser is needed for negation scope; disable the rest
            # for speed. Keep the parser (do NOT disable "parser").
            nlp = spacy.load(model_name, disable=["ner", "lemmatizer", "textcat"])
        except Exception:
            nlp = None
    except Exception:
        nlp = None
    if nlp is None:
        _log.info(
            "self_audit: spaCy dependency negation unavailable for model '%s'; "
            "falling back to heuristic negation scope.", model_name,
        )
    _SPACY_CACHE[model_name] = nlp
    return nlp


def _negated_keywords_dependency(
    text: str, keywords: Set[str], model_name: str
) -> Optional[Set[str]]:
    """Negation scope via a spaCy dependency parse.

    For each negation (dependency label ``neg`` or a known negation marker),
    the token it grammatically attaches to (its *head*) and the content words
    in that head's subtree are treated as negated. e.g. "not allergic to
    peanuts" -> head ``allergic``, subtree includes ``peanuts`` (both negated);
    "allergic to peanuts and cannot eat them" -> the negation of "cannot"
    attaches to ``eat`` only, leaving ``allergic``/``peanuts`` un-negated.

    Returns the subset of ``keywords`` that are negated, or ``None`` if spaCy
    or the model is unavailable (signal for the caller to use the heuristic).
    """
    if not keywords:
        return set()
    nlp = _load_spacy(model_name)
    if nlp is None:
        return None
    try:
        doc = nlp(text)
    except Exception:
        return None
    negated: Set[str] = set()
    for tok in doc:
        if tok.dep_ != "neg" and tok.lower_ not in _NEGATION_MARKERS:
            continue
        head = tok.head
        for sub in head.subtree:
            if sub.lower_ in keywords:
                negated.add(sub.lower_)
        if head.lower_ in keywords:
            negated.add(head.lower_)
    return negated


def _scoped_negations(
    text: str,
    tokens: List[str],
    keywords: Set[str],
    use_dependency_parse: bool = False,
    spacy_model: str = "en_core_web_sm",
) -> Set[str]:
    """Return the negated subset of ``keywords``.

    Uses the spaCy dependency parser when enabled *and* available; otherwise
    (default, or on any failure) the clause-bounded heuristic ``_negated_keywords``.
    """
    if use_dependency_parse:
        dep = _negated_keywords_dependency(text, keywords, spacy_model)
        if dep is not None:
            return dep
    return _negated_keywords(tokens, keywords)


def _split_sentences(text: str) -> List[str]:
    """Split text into sentences."""
    sentences = re.split(r"[.!?]+(?:\s|$)", text)
    return [s.strip() for s in sentences if s.strip()]


# ---------------------------------------------------------------------------
# Core audit checks
# ---------------------------------------------------------------------------

def _check_memory_contradiction(
    answer: str,
    memory_facts: List[Dict[str, Any]],
    *,
    use_dependency_parse: bool = False,
    spacy_model: str = "en_core_web_sm",
) -> AuditCheck:
    """Check if the answer contradicts any known memory fact.

    Uses keyword overlap + negation asymmetry to detect contradictions.
    A contradiction is flagged when the answer and a memory fact share
    significant topic overlap but differ in negation markers.

    Parameters
    ----------
    answer : str
        The generated answer text.
    memory_facts : list[dict]
        Memory facts, each with at least a ``"value"`` or ``"text"`` key.

    Returns
    -------
    AuditCheck
        With ``passed=True`` if no contradiction found.
    """
    if not memory_facts:
        return AuditCheck(name="memory_contradiction", passed=True,
                          details="no memory facts to check against")

    answer_tokens = _tokenize(answer)
    answer_keywords = _extract_topic_keywords(answer)

    for fact in memory_facts:
        fact_text = ""
        if isinstance(fact, str):
            fact_text = fact
        elif isinstance(fact, dict):
            fact_text = str(fact.get("value", fact.get("text", fact.get("content", ""))))
        if not fact_text.strip():
            continue

        fact_tokens = _tokenize(fact_text)
        fact_keywords = _extract_topic_keywords(fact_text)

        # Required overlap scales with the smaller keyword set, rather than
        # a flat count. A flat threshold of 4 works for long documents
        # (avoiding coincidental overlap) but misses genuine contradictions
        # in short exchanges, e.g. "peanuts are not a problem" vs "allergic
        # to peanuts, cannot eat them" only shares 2 keywords total.
        # Scale to at least half the smaller set, floor 2, ceiling 4.
        shared_keywords = answer_keywords & fact_keywords
        min_keyword_count = min(len(answer_keywords), len(fact_keywords))
        required_overlap = min(4, max(2, (min_keyword_count + 1) // 2))
        if len(shared_keywords) < required_overlap:
            continue

        # Check negation asymmetry, but only for negations that are actually
        # near a shared keyword (proximity-based) -- not just present anywhere
        # in the full fact/answer text.
        answer_negated_shared = _scoped_negations(
            answer, answer_tokens, shared_keywords, use_dependency_parse, spacy_model)
        fact_negated_shared = _scoped_negations(
            fact_text, fact_tokens, shared_keywords, use_dependency_parse, spacy_model)

        if answer_negated_shared != fact_negated_shared:
            return AuditCheck(
                name="memory_contradiction",
                passed=False,
                details=f"answer contradicts memory fact: '{fact_text[:120]}' "
                        f"(shared topics: {', '.join(sorted(shared_keywords)[:5])}, "
                        f"negated in answer: {sorted(answer_negated_shared)}, "
                        f"negated in fact: {sorted(fact_negated_shared)})",
            )

    return AuditCheck(name="memory_contradiction", passed=True,
                      details="no contradictions with memory")


def _check_session_contradiction(
    answer: str,
    session_history: List[Dict[str, Any]],
    *,
    use_dependency_parse: bool = False,
    spacy_model: str = "en_core_web_sm",
) -> AuditCheck:
    """Check if the answer contradicts anything said earlier in this session.

    Examines assistant responses in the session history for negation
    asymmetry on overlapping topics.

    Parameters
    ----------
    answer : str
        The generated answer text.
    session_history : list[dict]
        Conversation history entries with ``"role"`` and ``"text"`` keys.

    Returns
    -------
    AuditCheck
        With ``passed=True`` if no session contradiction found.
    """
    if not session_history:
        return AuditCheck(name="session_contradiction", passed=True,
                          details="no session history to check against")

    answer_tokens = _tokenize(answer)
    answer_keywords = _extract_topic_keywords(answer)

    # Only check previous assistant responses (not user messages)
    for entry in session_history:
        role = (entry.get("role") or "").lower()
        if role != "assistant":
            continue
        prev_text = entry.get("text", "")
        if not prev_text.strip():
            continue

        prev_tokens = _tokenize(prev_text)
        prev_keywords = _extract_topic_keywords(prev_text)

        # Proportional overlap requirement, matching _check_memory_contradiction:
        # short conversational turns share few keywords even when directly
        # opposed, so a flat threshold of 4 misses real contradictions.
        shared_keywords = answer_keywords & prev_keywords
        min_keyword_count = min(len(answer_keywords), len(prev_keywords))
        required_overlap = min(4, max(2, (min_keyword_count + 1) // 2))
        if len(shared_keywords) < required_overlap:
            continue

        # Scope-based negation asymmetry (Finding #4): compare which shared
        # keywords each side actually negates, using clause-bounded scoping
        # rather than whole-text presence.
        answer_negated_shared = _scoped_negations(
            answer, answer_tokens, shared_keywords, use_dependency_parse, spacy_model)
        prev_negated_shared = _scoped_negations(
            prev_text, prev_tokens, shared_keywords, use_dependency_parse, spacy_model)
        if answer_negated_shared != prev_negated_shared:
            return AuditCheck(
                name="session_contradiction",
                passed=False,
                details=f"answer contradicts earlier session response: "
                        f"'{prev_text[:120]}' "
                        f"(shared topics: {', '.join(sorted(shared_keywords)[:5])}, "
                        f"negated in answer: {sorted(answer_negated_shared)}, "
                        f"negated earlier: {sorted(prev_negated_shared)})",
            )

    return AuditCheck(name="session_contradiction", passed=True,
                      details="no contradictions with session history")


def _check_unverifiable_claims(
    answer: str,
    memory_facts: List[Dict[str, Any]],
    kb_context: Optional[List[str]] = None,
) -> AuditCheck:
    """Check if the answer contains claims not backed by KB or memory.

    Extracts substantive sentences from the answer and checks whether
    each has sufficient keyword support in the combined memory + KB
    context.  If more than half of the substantive sentences are
    unsupported, the check fails.

    Parameters
    ----------
    answer : str
        The generated answer text.
    memory_facts : list[dict]
        Memory facts for context.
    kb_context : list[str], optional
        KB retrieval context strings.

    Returns
    -------
    AuditCheck
        With ``passed=True`` if claims are sufficiently verifiable.
    """
    # Build combined context blob
    context_parts: List[str] = []
    for fact in (memory_facts or []):
        if isinstance(fact, str):
            context_parts.append(fact)
        elif isinstance(fact, dict):
            val = str(fact.get("value", fact.get("text", fact.get("content", ""))))
            if val.strip():
                context_parts.append(val)
    for ctx in (kb_context or []):
        if ctx and ctx.strip():
            context_parts.append(ctx)

    # If no context at all, we can't verify anything — but we don't
    # want to block every answer when context is unavailable.
    # Only flag if the answer makes specific factual claims.
    if not context_parts:
        # Check if answer contains specific factual markers (numbers, dates, names)
        has_specifics = bool(re.search(r"\b\d{2,}\b", answer))  # numbers
        has_specifics = has_specifics or bool(re.search(r"\b[A-Z][a-z]+\s+[A-Z][a-z]+\b", answer))  # proper nouns
        if has_specifics:
            return AuditCheck(
                name="unverifiable_claim",
                passed=False,
                details="answer contains specific claims but no context available to verify",
            )
        return AuditCheck(name="unverifiable_claim", passed=True,
                          details="no context available but answer has no specific claims")

    context_blob = " ".join(context_parts).lower()
    context_tokens = set(_tokenize(context_blob))

    sentences = _split_sentences(answer)
    if not sentences:
        return AuditCheck(name="unverifiable_claim", passed=True,
                          details="no substantive sentences to verify")

    # Filter to substantive sentences (>= 5 words, not filler)
    _FILLER_RE = re.compile(
        r"^(sure|okay|of course|certainly|here|let me|hope this|feel free|you're welcome)",
        re.I,
    )
    substantive = [
        s for s in sentences
        if len(s.split()) >= 5 and not _FILLER_RE.match(s)
    ]
    if not substantive:
        return AuditCheck(name="unverifiable_claim", passed=True,
                          details="no substantive claims to verify")

    unsupported_count = 0
    unsupported_examples: List[str] = []
    for sent in substantive:
        sent_keywords = _extract_keywords(sent)
        if not sent_keywords:
            continue
        matched = sum(1 for kw in sent_keywords if kw in context_tokens)
        ratio = matched / len(sent_keywords) if sent_keywords else 0
        if ratio < 0.3:  # less than 30% keyword overlap → unsupported
            unsupported_count += 1
            if len(unsupported_examples) < 2:
                unsupported_examples.append(sent[:80])

    # Fail if more than half of substantive sentences are unsupported
    threshold = len(substantive) / 2
    if unsupported_count > threshold:
        return AuditCheck(
            name="unverifiable_claim",
            passed=False,
            details=f"{unsupported_count}/{len(substantive)} claims unsupported. "
                    f"Examples: {'; '.join(unsupported_examples)}",
        )

    return AuditCheck(name="unverifiable_claim", passed=True,
                      details=f"{len(substantive) - unsupported_count}/{len(substantive)} claims verified")


# ---------------------------------------------------------------------------
# Step 3.5: CHECK 3 — Missing context
# ---------------------------------------------------------------------------

def _check_missing_context(
    answer: str,
    query: str,
    memory_facts: List[Dict[str, Any]],
) -> AuditCheck:
    """Check if there is a relevant memory fact NOT used in the answer.

    Identifies memory facts whose topic overlaps with the *query* but whose
    content keywords are absent from the *answer*.  When such a fact exists
    the answer could have been improved by including it.

    Parameters
    ----------
    answer : str
        The generated answer text.
    query : str
        The user's original question.
    memory_facts : list[dict]
        All available memory facts.

    Returns
    -------
    AuditCheck
        With ``passed=True`` if no useful memory fact was missed.
    """
    if not memory_facts:
        return AuditCheck(name="missing_context", passed=True,
                          details="no memory facts available")

    query_keywords = _extract_keywords(query)
    answer_keywords = _extract_keywords(answer)
    missing: List[str] = []

    for fact in memory_facts:
        fact_text = ""
        if isinstance(fact, str):
            fact_text = fact
        elif isinstance(fact, dict):
            fact_text = str(fact.get("value", fact.get("text", fact.get("content", ""))))
        if not fact_text.strip():
            continue

        fact_keywords = _extract_keywords(fact_text)

        # Fact must be relevant to the query (≥ 2 shared keywords with query)
        query_overlap = query_keywords & fact_keywords
        if len(query_overlap) < 2:
            continue

        # Fact content must be largely absent from the answer
        answer_overlap = answer_keywords & fact_keywords
        # If less than 40% of the fact's keywords appear in the answer,
        # the fact was not used
        if fact_keywords and (len(answer_overlap) / len(fact_keywords)) < 0.4:
            missing.append(fact_text[:150])

    if missing:
        return AuditCheck(
            name="missing_context",
            passed=False,
            details=f"{len(missing)} relevant memory fact(s) not used in answer. "
                    f"First: '{missing[0][:100]}'",
            missing_facts=missing[:3],  # Keep top 3 for injection
        )

    return AuditCheck(name="missing_context", passed=True,
                      details="all relevant memory facts were used")


# ---------------------------------------------------------------------------
# Step 3.5: CHECK 4 — Completeness
# ---------------------------------------------------------------------------

# Question-word patterns that indicate sub-questions or multi-part queries.
_QUESTION_WORDS_RE = re.compile(
    r"\b(what|where|when|who|why|how|which|"
    r"wat|waar|wanneer|wie|waarom|hoe|welke|"
    r"quoi|où|quand|qui|pourquoi|comment|quel|quelle)\b",
    re.I,
)


def _check_completeness(
    answer: str,
    query: str,
) -> AuditCheck:
    """Check if the answer addresses the full question.

    Detects multi-part questions (e.g. "What is X and where is Y?") and
    verifies that the answer contains keywords relevant to each part.

    Parameters
    ----------
    answer : str
        The generated answer text.
    query : str
        The user's original question.

    Returns
    -------
    AuditCheck
        With ``passed=True`` if the answer addresses the full question.
    """
    if not query or not answer:
        return AuditCheck(name="completeness", passed=True,
                          details="empty query or answer")

    # Split query into sub-questions by conjunctions / question marks
    # e.g. "What is X and where is Y?" → ["What is X", "where is Y"]
    parts = re.split(r"\band\b|\bet\b|\ben\b|[?]", query, flags=re.I)
    parts = [p.strip() for p in parts if p.strip() and len(p.strip()) > 3]

    if len(parts) <= 1:
        # Single-part question — check that the answer has meaningful
        # keyword overlap with the query
        query_keywords = _extract_keywords(query)
        answer_keywords = _extract_keywords(answer)
        if query_keywords:
            overlap = query_keywords & answer_keywords
            ratio = len(overlap) / len(query_keywords)
            if ratio < 0.2 and len(query_keywords) >= 3:
                return AuditCheck(
                    name="completeness",
                    passed=False,
                    details=f"answer has low topic overlap with query "
                            f"({len(overlap)}/{len(query_keywords)} keywords, "
                            f"ratio={ratio:.2f})",
                )
        return AuditCheck(name="completeness", passed=True,
                          details="single-part question addressed")

    # Multi-part question — check each part
    answer_keywords = _extract_keywords(answer)
    unanswered_parts: List[str] = []

    for part in parts:
        part_keywords = _extract_keywords(part)
        if not part_keywords or len(part_keywords) < 2:
            continue
        overlap = part_keywords & answer_keywords
        ratio = len(overlap) / len(part_keywords) if part_keywords else 1.0
        if ratio < 0.25:
            unanswered_parts.append(part[:80])

    if unanswered_parts:
        return AuditCheck(
            name="completeness",
            passed=False,
            details=f"{len(unanswered_parts)} part(s) of the question not addressed: "
                    f"{'; '.join(unanswered_parts[:2])}",
        )

    return AuditCheck(name="completeness", passed=True,
                      details=f"all {len(parts)} parts of the question addressed")


# ---------------------------------------------------------------------------
# Internal: run all checks on an answer
# ---------------------------------------------------------------------------

def _run_all_checks(
    answer: str,
    query: str,
    memory_facts: List[Dict[str, Any]],
    session_history: List[Dict[str, Any]],
    kb_context: Optional[List[str]],
    correction_loop: bool = True,
    *,
    use_dependency_parse: bool = False,
    spacy_model: str = "en_core_web_sm",
) -> List[AuditCheck]:
    """Run all audit checks (original 3 + Step 3.5 additions).

    Parameters
    ----------
    correction_loop : bool
        When True, include the Step 3.5 checks (missing_context, completeness).
    use_dependency_parse, spacy_model :
        Forwarded to the contradiction checks to select the negation-scope
        backend (spaCy dependency parse when enabled+available, else heuristic).
    """
    checks = [
        _check_memory_contradiction(
            answer, memory_facts,
            use_dependency_parse=use_dependency_parse, spacy_model=spacy_model),
        _check_session_contradiction(
            answer, session_history,
            use_dependency_parse=use_dependency_parse, spacy_model=spacy_model),
        _check_unverifiable_claims(answer, memory_facts, kb_context),
    ]
    if correction_loop:
        checks.append(_check_missing_context(answer, query, memory_facts))
        checks.append(_check_completeness(answer, query))
    return checks


# ---------------------------------------------------------------------------
# Main audit entry point
# ---------------------------------------------------------------------------

def audit_answer(
    query: str,
    answer: str,
    *,
    memory_facts: Optional[List[Dict[str, Any]]] = None,
    session_history: Optional[List[Dict[str, Any]]] = None,
    kb_context: Optional[List[str]] = None,
    cfg: Optional[Dict[str, Any]] = None,
    language: str = "en",
    regenerate_fn: Optional[Callable[[str, str], Optional[str]]] = None,
) -> SelfAuditResult:
    """Run the self-audit & self-correction loop on a generated answer.

    This is the main entry point called from ``post_dispatch.finalize_response()``.

    The loop runs all 5 checks (Steps 1.4 + 3.5).  If any check fails the
    answer is regenerated **once** with the failure details as a constraint.
    For CHECK 3 (missing context) the missing memory facts are injected into
    the regeneration prompt.  If the regenerated answer still fails, a safe
    fallback is returned.

    Parameters
    ----------
    query : str
        The user's original question.
    answer : str
        The generated answer to audit.
    memory_facts : list, optional
        Known memory facts to check for contradictions.
    session_history : list, optional
        Conversation history entries (``{"role": ..., "text": ...}``).
    kb_context : list[str], optional
        KB retrieval context strings.
    cfg : dict, optional
        Application configuration.
    language : str
        Response language code (en/nl/fr).
    regenerate_fn : callable, optional
        ``(query, constraint) -> Optional[str]``  Function to regenerate
        the answer with an additional constraint.  If not provided,
        regeneration is skipped and the fallback is used directly.

    Returns
    -------
    SelfAuditResult
        The audit result with the final answer (original, regenerated, or fallback).
    """
    config = cfg or {}
    if not config.get("self_audit_enabled", True):
        return SelfAuditResult(
            original_answer=answer,
            final_answer=answer,
            checks=[AuditCheck(name="disabled", passed=True, details="self-audit disabled")],
        )

    max_retries = int(config.get("self_audit_max_retries", 1))
    lang_key = _get_language_key(language)
    correction_loop = config.get("self_correction_loop_enabled", True)
    # Negation-scope backend for the contradiction checks. Opt-in; defaults to
    # the clause-bounded heuristic. When enabled, uses a spaCy dependency parse
    # and silently falls back to the heuristic if spaCy/the model is missing.
    use_dep = bool(config.get("self_audit_negation_use_dependency_parse", False))
    spacy_model = str(config.get("self_audit_spacy_model", "en_core_web_sm"))

    # Run all checks (original 3 + Step 3.5 additions when enabled)
    _mem = memory_facts or []
    _sess = session_history or []
    checks = _run_all_checks(
        answer, query, _mem, _sess, kb_context, correction_loop,
        use_dependency_parse=use_dep, spacy_model=spacy_model)

    result = SelfAuditResult(
        original_answer=answer,
        final_answer=answer,
        checks=checks,
    )

    # If all checks pass, return the answer untouched
    if result.all_passed:
        return result

    # --- Regeneration attempt (runs ONCE maximum) ---
    failed_checks = [c for c in checks if not c.passed]

    # Step 3.5 CHECK 3 special handling: inject missing memory facts
    missing_context_check = next(
        (c for c in failed_checks if c.name == "missing_context"), None
    )
    missing_facts_text = ""
    if missing_context_check and missing_context_check.missing_facts:
        missing_facts_text = (
            "\n\nRelevant memory facts that should be included:\n"
            + "\n".join(f"- {f}" for f in missing_context_check.missing_facts)
        )
        result.missing_context_injected = True

    constraint = "; ".join(
        f"[{c.name}] {c.details}" for c in failed_checks
    )
    if missing_facts_text:
        constraint += missing_facts_text

    if regenerate_fn and max_retries > 0:
        regenerated = regenerate_fn(query, constraint)
        if regenerated and regenerated.strip():
            result.was_regenerated = True

            # Re-run all checks on the regenerated answer
            new_checks = _run_all_checks(
                regenerated, query, _mem, _sess, kb_context, correction_loop,
                use_dependency_parse=use_dep, spacy_model=spacy_model,
            )

            if all(c.passed for c in new_checks):
                result.regeneration_helped = True
                result.final_answer = regenerated
                result.checks = new_checks
                _log_audit_event(query, answer, result, config)
                return result

            # Regeneration didn't help — update checks to reflect second pass
            result.checks = new_checks

    # --- Safe fallback ---
    # Determine severity of remaining failures
    has_contradiction = any(
        c.name in ("memory_contradiction", "session_contradiction") and not c.passed
        for c in result.checks
    )
    has_hallucination = any(
        c.name == "unverifiable_claim" and not c.passed
        for c in result.checks
    )
    has_missing_context = any(
        c.name == "missing_context" and not c.passed
        for c in result.checks
    )
    has_incomplete = any(
        c.name == "completeness" and not c.passed
        for c in result.checks
    )

    if has_contradiction or has_hallucination:
        # Hard failures: contradiction or hallucination → safe fallback
        result.used_fallback = True
        result.final_answer = _SAFE_FALLBACKS.get(lang_key, _SAFE_FALLBACKS["en"])
    elif has_missing_context or has_incomplete:
        # Soft failures: missing context or incomplete → add uncertainty note
        note = _UNCERTAIN_NOTES.get(lang_key, _UNCERTAIN_NOTES["en"])
        result.final_answer = note + answer
    else:
        # Only unverifiable claims failed — add uncertainty note
        note = _UNCERTAIN_NOTES.get(lang_key, _UNCERTAIN_NOTES["en"])
        result.final_answer = note + answer

    _log_audit_event(query, answer, result, config)
    return result


# ---------------------------------------------------------------------------
# Audit logging
# ---------------------------------------------------------------------------

_AUDIT_LOG_PATH = "data/self_evolving/self_audit_log.jsonl"


def _log_audit_event(
    query: str,
    original_answer: str,
    result: SelfAuditResult,
    config: Dict[str, Any],
) -> None:
    """Log a self-audit event to disk (JSONL format)."""
    if not config.get("self_audit_log_enabled", True):
        return

    log_path = config.get("self_audit_log_path", _AUDIT_LOG_PATH)

    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "query": query[:300],
        "original_answer": original_answer[:500],
        "final_answer": result.final_answer[:500],
        "was_regenerated": result.was_regenerated,
        "regeneration_helped": result.regeneration_helped,
        "used_fallback": result.used_fallback,
        "checks": [
            {"name": c.name, "passed": c.passed, "details": c.details[:200]}
            for c in result.checks
        ],
    }

    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with open(log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as exc:
        _log.warning("Failed to log self-audit event: %s", exc)
