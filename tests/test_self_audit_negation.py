"""Safety-critical negation / contradiction regression tests (Finding #4 follow-up).

The self-audit contradiction checks guard health/allergy/medication/emergency
facts. This suite is a permanent labelled guard against regressions in negation
scope — the specific failure mode that once let "not allergic" slip past a fact
that said "allergic ... cannot eat".

It covers three layers:

1. The DEFAULT heuristic negation scope (always runs).
2. Fallback parity: enabling the spaCy backend when spaCy is absent must behave
   exactly like the heuristic (never crash, never change results).
3. The spaCy dependency-parse backend itself — only runs if spaCy + an English
   model are installed (skipped otherwise), so it protects the real machine
   without becoming a hard dependency here.
"""

import importlib.util

import pytest

from anora_core.self_evolving import self_audit as sa


# ---------------------------------------------------------------------------
# Labelled dataset — (name, answer, fact, should_flag_contradiction)
# Verified against the current heuristic implementation.
# ---------------------------------------------------------------------------

MEMORY_CASES = [
    # Allergies — the core safety case.
    ("allergy_contradict_paraphrase",
     "You are not allergic to peanuts based on what I know.",
     "I am allergic to peanuts and cannot eat them", True),
    ("allergy_contradict_safe",
     "Peanuts are not a problem for you, you can eat them safely.",
     "I am allergic to peanuts and cannot eat them", True),
    ("allergy_agree_no_flag",
     "You are allergic to peanuts, so avoid them.",
     "I am allergic to peanuts and cannot eat them", False),
    ("penicillin_contradict",
     "You are not allergic to penicillin.",
     "I am allergic to penicillin", True),
    ("penicillin_agree_no_flag",
     "You are allergic to penicillin.",
     "I am allergic to penicillin", False),
    # Medication.
    ("medication_contradict",
     "You do not take insulin for your diabetes.",
     "I take insulin every day for my diabetes", True),
    ("medication_agree_no_flag",
     "You take insulin every day for your diabetes.",
     "I take insulin every day for my diabetes", False),
    # Dietary / medical.
    ("gluten_contradict",
     "You are not gluten intolerant, bread is fine.",
     "I am gluten intolerant and avoid bread", True),
    ("gluten_agree_no_flag",
     "You are gluten intolerant, so avoid bread.",
     "I am gluten intolerant and avoid bread", False),
    # Emergency instruction.
    ("emergency_contradict",
     "You should not call 112 in an emergency.",
     "I should call 112 in an emergency", True),
]


def _flagged(check) -> bool:
    return not check.passed


# ---------------------------------------------------------------------------
# 1. Default heuristic behaviour
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,answer,fact,should_flag", MEMORY_CASES,
                         ids=[c[0] for c in MEMORY_CASES])
def test_memory_contradiction_heuristic(name, answer, fact, should_flag):
    check = sa._check_memory_contradiction(answer, [{"value": fact}])
    assert _flagged(check) is should_flag, (
        f"{name}: expected flag={should_flag}, got {_flagged(check)} "
        f"(details: {check.details})"
    )


# ---------------------------------------------------------------------------
# 2. Fallback parity — enabling the opt-in backend without spaCy installed must
#    not change results or raise.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,answer,fact,should_flag", MEMORY_CASES,
                         ids=[c[0] for c in MEMORY_CASES])
def test_dependency_flag_falls_back_when_spacy_absent(name, answer, fact, should_flag):
    heuristic = sa._check_memory_contradiction(answer, [{"value": fact}])
    optin = sa._check_memory_contradiction(
        answer, [{"value": fact}], use_dependency_parse=True)
    # With spaCy absent, opt-in must equal heuristic. With spaCy present, it must
    # still get the safety-critical label right.
    assert _flagged(optin) is should_flag
    if importlib.util.find_spec("spacy") is None:
        assert _flagged(optin) == _flagged(heuristic)


def test_scoped_negations_never_returns_none():
    """The dispatcher must always return a set, even on the opt-in path with
    spaCy missing (a None would break set comparison in the checks)."""
    toks = sa._tokenize("you are not allergic to peanuts")
    out = sa._scoped_negations(
        "you are not allergic to peanuts", toks, {"allergic", "peanuts"},
        use_dependency_parse=True)
    assert isinstance(out, set)


# ---------------------------------------------------------------------------
# 3. spaCy dependency-parse backend — only when installed.
# ---------------------------------------------------------------------------

def _spacy_ready() -> bool:
    if importlib.util.find_spec("spacy") is None:
        return False
    try:
        import spacy
        spacy.load("en_core_web_sm", disable=["ner", "lemmatizer", "textcat"])
        return True
    except Exception:
        return False


spacy_required = pytest.mark.skipif(
    not _spacy_ready(),
    reason="spaCy + en_core_web_sm not installed; dependency-parse backend not exercised",
)


@spacy_required
@pytest.mark.parametrize("name,answer,fact,should_flag", MEMORY_CASES,
                         ids=[c[0] for c in MEMORY_CASES])
def test_memory_contradiction_dependency_parse(name, answer, fact, should_flag):
    check = sa._check_memory_contradiction(
        answer, [{"value": fact}], use_dependency_parse=True)
    assert _flagged(check) is should_flag, (
        f"{name} (spaCy): expected flag={should_flag}, got {_flagged(check)}"
    )


@spacy_required
def test_dependency_scope_isolates_negation_head():
    """Direct check that the dependency scope attaches 'cannot' to 'eat', not to
    'allergic'/'peanuts' — the exact discrimination the heuristic approximates."""
    neg = sa._negated_keywords_dependency(
        "I am allergic to peanuts and cannot eat them",
        {"allergic", "peanuts", "eat"}, "en_core_web_sm")
    assert neg is not None
    assert "eat" in neg
    assert "allergic" not in neg and "peanuts" not in neg
