"""B0.1c – verify tightened aliases in smart_home and info skills.

Ensures overly generic aliases no longer mis-route unrelated queries.
"""

import unittest
from unittest.mock import MagicMock

from anora_core.skill_registry import SkillRegistry
from skills.smart_home import SKILLS as SMART_HOME_SKILLS
from skills.info import SKILLS as INFO_SKILLS


def _build_registry(*skill_lists):
    """Register multiple SKILLS lists into a fresh SkillRegistry."""
    reg = SkillRegistry()
    for skills in skill_lists:
        for s in skills:
            reg.register(s["name"], s.get("fn") or MagicMock(), s.get("aliases", []))
    return reg


class TestSmartHomeAliasNarrowing(unittest.TestCase):
    """Alias changes for device_status in smart_home.py."""

    @classmethod
    def setUpClass(cls):
        cls.reg = _build_registry(SMART_HOME_SKILLS)

    # ── Must NOT route ────────────────────────────────────────────────
    def test_is_the_pharmacy_open_does_not_route_to_device_status(self):
        skill, _args = self.reg.resolve("is the pharmacy open")
        self.assertNotEqual(skill, "device_status",
                            "'is the pharmacy open' must not route to device_status")

    def test_is_the_weather_nice_does_not_route_to_device_status(self):
        skill, _args = self.reg.resolve("is the weather nice today")
        self.assertNotEqual(skill, "device_status")

    def test_is_it_on_bare_still_fuzzy_matches_device_status(self):
        """'is it on' removed as exact alias but still fuzzy-matches via
        'is it on or off' (3/5 token overlap) — acceptable behaviour."""
        skill, _args = self.reg.resolve("is it on")
        self.assertEqual(skill, "device_status")

    # ── Must still route ──────────────────────────────────────────────
    def test_is_the_light_on_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is the light on")
        self.assertEqual(skill, "device_status")

    def test_is_the_heater_on_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is the heater on")
        self.assertEqual(skill, "device_status")

    def test_is_the_thermostat_on_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is the thermostat on")
        self.assertEqual(skill, "device_status")

    def test_is_the_door_locked_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is the door locked")
        self.assertEqual(skill, "device_status")

    def test_is_it_on_or_off_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is it on or off")
        self.assertEqual(skill, "device_status")

    def test_device_status_routes_to_device_status(self):
        skill, _args = self.reg.resolve("device status")
        self.assertEqual(skill, "device_status")

    def test_is_it_off_routes_to_device_status(self):
        skill, _args = self.reg.resolve("is it off")
        self.assertEqual(skill, "device_status")

    # ── Removed aliases are gone from SKILLS list ─────────────────────
    def test_removed_aliases_not_present(self):
        device_status_entry = next(s for s in SMART_HOME_SKILLS if s["name"] == "device_status")
        lowered = [a.lower() for a in device_status_entry["aliases"]]
        self.assertNotIn("is the", lowered)
        self.assertNotIn("is it on", lowered)


class TestInfoExplainWhyAliasNarrowing(unittest.TestCase):
    """Alias changes for explain_why in info.py."""

    @classmethod
    def setUpClass(cls):
        cls.reg = _build_registry(INFO_SKILLS)

    # ── Must NOT route ────────────────────────────────────────────────
    def test_bare_why_does_not_route_to_explain_why(self):
        skill, _args = self.reg.resolve("why")
        self.assertNotEqual(skill, "explain_why",
                            "bare 'why' must not route to explain_why")

    def test_why_is_my_blood_pressure_high_does_not_route(self):
        skill, _args = self.reg.resolve("why is my blood pressure high")
        self.assertNotEqual(skill, "explain_why",
                            "'why is my blood pressure high' must not route to explain_why")

    def test_why_is_the_sky_blue_does_not_route(self):
        skill, _args = self.reg.resolve("why is the sky blue")
        self.assertNotEqual(skill, "explain_why")

    # ── Must still route ──────────────────────────────────────────────
    def test_explain_why_still_routes(self):
        skill, _args = self.reg.resolve("explain why")
        self.assertEqual(skill, "explain_why")

    def test_show_reasoning_still_routes(self):
        skill, _args = self.reg.resolve("show reasoning")
        self.assertEqual(skill, "explain_why")

    def test_what_is_your_reasoning_still_routes(self):
        skill, _args = self.reg.resolve("what is your reasoning")
        self.assertEqual(skill, "explain_why")

    def test_why_did_you_say_that_still_routes(self):
        skill, _args = self.reg.resolve("why did you say that")
        self.assertEqual(skill, "explain_why")

    def test_explain_your_answer_still_routes(self):
        skill, _args = self.reg.resolve("explain your answer")
        self.assertEqual(skill, "explain_why")

    def test_why_do_you_say_that_still_routes(self):
        skill, _args = self.reg.resolve("why do you say that")
        self.assertEqual(skill, "explain_why")

    # ── Removed alias is gone ─────────────────────────────────────────
    def test_bare_why_not_in_aliases(self):
        explain_entry = next(s for s in INFO_SKILLS if s["name"] == "explain_why")
        lowered = [a.strip().lower() for a in explain_entry["aliases"]]
        self.assertNotIn("why", lowered)


if __name__ == "__main__":
    unittest.main(verbosity=2)
