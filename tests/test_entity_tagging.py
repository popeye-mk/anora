"""Tests for E1: Entity tagging on memory facts."""

import json
import os
import tempfile
import unittest

from anora_core.memory.entity_tags import (
    extract_tags,
    save_tags,
    get_tags,
    remove_tags,
    find_by_tag,
    all_tags,
    tag_memory_fact,
    _BELGIAN_CITIES,
    _KEY_TAG_RULES,
    TAGS_FILE,
)


class TestExtractTags(unittest.TestCase):
    """Unit tests for extract_tags() — pure logic, no I/O."""

    # --- Key-based rule tests ---

    def test_name_key_gets_person_tag(self):
        tags = extract_tags("name", "Alice")
        self.assertIn("person", tags)

    def test_boss_name_gets_person_and_work(self):
        tags = extract_tags("boss_name", "Jan")
        self.assertIn("person", tags)
        self.assertIn("work", tags)

    def test_city_key_gets_place_tag(self):
        tags = extract_tags("city", "Berlin")
        self.assertIn("place", tags)

    def test_employer_key_gets_organization_and_work(self):
        tags = extract_tags("employer", "Acme Corp")
        self.assertIn("organization", tags)
        self.assertIn("work", tags)

    def test_school_key_gets_education_and_organization(self):
        tags = extract_tags("school", "MIT")
        self.assertIn("education", tags)
        self.assertIn("organization", tags)

    def test_hobby_key_gets_interest_tag(self):
        tags = extract_tags("hobby", "cycling")
        self.assertIn("interest", tags)

    def test_pet_key_gets_pet_tag(self):
        tags = extract_tags("pet", "Max")
        self.assertIn("pet", tags)

    def test_birthday_key_gets_date_tag(self):
        tags = extract_tags("birthday", "March 15")
        self.assertIn("date", tags)

    def test_email_key_gets_contact_tag(self):
        tags = extract_tags("email", "user@example.com")
        self.assertIn("contact", tags)

    def test_github_key_gets_contact_tag(self):
        tags = extract_tags("github", "octocat")
        self.assertIn("contact", tags)

    def test_language_key_gets_language_tag(self):
        tags = extract_tags("languages", "Dutch, French, English")
        self.assertIn("language", tags)

    def test_car_key_gets_possession_tag(self):
        tags = extract_tags("car", "Tesla Model 3")
        self.assertIn("possession", tags)

    def test_nationality_key_gets_nationality_tag(self):
        tags = extract_tags("nationality", "Belgian")
        self.assertIn("nationality", tags)

    def test_partner_key_gets_person_and_family(self):
        tags = extract_tags("partner", "Sophie")
        self.assertIn("person", tags)
        self.assertIn("family", tags)

    def test_municipality_key_gets_belgium_tag(self):
        tags = extract_tags("municipality", "Schaarbeek")
        self.assertIn("belgium", tags)
        self.assertIn("place", tags)

    # --- Value-based heuristic tests ---

    def test_capitalized_name_value_gets_person_tag(self):
        tags = extract_tags("boss", "Jan De Smedt")
        self.assertIn("person", tags)

    def test_belgian_city_in_value_gets_place_belgium(self):
        tags = extract_tags("preferred_city", "I prefer Brussels")
        self.assertIn("place", tags)
        self.assertIn("belgium", tags)

    def test_antwerp_detected_in_value(self):
        tags = extract_tags("favourite_city", "Antwerpen")
        self.assertIn("place", tags)
        self.assertIn("belgium", tags)

    def test_region_in_value_gets_belgium(self):
        tags = extract_tags("region", "Flanders")
        self.assertIn("place", tags)
        self.assertIn("belgium", tags)

    # --- Edge cases ---

    def test_unknown_key_no_value_tags(self):
        tags = extract_tags("random_setting", "42")
        self.assertEqual(tags, [])

    def test_empty_value(self):
        tags = extract_tags("name", "")
        # Key still matches "name" → person tag
        self.assertIn("person", tags)

    def test_none_value(self):
        tags = extract_tags("city", None)
        self.assertIn("place", tags)

    def test_boolean_value(self):
        tags = extract_tags("location_access_approved", True)
        # "location" in key matches the place rule — this is expected for
        # key-based tagging; person heuristic must NOT fire for booleans.
        self.assertIn("place", tags)
        self.assertNotIn("person", tags)

    def test_tags_are_sorted(self):
        tags = extract_tags("boss_name", "Jan")
        self.assertEqual(tags, sorted(tags))

    def test_tags_are_deduplicated(self):
        tags = extract_tags("gemeente", "Brussels")
        # gemeente → place + belgium (key) and Brussels → place + belgium (value)
        # Should still be unique
        self.assertEqual(len(tags), len(set(tags)))

    def test_city_key_with_person_name_value_no_person_tag(self):
        """City key should suppress person heuristic even with capitalized value."""
        tags = extract_tags("city", "London")
        self.assertNotIn("person", tags)
        self.assertIn("place", tags)

    def test_compound_key_job_title(self):
        tags = extract_tags("job_title", "Software Engineer")
        self.assertIn("work", tags)

    def test_multiple_tag_categories(self):
        """A key like 'employer' should get both organization and work."""
        tags = extract_tags("employer", "Google")
        self.assertIn("organization", tags)
        self.assertIn("work", tags)


class TestTagPersistence(unittest.TestCase):
    """Tests for tag index I/O using a temp directory."""

    def setUp(self):
        self._tmpdir = tempfile.mkdtemp()
        self._tags_file = os.path.join(self._tmpdir, "memory_tags.json")

        # Monkey-patch the path function.
        import anora_core.memory.entity_tags as mod
        self._orig_tags_path = mod._tags_path
        mod._tags_path = lambda: self._tags_file
        # Force fallback I/O so we don't need the full runtime.
        self._orig_load = mod.load_json
        self._orig_save = mod.save_json
        mod.load_json = None
        mod.save_json = None

    def tearDown(self):
        import anora_core.memory.entity_tags as mod
        mod._tags_path = self._orig_tags_path
        mod.load_json = self._orig_load
        mod.save_json = self._orig_save

        import shutil
        shutil.rmtree(self._tmpdir, ignore_errors=True)

    def test_save_and_get_tags(self):
        save_tags("boss_name", ["person", "work"])
        self.assertEqual(get_tags("boss_name"), ["person", "work"])

    def test_get_tags_missing_key(self):
        self.assertEqual(get_tags("nonexistent"), [])

    def test_remove_tags(self):
        save_tags("city", ["place"])
        remove_tags("city")
        self.assertEqual(get_tags("city"), [])

    def test_remove_tags_idempotent(self):
        remove_tags("never_existed")  # should not raise

    def test_find_by_tag(self):
        save_tags("boss_name", ["person", "work"])
        save_tags("city", ["place"])
        save_tags("employer", ["organization", "work"])

        work_keys = find_by_tag("work")
        self.assertIn("boss_name", work_keys)
        self.assertIn("employer", work_keys)
        self.assertNotIn("city", work_keys)

    def test_find_by_tag_case_insensitive(self):
        save_tags("boss_name", ["Person", "Work"])
        self.assertIn("boss_name", find_by_tag("person"))
        self.assertIn("boss_name", find_by_tag("WORK"))

    def test_all_tags(self):
        save_tags("name", ["person"])
        save_tags("city", ["place"])
        index = all_tags()
        self.assertIn("name", index)
        self.assertIn("city", index)

    def test_tag_memory_fact_persists(self):
        tags = tag_memory_fact("boss_name", "Jan")
        self.assertIn("person", tags)
        self.assertIn("work", tags)
        # Should be persisted.
        self.assertEqual(get_tags("boss_name"), tags)

    def test_tag_memory_fact_no_tags_for_unknown(self):
        tags = tag_memory_fact("random_flag", "true")
        self.assertEqual(tags, [])
        # Should not be persisted when empty.
        self.assertEqual(get_tags("random_flag"), [])

    def test_save_tags_deduplicates(self):
        save_tags("k", ["a", "b", "a", "c", "b"])
        self.assertEqual(get_tags("k"), ["a", "b", "c"])

    def test_overwrite_tags(self):
        save_tags("k", ["old"])
        save_tags("k", ["new1", "new2"])
        self.assertEqual(get_tags("k"), ["new1", "new2"])


class TestExtractTagsIntegration(unittest.TestCase):
    """Integration-style tests matching the E1 examples from the refactoring plan."""

    def test_boss_name_jan_example(self):
        """E1 spec: {"key": "boss_name", "value": "Jan", "tags": ["person", "work"]}"""
        tags = extract_tags("boss_name", "Jan")
        self.assertIn("person", tags)
        self.assertIn("work", tags)

    def test_city_brussels(self):
        tags = extract_tags("city", "Brussels")
        self.assertIn("place", tags)
        self.assertIn("belgium", tags)

    def test_employer_google(self):
        tags = extract_tags("employer", "Google")
        self.assertIn("organization", tags)
        self.assertIn("work", tags)

    def test_school_ku_leuven(self):
        tags = extract_tags("school", "KU Leuven")
        self.assertIn("education", tags)
        self.assertIn("organization", tags)
        self.assertIn("place", tags)  # Leuven is a Belgian city
        self.assertIn("belgium", tags)

    def test_pet_max(self):
        tags = extract_tags("pet", "Max")
        self.assertIn("pet", tags)
        self.assertIn("person", tags)  # capitalized short name also triggers person heuristic

    def test_favourite_colour(self):
        tags = extract_tags("favourite_colour", "blue")
        self.assertIn("interest", tags)


if __name__ == "__main__":
    unittest.main()
