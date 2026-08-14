"""Tests for multi-action query detection (Milestone F1).

Tests cover:
- Single-action queries (no split)
- English chaining patterns (and then, after that, and save, also remind, then)
- Dutch chaining patterns (en dan, daarna, en sla/herinner)
- French chaining patterns (et puis, après ça, et sauvegarde/rappelle)
- Guard patterns (quoted text, conditionals)
- Edge cases (empty, whitespace, triple-chain)
- Public API import from conversation facade
"""

import pytest

from anora_core.conversation.chaining import detect_multi_action


# ---------------------------------------------------------------------------
# Single-action — no splitting
# ---------------------------------------------------------------------------

class TestSingleAction:
    def test_simple_question(self):
        assert detect_multi_action("what time is it") == ["what time is it"]

    def test_simple_command(self):
        assert detect_multi_action("open YouTube") == ["open YouTube"]

    def test_empty_string(self):
        assert detect_multi_action("") == []

    def test_none(self):
        assert detect_multi_action(None) == []

    def test_whitespace_only(self):
        assert detect_multi_action("   ") == []

    def test_and_without_action_verb(self):
        """'and' followed by a non-action word should NOT split."""
        result = detect_multi_action("tell me about cats and dogs")
        assert result == ["tell me about cats and dogs"]

    def test_also_without_action_verb(self):
        result = detect_multi_action("I also like pizza")
        assert result == ["I also like pizza"]


# ---------------------------------------------------------------------------
# English chaining patterns
# ---------------------------------------------------------------------------

class TestEnglishChaining:
    def test_and_then(self):
        result = detect_multi_action(
            "set a timer for 5 minutes and then remind me to check the oven"
        )
        assert result == [
            "set a timer for 5 minutes",
            "remind me to check the oven",
        ]

    def test_after_that(self):
        result = detect_multi_action(
            "search Belgian electricity prices after that save a note about cheapest"
        )
        assert result == [
            "search Belgian electricity prices",
            "save a note about cheapest",
        ]

    def test_after_that_with_comma(self):
        result = detect_multi_action(
            "play some music after that, remind me to call mom"
        )
        assert result == [
            "play some music",
            "remind me to call mom",
        ]

    def test_and_save(self):
        result = detect_multi_action(
            "search Belgian electricity prices and save a note about cheapest"
        )
        assert result == [
            "search Belgian electricity prices",
            "save a note about cheapest",
        ]

    def test_and_remind(self):
        result = detect_multi_action(
            "check the weather and remind me to bring an umbrella"
        )
        assert result == [
            "check the weather",
            "remind me to bring an umbrella",
        ]

    def test_and_open(self):
        result = detect_multi_action(
            "tell me the time and open YouTube"
        )
        assert result == [
            "tell me the time",
            "open YouTube",
        ]

    def test_and_search(self):
        result = detect_multi_action(
            "add a task to buy groceries and search for recipe ideas"
        )
        assert result == [
            "add a task to buy groceries",
            "search for recipe ideas",
        ]

    def test_also_remind(self):
        result = detect_multi_action(
            "check my tasks also remind me to take medicine at 3pm"
        )
        assert result == [
            "check my tasks",
            "remind me to take medicine at 3pm",
        ]

    def test_then_keyword(self):
        result = detect_multi_action(
            "search for trains to Brussels then show me the weather"
        )
        assert result == [
            "search for trains to Brussels",
            "show me the weather",
        ]

    def test_and_add(self):
        result = detect_multi_action(
            "list my notes and add a new note buy milk"
        )
        assert result == [
            "list my notes",
            "add a new note buy milk",
        ]

    def test_and_delete(self):
        result = detect_multi_action(
            "show my tasks and delete task 3"
        )
        assert result == [
            "show my tasks",
            "delete task 3",
        ]


# ---------------------------------------------------------------------------
# Dutch chaining patterns
# ---------------------------------------------------------------------------

class TestDutchChaining:
    def test_en_dan(self):
        result = detect_multi_action(
            "zoek het weer op en dan herinner me om een paraplu mee te nemen"
        )
        assert result == [
            "zoek het weer op",
            "herinner me om een paraplu mee te nemen",
        ]

    def test_daarna(self):
        result = detect_multi_action(
            "speel muziek daarna zoek een recept"
        )
        assert result == [
            "speel muziek",
            "zoek een recept",
        ]

    def test_en_bewaar(self):
        result = detect_multi_action(
            "zoek Belgische elektriciteitsprijzen en bewaar een notitie"
        )
        assert result == [
            "zoek Belgische elektriciteitsprijzen",
            "bewaar een notitie",
        ]


# ---------------------------------------------------------------------------
# French chaining patterns
# ---------------------------------------------------------------------------

class TestFrenchChaining:
    def test_et_puis(self):
        result = detect_multi_action(
            "cherche la météo et puis rappelle-moi d'apporter un parapluie"
        )
        assert result == [
            "cherche la météo",
            "rappelle-moi d'apporter un parapluie",
        ]

    def test_et_ensuite(self):
        result = detect_multi_action(
            "joue de la musique et ensuite montre mes tâches"
        )
        assert result == [
            "joue de la musique",
            "montre mes tâches",
        ]

    def test_apres_ca(self):
        result = detect_multi_action(
            "cherche un restaurant après ça sauvegarde l'adresse"
        )
        assert result == [
            "cherche un restaurant",
            "sauvegarde l'adresse",
        ]

    def test_et_note(self):
        result = detect_multi_action(
            "vérifie mes rappels et note acheter du lait"
        )
        assert result == [
            "vérifie mes rappels",
            "note acheter du lait",
        ]


# ---------------------------------------------------------------------------
# Guard patterns — should NOT split
# ---------------------------------------------------------------------------

class TestGuardPatterns:
    def test_quoted_and_then(self):
        """Action words inside quotes should not trigger splitting."""
        result = detect_multi_action(
            'save a note "buy milk and then pick up bread"'
        )
        assert len(result) == 1

    def test_single_quoted(self):
        result = detect_multi_action(
            "save a note 'go to store and then come home'"
        )
        assert len(result) == 1

    def test_conditional_and_then(self):
        """'if ... and then ...' is a conditional, not a chain."""
        result = detect_multi_action(
            "if it rains and then the sun comes out is that a rainbow"
        )
        assert len(result) == 1


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------

class TestEdgeCases:
    def test_triple_chain(self):
        """Three actions split correctly."""
        result = detect_multi_action(
            "check the weather and then add a task buy umbrella and then remind me at 5pm"
        )
        assert len(result) == 3
        assert result[0] == "check the weather"
        assert result[1] == "add a task buy umbrella"
        assert result[2] == "remind me at 5pm"

    def test_case_insensitive(self):
        result = detect_multi_action(
            "Check the weather AND THEN remind me to take pills"
        )
        assert len(result) == 2

    def test_preserves_action_text(self):
        """Ensure action text is trimmed but not otherwise modified."""
        result = detect_multi_action(
            "  search trains   and then   open maps  "
        )
        assert result == ["search trains", "open maps"]

    def test_and_find(self):
        result = detect_multi_action(
            "tell me the date and find a restaurant nearby"
        )
        assert result == [
            "tell me the date",
            "find a restaurant nearby",
        ]

    def test_and_check(self):
        result = detect_multi_action(
            "play jazz music and check my reminders"
        )
        assert result == [
            "play jazz music",
            "check my reminders",
        ]

    def test_and_start(self):
        result = detect_multi_action(
            "stop the timer and start a new timer for 10 minutes"
        )
        assert result == [
            "stop the timer",
            "start a new timer for 10 minutes",
        ]


# ---------------------------------------------------------------------------
# Import from facade
# ---------------------------------------------------------------------------

class TestFacadeImport:
    def test_importable_from_conversation(self):
        from anora_core.conversation import detect_multi_action as fn
        assert callable(fn)

    def test_same_function(self):
        from anora_core.conversation import detect_multi_action as fn
        assert fn is detect_multi_action
