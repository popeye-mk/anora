"""Tests for D4 — tone adaptation (detect formal/casual, mirror in responses, store preference)."""

import os
import tempfile
import unittest

from anora_core.profile.models import UserProfile
from anora_core.profile.store import UserProfileStore
from anora_core.profile.adaptation import (
    detect_tone,
    detect_tone_override,
    record_tone_signal,
    _TONE_UPDATE_MIN_MESSAGES,
    _TONE_UPDATE_RATIO,
    _TONE_WINDOW,
)
from anora_core.prompts import build_tone_instruction, TONE_INSTRUCTIONS


# ---------------------------------------------------------------------------
# detect_tone — per-message tone signal detection
# ---------------------------------------------------------------------------

class TestDetectTone(unittest.TestCase):
    """Verify formal/casual detection from individual messages."""

    # --- English formal signals ---

    def test_could_you_please(self):
        self.assertEqual(detect_tone("Could you please explain this?"), "formal")

    def test_would_you_kindly(self):
        self.assertEqual(detect_tone("Would you kindly provide more details?"), "formal")

    def test_i_would_appreciate(self):
        self.assertEqual(detect_tone("I would appreciate your assistance"), "formal")

    def test_please_advise(self):
        self.assertEqual(detect_tone("Please advise on the next steps"), "formal")

    def test_thank_you_in_advance(self):
        self.assertEqual(detect_tone("Thank you in advance for your help"), "formal")

    def test_may_i_ask(self):
        self.assertEqual(detect_tone("May I ask about Belgian tax rules?"), "formal")

    def test_furthermore(self):
        self.assertEqual(detect_tone("Furthermore, I need clarification"), "formal")

    # --- English casual signals ---

    def test_hey(self):
        self.assertEqual(detect_tone("hey what's the weather like"), "casual")

    def test_yo(self):
        self.assertEqual(detect_tone("yo tell me a joke"), "casual")

    def test_lol(self):
        self.assertEqual(detect_tone("lol that's hilarious"), "casual")

    def test_gonna(self):
        self.assertEqual(detect_tone("I'm gonna need help with this"), "casual")

    def test_wanna(self):
        self.assertEqual(detect_tone("I wanna know about taxes"), "casual")

    def test_thx(self):
        self.assertEqual(detect_tone("thx for the info"), "casual")

    def test_btw(self):
        self.assertEqual(detect_tone("btw what time is it"), "casual")

    def test_multiple_exclamation_marks(self):
        self.assertEqual(detect_tone("that's amazing!!"), "casual")

    def test_nah(self):
        self.assertEqual(detect_tone("nah I don't think so"), "casual")

    def test_idk(self):
        self.assertEqual(detect_tone("idk what to do"), "casual")

    # --- Dutch formal signals ---

    def test_dutch_zou_u_alstublieft(self):
        self.assertEqual(detect_tone("Zou u alstublieft dit kunnen uitleggen?"), "formal")

    def test_dutch_bij_voorbaat_dank(self):
        self.assertEqual(detect_tone("Bij voorbaat dank voor uw hulp"), "formal")

    def test_dutch_gelieve(self):
        self.assertEqual(detect_tone("Gelieve mij te informeren"), "formal")

    # --- Dutch casual signals ---

    def test_dutch_hoi(self):
        self.assertEqual(detect_tone("hoi hoe gaat het"), "casual")

    def test_dutch_ff(self):
        self.assertEqual(detect_tone("kan je ff helpen"), "casual")

    def test_dutch_gast(self):
        self.assertEqual(detect_tone("gast wat een weer"), "casual")

    # --- French formal signals ---

    def test_french_veuillez(self):
        self.assertEqual(detect_tone("Veuillez m'expliquer ce sujet"), "formal")

    def test_french_je_vous_prie(self):
        self.assertEqual(detect_tone("Je vous prie de bien vouloir"), "formal")

    def test_french_cordialement(self):
        self.assertEqual(detect_tone("Cordialement et merci"), "formal")

    # --- French casual signals ---

    def test_french_salut(self):
        self.assertEqual(detect_tone("salut ça va"), "casual")

    def test_french_mdr(self):
        self.assertEqual(detect_tone("mdr c'est trop drôle"), "casual")

    def test_french_ouais(self):
        self.assertEqual(detect_tone("ouais je pense"), "casual")

    # --- Neutral / ambiguous ---

    def test_plain_question(self):
        self.assertIsNone(detect_tone("What is the capital of Belgium?"))

    def test_empty_string(self):
        self.assertIsNone(detect_tone(""))

    def test_simple_command(self):
        self.assertIsNone(detect_tone("set a timer for 5 minutes"))

    def test_both_signals_returns_none(self):
        # Formal "could you please" + casual "lol" → ambiguous
        self.assertIsNone(detect_tone("Could you please explain lol"))


# ---------------------------------------------------------------------------
# detect_tone_override — explicit tone-change requests
# ---------------------------------------------------------------------------

class TestDetectToneOverride(unittest.TestCase):
    """Verify explicit tone override detection."""

    # --- Formal overrides ---

    def test_be_formal(self):
        self.assertEqual(detect_tone_override("be formal please"), "formal")

    def test_formal_mode(self):
        self.assertEqual(detect_tone_override("switch to formal mode"), "formal")

    def test_speak_formally(self):
        self.assertEqual(detect_tone_override("speak formally"), "formal")

    def test_formal_tone(self):
        self.assertEqual(detect_tone_override("use a formal tone"), "formal")

    # --- Casual overrides ---

    def test_be_casual(self):
        self.assertEqual(detect_tone_override("be casual with me"), "casual")

    def test_casual_mode(self):
        self.assertEqual(detect_tone_override("switch to casual mode"), "casual")

    def test_speak_casually(self):
        self.assertEqual(detect_tone_override("speak casually"), "casual")

    def test_talk_like_a_friend(self):
        self.assertEqual(detect_tone_override("talk to me like a friend"), "casual")

    def test_be_more_casual(self):
        self.assertEqual(detect_tone_override("be more casual"), "casual")

    # --- Dutch overrides ---

    def test_dutch_formal_override(self):
        self.assertEqual(detect_tone_override("wees meer formeel"), "formal")

    def test_dutch_casual_override(self):
        self.assertEqual(detect_tone_override("wees meer informeel"), "casual")

    def test_dutch_gewoon_praten(self):
        self.assertEqual(detect_tone_override("gewoon praten alsjeblieft"), "casual")

    # --- French overrides ---

    def test_french_formal_override(self):
        self.assertEqual(detect_tone_override("sois plus formel"), "formal")

    def test_french_casual_override(self):
        self.assertEqual(detect_tone_override("ton décontracté svp"), "casual")

    # --- No override ---

    def test_normal_query_no_override(self):
        self.assertIsNone(detect_tone_override("what time is it"))

    def test_empty_string_no_override(self):
        self.assertIsNone(detect_tone_override(""))

    def test_casual_speech_is_not_override(self):
        # Using casual words is NOT the same as requesting casual mode
        self.assertIsNone(detect_tone_override("hey what's up"))


# ---------------------------------------------------------------------------
# build_tone_instruction — prompt template selection
# ---------------------------------------------------------------------------

class TestBuildToneInstruction(unittest.TestCase):
    """Verify prompt template selection by tone level."""

    def test_formal_prompt(self):
        instruction = build_tone_instruction("formal")
        self.assertIn("FORMAL", instruction)
        self.assertIn("complete, well-structured sentences", instruction)

    def test_casual_prompt(self):
        instruction = build_tone_instruction("casual")
        self.assertIn("CASUAL", instruction)
        self.assertIn("friendly, conversational", instruction)

    def test_unknown_tone_returns_empty(self):
        self.assertEqual(build_tone_instruction("sarcastic"), "")

    def test_empty_string_returns_empty(self):
        self.assertEqual(build_tone_instruction(""), "")

    def test_both_tones_are_nonempty(self):
        for tone in ("formal", "casual"):
            self.assertTrue(len(build_tone_instruction(tone)) > 50)


# ---------------------------------------------------------------------------
# record_tone_signal — rolling window + preference update
# ---------------------------------------------------------------------------

class TestRecordToneSignal(unittest.TestCase):
    """Verify tone signal tracking and auto-update of stored preference."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "profiles.json")
        self.store = UserProfileStore(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rmdir(self.tmpdir)

    def test_default_tone_is_casual(self):
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.tone_preference, "casual")

    def test_single_signal_does_not_switch(self):
        result = record_tone_signal(self.store, "u1", "formal")
        self.assertIsNone(result)
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.tone_preference, "casual")

    def test_enough_formal_signals_switches_to_formal(self):
        # Send enough consistent formal signals to trigger the switch.
        needed = _TONE_UPDATE_MIN_MESSAGES
        for i in range(needed):
            result = record_tone_signal(self.store, "u1", "formal")
        self.assertEqual(result, "formal")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.tone_preference, "formal")

    def test_mixed_signals_do_not_switch(self):
        # Alternate formal/casual — no strong trend.
        for i in range(_TONE_UPDATE_MIN_MESSAGES + 2):
            tone = "formal" if i % 2 == 0 else "casual"
            record_tone_signal(self.store, "u1", tone)
        profile = self.store.get_or_create("u1")
        # Should still be the default.
        self.assertEqual(profile.tone_preference, "casual")

    def test_switch_back_to_casual_after_formal(self):
        # First switch to formal.
        for _ in range(_TONE_UPDATE_MIN_MESSAGES):
            record_tone_signal(self.store, "u1", "formal")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.tone_preference, "formal")

        # Then send enough casual signals to switch back.
        # Need to fill the window with casual signals.
        for _ in range(_TONE_WINDOW):
            record_tone_signal(self.store, "u1", "casual")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.tone_preference, "casual")

    def test_invalid_tone_ignored(self):
        result = record_tone_signal(self.store, "u1", "sarcastic")
        self.assertIsNone(result)

    def test_does_not_switch_again_when_already_matching(self):
        # Default is already casual. Sending casual signals should not return a switch.
        for _ in range(_TONE_UPDATE_MIN_MESSAGES):
            result = record_tone_signal(self.store, "u1", "casual")
        self.assertIsNone(result)

    def test_tone_preference_persists_to_disk(self):
        for _ in range(_TONE_UPDATE_MIN_MESSAGES):
            record_tone_signal(self.store, "u1", "formal")
        store2 = UserProfileStore(self.path)
        reloaded = store2.get_or_create("u1")
        self.assertEqual(reloaded.tone_preference, "formal")


# ---------------------------------------------------------------------------
# UserProfile tone_preference persistence
# ---------------------------------------------------------------------------

class TestTonePreferencePersistence(unittest.TestCase):
    """Verify tone_preference round-trips through profile storage."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "profiles.json")
        self.store = UserProfileStore(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rmdir(self.tmpdir)

    def test_set_and_persist_formal(self):
        profile = self.store.get_or_create("u1")
        profile.tone_preference = "formal"
        self.store.save_profile(profile)
        store2 = UserProfileStore(self.path)
        reloaded = store2.get_or_create("u1")
        self.assertEqual(reloaded.tone_preference, "formal")

    def test_set_and_persist_casual(self):
        profile = self.store.get_or_create("u1")
        profile.tone_preference = "casual"
        self.store.save_profile(profile)
        store2 = UserProfileStore(self.path)
        reloaded = store2.get_or_create("u1")
        self.assertEqual(reloaded.tone_preference, "casual")


if __name__ == "__main__":
    unittest.main()
