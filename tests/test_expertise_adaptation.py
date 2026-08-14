"""Tests for D3 — adjust answer depth by expertise level."""

import os
import tempfile
import unittest

from anora_core.profile.models import UserProfile
from anora_core.profile.store import UserProfileStore
from anora_core.profile.adaptation import detect_expertise_override
from anora_core.prompts import build_expertise_instruction, EXPERTISE_DEPTH_INSTRUCTIONS


# ---------------------------------------------------------------------------
# detect_expertise_override — per-query override detection
# ---------------------------------------------------------------------------

class TestDetectExpertiseOverride(unittest.TestCase):
    """Verify per-query expertise override patterns."""

    # --- English simplify patterns → beginner ---

    def test_explain_simply(self):
        self.assertEqual(detect_expertise_override("explain simply what DNS is"), "beginner")

    def test_eli5(self):
        self.assertEqual(detect_expertise_override("eli5 how taxes work"), "beginner")

    def test_keep_it_simple(self):
        self.assertEqual(detect_expertise_override("keep it simple please"), "beginner")

    def test_for_a_beginner(self):
        self.assertEqual(detect_expertise_override("explain this for a beginner"), "beginner")

    def test_laymans_terms(self):
        self.assertEqual(detect_expertise_override("explain in layman's terms"), "beginner")

    def test_dumb_it_down(self):
        self.assertEqual(detect_expertise_override("dumb it down for me"), "beginner")

    def test_explain_like_im_five(self):
        self.assertEqual(detect_expertise_override("explain like I'm 5"), "beginner")

    def test_in_simple_terms(self):
        self.assertEqual(detect_expertise_override("what is GDPR in simple terms"), "beginner")

    # --- English detail patterns → expert ---

    def test_give_me_details(self):
        self.assertEqual(detect_expertise_override("give me details on this"), "expert")

    def test_in_detail(self):
        self.assertEqual(detect_expertise_override("explain in detail"), "expert")

    def test_be_technical(self):
        self.assertEqual(detect_expertise_override("be technical about it"), "expert")

    def test_expert_mode(self):
        self.assertEqual(detect_expertise_override("switch to expert mode"), "expert")

    def test_go_deeper(self):
        self.assertEqual(detect_expertise_override("go deeper into this topic"), "expert")

    def test_full_detail(self):
        self.assertEqual(detect_expertise_override("give me full detail"), "expert")

    def test_dont_simplify(self):
        self.assertEqual(detect_expertise_override("don't simplify it"), "expert")

    def test_advanced_explanation(self):
        self.assertEqual(detect_expertise_override("I need an advanced explanation"), "expert")

    def test_technical_explanation(self):
        self.assertEqual(detect_expertise_override("give me a technical explanation"), "expert")

    # --- Dutch patterns ---

    def test_dutch_simplify(self):
        self.assertEqual(detect_expertise_override("leg het eenvoudig uit"), "beginner")

    def test_dutch_beginner(self):
        self.assertEqual(detect_expertise_override("uitleg voor een beginner"), "beginner")

    def test_dutch_detail(self):
        self.assertEqual(detect_expertise_override("geef me details over dit onderwerp"), "expert")

    def test_dutch_technical(self):
        self.assertEqual(detect_expertise_override("technisch uitleggen alsjeblieft"), "expert")

    # --- French patterns ---

    def test_french_simplify(self):
        self.assertEqual(detect_expertise_override("explique simplement comment ça marche"), "beginner")

    def test_french_beginner(self):
        self.assertEqual(detect_expertise_override("pour un débutant s'il te plaît"), "beginner")

    def test_french_detail(self):
        self.assertEqual(detect_expertise_override("donne-moi les détails"), "expert")

    def test_french_technical(self):
        self.assertEqual(detect_expertise_override("explication technique de ce concept"), "expert")

    # --- No override ---

    def test_normal_query_returns_none(self):
        self.assertIsNone(detect_expertise_override("what time is it"))

    def test_empty_string(self):
        self.assertIsNone(detect_expertise_override(""))

    def test_unrelated_sentence(self):
        self.assertIsNone(detect_expertise_override("remind me to call the dentist"))

    # --- Simplify wins when both present ---

    def test_simplify_wins_over_detail(self):
        # If user says both, simplify pattern appears first → beginner takes precedence
        result = detect_expertise_override("explain simply, give me details")
        self.assertEqual(result, "beginner")


# ---------------------------------------------------------------------------
# build_expertise_instruction — prompt templates
# ---------------------------------------------------------------------------

class TestBuildExpertiseInstruction(unittest.TestCase):
    """Verify prompt template selection by expertise level."""

    def test_beginner_prompt(self):
        instruction = build_expertise_instruction("beginner")
        self.assertIn("BEGINNER", instruction)
        self.assertIn("simple, everyday language", instruction)
        self.assertIn("numbered steps", instruction)

    def test_intermediate_prompt(self):
        instruction = build_expertise_instruction("intermediate")
        self.assertIn("INTERMEDIATE", instruction)
        self.assertIn("concise but thorough", instruction)

    def test_expert_prompt(self):
        instruction = build_expertise_instruction("expert")
        self.assertIn("EXPERT", instruction)
        self.assertIn("concise and technical", instruction)
        self.assertIn("precise terminology", instruction)

    def test_unknown_level_defaults_to_intermediate(self):
        instruction = build_expertise_instruction("wizard")
        self.assertEqual(instruction, EXPERTISE_DEPTH_INSTRUCTIONS["intermediate"])

    def test_all_levels_are_nonempty(self):
        for level in ("beginner", "intermediate", "expert"):
            self.assertTrue(len(build_expertise_instruction(level)) > 50)


# ---------------------------------------------------------------------------
# UserProfile expertise_level persistence
# ---------------------------------------------------------------------------

class TestExpertiseLevelPersistence(unittest.TestCase):
    """Verify expertise_level round-trips through profile storage."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "profiles.json")
        self.store = UserProfileStore(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rmdir(self.tmpdir)

    def test_default_expertise_is_intermediate(self):
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.expertise_level, "intermediate")

    def test_set_and_persist_expertise(self):
        profile = self.store.get_or_create("u1")
        profile.expertise_level = "expert"
        self.store.save_profile(profile)

        # Reload from disk
        store2 = UserProfileStore(self.path)
        reloaded = store2.get_or_create("u1")
        self.assertEqual(reloaded.expertise_level, "expert")

    def test_set_beginner_and_persist(self):
        profile = self.store.get_or_create("u1")
        profile.expertise_level = "beginner"
        self.store.save_profile(profile)

        store2 = UserProfileStore(self.path)
        reloaded = store2.get_or_create("u1")
        self.assertEqual(reloaded.expertise_level, "beginner")

    def test_per_query_override_does_not_change_profile(self):
        """detect_expertise_override is stateless — it must not mutate the profile."""
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.expertise_level, "intermediate")

        # Simulate what the dispatcher does: detect override but don't save.
        override = detect_expertise_override("explain simply how DNS works")
        self.assertEqual(override, "beginner")

        # Profile should still be intermediate.
        reloaded = self.store.get_or_create("u1")
        self.assertEqual(reloaded.expertise_level, "intermediate")


if __name__ == "__main__":
    unittest.main()
