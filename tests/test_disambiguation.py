"""Tests for detect_ambiguity (Milestone 3A.3)."""
import unittest

from anora_core.knowledge.query import (
    ClarificationQuestion,
    detect_ambiguity,
    _extract_candidate_terms,
    _build_context_blob,
    _resolve_from_context,
    _AMBIGUOUS_TERMS,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _conv(*pairs):
    """Build a conversation list from (role, text) pairs."""
    return [{"role": r, "text": t} for r, t in pairs]


def _ctx(
    session_turns=None,
    memory_snippets=None,
    profile_snapshot=None,
):
    """Build a context dict matching AgentContext fields."""
    ctx = {}
    if session_turns is not None:
        ctx["session_turns"] = session_turns
    if memory_snippets is not None:
        ctx["memory_snippets"] = memory_snippets
    if profile_snapshot is not None:
        ctx["profile_snapshot"] = profile_snapshot
    return ctx


# ---------------------------------------------------------------------------
# Tests: _extract_candidate_terms
# ---------------------------------------------------------------------------

class TestExtractCandidateTerms(unittest.TestCase):
    def test_single_known_term(self):
        self.assertEqual(_extract_candidate_terms("Tell me about Paris"), ["paris"])

    def test_multiple_terms(self):
        result = _extract_candidate_terms("Apple and Java")
        self.assertIn("apple", result)
        self.assertIn("java", result)

    def test_no_ambiguous_term(self):
        self.assertEqual(_extract_candidate_terms("What is the weather today?"), [])

    def test_case_insensitive(self):
        self.assertEqual(_extract_candidate_terms("PYTHON"), ["python"])

    def test_punctuation_stripped(self):
        self.assertEqual(_extract_candidate_terms("What about Paris?"), ["paris"])

    def test_empty(self):
        self.assertEqual(_extract_candidate_terms(""), [])


# ---------------------------------------------------------------------------
# Tests: _build_context_blob
# ---------------------------------------------------------------------------

class TestBuildContextBlob(unittest.TestCase):
    def test_includes_session_turns(self):
        ctx = _ctx(session_turns=_conv(("user", "I live in France")))
        blob = _build_context_blob(ctx)
        self.assertIn("france", blob)

    def test_includes_memory_snippets(self):
        ctx = _ctx(memory_snippets=[{"key": "user_location", "value": "Belgium"}])
        blob = _build_context_blob(ctx)
        self.assertIn("belgium", blob)

    def test_includes_profile(self):
        ctx = _ctx(profile_snapshot={"region": "flanders"})
        blob = _build_context_blob(ctx)
        self.assertIn("flanders", blob)

    def test_empty_context(self):
        self.assertEqual(_build_context_blob({}), "")

    def test_string_memory_snippet(self):
        ctx = _ctx(memory_snippets=["user works at a tech company"])
        blob = _build_context_blob(ctx)
        self.assertIn("tech company", blob)


# ---------------------------------------------------------------------------
# Tests: _resolve_from_context
# ---------------------------------------------------------------------------

class TestResolveFromContext(unittest.TestCase):
    def test_keyword_match(self):
        result = _resolve_from_context(
            "apple",
            _AMBIGUOUS_TERMS["apple"],
            "i want to buy a new iphone",
            {},
        )
        self.assertEqual(result, "Apple (the technology company)")

    def test_fruit_context(self):
        result = _resolve_from_context(
            "apple",
            _AMBIGUOUS_TERMS["apple"],
            "bake a pie with apple and cinnamon",
            {},
        )
        self.assertEqual(result, "apple (the fruit)")

    def test_region_bias_belgium(self):
        result = _resolve_from_context(
            "paris",
            _AMBIGUOUS_TERMS["paris"],
            "",
            {"region": "flanders"},
        )
        self.assertEqual(result, "Paris, France")

    def test_no_context_returns_none(self):
        result = _resolve_from_context(
            "paris",
            _AMBIGUOUS_TERMS["paris"],
            "",
            {},
        )
        self.assertIsNone(result)

    def test_conversation_hint(self):
        result = _resolve_from_context(
            "paris",
            _AMBIGUOUS_TERMS["paris"],
            "i am planning a trip to texas next week",
            {},
        )
        self.assertEqual(result, "Paris, Texas")


# ---------------------------------------------------------------------------
# Tests: detect_ambiguity (end-to-end)
# ---------------------------------------------------------------------------

class TestDetectAmbiguity(unittest.TestCase):
    # --- No ambiguity ---

    def test_no_ambiguity(self):
        result = detect_ambiguity("What is the weather today?")
        self.assertIsNone(result)

    def test_empty_input(self):
        self.assertIsNone(detect_ambiguity(""))
        self.assertIsNone(detect_ambiguity(None))

    # --- Ambiguity detected, no context → ask user ---

    def test_ambiguous_no_context(self):
        result = detect_ambiguity("Tell me about Paris")
        self.assertIsNotNone(result)
        self.assertIsInstance(result, ClarificationQuestion)
        self.assertEqual(result.term, "paris")
        self.assertFalse(result.resolved)
        self.assertIsNone(result.chosen)
        self.assertIn("Paris", result.question)
        self.assertTrue(len(result.interpretations) >= 2)

    def test_ambiguous_apple_no_context(self):
        result = detect_ambiguity("What is Apple?")
        self.assertIsNotNone(result)
        self.assertEqual(result.term, "apple")
        self.assertFalse(result.resolved)

    # --- Auto-resolved via memory ---

    def test_resolved_via_memory_belgium(self):
        ctx = _ctx(memory_snippets=[
            {"key": "user_location", "value": "Belgium"},
        ])
        result = detect_ambiguity("Tell me about Paris", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Paris, France")

    def test_resolved_via_memory_tech(self):
        ctx = _ctx(memory_snippets=[
            {"key": "user_interests", "value": "hiking and nature"},
        ])
        # "hiking" is not a direct hint for Apple; should remain unresolved
        result = detect_ambiguity("What is Apple?", ctx)
        self.assertIsNotNone(result)
        self.assertFalse(result.resolved)

    # --- Auto-resolved via conversation context ---

    def test_resolved_via_conversation(self):
        ctx = _ctx(session_turns=_conv(
            ("user", "I'm learning to code in Python"),
            ("assistant", "Python is a great programming language!"),
        ))
        result = detect_ambiguity("How do I install Python?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Python (programming language)")

    def test_resolved_via_conversation_fruit(self):
        ctx = _ctx(session_turns=_conv(
            ("user", "I'm baking a pie"),
            ("assistant", "What kind of pie?"),
        ))
        result = detect_ambiguity("Can I use apple?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "apple (the fruit)")

    # --- Auto-resolved via profile region ---

    def test_resolved_via_profile_region(self):
        ctx = _ctx(profile_snapshot={"region": "brussels"})
        result = detect_ambiguity("How far is Paris?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Paris, France")

    def test_resolved_via_profile_region_usa(self):
        ctx = _ctx(profile_snapshot={"region": "usa"})
        result = detect_ambiguity("Tell me about Georgia", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Georgia (US state)")

    # --- ClarificationQuestion structure ---

    def test_clarification_question_structure(self):
        result = detect_ambiguity("What is Mercury?")
        self.assertIsNotNone(result)
        self.assertEqual(result.term, "mercury")
        self.assertIn("Mercury (planet)", result.interpretations)
        self.assertIn("Mercury (element)", result.interpretations)
        self.assertIn("mercury", result.question.lower())

    # --- Context=None default ---

    def test_none_context(self):
        result = detect_ambiguity("Tell me about Mars", None)
        self.assertIsNotNone(result)
        self.assertFalse(result.resolved)

    # --- Only first ambiguous term triggers ---

    def test_first_term_only(self):
        result = detect_ambiguity("Apple and Java")
        self.assertIsNotNone(result)
        self.assertEqual(result.term, "apple")

    # --- Non-ambiguous terms in the dictionary (single interpretation) ---

    def test_single_interpretation_auto_resolves(self):
        result = detect_ambiguity("Tell me about Brugge")
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Bruges, Belgium")

    # --- Belgian place names ---

    def test_belgian_place_antwerpen(self):
        result = detect_ambiguity("What's happening in Antwerpen?")
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Antwerp, Belgium")

    def test_bergen_resolved_by_belgium_profile(self):
        ctx = _ctx(profile_snapshot={"region": "wallonia"})
        result = detect_ambiguity("How do I get to Bergen?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Bergen (Mons), Belgium")

    # --- Programming terms ---

    def test_java_programming_context(self):
        ctx = _ctx(session_turns=_conv(
            ("user", "I need help with my JVM settings"),
        ))
        result = detect_ambiguity("What version of Java should I use?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Java (programming language)")

    def test_spring_season_context(self):
        ctx = _ctx(session_turns=_conv(
            ("user", "The weather has been nice lately"),
        ))
        result = detect_ambiguity("When does spring start?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Spring (season)")

    def test_windows_os_context(self):
        ctx = _ctx(session_turns=_conv(
            ("user", "My computer is slow"),
        ))
        result = detect_ambiguity("How do I update Windows?", ctx)
        self.assertIsNotNone(result)
        self.assertTrue(result.resolved)
        self.assertEqual(result.chosen, "Windows (operating system)")


# ===========================================================================
# E+3.3 — Intent disambiguation prompts for ambiguous queries
# ===========================================================================

from anora_core.conversation.disambiguation import (
    CLOSE_TIE_MARGIN,
    CONFIDENCE_THRESHOLD,
    build_disambiguation_prompt,
    needs_disambiguation,
)


class TestNeedsDisambiguation(unittest.TestCase):
    """Decision function: when to show disambiguation prompts."""

    def test_low_confidence_triggers(self):
        self.assertTrue(needs_disambiguation(0.2, []))
        self.assertTrue(needs_disambiguation(0.39, []))
        self.assertTrue(needs_disambiguation(0.0, []))

    def test_close_tie_triggers(self):
        candidates = [("skill_a", 0.80), ("skill_b", 0.78)]
        self.assertTrue(needs_disambiguation(0.9, candidates))

    def test_exact_tie_triggers(self):
        candidates = [("skill_a", 0.75), ("skill_b", 0.75)]
        self.assertTrue(needs_disambiguation(0.9, candidates))

    def test_high_confidence_skips(self):
        self.assertFalse(needs_disambiguation(0.9, []))
        self.assertFalse(needs_disambiguation(0.8, [("skill_a", 0.9)]))

    def test_high_confidence_wide_gap_skips(self):
        candidates = [("skill_a", 0.90), ("skill_b", 0.70)]
        self.assertFalse(needs_disambiguation(0.9, candidates))

    def test_eval_mode_auto_picks(self):
        self.assertFalse(needs_disambiguation(0.1, [], eval_mode=True))
        candidates = [("skill_a", 0.80), ("skill_b", 0.79)]
        self.assertFalse(needs_disambiguation(0.1, candidates, eval_mode=True))

    def test_disabled_via_config(self):
        cfg = {"disambiguation_enabled": False}
        self.assertFalse(needs_disambiguation(0.1, [], cfg=cfg))
        candidates = [("skill_a", 0.80), ("skill_b", 0.79)]
        self.assertFalse(needs_disambiguation(0.1, candidates, cfg=cfg))

    def test_enabled_via_config_default(self):
        self.assertTrue(needs_disambiguation(0.2, [], cfg={}))

    def test_boundary_at_threshold(self):
        self.assertFalse(needs_disambiguation(CONFIDENCE_THRESHOLD, []))

    def test_boundary_tie_at_margin(self):
        # Use exact floats to avoid precision issues.
        candidates = [("a", 0.80), ("b", 0.76)]
        self.assertTrue(needs_disambiguation(0.9, candidates))

    def test_boundary_tie_above_margin(self):
        candidates = [("a", 0.80), ("b", 0.74)]
        self.assertFalse(needs_disambiguation(0.9, candidates))


def _mock_lt(key, language_name=None, **kwargs):
    parts = [f"{key}@{language_name}"]
    for k, v in sorted(kwargs.items()):
        parts.append(f"{k}={v}")
    return "|".join(parts)


class TestBuildDisambiguationPrompt(unittest.TestCase):
    """Building the user-facing disambiguation question."""

    def test_two_candidates_uses_prompt(self):
        candidates = [("garbage_schedule", 0.80), ("tax_deadlines", 0.78)]
        result = build_disambiguation_prompt(candidates, "english", _mock_lt)
        self.assertIn("disambiguation_prompt@english", result)
        self.assertIn("option_a=garbage schedule", result)
        self.assertIn("option_b=tax deadlines", result)

    def test_no_candidates_uses_low_confidence(self):
        result = build_disambiguation_prompt([], "english", _mock_lt)
        self.assertIn("disambiguation_low_confidence@english", result)

    def test_single_candidate_uses_low_confidence(self):
        result = build_disambiguation_prompt([("x", 0.80)], "dutch", _mock_lt)
        self.assertIn("disambiguation_low_confidence@dutch", result)

    def test_phrasing_english(self):
        from languages.texts import LOCALIZED_TEXT
        tpl = LOCALIZED_TEXT["disambiguation_prompt"]["english"]
        result = tpl.format(option_a="garbage schedule", option_b="tax deadlines")
        self.assertIn("Did you mean", result)

    def test_phrasing_dutch(self):
        from languages.texts import LOCALIZED_TEXT
        tpl = LOCALIZED_TEXT["disambiguation_prompt"]["dutch"]
        result = tpl.format(option_a="afvalkalender", option_b="belastingen")
        self.assertIn("Bedoelde je", result)

    def test_phrasing_french(self):
        from languages.texts import LOCALIZED_TEXT
        tpl = LOCALIZED_TEXT["disambiguation_prompt"]["french"]
        result = tpl.format(option_a="poubelles", option_b="impôts")
        self.assertIn("Vouliez-vous dire", result)

    def test_phrasing_low_confidence_all_languages(self):
        from languages.texts import LOCALIZED_TEXT
        for lang in ("english", "dutch", "french"):
            tpl = LOCALIZED_TEXT["disambiguation_low_confidence"][lang]
            self.assertIsInstance(tpl, str)
            self.assertGreater(len(tpl), 10)

    def test_skill_name_formatting(self):
        candidates = [("log_vital", 0.80), ("vital_history", 0.78)]
        result = build_disambiguation_prompt(candidates, "english", _mock_lt)
        self.assertIn("option_a=log vital", result)
        self.assertIn("option_b=vital history", result)


class TestResolveTopCandidates(unittest.TestCase):
    """SkillRegistry.resolve_top_candidates returns ranked candidates."""

    def _make_registry(self):
        from anora_core.skill_registry import SkillRegistry
        reg = SkillRegistry()
        reg.register("garbage_schedule", lambda a, s: None,
                      ["garbage collection", "when is garbage collection",
                       "when is trash day"])
        reg.register("tax_deadlines", lambda a, s: None,
                      ["tax deadline", "when is my tax deadline",
                       "when is tax day"])
        reg.register("joke", lambda a, s: None, ["tell me a joke"])
        return reg

    def test_exact_match_returns_one(self):
        reg = self._make_registry()
        result = reg.resolve_top_candidates("tell me a joke")
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0], ("joke", 1.0))

    def test_fuzzy_returns_ranked(self):
        reg = self._make_registry()
        # "garbage collection schedule" overlaps with alias
        # "garbage collection" (2/2 = full coverage).
        result = reg.resolve_top_candidates("garbage collection schedule")
        self.assertGreaterEqual(len(result), 1)
        self.assertEqual(result[0][0], "garbage_schedule")

    def test_no_match_returns_empty(self):
        reg = self._make_registry()
        result = reg.resolve_top_candidates("play some music")
        self.assertEqual(result, [])

    def test_top_n_respected(self):
        reg = self._make_registry()
        result = reg.resolve_top_candidates("tax deadline garbage collection", top_n=3)
        self.assertLessEqual(len(result), 3)


if __name__ == "__main__":
    unittest.main()
