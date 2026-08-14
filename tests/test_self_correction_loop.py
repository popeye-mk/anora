"""
Tests for the self-correction loop (Step 3.5).

Extends the self-audit layer (Step 1.4) with 4 additional checks:
  CHECK 1 — Contradiction (memory + session)
  CHECK 2 — Hallucination (unverifiable claims)
  CHECK 3 — Missing context (relevant memory not used)
  CHECK 4 — Completeness (answer addresses full question)

Test distribution (12 tests):
  - 3 tests: contradiction caught → corrected on regeneration
  - 3 tests: hallucination caught → fallback triggered
  - 3 tests: missing context injected → better answer on retry
  - 3 tests: clean answer → passes all checks, no regeneration
"""

import pytest

from anora_core.self_evolving.self_audit import (
    AuditCheck,
    SelfAuditResult,
    _check_memory_contradiction,
    _check_session_contradiction,
    _check_unverifiable_claims,
    _check_missing_context,
    _check_completeness,
    _run_all_checks,
    audit_answer,
)


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 1: Contradiction caught → corrected on regeneration (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestContradictionCorrectedOnRegeneration:
    """Contradiction is detected, regeneration produces a corrected answer."""

    def test_memory_contradiction_corrected_via_loop(self):
        """Memory contradiction detected → self-correction loop fixes it."""
        memory_facts = [
            {"key": "color", "value": "My favorite color is blue"},
        ]
        # Answer contradicts memory — negation asymmetry on shared topic
        bad_answer = "Your favorite color is not blue, it is actually red."

        # Regeneration returns a corrected answer
        corrected = "Your favorite color is blue."

        def regenerate_fn(query, constraint):
            assert "memory_contradiction" in constraint
            return corrected

        result = audit_answer(
            query="What is my favorite color?",
            answer=bad_answer,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Blue is a common favorite color."],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.used_fallback is False
        assert result.final_answer == corrected

    def test_session_contradiction_corrected_via_loop(self):
        """Session contradiction detected → self-correction loop fixes it."""
        session_history = [
            {"role": "user", "text": "What time does the store close?"},
            {"role": "assistant", "text": "The store closes at 8 PM every day."},
        ]
        # Answer contradicts session — negation on shared topic
        bad_answer = "The store does not close at 8 PM, it closes at 10 PM."

        corrected = "The store closes at 8 PM every day, as I mentioned."

        def regenerate_fn(query, constraint):
            assert "session_contradiction" in constraint
            return corrected

        result = audit_answer(
            query="When does the store close again?",
            answer=bad_answer,
            memory_facts=[],
            session_history=session_history,
            kb_context=["The store closes at 8 PM."],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.final_answer == corrected

    def test_contradiction_with_completeness_both_fixed(self):
        """Both contradiction and completeness fail → regeneration fixes both."""
        memory_facts = [
            {"key": "city", "value": "I live in Antwerp Belgium"},
        ]
        # Bad answer contradicts memory AND doesn't address the full question
        bad_answer = "You don't live in Antwerp."

        corrected = "You live in Antwerp, Belgium. It's a beautiful city in the Flemish region."

        def regenerate_fn(query, constraint):
            return corrected

        result = audit_answer(
            query="Where do I live and what's it like there?",
            answer=bad_answer,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Antwerp is a city in the Flemish region of Belgium."],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.final_answer == corrected


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 2: Hallucination caught → fallback triggered (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestHallucinationFallback:
    """Hallucination detected, regeneration fails → safe fallback."""

    def test_hallucination_no_context_fallback_en(self):
        """Unverifiable claims with no context → English fallback."""
        # Answer has specific claims (numbers, proper nouns) but no context
        bad_answer = (
            "The population of Ghent is exactly 263,927 people. "
            "Mayor Mathias De Clercq has been in office since 2018. "
            "The city has 25 districts in total."
        )

        # Regeneration also hallucinates
        def regenerate_fn(query, constraint):
            return (
                "Ghent has approximately 260,000 residents. "
                "The current mayor is Mathias De Clercq. "
                "It is divided into multiple districts."
            )

        result = audit_answer(
            query="Tell me about Ghent",
            answer=bad_answer,
            memory_facts=[],
            session_history=[],
            kb_context=[],  # No KB context
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            language="en",
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is False
        # Should use fallback since hallucination persists
        assert result.used_fallback is True
        assert "accurate information" in result.final_answer

    def test_hallucination_persists_fallback_nl(self):
        """Hallucination persists after regen → Dutch fallback."""
        bad_answer = (
            "De bevolking van Brugge is precies 118,284 inwoners. "
            "Burgemeester Dirk De Fauw is al 10 jaar in functie. "
            "De stad heeft 8 deelgemeenten."
        )

        def regenerate_fn(query, constraint):
            return (
                "Brugge heeft ongeveer 120,000 inwoners. "
                "Dirk De Fauw is de huidige burgemeester. "
                "Het is een historische stad in West-Vlaanderen."
            )

        result = audit_answer(
            query="Vertel me over Brugge",
            answer=bad_answer,
            memory_facts=[],
            session_history=[],
            kb_context=[],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            language="nl",
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.used_fallback is True
        assert "correcte informatie" in result.final_answer

    def test_hallucination_persists_fallback_fr(self):
        """Hallucination persists after regen → French fallback."""
        bad_answer = (
            "La population de Liège est exactement 197,355 habitants. "
            "Le bourgmestre Willy Demeyer est en fonction depuis 2006. "
            "La ville compte 15 arrondissements."
        )

        def regenerate_fn(query, constraint):
            return (
                "Liège compte environ 200,000 habitants. "
                "Willy Demeyer est le bourgmestre actuel. "
                "C'est une grande ville wallonne."
            )

        result = audit_answer(
            query="Parlez-moi de Liège",
            answer=bad_answer,
            memory_facts=[],
            session_history=[],
            kb_context=[],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            language="fr",
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.used_fallback is True
        assert "informations exactes" in result.final_answer


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 3: Missing context injected → better answer on retry (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestMissingContextInjected:
    """Missing memory context is detected and injected for regeneration."""

    def test_missing_memory_fact_injected_and_used(self):
        """Relevant memory fact not in answer → injected → better answer."""
        memory_facts = [
            {"key": "allergy", "value": "allergic to shellfish seafood shrimp crab lobster"},
            {"key": "diet", "value": "vegetarian diet strictly plant based food meals"},
        ]
        # Answer about diet doesn't mention the allergy at all
        original = "You follow a vegetarian diet with plant based meals."

        # After injection, regeneration includes the allergy info
        # (must match the memory fact closely to avoid false contradiction)
        improved = (
            "You follow a vegetarian diet with plant based food. "
            "You are also allergic to shellfish seafood like shrimp crab and lobster."
        )

        def regenerate_fn(query, constraint):
            # Verify the missing fact was injected into the constraint
            assert "shellfish" in constraint or "allergic" in constraint
            return improved

        result = audit_answer(
            query="What about my diet allergies shellfish seafood restrictions?",
            answer=original,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Vegetarian diets exclude meat and fish products.",
                        "Shellfish allergies are common food allergies."],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.missing_context_injected is True
        assert result.regeneration_helped is True
        assert "shellfish" in result.final_answer or "allergic" in result.final_answer

    def test_missing_context_check_detects_unused_fact(self):
        """_check_missing_context correctly identifies unused relevant facts."""
        memory_facts = [
            {"key": "birthday", "value": "birthday celebration party March 15th spring"},
            {"key": "age", "value": "age years old born 1983 birthday March"},
        ]
        # Answer about birthday doesn't mention age/born year
        answer = "Your birthday celebration is on March 15th in spring."
        query = "Tell me about my birthday age years born"

        check = _check_missing_context(answer, query, memory_facts)

        assert check.passed is False
        assert check.name == "missing_context"
        assert check.missing_facts is not None
        assert len(check.missing_facts) >= 1

    def test_missing_context_with_all_facts_used_passes(self):
        """When all relevant facts are used, missing_context check passes."""
        memory_facts = [
            {"key": "name", "value": "My name is Stefan"},
            {"key": "city", "value": "I live in Brussels"},
        ]
        answer = "Your name is Stefan and you live in Brussels."
        query = "What's my name and where do I live?"

        check = _check_missing_context(answer, query, memory_facts)

        assert check.passed is True


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 4: Clean answer → passes all checks, no regeneration (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestCleanAnswerPassesAllChecks:
    """Clean answers pass all 5 checks without regeneration."""

    def test_complete_answer_with_memory_passes_all(self):
        """Answer using all relevant memory, no contradictions → all 5 pass."""
        memory_facts = [
            {"key": "language", "value": "I speak Dutch and English fluently"},
            {"key": "work", "value": "I work as a software engineer"},
        ]
        answer = (
            "You speak Dutch and English fluently, "
            "and you work as a software engineer."
        )

        result = audit_answer(
            query="What languages do I speak and what do I do for work?",
            answer=answer,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Software engineering is a common profession in Belgium."],
            cfg={"self_audit_enabled": True, "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
        )

        assert result.all_passed is True
        assert result.was_regenerated is False
        assert result.used_fallback is False
        assert result.final_answer == answer
        # Should have 5 checks (3 original + 2 from Step 3.5)
        assert len(result.checks) == 5
        assert all(c.passed for c in result.checks)

    def test_simple_greeting_passes_all_checks(self):
        """Simple greeting with no memory context → all checks pass."""
        result = audit_answer(
            query="Hello!",
            answer="Hello! How can I help you today?",
            memory_facts=[],
            session_history=[],
            cfg={"self_audit_enabled": True, "self_correction_loop_enabled": True,
                 "self_audit_log_enabled": False},
        )

        assert result.all_passed is True
        assert result.was_regenerated is False
        assert result.final_answer == "Hello! How can I help you today?"

    def test_correction_loop_disabled_skips_new_checks(self):
        """When self_correction_loop_enabled=False, only 3 original checks run."""
        memory_facts = [
            {"key": "color", "value": "My favorite color is green"},
        ]
        answer = "Your favorite color is green."

        result = audit_answer(
            query="What's my favorite color?",
            answer=answer,
            memory_facts=memory_facts,
            session_history=[],
            cfg={"self_audit_enabled": True, "self_correction_loop_enabled": False,
                 "self_audit_log_enabled": False},
        )

        assert result.all_passed is True
        # Should have only 3 checks (original Step 1.4 checks)
        assert len(result.checks) == 3
        check_names = {c.name for c in result.checks}
        assert "missing_context" not in check_names
        assert "completeness" not in check_names
