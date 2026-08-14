"""Tests for anora_core.knowledge.question_classifier."""

import pytest
from anora_core.knowledge.question_classifier import (
    QuestionCategory,
    classify_question,
    QUESTION_CATEGORIES,
    CATEGORY_STRATEGY,
)


# ── Constants ─────────────────────────────────────────────────────────────

class TestConstants:
    def test_all_categories_have_strategies(self):
        for cat in QUESTION_CATEGORIES:
            assert cat in CATEGORY_STRATEGY

    def test_category_count(self):
        assert len(QUESTION_CATEGORIES) == 8

    def test_strategy_values_are_strings(self):
        for v in CATEGORY_STRATEGY.values():
            assert isinstance(v, str)


# ── Factual questions ─────────────────────────────────────────────────────

class TestFactual:
    @pytest.mark.parametrize("text", [
        "What is the capital of Belgium?",
        "Who is the current prime minister?",
        "How many provinces does Belgium have?",
        "Tell me about the EU parliament",
        "Wat is de hoofdstad van België?",
        "Qui est le roi de Belgique?",
    ])
    def test_factual_detection(self, text):
        r = classify_question(text)
        assert r.category == "factual"
        assert r.strategy == "web_first"

    def test_factual_default_for_unknown(self):
        r = classify_question("something completely random")
        assert r.category == "factual"


# ── Opinion questions ─────────────────────────────────────────────────────

class TestOpinion:
    @pytest.mark.parametrize("text", [
        "Do you think Python is better than Java?",
        "Should I learn Rust?",
        "Is it worth moving to Ghent?",
        "What do you recommend for dinner?",
        "Vind je dat een goed idee?",
        "Que penses-tu de ce plan?",
    ])
    def test_opinion_detection(self, text):
        r = classify_question(text)
        assert r.category == "opinion"
        assert r.strategy == "llm_first"


# ── How-to questions ──────────────────────────────────────────────────────

class TestHowTo:
    @pytest.mark.parametrize("text", [
        "How do I file my Belgian taxes?",
        "How can I register at the municipality?",
        "Step by step guide to composting",
        "How to install Python on Windows",
        "Hoe kan ik mijn belastingen indienen?",
        "Comment faire une demande de visa?",
    ])
    def test_howto_detection(self, text):
        r = classify_question(text)
        assert r.category == "how_to"
        assert r.strategy == "procedural_memory_first"

    def test_sub_intent_procedural_maps_to_howto(self):
        r = classify_question("anything at all", sub_intent="procedural")
        assert r.category == "how_to"
        assert r.confidence == 0.85

    def test_sub_intent_troubleshoot_maps_to_howto(self):
        r = classify_question("my printer is broken", sub_intent="troubleshoot")
        assert r.category == "how_to"


# ── Comparison questions ──────────────────────────────────────────────────

class TestComparison:
    @pytest.mark.parametrize("text", [
        "Compare Python and JavaScript",
        "What is the difference between Flanders and Wallonia?",
        "Python vs Java",
        "Which is better, Brussels or Antwerp?",
        "Vergelijk de twee opties",
        "Quelle est la différence entre les deux?",
    ])
    def test_comparison_detection(self, text):
        r = classify_question(text)
        assert r.category == "comparison"
        assert r.strategy == "llm_first"

    def test_sub_intent_comparison(self):
        r = classify_question("x", sub_intent="comparison")
        assert r.category == "comparison"
        assert r.confidence == 0.85


# ── Calculation questions ─────────────────────────────────────────────────

class TestCalculation:
    @pytest.mark.parametrize("text", [
        "Calculate 15% of 250",
        "What is 42 + 17?",
        "Convert 100 euros to dollars",
        "How much is 3 * 7?",
        "Solve 2^10",
    ])
    def test_calculation_detection(self, text):
        r = classify_question(text)
        assert r.category == "calculation"
        assert r.strategy == "math_first"


# ── Personal questions ────────────────────────────────────────────────────

class TestPersonal:
    @pytest.mark.parametrize("text", [
        "What is my name?",
        "Do you remember my birthday?",
        "What do you know about me?",
        "I told you I live in Brussels",
        "Mijn naam is Jan",
        "Tu te souviens de mon adresse?",
    ])
    def test_personal_detection(self, text):
        r = classify_question(text)
        assert r.category == "personal"
        assert r.strategy == "memory_first"

    def test_sub_intent_personal(self):
        r = classify_question("x", sub_intent="personal")
        assert r.category == "personal"
        assert r.confidence == 0.85


# ── Location-based questions ─────────────────────────────────────────────

class TestLocation:
    @pytest.mark.parametrize("text", [
        "Where is the nearest hospital?",
        "Directions to Brussels Central",
        "What restaurants are in Ghent?",
        "Where can I park in Antwerp?",
        "Waar is het dichtstbijzijnde station?",
        "Où est la gare la plus proche?",
    ])
    def test_location_detection(self, text):
        r = classify_question(text)
        assert r.category == "location"
        assert r.strategy == "location_first"


# ── Time-based questions ─────────────────────────────────────────────────

class TestTimeBased:
    @pytest.mark.parametrize("text", [
        "When is the next public holiday?",
        "What time does the store open?",
        "How long until my deadline?",
        "What date is Easter this year?",
        "Wanneer is het volgende feestdag?",
        "Quand est la fête nationale?",
    ])
    def test_time_detection(self, text):
        r = classify_question(text)
        assert r.category == "time_based"
        assert r.strategy == "time_first"


# ── Sub-intent hint precedence ────────────────────────────────────────────

class TestSubIntentHint:
    def test_sub_intent_overrides_regex(self):
        # "Compare" regex would say comparison, but sub_intent says personal
        r = classify_question("Compare my settings", sub_intent="personal")
        assert r.category == "personal"

    def test_unknown_sub_intent_falls_through(self):
        r = classify_question("What is Python?", sub_intent="definition")
        assert r.category == "factual"  # definition not in hint map, regex matches factual


# ── Edge cases ────────────────────────────────────────────────────────────

class TestEdgeCases:
    def test_empty_string(self):
        r = classify_question("")
        assert r.category == "factual"
        assert r.confidence < 0.5

    def test_none_text(self):
        r = classify_question(None)  # type: ignore[arg-type]
        assert r.category == "factual"

    def test_returns_frozen_dataclass(self):
        r = classify_question("hello")
        assert isinstance(r, QuestionCategory)
        with pytest.raises(AttributeError):
            r.category = "opinion"  # type: ignore[misc]

    def test_confidence_range(self):
        for text in ["what is x", "how do i y", "", "compare a b"]:
            r = classify_question(text)
            assert 0.0 <= r.confidence <= 1.0
