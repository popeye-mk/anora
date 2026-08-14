"""Tests for D2 — language usage tracking and auto-switch."""

import json
import os
import tempfile
import unittest

from anora_core.profile.models import UserProfile
from anora_core.profile.store import UserProfileStore
from anora_core.profile.adaptation import (
    LANGUAGE_DOMINANCE_RATIO,
    LANGUAGE_DOMINANCE_THRESHOLD,
    get_dominant_language,
    record_language_usage,
)


class TestRecordLanguageUsage(unittest.TestCase):
    """Test record_language_usage increments and persists counts."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.path = os.path.join(self.tmpdir, "profiles.json")
        self.store = UserProfileStore(self.path)

    def tearDown(self):
        if os.path.exists(self.path):
            os.remove(self.path)
        os.rmdir(self.tmpdir)

    def test_increments_counter(self):
        record_language_usage(self.store, "u1", "english")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.language_usage_counts["english"], 1)

    def test_increments_multiple_languages(self):
        record_language_usage(self.store, "u1", "english")
        record_language_usage(self.store, "u1", "dutch")
        record_language_usage(self.store, "u1", "english")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.language_usage_counts["english"], 2)
        self.assertEqual(profile.language_usage_counts["dutch"], 1)

    def test_normalizes_to_lowercase(self):
        record_language_usage(self.store, "u1", "English")
        record_language_usage(self.store, "u1", "english")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.language_usage_counts["english"], 2)

    def test_persists_to_disk(self):
        record_language_usage(self.store, "u1", "french")
        # Reload from disk
        store2 = UserProfileStore(self.path)
        profile = store2.get_or_create("u1")
        self.assertEqual(profile.language_usage_counts["french"], 1)

    def test_no_switch_below_threshold(self):
        for _ in range(LANGUAGE_DOMINANCE_THRESHOLD - 1):
            switched = record_language_usage(self.store, "u1", "dutch")
            self.assertIsNone(switched)
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.preferred_language, "en")  # unchanged

    def test_switch_at_threshold(self):
        # Send exactly threshold queries all in dutch
        for i in range(LANGUAGE_DOMINANCE_THRESHOLD):
            switched = record_language_usage(self.store, "u1", "dutch")
        # The last call should trigger the switch
        self.assertEqual(switched, "dutch")
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.preferred_language, "dutch")

    def test_no_switch_without_dominant_ratio(self):
        # Split evenly: neither language reaches 60%
        half = LANGUAGE_DOMINANCE_THRESHOLD // 2
        for _ in range(half):
            record_language_usage(self.store, "u1", "english")
        for _ in range(half):
            switched = record_language_usage(self.store, "u1", "dutch")
        # 50/50 should NOT trigger switch
        self.assertIsNone(switched)
        profile = self.store.get_or_create("u1")
        self.assertEqual(profile.preferred_language, "en")  # unchanged

    def test_switch_only_fires_once(self):
        # First: trigger switch
        for _ in range(LANGUAGE_DOMINANCE_THRESHOLD):
            switched = record_language_usage(self.store, "u1", "french")
        self.assertEqual(switched, "french")
        # Second call: already switched, should return None
        switched = record_language_usage(self.store, "u1", "french")
        self.assertIsNone(switched)

    def test_separate_users(self):
        record_language_usage(self.store, "alice", "dutch")
        record_language_usage(self.store, "bob", "french")
        alice = self.store.get_or_create("alice")
        bob = self.store.get_or_create("bob")
        self.assertEqual(alice.language_usage_counts.get("dutch"), 1)
        self.assertIsNone(alice.language_usage_counts.get("french"))
        self.assertEqual(bob.language_usage_counts.get("french"), 1)
        self.assertIsNone(bob.language_usage_counts.get("dutch"))


class TestGetDominantLanguage(unittest.TestCase):
    """Test get_dominant_language read-only helper."""

    def test_none_below_threshold(self):
        profile = UserProfile(user_id="u1", language_usage_counts={"english": 10})
        self.assertIsNone(get_dominant_language(profile))

    def test_returns_dominant(self):
        counts = {"english": 40, "dutch": 15}
        profile = UserProfile(user_id="u1", language_usage_counts=counts)
        # total=55 >= 50, english=40/55≈0.73 >= 0.6
        self.assertEqual(get_dominant_language(profile), "english")

    def test_none_when_no_dominant(self):
        counts = {"english": 26, "dutch": 24}
        profile = UserProfile(user_id="u1", language_usage_counts=counts)
        # total=50, english=26/50=0.52 < 0.6
        self.assertIsNone(get_dominant_language(profile))

    def test_empty_counts(self):
        profile = UserProfile(user_id="u1")
        self.assertIsNone(get_dominant_language(profile))


class TestConstants(unittest.TestCase):
    """Sanity checks on threshold constants."""

    def test_threshold_is_positive_int(self):
        self.assertIsInstance(LANGUAGE_DOMINANCE_THRESHOLD, int)
        self.assertGreater(LANGUAGE_DOMINANCE_THRESHOLD, 0)

    def test_ratio_between_0_and_1(self):
        self.assertGreater(LANGUAGE_DOMINANCE_RATIO, 0)
        self.assertLessEqual(LANGUAGE_DOMINANCE_RATIO, 1)


if __name__ == "__main__":
    unittest.main()
