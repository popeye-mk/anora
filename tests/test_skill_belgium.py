"""Tests for skills/belgian_life.py — belgium topic lookup, official link lookup,
garbage collection (E1.1), pharmacy on-call (E1.2), tax deadlines (E1.3).
"""

import json
import os
import sys
import tempfile
import types
import unittest
from dataclasses import dataclass
from datetime import date, timedelta
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


# --- Sample Belgium KB data -----------------------------------------------

_SAMPLE_OFFICIAL_LINKS = {
    "myminfin": {
        "url": "https://eservices.minfin.fgov.be/",
        "label": "MyMinfin (Tax portal)",
        "keywords": ["tax", "myminfin", "minfin", "taxonweb", "taxes"],
    },
    "eid": {
        "url": "https://eid.belgium.be/",
        "label": "eID Portal",
        "keywords": ["eid", "identity card", "electronic id"],
    },
    "itsme": {
        "url": "https://www.itsme-id.com/",
        "label": "itsme Digital ID",
        "keywords": ["itsme", "digital id", "authentication"],
    },
}


def _best_belgium_official_link(query):
    """Simplified scoring: count keyword hits, return best or None."""
    query_lower = query.lower()
    best, best_score = None, 0
    for key, entry in _SAMPLE_OFFICIAL_LINKS.items():
        score = sum(1 for kw in entry["keywords"] if kw in query_lower)
        if score > best_score:
            best_score = score
            best = {"key": key, "url": entry["url"], "label": entry["label"]}
    return best if best_score > 0 else None


_SAMPLE_KB_ANSWERS = {
    "taxes": "Belgian residents must file an annual tax return via Tax-on-web.",
    "municipality": "Register at your local gemeente/commune within 8 days of moving.",
    "healthcare": "Belgium has mandatory health insurance through a mutuality.",
}


def _belgium_quick_answer(query):
    """Return KB answer if a topic keyword matches."""
    query_lower = query.lower()
    for topic, answer in _SAMPLE_KB_ANSWERS.items():
        if topic in query_lower:
            return answer
    return None


def _online_quick_answer(query):
    return None


# --- Fake anora module ----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.require_approval = MagicMock(return_value=True)
_fake_anora.BELGIUM_OFFICIAL_LINKS = _SAMPLE_OFFICIAL_LINKS
_fake_anora.best_belgium_official_link = _best_belgium_official_link
_fake_anora.belgium_quick_answer = _belgium_quick_answer
_fake_anora.online_quick_answer = _online_quick_answer
_fake_anora.EXTENSIONS_AVAILABLE = False
_fake_anora._session_store = None
_fake_anora.USER_PROFILE = {}
_fake_anora.ResponseTemplate = MagicMock()
_fake_anora.IntegrationService = MagicMock()

# Stub anora_core.anora_extensions to prevent real import.
_fake_ext = types.ModuleType("anora_core.anora_extensions")
_fake_ext.SimpleNLU = MagicMock()
_fake_ext.BelgiumKBService = MagicMock()

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
    "anora_core": types.ModuleType("anora_core"),
    "anora_core.anora_extensions": _fake_ext,
}

_SKILL_REBINDS = {
    "skills.belgian_life": [
        "skill_belgium", "skill_belgiumlink",
        "skill_garbage_schedule", "skill_set_gemeente",
        "get_garbage_reminders",
        "_load_garbage_schedule", "_save_garbage_schedule",
        "_next_collection_date",
        "skill_pharmacy_oncall", "_load_pharmacy_oncall",
        "skill_tax_deadlines", "skill_set_tax_deadline",
        "get_tax_reminders",
        "_load_tax_deadlines", "_save_tax_deadlines",
        "_all_deadlines",
        "skill_school_holidays", "_next_school_holiday",
        "_SCHOOL_HOLIDAYS", "_COMMUNITY_ALIASES",
        "skill_energy_contract", "skill_set_energy_contract",
        "get_energy_contract_reminders",
        "_load_energy_contract", "_save_energy_contract",
    ],
}

# Placeholders — conftest re-imports skills.belgian_life and binds these names.
skill_belgium = skill_belgiumlink = None
skill_garbage_schedule = skill_set_gemeente = None
get_garbage_reminders = None
_load_garbage_schedule = _save_garbage_schedule = None
_next_collection_date = None
skill_pharmacy_oncall = _load_pharmacy_oncall = None
skill_tax_deadlines = skill_set_tax_deadline = None
get_tax_reminders = None
_load_tax_deadlines = _save_tax_deadlines = None
_all_deadlines = None
skill_school_holidays = _next_school_holiday = None
_SCHOOL_HOLIDAYS = _COMMUNITY_ALIASES = None
skill_energy_contract = skill_set_energy_contract = None
get_energy_contract_reminders = None
_load_energy_contract = _save_energy_contract = None


# =========================================================================
# skill_belgium — topic lookup
# =========================================================================

class TestSkillBelgiumTopicLookup(unittest.TestCase):
    """skill_belgium() answers Belgian administration questions."""

    def test_valid_topic_returns_answer(self):
        result = skill_belgium("taxes", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("tax return", result.message.lower())

    def test_unknown_topic_returns_empty(self):
        """Unknown topics with no KB match and no online fallback return empty."""
        result = skill_belgium("quantum physics", MagicMock())
        self.assertFalse(result.ok)

    def test_municipality_topic(self):
        result = skill_belgium("municipality", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("gemeente", result.message.lower())

    def test_healthcare_topic(self):
        result = skill_belgium("healthcare", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("mutuality", result.message.lower())

    def test_no_args_lists_topics(self):
        """Calling with empty args shows available topics."""
        result = skill_belgium("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("municipality", result.message.lower())
        self.assertIn("taxes", result.message.lower())

    def test_topic_with_link_hint(self):
        """When a matching official link exists, a tip is appended."""
        result = skill_belgium("taxes", MagicMock())
        self.assertTrue(result.ok)
        # Our sample links include a tax entry, so a tip should appear.
        self.assertIn("belgiumlink", result.message.lower())


# =========================================================================
# skill_belgiumlink — official link lookup
# =========================================================================

class TestSkillBelgiumLink(unittest.TestCase):
    """skill_belgiumlink() opens official Belgian portal links."""

    def test_valid_key_opens_link(self):
        with patch("webbrowser.open") as mock_open:
            result = skill_belgiumlink("tax", MagicMock())
            self.assertTrue(result.ok)
            mock_open.assert_called_once()
            self.assertIn("minfin", result.message.lower())

    def test_missing_key_returns_known_list(self):
        result = skill_belgiumlink("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Known links", result.message)

    def test_no_match_returns_error(self):
        result = skill_belgiumlink("nonexistent_xyz", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("No official Belgium link", result.message)

    def test_approval_denied_cancels(self):
        _fake_anora.require_approval = MagicMock(return_value=False)
        try:
            with patch("webbrowser.open") as mock_open:
                result = skill_belgiumlink("tax", MagicMock())
                self.assertFalse(result.ok)
                mock_open.assert_not_called()
        finally:
            _fake_anora.require_approval = MagicMock(return_value=True)


# =========================================================================
# Migration verification — E0.1b
# =========================================================================

class TestBelgiumMigration(unittest.TestCase):
    """Verify skills/belgium.py → skills/belgian_life.py migration."""

    def test_old_belgium_py_does_not_exist(self):
        import os
        skills_dir = os.path.join(os.path.dirname(__file__), "..", "skills")
        old_path = os.path.join(skills_dir, "belgium.py")
        self.assertFalse(
            os.path.exists(old_path),
            "skills/belgium.py should no longer exist after migration",
        )

    def test_belgian_life_py_exists(self):
        import os
        skills_dir = os.path.join(os.path.dirname(__file__), "..", "skills")
        new_path = os.path.join(skills_dir, "belgian_life.py")
        self.assertTrue(
            os.path.exists(new_path),
            "skills/belgian_life.py must exist after migration",
        )

    def test_open_official_alias_removed(self):
        """Generic 'open official' aliases must not appear in SKILLS."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        all_aliases = []
        for entry in mod.SKILLS:
            all_aliases.extend(entry["aliases"])
        self.assertNotIn("open official", all_aliases)
        self.assertNotIn("open official site", all_aliases)

    def test_kept_belgiumlink_aliases_present(self):
        """Specific belgiumlink aliases must still be present."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        link_entry = next(e for e in mod.SKILLS if e["name"] == "belgiumlink")
        for alias in [
            "open belgium website", "open tax website",
            "open train website", "open itsme", "official belgium link",
        ]:
            self.assertIn(alias, link_entry["aliases"])

    def test_original_belgium_aliases_still_resolve(self):
        """All original belgium skill aliases must still be present."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        belgium_entry = next(e for e in mod.SKILLS if e["name"] == "belgium")
        expected = [
            "belgian", "belgium info", "belgium admin", "belgium help",
            "gemeente", "commune", "municipality",
            "belgique", "belgie", "belgisch",
            "new in belgium", "just moved", "moving to belgium",
            "tax on web", "taxonweb", "myminfin",
            "vdab", "actiris", "forem",
            "ziekenfonds", "mutualite", "mutuality belgium",
            "sncb", "nmbs", "de lijn",
        ]
        for alias in expected:
            self.assertIn(alias, belgium_entry["aliases"])

    def test_auto_discover_finds_exactly_one_belgian_module(self):
        """auto_discover must find belgian_life but NOT belgium."""
        import os
        skills_dir = os.path.join(os.path.dirname(__file__), "..", "skills")
        belgian_files = [
            f for f in os.listdir(skills_dir)
            if f.endswith(".py")
            and not f.startswith("_")
            and "belgium" in f.lower() or "belgian" in f.lower()
        ]
        # Only belgian_life.py should exist — not belgium.py
        self.assertEqual(
            belgian_files, ["belgian_life.py"],
            f"Expected exactly ['belgian_life.py'], got {belgian_files}",
        )


# =========================================================================
# Helper: temporary garbage schedule file
# =========================================================================

def _write_schedule(tmp_path, gemeente="", schedules=None):
    """Write a garbage schedule JSON and return the path."""
    data = {"gemeente": gemeente, "schedules": schedules or []}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return tmp_path


# =========================================================================
# skill_garbage_schedule — E1.1
# =========================================================================

class TestSkillGarbageSchedule(unittest.TestCase):
    """skill_garbage_schedule() reports next garbage collection dates."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w", encoding="utf-8",
        )
        self.tmp.close()
        self.tmp_path = self.tmp.name

    def tearDown(self):
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def _patch_path(self):
        return patch(
            "skills.belgian_life._GARBAGE_SCHEDULE_PATH", self.tmp_path,
        )

    def test_returns_next_collection_date(self):
        """Reports the next collection when schedule is configured."""
        today = date.today()
        # Create a schedule for 3 days from now.
        future = today + timedelta(days=3)
        weekday_name = future.strftime("%A").lower()
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[
            {"type": "PMD", "weekday": weekday_name, "frequency": "biweekly",
             "next_date": future.isoformat()},
        ])
        with self._patch_path():
            result = skill_garbage_schedule("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("PMD", result.message)
        self.assertIn("Beringen", result.message)

    def test_set_gemeente_persists(self):
        """skill_set_gemeente stores the gemeente to the config file."""
        _write_schedule(self.tmp_path)
        with self._patch_path():
            result = skill_set_gemeente("I live in Beringen", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Beringen", result.message)
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["gemeente"], "Beringen")

    def test_set_gemeente_dutch_pattern(self):
        """Parse 'mijn gemeente is ...' pattern."""
        _write_schedule(self.tmp_path)
        with self._patch_path():
            result = skill_set_gemeente("mijn gemeente is Hasselt", MagicMock())
        self.assertTrue(result.ok)
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["gemeente"], "Hasselt")

    def test_proactive_reminder_text(self):
        """get_garbage_reminders returns text when collection is tomorrow."""
        today = date.today()
        tomorrow = today + timedelta(days=1)
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[
            {"type": "PMD", "weekday": tomorrow.strftime("%A").lower(),
             "frequency": "weekly", "next_date": tomorrow.isoformat()},
        ])
        with self._patch_path():
            reminders = get_garbage_reminders(ref_date=today)
        self.assertEqual(len(reminders), 1)
        self.assertIn("PMD", reminders[0])
        self.assertIn("tomorrow", reminders[0])

    def test_no_reminder_when_not_tomorrow(self):
        """No reminder if next collection is 3+ days away."""
        today = date.today()
        future = today + timedelta(days=4)
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[
            {"type": "restafval", "weekday": future.strftime("%A").lower(),
             "frequency": "weekly", "next_date": future.isoformat()},
        ])
        with self._patch_path():
            reminders = get_garbage_reminders(ref_date=today)
        self.assertEqual(len(reminders), 0)

    def test_empty_schedule_handled(self):
        """Empty schedule returns a helpful error, not a crash."""
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[])
        with self._patch_path():
            result = skill_garbage_schedule("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("no collection schedules", result.message.lower())

    def test_no_gemeente_returns_helpful_error(self):
        """No gemeente configured returns a prompt to set it."""
        _write_schedule(self.tmp_path, gemeente="", schedules=[])
        with self._patch_path():
            result = skill_garbage_schedule("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("no gemeente", result.message.lower())

    def test_filter_by_type(self):
        """Querying a specific type filters results."""
        today = date.today()
        future = today + timedelta(days=2)
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[
            {"type": "PMD", "weekday": future.strftime("%A").lower(),
             "frequency": "biweekly", "next_date": future.isoformat()},
            {"type": "restafval", "weekday": future.strftime("%A").lower(),
             "frequency": "weekly", "next_date": future.isoformat()},
        ])
        with self._patch_path():
            result = skill_garbage_schedule("PMD", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("PMD", result.message)
        self.assertNotIn("restafval", result.message)

    def test_unknown_type_returns_available(self):
        """Querying an unknown type lists available types."""
        today = date.today()
        future = today + timedelta(days=2)
        _write_schedule(self.tmp_path, gemeente="Beringen", schedules=[
            {"type": "PMD", "weekday": future.strftime("%A").lower(),
             "frequency": "biweekly", "next_date": future.isoformat()},
        ])
        with self._patch_path():
            result = skill_garbage_schedule("glas", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("PMD", result.message)

    def test_next_collection_date_weekday_calc(self):
        """_next_collection_date finds the next occurrence of a weekday."""
        # Use a known date: 2026-04-09 is a Thursday
        ref = date(2026, 4, 9)
        entry = {"type": "PMD", "weekday": "monday", "frequency": "weekly"}
        nd = _next_collection_date(entry, ref)
        self.assertIsNotNone(nd)
        self.assertEqual(nd.weekday(), 0)  # Monday
        self.assertGreaterEqual(nd, ref)

    def test_next_collection_date_uses_stored_next_date(self):
        """Prefers stored next_date when it's in the future."""
        ref = date(2026, 4, 9)
        entry = {"type": "PMD", "weekday": "monday", "frequency": "biweekly",
                 "next_date": "2026-04-13"}
        nd = _next_collection_date(entry, ref)
        self.assertEqual(nd, date(2026, 4, 13))

    def test_next_collection_date_ignores_past_next_date(self):
        """Falls back to weekday calc when next_date is in the past."""
        ref = date(2026, 4, 9)
        entry = {"type": "PMD", "weekday": "monday", "frequency": "weekly",
                 "next_date": "2026-03-01"}
        nd = _next_collection_date(entry, ref)
        self.assertIsNotNone(nd)
        self.assertGreaterEqual(nd, ref)

    def test_set_gemeente_empty_args(self):
        """Empty args return an error."""
        _write_schedule(self.tmp_path)
        with self._patch_path():
            result = skill_set_gemeente("", MagicMock())
        self.assertFalse(result.ok)

    def test_garbage_skills_in_skills_list(self):
        """SKILLS list contains garbage_schedule and set_gemeente entries."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        names = [e["name"] for e in mod.SKILLS]
        self.assertIn("garbage_schedule", names)
        self.assertIn("set_gemeente", names)

    def test_garbage_aliases_present(self):
        """Garbage skill has expected trilingual aliases."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        entry = next(e for e in mod.SKILLS if e["name"] == "garbage_schedule")
        for alias in ["garbage collection", "vuilnisophaling",
                       "collecte poubelles", "when is PMD", "wanneer PMD"]:
            self.assertIn(alias, entry["aliases"])


# =========================================================================
# Helper: temporary pharmacy on-call file
# =========================================================================

def _write_pharmacy(tmp_path, pharmacies=None):
    """Write a pharmacy on-call JSON and return the path."""
    data = {"pharmacies": pharmacies or {}}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return tmp_path


# =========================================================================
# skill_pharmacy_oncall — E1.2
# =========================================================================

class TestSkillPharmacyOncall(unittest.TestCase):
    """skill_pharmacy_oncall() looks up on-call pharmacy by postal code."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w", encoding="utf-8",
        )
        self.tmp.close()
        self.tmp_path = self.tmp.name

    def tearDown(self):
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def _patch_path(self):
        return patch(
            "skills.belgian_life._PHARMACY_ONCALL_PATH", self.tmp_path,
        )

    def test_returns_pharmacy_for_postal_code(self):
        """Returns pharmacy info when data exists for the postal code."""
        _write_pharmacy(self.tmp_path, pharmacies={
            "3500": [{
                "name": "Apotheek Centrale Hasselt",
                "address": "Grote Markt 12, 3500 Hasselt",
                "phone": "011 22 33 44",
            }],
        })
        with self._patch_path():
            result = skill_pharmacy_oncall("3500", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Apotheek Centrale Hasselt", result.message)
        self.assertIn("Grote Markt", result.message)
        self.assertIn("011 22 33 44", result.message)

    def test_no_data_returns_official_lookup(self):
        """No local data → point to the official daily-rotation lookup.

        On-call pharmacies rotate daily, so 'no local data' is the normal
        case, not an error — the skill answers with the official sources.
        """
        _write_pharmacy(self.tmp_path, pharmacies={})
        with self._patch_path():
            result = skill_pharmacy_oncall("9999", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("9999", result.message)
        self.assertIn("apotheek.be", result.message.lower())
        self.assertIn("0903 99 000", result.message)

    def test_different_postal_codes_return_different_results(self):
        """Different postal codes return different pharmacies."""
        _write_pharmacy(self.tmp_path, pharmacies={
            "3500": [{"name": "Apotheek Hasselt", "address": "Hasselt", "phone": "011"}],
            "3580": [{"name": "Apotheek Beringen", "address": "Beringen", "phone": "012"}],
        })
        with self._patch_path():
            r1 = skill_pharmacy_oncall("3500", MagicMock())
            r2 = skill_pharmacy_oncall("3580", MagicMock())
        self.assertTrue(r1.ok)
        self.assertTrue(r2.ok)
        self.assertIn("Hasselt", r1.message)
        self.assertNotIn("Beringen", r1.message)
        self.assertIn("Beringen", r2.message)
        self.assertNotIn("Hasselt", r2.message)

    def test_no_postal_code_and_no_profile_returns_error(self):
        """Missing postal code from both args and profile returns error."""
        _write_pharmacy(self.tmp_path)
        _fake_anora.USER_PROFILE = {}
        try:
            with self._patch_path():
                result = skill_pharmacy_oncall("", MagicMock())
            self.assertFalse(result.ok)
            self.assertIn("no postal code", result.message.lower())
        finally:
            _fake_anora.USER_PROFILE = {}

    def test_falls_back_to_user_profile_postal_code(self):
        """Uses postal_code from user profile when not in args."""
        _write_pharmacy(self.tmp_path, pharmacies={
            "3500": [{"name": "Apotheek Hasselt", "address": "Hasselt", "phone": "011"}],
        })
        _fake_anora.USER_PROFILE = {"postal_code": "3500"}
        try:
            with self._patch_path():
                result = skill_pharmacy_oncall("", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("Hasselt", result.message)
        finally:
            _fake_anora.USER_PROFILE = {}

    def test_extracts_postal_code_from_natural_language(self):
        """Extracts 4-digit postal code from natural language input."""
        _write_pharmacy(self.tmp_path, pharmacies={
            "3500": [{"name": "Apotheek Hasselt", "address": "Hasselt", "phone": "011"}],
        })
        with self._patch_path():
            result = skill_pharmacy_oncall("pharmacy near 3500", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Hasselt", result.message)

    def test_empty_pharmacy_file_returns_official_lookup(self):
        """Empty/corrupt file handled gracefully → official lookup answer."""
        with open(self.tmp_path, "w") as fh:
            fh.write("invalid json")
        with self._patch_path():
            result = skill_pharmacy_oncall("3500", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("apotheek.be", result.message.lower())

    def test_pharmacy_oncall_in_skills_list(self):
        """SKILLS list contains pharmacy_oncall entry."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        names = [e["name"] for e in mod.SKILLS]
        self.assertIn("pharmacy_oncall", names)

    def test_pharmacy_aliases_present(self):
        """Pharmacy skill has expected trilingual aliases."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        entry = next(e for e in mod.SKILLS if e["name"] == "pharmacy_oncall")
        for alias in ["pharmacy on call", "which pharmacy is open",
                       "apotheek van wacht", "pharmacie de garde"]:
            self.assertIn(alias, entry["aliases"])


# =========================================================================
# Helper: temporary tax deadlines file
# =========================================================================

def _write_tax_deadlines(tmp_path, custom_deadlines=None):
    """Write a tax deadlines JSON and return the path."""
    data = {"custom_deadlines": custom_deadlines or []}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return tmp_path


# =========================================================================
# skill_tax_deadlines + skill_set_tax_deadline — E1.3
# =========================================================================

class TestSkillTaxDeadlines(unittest.TestCase):
    """skill_tax_deadlines() reports upcoming Belgian tax & admin deadlines."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w", encoding="utf-8",
        )
        self.tmp.close()
        self.tmp_path = self.tmp.name

    def tearDown(self):
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def _patch_path(self):
        return patch(
            "skills.belgian_life._TAX_DEADLINES_PATH", self.tmp_path,
        )

    def test_returns_next_upcoming_deadline(self):
        """Reports built-in deadlines (always present)."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_tax_deadlines("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Aanslagbiljet PB", result.message)
        self.assertIn("Voorafbetaling", result.message)

    def test_custom_deadline_persists(self):
        """skill_set_tax_deadline stores a custom deadline."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_set_tax_deadline(
                "my car insurance renews on november 15", MagicMock(),
            )
        self.assertTrue(result.ok)
        self.assertIn("november", result.message.lower())
        self.assertIn("15", result.message)

        # Verify it persisted.
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(len(data["custom_deadlines"]), 1)
        self.assertEqual(data["custom_deadlines"][0]["month"], 11)
        self.assertEqual(data["custom_deadlines"][0]["day"], 15)

    def test_custom_deadline_appears_in_listing(self):
        """Custom deadlines show up in skill_tax_deadlines output."""
        _write_tax_deadlines(self.tmp_path, custom_deadlines=[
            {"name": "Car insurance", "month": 11, "day": 15,
             "description": "Annual renewal"},
        ])
        with self._patch_path():
            result = skill_tax_deadlines("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Car insurance", result.message)

    def test_proactive_reminder_14_days_before(self):
        """get_tax_reminders returns text when deadline is <= 14 days away."""
        today = date.today()
        target = today + timedelta(days=10)
        _write_tax_deadlines(self.tmp_path, custom_deadlines=[
            {"name": "Test deadline", "month": target.month,
             "day": target.day, "description": "test"},
        ])
        with self._patch_path():
            reminders = get_tax_reminders(ref_date=today)
        matching = [r for r in reminders if "Test deadline" in r]
        self.assertTrue(len(matching) >= 1)
        self.assertIn("10 days", matching[0])

    def test_no_reminder_when_far_away(self):
        """No reminder for deadlines more than 14 days out."""
        today = date(2026, 1, 1)
        # Built-in deadlines are all > 14 days from Jan 1
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            reminders = get_tax_reminders(ref_date=today)
        # No custom, and all built-in deadlines are months away.
        self.assertEqual(len(reminders), 0)

    def test_reminder_on_deadline_day(self):
        """Reminder says 'TODAY' when deadline is today."""
        today = date.today()
        _write_tax_deadlines(self.tmp_path, custom_deadlines=[
            {"name": "Due today", "month": today.month,
             "day": today.day, "description": "test"},
        ])
        with self._patch_path():
            reminders = get_tax_reminders(ref_date=today)
        matching = [r for r in reminders if "Due today" in r]
        self.assertTrue(len(matching) >= 1)
        self.assertIn("TODAY", matching[0])

    def test_set_tax_deadline_empty_args(self):
        """Empty args return an error."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_set_tax_deadline("", MagicMock())
        self.assertFalse(result.ok)

    def test_set_tax_deadline_no_date_returns_error(self):
        """Unparseable date returns an error."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_set_tax_deadline("something random", MagicMock())
        self.assertFalse(result.ok)

    def test_set_tax_deadline_dutch_month(self):
        """Dutch month name parsed correctly."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_set_tax_deadline(
                "autoverzekering vernieuwt op 15 november", MagicMock(),
            )
        self.assertTrue(result.ok)
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["custom_deadlines"][0]["month"], 11)

    def test_set_tax_deadline_french_month(self):
        """French month name parsed correctly."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            result = skill_set_tax_deadline(
                "mon assurance renouvelle le 20 décembre", MagicMock(),
            )
        self.assertTrue(result.ok)
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["custom_deadlines"][0]["month"], 12)
        self.assertEqual(data["custom_deadlines"][0]["day"], 20)

    def test_duplicate_custom_deadline_replaced(self):
        """Setting a deadline with the same derived name replaces it."""
        _write_tax_deadlines(self.tmp_path, custom_deadlines=[
            {"name": "Car insurance", "month": 11, "day": 15,
             "description": "old"},
        ])
        with self._patch_path():
            skill_set_tax_deadline(
                "car insurance renews on december 1", MagicMock(),
            )
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        # Should have exactly 1 entry, not 2.
        self.assertEqual(len(data["custom_deadlines"]), 1)
        self.assertEqual(data["custom_deadlines"][0]["month"], 12)

    def test_all_deadlines_sorted_by_date(self):
        """_all_deadlines returns sorted by next occurrence."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            deadlines = _all_deadlines(
                _load_tax_deadlines(self.tmp_path),
                ref_date=date(2026, 1, 1),
            )
        dates = [d["next_date"] for d in deadlines]
        self.assertEqual(dates, sorted(dates))

    def test_builtin_deadlines_always_present(self):
        """Built-in deadlines exist even with empty custom file."""
        _write_tax_deadlines(self.tmp_path)
        with self._patch_path():
            deadlines = _all_deadlines(
                _load_tax_deadlines(self.tmp_path),
                ref_date=date(2026, 1, 1),
            )
        names = [d["name"] for d in deadlines]
        self.assertIn("Aanslagbiljet PB", names)
        self.assertTrue(any("Voorafbetaling" in n for n in names))

    def test_tax_deadlines_in_skills_list(self):
        """SKILLS list contains tax_deadlines and set_tax_deadline entries."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        names = [e["name"] for e in mod.SKILLS]
        self.assertIn("tax_deadlines", names)
        self.assertIn("set_tax_deadline", names)

    def test_tax_aliases_present(self):
        """Tax skill has expected trilingual aliases."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        entry = next(e for e in mod.SKILLS if e["name"] == "tax_deadlines")
        for alias in ["tax deadline", "when is my tax deadline",
                       "belasting deadline", "voorafbetaling",
                       "date limite impôts"]:
            self.assertIn(alias, entry["aliases"])


# =========================================================================
# Helper: temporary energy contract file
# =========================================================================

def _write_energy_contract(tmp_path, provider="", rate_kwh=None,
                           contract_end=""):
    """Write an energy contract JSON and return the path."""
    data = {"provider": provider, "rate_kwh": rate_kwh,
            "contract_end": contract_end}
    with open(tmp_path, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    return tmp_path


# =========================================================================
# skill_school_holidays — E1.4
# =========================================================================

class TestSkillSchoolHolidays(unittest.TestCase):
    """skill_school_holidays() reports the next Belgian school holiday."""

    def test_returns_next_holiday_for_flanders(self):
        """Returns the next holiday when community is Flanders."""
        _fake_anora.USER_PROFILE = {"community": "flanders"}
        try:
            result = skill_school_holidays("", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("Flanders", result.message)
        finally:
            _fake_anora.USER_PROFILE = {}

    def test_returns_different_dates_for_wallonia(self):
        """Returns holidays for Wallonia when specified in args."""
        result = skill_school_holidays("wallonia", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Wallonia", result.message)

    def test_no_community_set_returns_prompt(self):
        """Returns a prompt when no community is configured."""
        _fake_anora.USER_PROFILE = {}
        result = skill_school_holidays("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("community", result.message.lower())

    def test_community_from_args_overrides_profile(self):
        """Community specified in args overrides profile."""
        _fake_anora.USER_PROFILE = {"community": "flanders"}
        try:
            result = skill_school_holidays("brussels", MagicMock())
            self.assertTrue(result.ok)
            self.assertIn("Brussels", result.message)
        finally:
            _fake_anora.USER_PROFILE = {}

    def test_dutch_community_alias(self):
        """Dutch alias 'vlaanderen' resolves to Flanders."""
        result = skill_school_holidays("vlaanderen", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Flanders", result.message)

    def test_french_community_alias(self):
        """French alias 'bruxelles' resolves to Brussels."""
        result = skill_school_holidays("bruxelles", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Brussels", result.message)

    def test_next_school_holiday_returns_correct_structure(self):
        """_next_school_holiday returns dict with expected keys."""
        ref = date(2026, 1, 15)
        info = _next_school_holiday("flanders", ref_date=ref)
        self.assertIsNotNone(info)
        self.assertIn("name", info)
        self.assertIn("start", info)
        self.assertIn("end", info)
        self.assertIn("days_until", info)

    def test_next_school_holiday_skips_past_holidays(self):
        """Holidays entirely in the past are skipped."""
        ref = date(2026, 1, 15)
        info = _next_school_holiday("flanders", ref_date=ref)
        self.assertIsNotNone(info)
        self.assertGreaterEqual(info["end"], ref)

    def test_ongoing_holiday_days_until_zero(self):
        """A holiday that is currently ongoing returns days_until=0."""
        # Christmas break includes Jan 2, 2026.
        ref = date(2026, 1, 2)
        info = _next_school_holiday("flanders", ref_date=ref)
        self.assertIsNotNone(info)
        self.assertEqual(info["name"], "Christmas break")
        self.assertEqual(info["days_until"], 0)

    def test_no_future_holidays_returns_none(self):
        """Returns None when all holidays are in the past."""
        ref = date(2027, 1, 1)
        info = _next_school_holiday("flanders", ref_date=ref)
        self.assertIsNone(info)

    def test_unknown_community_returns_none(self):
        """Unknown community returns None from helper."""
        info = _next_school_holiday("limburg", ref_date=date(2026, 1, 1))
        self.assertIsNone(info)

    def test_school_holidays_in_skills_list(self):
        """SKILLS list contains school_holidays entry."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        names = [e["name"] for e in mod.SKILLS]
        self.assertIn("school_holidays", names)

    def test_school_holidays_aliases_present(self):
        """School holiday skill has expected trilingual aliases."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        entry = next(e for e in mod.SKILLS if e["name"] == "school_holidays")
        for alias in ["school holidays", "when is the next school holiday",
                       "schoolvakantie", "vacances scolaires"]:
            self.assertIn(alias, entry["aliases"])


# =========================================================================
# skill_energy_contract + skill_set_energy_contract — E1.5
# =========================================================================

class TestSkillEnergyContract(unittest.TestCase):
    """skill_energy_contract() reports energy contract status."""

    def setUp(self):
        self.tmp = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w", encoding="utf-8",
        )
        self.tmp.close()
        self.tmp_path = self.tmp.name

    def tearDown(self):
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def _patch_path(self):
        return patch(
            "skills.belgian_life._ENERGY_CONTRACT_PATH", self.tmp_path,
        )

    def test_no_contract_returns_prompt(self):
        """Returns prompt when no contract is configured."""
        _write_energy_contract(self.tmp_path)
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("no energy contract", result.message.lower())

    def test_reports_contract_status(self):
        """Reports provider and rate when configured."""
        _write_energy_contract(
            self.tmp_path, provider="Engie", rate_kwh=0.28,
            contract_end="2027-03-15",
        )
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Engie", result.message)
        self.assertIn("0.28", result.message)

    def test_rate_above_average_warns(self):
        """Rate above Belgian average shows 'consider switching'."""
        _write_energy_contract(
            self.tmp_path, provider="Expensive", rate_kwh=0.45,
            contract_end="2027-06-01",
        )
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("consider switching", result.message.lower())

    def test_rate_below_average_good_deal(self):
        """Rate below Belgian average shows 'good deal'."""
        _write_energy_contract(
            self.tmp_path, provider="Cheap", rate_kwh=0.20,
            contract_end="2027-06-01",
        )
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("good deal", result.message.lower())

    def test_contract_ending_soon_warns(self):
        """Contract ending within 30 days shows warning."""
        today = date.today()
        soon = (today + timedelta(days=15)).isoformat()
        _write_energy_contract(
            self.tmp_path, provider="Engie", rate_kwh=0.30,
            contract_end=soon,
        )
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("comparing offers", result.message.lower())

    def test_contract_expired_warns(self):
        """Expired contract shows 'renew now'."""
        today = date.today()
        past = (today - timedelta(days=5)).isoformat()
        _write_energy_contract(
            self.tmp_path, provider="Old", rate_kwh=0.30,
            contract_end=past,
        )
        with self._patch_path():
            result = skill_energy_contract("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("renew now", result.message.lower())

    def test_set_energy_contract_persists(self):
        """skill_set_energy_contract stores contract details."""
        _write_energy_contract(self.tmp_path)
        with self._patch_path():
            result = skill_set_energy_contract(
                "Engie 0.28 EUR/kWh ends 2027-03-15", MagicMock(),
            )
        self.assertTrue(result.ok)
        self.assertIn("Engie", result.message)
        with open(self.tmp_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        self.assertEqual(data["provider"], "Engie")
        self.assertAlmostEqual(data["rate_kwh"], 0.28)
        self.assertEqual(data["contract_end"], "2027-03-15")

    def test_set_energy_contract_empty_args(self):
        """Empty args return an error."""
        _write_energy_contract(self.tmp_path)
        with self._patch_path():
            result = skill_set_energy_contract("", MagicMock())
        self.assertFalse(result.ok)

    def test_reminder_30_days_before_end(self):
        """get_energy_contract_reminders fires within 30 days of end."""
        today = date.today()
        soon = (today + timedelta(days=20)).isoformat()
        _write_energy_contract(
            self.tmp_path, provider="Engie", rate_kwh=0.30,
            contract_end=soon,
        )
        with self._patch_path():
            reminders = get_energy_contract_reminders(ref_date=today)
        self.assertEqual(len(reminders), 1)
        self.assertIn("Engie", reminders[0])
        self.assertIn("20 days", reminders[0])

    def test_no_reminder_when_far_away(self):
        """No reminder when contract end is > 30 days out."""
        today = date.today()
        far = (today + timedelta(days=100)).isoformat()
        _write_energy_contract(
            self.tmp_path, provider="Engie", rate_kwh=0.30,
            contract_end=far,
        )
        with self._patch_path():
            reminders = get_energy_contract_reminders(ref_date=today)
        self.assertEqual(len(reminders), 0)

    def test_reminder_when_expired(self):
        """Reminder fires when contract has already expired."""
        today = date.today()
        past = (today - timedelta(days=3)).isoformat()
        _write_energy_contract(
            self.tmp_path, provider="Old", rate_kwh=0.30,
            contract_end=past,
        )
        with self._patch_path():
            reminders = get_energy_contract_reminders(ref_date=today)
        self.assertEqual(len(reminders), 1)
        self.assertIn("expired", reminders[0].lower())

    def test_energy_contract_in_skills_list(self):
        """SKILLS list contains energy_contract and set_energy_contract."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        names = [e["name"] for e in mod.SKILLS]
        self.assertIn("energy_contract", names)
        self.assertIn("set_energy_contract", names)

    def test_energy_aliases_present(self):
        """Energy contract skill has expected trilingual aliases."""
        import importlib
        mod = importlib.import_module("skills.belgian_life")
        entry = next(e for e in mod.SKILLS if e["name"] == "energy_contract")
        for alias in ["energy contract", "is my energy deal still good",
                       "energiecontract", "contrat énergie"]:
            self.assertIn(alias, entry["aliases"])


if __name__ == "__main__":
    unittest.main()
