"""Compatibility tests for moved modules (Phase 0D.2).

Every class that was relocated during 0B still has a temporary re-export
in its old location (anora_core.anora_extensions).  These tests verify
that both the NEW canonical path and the OLD compatibility path resolve
to the exact same class object, so downstream code keeps working until
the old paths are retired.
"""

import unittest
import warnings

warnings.filterwarnings(
    "ignore",
    message=r"builtin type (SwigPyPacked|SwigPyObject|swigvarlink) has no __module__ attribute",
    category=DeprecationWarning,
)


class TestConversationCompatibility(unittest.TestCase):
    """ConversationTurn, SessionMemory, SessionMemoryStore."""

    # -- new canonical paths --------------------------------------------------

    def test_conversation_turn_new_path(self):
        from anora_core.conversation.history import ConversationTurn
        self.assertTrue(callable(ConversationTurn))

    def test_session_memory_new_path(self):
        from anora_core.conversation.session_store import SessionMemory
        self.assertTrue(callable(SessionMemory))

    def test_session_memory_store_new_path(self):
        from anora_core.conversation.session_store import SessionMemoryStore
        self.assertTrue(callable(SessionMemoryStore))

    # -- facade re-exports ----------------------------------------------------

    def test_conversation_turn_facade(self):
        from anora_core.conversation import ConversationTurn
        self.assertTrue(callable(ConversationTurn))

    def test_session_memory_facade(self):
        from anora_core.conversation import SessionMemory
        self.assertTrue(callable(SessionMemory))

    def test_session_memory_store_facade(self):
        from anora_core.conversation import SessionMemoryStore
        self.assertTrue(callable(SessionMemoryStore))

    # -- old compatibility paths (anora_extensions) ---------------------------

    def test_conversation_turn_old_path(self):
        from anora_core.anora_extensions import ConversationTurn
        self.assertTrue(callable(ConversationTurn))

    def test_session_memory_old_path(self):
        from anora_core.anora_extensions import SessionMemory
        self.assertTrue(callable(SessionMemory))

    def test_session_memory_store_old_path(self):
        from anora_core.anora_extensions import SessionMemoryStore
        self.assertTrue(callable(SessionMemoryStore))

    # -- identity: old and new must resolve to the same class -----------------

    def test_conversation_turn_identity(self):
        from anora_core.conversation.history import ConversationTurn as New
        from anora_core.anora_extensions import ConversationTurn as Old
        self.assertIs(New, Old)

    def test_session_memory_identity(self):
        from anora_core.conversation.session_store import SessionMemory as New
        from anora_core.anora_extensions import SessionMemory as Old
        self.assertIs(New, Old)

    def test_session_memory_store_identity(self):
        from anora_core.conversation.session_store import SessionMemoryStore as New
        from anora_core.anora_extensions import SessionMemoryStore as Old
        self.assertIs(New, Old)


class TestProfileCompatibility(unittest.TestCase):
    """UserProfile, UserProfileStore."""

    # -- new canonical paths --------------------------------------------------

    def test_user_profile_new_path(self):
        from anora_core.profile.models import UserProfile
        self.assertTrue(callable(UserProfile))

    def test_user_profile_store_new_path(self):
        from anora_core.profile.store import UserProfileStore
        self.assertTrue(callable(UserProfileStore))

    # -- facade re-exports ----------------------------------------------------

    def test_user_profile_facade(self):
        from anora_core.profile import UserProfile
        self.assertTrue(callable(UserProfile))

    def test_user_profile_store_facade(self):
        from anora_core.profile import UserProfileStore
        self.assertTrue(callable(UserProfileStore))

    # -- old compatibility paths (anora_extensions) ---------------------------

    def test_user_profile_old_path(self):
        from anora_core.anora_extensions import UserProfile
        self.assertTrue(callable(UserProfile))

    def test_user_profile_store_old_path(self):
        from anora_core.anora_extensions import UserProfileStore
        self.assertTrue(callable(UserProfileStore))

    # -- identity: old and new must resolve to the same class -----------------

    def test_user_profile_identity(self):
        from anora_core.profile.models import UserProfile as New
        from anora_core.anora_extensions import UserProfile as Old
        self.assertIs(New, Old)

    def test_user_profile_store_identity(self):
        from anora_core.profile.store import UserProfileStore as New
        from anora_core.anora_extensions import UserProfileStore as Old
        self.assertIs(New, Old)


class TestKnowledgeCompatibility(unittest.TestCase):
    """BelgiumKBService, SimpleNLU."""

    # -- new canonical paths --------------------------------------------------

    def test_belgium_kb_service_new_path(self):
        from anora_core.knowledge.kb_service import BelgiumKBService
        self.assertTrue(callable(BelgiumKBService))

    def test_simple_nlu_new_path(self):
        from anora_core.knowledge.kb_service import SimpleNLU
        self.assertTrue(callable(SimpleNLU))

    # -- old compatibility paths (anora_extensions) ---------------------------

    def test_belgium_kb_service_old_path(self):
        from anora_core.anora_extensions import BelgiumKBService
        self.assertTrue(callable(BelgiumKBService))

    def test_simple_nlu_old_path(self):
        from anora_core.anora_extensions import SimpleNLU
        self.assertTrue(callable(SimpleNLU))

    # -- identity: old and new must resolve to the same class -----------------

    def test_belgium_kb_service_identity(self):
        from anora_core.knowledge.kb_service import BelgiumKBService as New
        from anora_core.anora_extensions import BelgiumKBService as Old
        self.assertIs(New, Old)

    def test_simple_nlu_identity(self):
        from anora_core.knowledge.kb_service import SimpleNLU as New
        from anora_core.anora_extensions import SimpleNLU as Old
        self.assertIs(New, Old)


if __name__ == "__main__":
    unittest.main(verbosity=2)
