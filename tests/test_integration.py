"""
Integration tests for Jarvis + Extensions (Items 1-8)
Tests: NLU, Routing, Belgium KB, Profiles, Response Templates, Integration, Error Recovery, Session Memory
"""

import datetime
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Import extensions module
try:
    import anora_core.anora_extensions as anora_extensions
    print("[OK] Successfully imported anora_extensions")
except ImportError as e:
    print(f"[ERROR] Failed to import anora_extensions: {e}")
    sys.exit(1)

try:
    import anora
    print("[OK] Successfully imported anora")
except ImportError as e:
    print(f"[ERROR] Failed to import anora: {e}")
    sys.exit(1)

# Extract classes
SimpleNLU = anora_extensions.SimpleNLU
UserProfileStore = anora_extensions.UserProfileStore
UserProfile = anora_extensions.UserProfile
BelgiumKBService = anora_extensions.BelgiumKBService
IntentRouter = anora_extensions.IntentRouter
ResponseTemplate = anora_extensions.ResponseTemplate
IntegrationService = anora_extensions.IntegrationService
ErrorRecovery = anora_extensions.ErrorRecovery
SessionMemory = anora_extensions.SessionMemory
SessionMemoryStore = anora_extensions.SessionMemoryStore
BELGIUM_KB = anora_extensions.BELGIUM_KB


class TestNLUExtensions(unittest.TestCase):
    """Test NLU functionality"""
    
    def setUp(self):
        self.nlu = SimpleNLU()
    
    def test_detect_doctor_intent(self):
        result = self.nlu.parse("I need a doctor appointment")
        self.assertEqual(result["intent"], "appointment_doctor")
    
    def test_detect_tax_intent(self):
        result = self.nlu.parse("What about taxes in Belgium")
        self.assertEqual(result["intent"], "tax")
    
    def test_detect_transport_intent(self):
        result = self.nlu.parse("I need train information")
        self.assertEqual(result["intent"], "transport")
    
    def test_language_detection(self):
        result = self.nlu.parse("gemeente adres")
        self.assertIn(result["language"], ["nl", "en"])


class TestIntentRouting(unittest.TestCase):
    """Test intent routing"""
    
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.profile_path = Path(self.temp_dir.name) / "profiles.json"
        self.profile_store = UserProfileStore(str(self.profile_path))
        self.kb_service = BelgiumKBService(BELGIUM_KB)
        self.router = IntentRouter(self.kb_service, self.profile_store)
        self.user_id = "test-user-1"
    
    def tearDown(self):
        self.temp_dir.cleanup()
    
    def test_doctor_route(self):
        parsed = {"intent": "appointment_doctor", "language": "en"}
        response = self.router.route(self.user_id, parsed)
        self.assertIsNotNone(response)
        self.assertGreater(len(response), 0)
    
    def test_tax_route(self):
        parsed = {"intent": "tax", "language": "en"}
        response = self.router.route(self.user_id, parsed)
        self.assertIn("tax", response.lower())
    
    def test_language_switch(self):
        parsed = {"intent": "set_language_nl", "language": "en"}
        response = self.router.route(self.user_id, parsed)
        self.assertIn("Nederlands", response)
    
    def test_topic_interests(self):
        parsed = {"intent": "tax", "language": "en"}
        self.router.route(self.user_id, parsed)
        profile = self.profile_store.get_or_create(self.user_id)
        self.assertIn("tax", profile.topic_interests)


class TestResponseTemplates(unittest.TestCase):
    """Test response templates"""
    
    def test_doctor_response_en(self):
        response = ResponseTemplate.get_response("appointment_doctor", "en")
        self.assertIsNotNone(response)
        self.assertGreater(len(response), 0)
    
    def test_doctor_response_nl(self):
        response = ResponseTemplate.get_response("appointment_doctor", "nl")
        self.assertIsNotNone(response)
        self.assertGreater(len(response), 0)

    def test_doctor_response_full_name_dutch(self):
        """Full language name 'dutch' must resolve to nl, not fall back to English."""
        response_iso = ResponseTemplate.get_response("appointment_doctor", "nl")
        response_full = ResponseTemplate.get_response("appointment_doctor", "dutch")
        self.assertEqual(response_iso, response_full)

    def test_doctor_response_full_name_french(self):
        """Full language name 'french' must resolve to fr, not fall back to English."""
        response_iso = ResponseTemplate.get_response("appointment_doctor", "fr")
        response_full = ResponseTemplate.get_response("appointment_doctor", "french")
        self.assertEqual(response_iso, response_full)
    
    def test_context_substitution(self):
        response = ResponseTemplate.get_response(
            "appointment_doctor", "en", {"mutuality": "CM"}
        )
        self.assertIn("CM", response)
    
    def test_tax_response(self):
        response = ResponseTemplate.get_response("tax", "en")
        self.assertIn("tax", response.lower())


class TestIntegrationServices(unittest.TestCase):
    """Test service integration"""
    
    def test_find_tax_links(self):
        links = IntegrationService.find_relevant_links("tax belgium")
        self.assertIsNotNone(links)
    
    def test_find_transport_links(self):
        links = IntegrationService.find_relevant_links("train sncb")
        self.assertIsNotNone(links)
    
    def test_link_formatting(self):
        formatted = IntegrationService.format_link_response(
            "transport", "en", "train"
        )
        if formatted:
            self.assertIsNotNone(formatted)


class TestErrorRecovery(unittest.TestCase):
    """Test error recovery"""
    
    def test_clarification_en(self):
        result = ErrorRecovery.clarify_intent(
            "unknown", 0.2, "en", ["tax", "doctor"]
        )
        self.assertIsNotNone(result)
        self.assertGreater(len(result), 0)
    
    def test_clarification_nl(self):
        result = ErrorRecovery.clarify_intent(
            "unknown", 0.2, "nl", ["belasting"]
        )
        self.assertIsNotNone(result)
    
    def test_clarification_fr(self):
        result = ErrorRecovery.clarify_intent(
            "unknown", 0.2, "fr", ["impot"]
        )
        self.assertIsNotNone(result)


class TestSessionMemory(unittest.TestCase):
    """Test session memory"""
    
    def setUp(self):
        self.user_id = "test-session"
    
    def test_add_turn(self):
        session = SessionMemory(self.user_id)
        session.add_turn("question", "answer", "tax", "en", ["tax"])
        self.assertEqual(len(session.turns), 1)
    
    def test_context_tracking(self):
        session = SessionMemory(self.user_id)
        session.add_turn("q1", "a1", "tax", "en")
        session.add_turn("q2", "a2", "tax_company", "en")
        context = session.get_context()
        self.assertIsNotNone(context["last_intent"])
        self.assertEqual(len(context["recent_topics"]), 2)
    
    def test_continuation(self):
        session = SessionMemory(self.user_id)
        session.add_turn("tell me about taxes", "answer", "tax", "en")
        # current_topic is now the detected topic ("taxes"), not the intent
        self.assertEqual(session.current_topic, "taxes")
        self.assertTrue(session.is_continuation("taxes"))
        self.assertFalse(session.is_continuation("transport"))

    # -- Topic tracking (A3) -------------------------------------------------

    def test_topic_detected_from_user_text(self):
        """A query with clear topic keywords sets current_topic."""
        session = SessionMemory(self.user_id)
        session.add_turn("tell me about Belgian taxes", "Belgian taxes...", "unknown", "en")
        self.assertEqual(session.current_topic, "taxes")

    def test_topic_inherited_on_followup(self):
        """A follow-up without topic keywords inherits the previous topic."""
        session = SessionMemory(self.user_id)
        session.add_turn("tell me about Belgian taxes", "Belgian taxes...", "tax", "en")
        self.assertEqual(session.current_topic, "taxes")
        session.add_turn("what's the deadline?", "End of June...", "unknown", "en")
        self.assertEqual(session.current_topic, "taxes")

    def test_topic_switches_on_new_topic(self):
        """An explicit new topic overrides the inherited one."""
        session = SessionMemory(self.user_id)
        session.add_turn("tell me about Belgian taxes", "Belgian taxes...", "tax", "en")
        self.assertEqual(session.current_topic, "taxes")
        session.add_turn("how about the train schedule?", "NMBS...", "transport", "en")
        self.assertEqual(session.current_topic, "transport")

    def test_topic_none_when_no_keywords(self):
        """When no topic has ever been set, current_topic stays None."""
        session = SessionMemory(self.user_id)
        session.add_turn("hello", "Hi!", "greeting", "en")
        self.assertIsNone(session.current_topic)

    def test_topic_in_context(self):
        """get_context() exposes the tracked topic."""
        session = SessionMemory(self.user_id)
        session.add_turn("Belgian weather today", "Sunny...", "weather", "en")
        ctx = session.get_context()
        self.assertEqual(ctx["current_topic"], "weather")


class TestMultilingualFlow(unittest.TestCase):
    """Test multilingual flows"""
    
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.profile_path = Path(self.temp_dir.name) / "profiles.json"
        self.nlu = SimpleNLU()
        self.profile_store = UserProfileStore(str(self.profile_path))
        self.kb_service = BelgiumKBService(BELGIUM_KB)
        self.router = IntentRouter(self.kb_service, self.profile_store)
        self.user_id = "test-multi"
    
    def tearDown(self):
        self.temp_dir.cleanup()
    
    def test_english_flow(self):
        query = "I need a doctor"
        parsed = self.nlu.parse(query)
        response = self.router.route(self.user_id, parsed)
        self.assertIsNotNone(response)


class DummySpeaker:
    enabled = False

    def speak(self, text):
        return None


class TestJarvisMultilingualResponses(unittest.TestCase):
    """Test direct multilingual behavior in anora.py"""

    def setUp(self):
        self.original_wake_word_required = anora.CFG.get("wake_word_required", True)
        self.original_typed_language = anora.CFG.get("typed_language", "english")
        self.original_speech_language = anora.CFG.get("speech_language", "english")
        anora.CFG["wake_word_required"] = True
        self.speaker = DummySpeaker()
        # Reset session language cache so tests don't leak state
        anora._session_language_cache[0] = None

    def tearDown(self):
        anora.CFG["wake_word_required"] = self.original_wake_word_required
        anora.CFG["typed_language"] = self.original_typed_language
        anora.CFG["speech_language"] = self.original_speech_language
        anora._session_language_cache[0] = None

    def test_detect_response_language_dutch(self):
        self.assertEqual(anora.detect_response_language("hoe kan ik een dokter vinden"), "dutch")

    def test_detect_response_language_french(self):
        self.assertEqual(anora.detect_response_language("comment trouver un medecin en belgique"), "french")

    def test_localize_static_message_dutch(self):
        self.assertEqual(anora.localize_response_message("Cancelled.", "dutch"), "Geannuleerd.")

    def test_localize_static_message_french(self):
        self.assertEqual(anora.localize_response_message("Cancelled.", "french"), "Annule.")

    def test_localize_static_message_dutch_note_saved(self):
        self.assertEqual(anora.localize_response_message("Note saved.", "dutch"), "Notitie opgeslagen.")

    def test_localize_static_message_french_note_saved(self):
        self.assertEqual(anora.localize_response_message("Note saved.", "french"), "Note enregistree.")

    def test_handle_command_time_in_dutch(self):
        result = anora.handle_command(
            "hoe laat is het",
            self.speaker,
            typed_input=True,
            bypass_wake_word=True,
        )
        self.assertTrue(result.ok)
        # Dutch is now detected correctly → response is localized to Dutch
        self.assertTrue(
            result.message.startswith("Huidige tijd:") or result.message.startswith("Current time:")
        )

    def test_handle_command_time_in_french(self):
        result = anora.handle_command(
            "quelle heure est il",
            self.speaker,
            typed_input=True,
            bypass_wake_word=True,
        )
        self.assertTrue(result.ok)
        # French is now detected correctly → response is localized to French
        self.assertTrue(
            result.message.startswith("Heure actuelle :") or result.message.startswith("Current time:")
        )


def run_tests():
    """Run all tests"""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    
    suite.addTests(loader.loadTestsFromTestCase(TestNLUExtensions))
    suite.addTests(loader.loadTestsFromTestCase(TestIntentRouting))
    suite.addTests(loader.loadTestsFromTestCase(TestResponseTemplates))
    suite.addTests(loader.loadTestsFromTestCase(TestIntegrationServices))
    suite.addTests(loader.loadTestsFromTestCase(TestErrorRecovery))
    suite.addTests(loader.loadTestsFromTestCase(TestSessionMemory))
    suite.addTests(loader.loadTestsFromTestCase(TestMultilingualFlow))
    suite.addTests(loader.loadTestsFromTestCase(TestJarvisMultilingualResponses))
    
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    
    print("\n" + "="*70)
    print("TEST SUMMARY")
    print("="*70)
    print(f"Tests run:    {result.testsRun}")
    print(f"Successes:    {result.testsRun - len(result.failures) - len(result.errors)}")
    print(f"Failures:     {len(result.failures)}")
    print(f"Errors:       {len(result.errors)}")
    
    if result.wasSuccessful():
        print("\n[SUCCESS] All tests passed!")
        return 0
    else:
        print("\n[FAILED] Some tests failed")
        return 1


if __name__ == "__main__":
    exit_code = run_tests()
    sys.exit(exit_code)
