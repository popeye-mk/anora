"""
Tests for the self-audit layer (Step 1.4).

Test distribution (10 tests):
  - 3 tests: contradiction detected → regeneration triggered → clean answer
  - 3 tests: no contradiction → answer passes through untouched
  - 2 tests: contradiction persists after regeneration → safe fallback output
  - 2 tests: session context used correctly to detect contradiction
"""

import pytest

from anora_core.self_evolving.self_audit import (
    AuditCheck,
    SelfAuditResult,
    _check_memory_contradiction,
    _check_session_contradiction,
    _check_unverifiable_claims,
    audit_answer,
)


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 1: Contradiction detected → regeneration triggered → clean answer
#           (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestContradictionRegenerationClean:
    """Contradiction is detected, regeneration produces a clean answer."""

    def test_memory_contradiction_regenerated_clean(self):
        """Memory contradiction detected → regenerate → new answer passes."""
        memory_facts = [
            {"key": "favorite_color", "value": "My favorite color is blue"},
        ]
        # Answer contradicts memory (says "not blue")
        bad_answer = "Your favorite color is not blue, it is actually red."

        # Regeneration function returns a corrected answer
        clean_answer = "Your favorite color is blue."

        def regenerate_fn(query, constraint):
            return clean_answer

        result = audit_answer(
            query="What is my favorite color?",
            answer=bad_answer,
            memory_facts=memory_facts,
            session_history=[],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.used_fallback is False
        assert result.final_answer == clean_answer

    def test_session_contradiction_regenerated_clean(self):
        """Session contradiction detected → regenerate → new answer passes."""
        session_history = [
            {"role": "user", "text": "What time does the store close?"},
            {"role": "assistant", "text": "The store closes at 8 PM every day."},
        ]
        # New answer contradicts session (says "not" + same topic)
        bad_answer = "The store does not close at 8 PM, it closes at 10 PM."

        clean_answer = "The store closes at 8 PM every day, as I mentioned."

        def regenerate_fn(query, constraint):
            return clean_answer

        result = audit_answer(
            query="When does the store close again?",
            answer=bad_answer,
            memory_facts=[],
            session_history=session_history,
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.final_answer == clean_answer

    def test_unverifiable_claim_regenerated_clean(self):
        """Unverifiable claim detected → regenerate → verified answer passes."""
        memory_facts = [
            {"key": "capital", "value": "Brussels is the capital of Belgium"},
        ]
        # Answer has specific claims not in context
        bad_answer = (
            "Brussels is the capital of Belgium. "
            "The population of Brussels is exactly 1,234,567 people as of 2025. "
            "The mayor of Brussels is Philippe Close since 2017. "
            "Brussels has 19 municipalities in total."
        )

        # Regenerated answer sticks to known facts
        clean_answer = "Brussels is the capital of Belgium."

        def regenerate_fn(query, constraint):
            return clean_answer

        result = audit_answer(
            query="Tell me about Brussels",
            answer=bad_answer,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Brussels is the capital city of Belgium."],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_audit_log_enabled": False},
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is True
        assert result.final_answer == clean_answer


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 2: No contradiction → answer passes through untouched
#           (3 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestNoContradictionPassthrough:
    """Clean answers pass through the self-audit untouched."""

    def test_consistent_with_memory_passes(self):
        """Answer consistent with memory → passes through unchanged."""
        memory_facts = [
            {"key": "pet", "value": "I have a dog named Max"},
            {"key": "city", "value": "I live in Brussels"},
        ]
        answer = "You have a dog named Max and you live in Brussels."

        result = audit_answer(
            query="What do you know about me?",
            answer=answer,
            memory_facts=memory_facts,
            session_history=[],
            kb_context=["Brussels is a city in Belgium."],
            cfg={"self_audit_enabled": True, "self_audit_log_enabled": False},
        )

        assert result.all_passed is True
        assert result.was_regenerated is False
        assert result.used_fallback is False
        assert result.final_answer == answer

    def test_no_memory_no_session_passes(self):
        """Answer with no memory/session context → passes through."""
        answer = "Hello! How can I help you today?"

        result = audit_answer(
            query="Hi",
            answer=answer,
            memory_facts=[],
            session_history=[],
            cfg={"self_audit_enabled": True, "self_audit_log_enabled": False},
        )

        assert result.all_passed is True
        assert result.final_answer == answer

    def test_self_audit_disabled_passes(self):
        """When self_audit_enabled is False, answer passes through."""
        # Even a contradictory answer should pass when audit is disabled
        memory_facts = [
            {"key": "color", "value": "My favorite color is blue"},
        ]
        answer = "Your favorite color is not blue."

        result = audit_answer(
            query="What is my favorite color?",
            answer=answer,
            memory_facts=memory_facts,
            session_history=[],
            cfg={"self_audit_enabled": False, "self_audit_log_enabled": False},
        )

        assert result.final_answer == answer
        assert len(result.checks) == 1
        assert result.checks[0].name == "disabled"


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 3: Contradiction persists after regeneration → safe fallback
#           (2 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestContradictionPersistsFallback:
    """Contradiction persists after regeneration → safe fallback output."""

    def test_memory_contradiction_persists_fallback_en(self):
        """Memory contradiction persists after regen → English fallback."""
        memory_facts = [
            {"key": "allergy", "value": "I am allergic to peanuts and cannot eat them"},
        ]
        bad_answer = "Peanuts are not a problem for you, you can eat them safely."

        # Regeneration also produces a contradictory answer
        def regenerate_fn(query, constraint):
            return "You are not allergic to peanuts based on what I know."

        result = audit_answer(
            query="Can I eat peanuts?",
            answer=bad_answer,
            memory_facts=memory_facts,
            session_history=[],
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_audit_log_enabled": False},
            language="en",
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is False
        assert result.used_fallback is True
        assert "accurate information" in result.final_answer
        assert "clarify" in result.final_answer

    def test_session_contradiction_persists_fallback_nl(self):
        """Session contradiction persists after regen → Dutch fallback."""
        session_history = [
            {"role": "assistant", "text": "De winkel sluit om 18 uur vandaag."},
        ]
        bad_answer = "De winkel sluit niet om 18 uur, maar om 20 uur."

        def regenerate_fn(query, constraint):
            return "De winkel sluit niet om 18 uur, dat klopt niet."

        result = audit_answer(
            query="Hoe laat sluit de winkel?",
            answer=bad_answer,
            memory_facts=[],
            session_history=session_history,
            cfg={"self_audit_enabled": True, "self_audit_max_retries": 1,
                 "self_audit_log_enabled": False},
            language="nl",
            regenerate_fn=regenerate_fn,
        )

        assert result.was_regenerated is True
        assert result.regeneration_helped is False
        assert result.used_fallback is True
        assert "correcte informatie" in result.final_answer


# ═══════════════════════════════════════════════════════════════════════════
# GROUP 4: Session context used correctly to detect contradiction
#           (2 tests)
# ═══════════════════════════════════════════════════════════════════════════


class TestSessionContextContradiction:
    """Session history is correctly used to detect contradictions."""

    def test_session_negation_asymmetry_detected(self):
        """Detects when new answer negates what was said in session."""
        session_history = [
            {"role": "user", "text": "Is the library open today?"},
            {"role": "assistant", "text": "Yes, the library is open today until 5 PM."},
        ]
        # New answer contradicts the session
        answer = "The library is not open today, it is closed on weekends."

        check = _check_session_contradiction(answer, session_history)

        assert check.passed is False
        assert "session" in check.name
        assert "library" in check.details.lower() or "open" in check.details.lower()

    def test_session_user_messages_ignored(self):
        """Only assistant messages are checked for session contradictions."""
        session_history = [
            {"role": "user", "text": "The restaurant is not open on Mondays."},
            {"role": "assistant", "text": "I'll note that for you."},
        ]
        # Answer agrees with user but would contradict if user messages were checked
        answer = "The restaurant is open on Mondays according to their website."

        check = _check_session_contradiction(answer, session_history)

        # Should pass because we only check assistant messages, and the
        # assistant message "I'll note that for you" has no topic overlap
        assert check.passed is True
