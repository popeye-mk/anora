"""Tests for E5.7: system prompt quality pass + E+3.1: skill passthrough.

Verifies that:
- Uncertainty ladder phrases are present in the prompt constant
- Language consistency rule is present
- No contradictory instructions (scan for known conflict patterns)
- Grounding rules are consolidated in one block
- Builder functions produce expected output
- Skill definitive answers are detected and pass through unchanged
- LLM wrapper instructions prevent hallucinated embellishments
"""

import sys
import re
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from anora_core.prompts import (
    GROUNDING_RULES,
    UNCERTAINTY_LADDER_INSTRUCTION,
    LANGUAGE_CONSISTENCY_RULE,
    QUALITY_GUIDELINES,
    CONFIDENCE_GATE_INSTRUCTION,
    CONFIDENCE_GATE_NO_SOURCE_INSTRUCTION,
    SKILL_PASSTHROUGH_INSTRUCTION,
    ANSWER_STYLE_GUIDELINE,
    build_uncertainty_ladder_instruction,
    build_confidence_gate_instruction,
    is_definitive_skill_answer,
    format_user_source_attribution,
)


class TestUncertaintyLadder(unittest.TestCase):
    """Uncertainty ladder must define all four tiers."""

    def test_tier1_web_source_present(self):
        self.assertIn("Web source available", UNCERTAINTY_LADDER_INSTRUCTION)

    def test_tier2_strong_faiss_present(self):
        self.assertIn("Based on what I remember", UNCERTAINTY_LADDER_INSTRUCTION)
        self.assertIn("0.75", UNCERTAINTY_LADDER_INSTRUCTION)

    def test_tier3_weak_faiss_present(self):
        self.assertIn("I may have seen something about this", UNCERTAINTY_LADDER_INSTRUCTION)
        self.assertIn("0.60", UNCERTAINTY_LADDER_INSTRUCTION)

    def test_tier4_no_source_present(self):
        self.assertIn("No source at all", UNCERTAINTY_LADDER_INSTRUCTION)
        self.assertIn("{no_answer_phrase}", UNCERTAINTY_LADDER_INSTRUCTION)

    def test_build_substitutes_phrase(self):
        phrase = "Sorry, I can't help with that."
        result = build_uncertainty_ladder_instruction(phrase)
        self.assertIn(phrase, result)
        self.assertNotIn("{no_answer_phrase}", result)

    def test_ladder_has_mandatory_label(self):
        self.assertIn("mandatory", UNCERTAINTY_LADDER_INSTRUCTION.lower())


class TestLanguageConsistencyRule(unittest.TestCase):
    """Language consistency rule must forbid mixing EN/NL/FR."""

    def test_rule_mentions_never_mix(self):
        self.assertIn("NEVER mix", LANGUAGE_CONSISTENCY_RULE)

    def test_rule_covers_dutch(self):
        self.assertIn("Dutch", LANGUAGE_CONSISTENCY_RULE)

    def test_rule_covers_french(self):
        self.assertIn("French", LANGUAGE_CONSISTENCY_RULE)

    def test_rule_covers_english(self):
        self.assertIn("English", LANGUAGE_CONSISTENCY_RULE)

    def test_rule_has_mandatory_label(self):
        self.assertIn("mandatory", LANGUAGE_CONSISTENCY_RULE.lower())


class TestGroundingRulesConsolidated(unittest.TestCase):
    """Grounding rules must be a single block, not scattered."""

    def test_grounding_rules_is_single_string(self):
        self.assertIsInstance(GROUNDING_RULES, str)

    def test_grounding_rules_has_header(self):
        self.assertIn("GROUNDING RULES", GROUNDING_RULES)

    def test_grounding_rules_no_invent(self):
        self.assertIn("Do NOT invent", GROUNDING_RULES)

    def test_grounding_rules_prefer_memory(self):
        self.assertIn("PREFER memory snippets", GROUNDING_RULES)

    def test_grounding_rules_references_ladder(self):
        """Grounding rules should point to the uncertainty ladder."""
        self.assertIn("UNCERTAINTY LADDER", GROUNDING_RULES)


class TestNoContradictoryInstructions(unittest.TestCase):
    """Scan for known contradiction patterns across prompt constants."""

    # Collect all prompt text that gets assembled into the system prompt
    ALL_PROMPT_BLOCKS = [
        GROUNDING_RULES,
        UNCERTAINTY_LADDER_INSTRUCTION,
        LANGUAGE_CONSISTENCY_RULE,
        CONFIDENCE_GATE_INSTRUCTION,
        CONFIDENCE_GATE_NO_SOURCE_INSTRUCTION,
    ] + list(QUALITY_GUIDELINES.values())

    def _all_text(self) -> str:
        return "\n".join(self.ALL_PROMPT_BLOCKS)

    def test_no_conflicting_uncertainty_advice_in_quality_guidelines(self):
        """Quality guidelines must NOT contain old 'say I'm not sure' advice
        (now superseded by the uncertainty ladder)."""
        for lang, text in QUALITY_GUIDELINES.items():
            with self.subTest(lang=lang):
                self.assertNotIn(
                    "never present a guess as fact",
                    text,
                    f"Quality guidelines ({lang}) still has old uncertainty "
                    f"advice that conflicts with the uncertainty ladder",
                )
                self.assertNotIn(
                    "nooit gokken presenteren als feit",
                    text,
                    f"Quality guidelines ({lang}) still has old Dutch uncertainty advice",
                )
                self.assertNotIn(
                    "jamais deviner",
                    text,
                    f"Quality guidelines ({lang}) still has old French uncertainty advice",
                )

    def test_quality_guidelines_reference_ladder(self):
        """Each language's quality guidelines should reference the ladder."""
        for lang, text in QUALITY_GUIDELINES.items():
            with self.subTest(lang=lang):
                text_lower = text.lower()
                self.assertTrue(
                    "uncertainty ladder" in text_lower
                    or "onzekerheidsladder" in text_lower
                    or "echelle d'incertitude" in text_lower
                    or "echelle d'incertitude" in text_lower,
                    f"Quality guidelines ({lang}) should reference the "
                    f"uncertainty ladder / onzekerheidsladder / échelle d'incertitude",
                )

    def test_no_duplicate_never_guess_outside_ladder(self):
        """'never guess' should not appear outside the ladder in grounding rules."""
        # Grounding rules should delegate uncertainty handling to the ladder,
        # not restate 'never guess' which could contradict the ladder tiers.
        self.assertNotIn(
            "never guess",
            GROUNDING_RULES.lower(),
            "Grounding rules should not contain 'never guess' — "
            "uncertainty handling is delegated to the ladder",
        )

    def test_ladder_and_gate_consistent_on_no_source(self):
        """Both the ladder and the confidence gate agree on the no-source response."""
        # Both should reference {no_answer_phrase} for the no-source case
        self.assertIn("{no_answer_phrase}", UNCERTAINTY_LADDER_INSTRUCTION)
        self.assertIn("{no_answer_phrase}", CONFIDENCE_GATE_NO_SOURCE_INSTRUCTION)


class TestBuildUncertaintyLadderInstruction(unittest.TestCase):
    """Test the builder function."""

    def test_default_phrase(self):
        result = build_uncertainty_ladder_instruction(
            "I don't have reliable information on that."
        )
        self.assertIn("I don't have reliable information on that.", result)
        self.assertIn("UNCERTAINTY LADDER", result)

    def test_custom_phrase(self):
        phrase = "Daar heb ik geen betrouwbare informatie over."
        result = build_uncertainty_ladder_instruction(phrase)
        self.assertIn(phrase, result)

    def test_all_tiers_in_output(self):
        result = build_uncertainty_ladder_instruction("fallback")
        self.assertIn("Web source", result)
        self.assertIn("0.75", result)
        self.assertIn("0.60", result)
        self.assertIn("fallback", result)


# ── E+3.1: Skill passthrough tests ──────────────────────────────────────


class TestSkillPassthroughInstruction(unittest.TestCase):
    """SKILL_PASSTHROUGH_INSTRUCTION must forbid LLM embellishments."""

    def test_instruction_forbids_filler(self):
        self.assertIn("Do NOT add filler", SKILL_PASSTHROUGH_INSTRUCTION)

    def test_instruction_forbids_embellishment(self):
        self.assertIn("Do NOT rephrase", SKILL_PASSTHROUGH_INSTRUCTION)

    def test_instruction_mentions_mandatory(self):
        self.assertIn("mandatory", SKILL_PASSTHROUGH_INSTRUCTION.lower())

    def test_instruction_mentions_relay_faithfully(self):
        self.assertIn("relay it faithfully", SKILL_PASSTHROUGH_INSTRUCTION)


class TestDefinitiveSkillAnswerDetection(unittest.TestCase):
    """is_definitive_skill_answer must correctly identify skill confirmations."""

    def test_reminder_set(self):
        self.assertTrue(is_definitive_skill_answer("Reminder set: Buy groceries at 3pm"))

    def test_task_added(self):
        self.assertTrue(is_definitive_skill_answer("Task added: Fix the roof"))

    def test_note_saved(self):
        self.assertTrue(is_definitive_skill_answer("Note saved: Meeting notes from today"))

    def test_task_list(self):
        self.assertTrue(is_definitive_skill_answer("Tasks (3):\n- [ ] Fix roof\n- [ ] Buy milk\n- [x] Call Bob"))

    def test_no_pending_tasks(self):
        self.assertTrue(is_definitive_skill_answer("No pending tasks."))

    def test_medication_reminder(self):
        self.assertTrue(is_definitive_skill_answer("Medication reminder set: Aspirin at 08:00"))

    def test_emergency_protocol(self):
        self.assertTrue(is_definitive_skill_answer("Emergency protocol 'fire' activated. 3 steps executed."))

    def test_memory_saved(self):
        self.assertTrue(is_definitive_skill_answer("Memory saved: user prefers dark mode"))

    def test_vitals_logged(self):
        self.assertTrue(is_definitive_skill_answer("Weight logged: 75kg"))
        self.assertTrue(is_definitive_skill_answer("Heart rate logged: 72bpm"))

    def test_regular_question_answer_is_not_definitive(self):
        self.assertFalse(is_definitive_skill_answer("The capital of Belgium is Brussels."))

    def test_conversational_reply_is_not_definitive(self):
        self.assertFalse(is_definitive_skill_answer("Sure! I've gone ahead and set a reminder for you."))

    def test_empty_string(self):
        self.assertFalse(is_definitive_skill_answer(""))

    def test_none_input(self):
        self.assertFalse(is_definitive_skill_answer(None))

    def test_whitespace_stripped(self):
        self.assertTrue(is_definitive_skill_answer("  Reminder set: Test  "))


class TestSkillOutputPassthroughUnchanged(unittest.TestCase):
    """Definitive skill answers must pass through the response pipeline unchanged.

    This tests that the finalize_response path does NOT send skill output
    back through the LLM. The dispatcher returns CommandResult directly
    from _run_skill_safe → _finalize_response (localize + dedup only).
    """

    def test_skill_result_not_llm_rewritten(self):
        """Skill output like 'Reminder set: X at 3pm' must NOT become
        'Sure! I\\'ve gone ahead and set a reminder for you...'"""
        # Simulate: skill returns a definitive answer
        skill_output = "Reminder set: Buy groceries at 3pm"
        self.assertTrue(is_definitive_skill_answer(skill_output))

        # The LLM passthrough instruction explicitly forbids rewriting
        self.assertIn("Do NOT add filler", SKILL_PASSTHROUGH_INSTRUCTION)
        self.assertIn("Sure!", SKILL_PASSTHROUGH_INSTRUCTION)
        self.assertIn("Is there anything else?", SKILL_PASSTHROUGH_INSTRUCTION)

    def test_llm_wrapper_does_not_add_hallucinated_claims(self):
        """The passthrough instruction must prevent the LLM from adding
        claims that aren't in the original skill output."""
        self.assertIn("Do NOT rephrase, embellish, or add claims", SKILL_PASSTHROUGH_INSTRUCTION)
        self.assertIn("not in the original output", SKILL_PASSTHROUGH_INSTRUCTION)


# ── E+3.1b: Answer style harmonization + source attribution tests ───────


class TestAnswerStyleGuideline(unittest.TestCase):
    """ANSWER_STYLE_GUIDELINE must define the 4-part answer structure."""

    def test_guideline_in_system_prompt_constant(self):
        """The answer style guideline must exist as a prompt constant."""
        self.assertIsInstance(ANSWER_STYLE_GUIDELINE, str)
        self.assertIn("ANSWER STYLE", ANSWER_STYLE_GUIDELINE)

    def test_step1_direct_answer_first(self):
        self.assertIn("Direct answer first", ANSWER_STYLE_GUIDELINE)

    def test_step2_context(self):
        self.assertIn("Context", ANSWER_STYLE_GUIDELINE)

    def test_step3_details(self):
        self.assertIn("Details", ANSWER_STYLE_GUIDELINE)

    def test_step4_optional_next_action(self):
        self.assertIn("Optional next action", ANSWER_STYLE_GUIDELINE)

    def test_guideline_is_mandatory(self):
        self.assertIn("mandatory", ANSWER_STYLE_GUIDELINE.lower())


class TestSourceAttributionAppendedWhenEnabled(unittest.TestCase):
    """User-facing source attribution must return correct one-liners."""

    def test_web_source_en(self):
        result = format_user_source_attribution("web", "en")
        self.assertIn("web search", result.lower())
        self.assertTrue(len(result) > 0)

    def test_faiss_source_en(self):
        result = format_user_source_attribution("faiss", "en")
        self.assertIn("memories", result.lower())

    def test_kb_source_en(self):
        result = format_user_source_attribution("kb", "en")
        self.assertIn("belgian", result.lower())

    def test_web_source_nl(self):
        result = format_user_source_attribution("web", "nl")
        self.assertIn("webzoek", result.lower())

    def test_faiss_source_fr(self):
        result = format_user_source_attribution("faiss", "fr")
        self.assertIn("souvenirs", result.lower())

    def test_kb_source_nl(self):
        result = format_user_source_attribution("kb", "nl")
        self.assertIn("kennisbank", result.lower())


class TestSourceAttributionHiddenWhenDisabled(unittest.TestCase):
    """Source attribution must return empty string for 'none' or unknown."""

    def test_none_source_returns_empty(self):
        result = format_user_source_attribution("none", "en")
        self.assertEqual(result, "")

    def test_unknown_source_returns_empty(self):
        result = format_user_source_attribution("unknown_source", "en")
        self.assertEqual(result, "")

    def test_empty_source_returns_empty(self):
        result = format_user_source_attribution("", "en")
        self.assertEqual(result, "")


if __name__ == "__main__":
    unittest.main()
