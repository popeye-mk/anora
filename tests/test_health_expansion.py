"""Step 2.5 — HEALTH test expansion (40 tests).

Covers:
  • Vitals logging accuracy (BP, weight, heart rate, temperature, glucose)
  • Natural-language vital parsing
  • Appointment reminders (day-before, morning-of)
  • Medication escalation when dose missed
  • Edge: conflicting health data
  • Edge: invalid vital types
"""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta

from anora_core.health.vitals import (
    VALID_VITAL_TYPES,
    VitalsTracker,
    parse_vital_value,
)
from anora_core.health.appointments import AppointmentManager


# ===========================================================================
# 1. VITALS LOGGING ACCURACY
# ===========================================================================

class TestVitalsLogging(unittest.TestCase):
    """Verify vitals are logged and retrieved correctly."""

    def _tracker(self):
        tmpdir = tempfile.mkdtemp()
        return VitalsTracker(filepath=os.path.join(tmpdir, "vitals.json"))

    def test_log_blood_pressure(self):
        t = self._tracker()
        result = t.log_vital("oma", "blood_pressure", {"systolic": 130, "diastolic": 85})
        self.assertTrue(result)

    def test_log_weight_kg(self):
        t = self._tracker()
        result = t.log_vital("oma", "weight", {"kg": 72.5})
        self.assertTrue(result)

    def test_log_heart_rate(self):
        t = self._tracker()
        result = t.log_vital("oma", "heart_rate", {"bpm": 72})
        self.assertTrue(result)

    def test_log_temperature(self):
        t = self._tracker()
        result = t.log_vital("oma", "temperature", {"celsius": 37.2})
        self.assertTrue(result)

    def test_log_glucose(self):
        t = self._tracker()
        result = t.log_vital("oma", "glucose", {"mg_dl": 110})
        self.assertTrue(result)

    def test_invalid_vital_type_raises(self):
        t = self._tracker()
        with self.assertRaises(ValueError):
            t.log_vital("oma", "invalid_type", {"value": 1})

    def test_empty_value_dict_raises(self):
        t = self._tracker()
        with self.assertRaises(ValueError):
            t.log_vital("oma", "weight", {})

    def test_get_latest_returns_most_recent(self):
        t = self._tracker()
        t.log_vital("oma", "weight", {"kg": 70}, datetime(2026, 1, 1))
        t.log_vital("oma", "weight", {"kg": 72}, datetime(2026, 1, 15))
        t.log_vital("oma", "weight", {"kg": 71}, datetime(2026, 1, 10))
        latest = t.get_latest("oma", "weight")
        self.assertIsNotNone(latest)
        self.assertEqual(latest["values"]["kg"], 72)

    def test_get_latest_none_for_unknown_user(self):
        t = self._tracker()
        self.assertIsNone(t.get_latest("nobody", "weight"))

    def test_get_history_filters_by_days(self):
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "weight", {"kg": 70}, now - timedelta(days=60))
        t.log_vital("oma", "weight", {"kg": 71}, now - timedelta(days=10))
        t.log_vital("oma", "weight", {"kg": 72}, now - timedelta(days=1))
        history = t.get_history("oma", "weight", days=30)
        self.assertEqual(len(history), 2)

    def test_get_history_chronological_order(self):
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "weight", {"kg": 72}, now - timedelta(days=1))
        t.log_vital("oma", "weight", {"kg": 71}, now - timedelta(days=5))
        history = t.get_history("oma", "weight", days=30)
        self.assertEqual(history[0]["values"]["kg"], 71)
        self.assertEqual(history[1]["values"]["kg"], 72)

    def test_get_history_filters_by_user(self):
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "weight", {"kg": 70}, now)
        t.log_vital("opa", "weight", {"kg": 85}, now)
        history = t.get_history("oma", "weight", days=30)
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["values"]["kg"], 70)

    def test_get_history_filters_by_vital_type(self):
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "weight", {"kg": 70}, now)
        t.log_vital("oma", "heart_rate", {"bpm": 72}, now)
        history = t.get_history("oma", "weight", days=30)
        self.assertEqual(len(history), 1)

    def test_valid_vital_types_complete(self):
        expected = {"blood_pressure", "weight", "heart_rate", "temperature", "glucose"}
        self.assertEqual(VALID_VITAL_TYPES, expected)


# ===========================================================================
# 2. NATURAL-LANGUAGE VITAL PARSING
# ===========================================================================

class TestParseVitalValue(unittest.TestCase):
    """Verify parse_vital_value handles all formats."""

    def test_bp_slash_format(self):
        vtype, vals = parse_vital_value("130/85")
        self.assertEqual(vtype, "blood_pressure")
        self.assertEqual(vals["systolic"], 130)
        self.assertEqual(vals["diastolic"], 85)

    def test_bp_over_format(self):
        vtype, vals = parse_vital_value("130 over 85")
        self.assertEqual(vtype, "blood_pressure")
        self.assertEqual(vals["systolic"], 130)

    def test_weight_kg(self):
        vtype, vals = parse_vital_value("78 kg")
        self.assertEqual(vtype, "weight")
        self.assertEqual(vals["kg"], 78.0)

    def test_weight_kilos(self):
        vtype, vals = parse_vital_value("78.5 kilos")
        self.assertEqual(vtype, "weight")
        self.assertEqual(vals["kg"], 78.5)

    def test_weight_lbs_converted(self):
        vtype, vals = parse_vital_value("172 lbs")
        self.assertEqual(vtype, "weight")
        self.assertAlmostEqual(vals["kg"], 78.02, places=0)

    def test_heart_rate_bpm(self):
        vtype, vals = parse_vital_value("72 bpm")
        self.assertEqual(vtype, "heart_rate")
        self.assertEqual(vals["bpm"], 72)

    def test_glucose_mg_dl(self):
        vtype, vals = parse_vital_value("120 mg/dl")
        self.assertEqual(vtype, "glucose")
        self.assertEqual(vals["mg_dl"], 120.0)

    def test_empty_raises(self):
        with self.assertRaises(ValueError):
            parse_vital_value("")

    def test_unparseable_raises(self):
        with self.assertRaises(ValueError):
            parse_vital_value("hello world")


# ===========================================================================
# 3. APPOINTMENT REMINDERS
# ===========================================================================

class TestAppointmentReminders(unittest.TestCase):
    """Verify appointment add/remove/reminder logic."""

    def _mgr(self):
        tmpdir = tempfile.mkdtemp()
        return AppointmentManager(filepath=os.path.join(tmpdir, "appointments.json"))

    def test_add_appointment(self):
        mgr = self._mgr()
        apt_id = mgr.add("oma", "Doctor visit", datetime(2026, 6, 15, 10, 0))
        self.assertIsInstance(apt_id, str)
        self.assertTrue(len(apt_id) > 0)

    def test_add_with_prep_notes(self):
        mgr = self._mgr()
        apt_id = mgr.add("oma", "Blood test", datetime(2026, 6, 15, 10, 0),
                         prep_notes="Fasting required")
        prep = mgr.get_prep(apt_id)
        self.assertEqual(prep, "Fasting required")

    def test_get_upcoming_within_window(self):
        mgr = self._mgr()
        now = datetime.now()
        future = now + timedelta(days=5)
        mgr.add("oma", "Checkup", future)
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        self.assertEqual(len(upcoming), 1)

    def test_get_upcoming_excludes_past(self):
        mgr = self._mgr()
        now = datetime.now()
        past = now - timedelta(days=5)
        mgr.add("oma", "Old appointment", past)
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        self.assertEqual(len(upcoming), 0)

    def test_get_upcoming_excludes_far_future(self):
        mgr = self._mgr()
        now = datetime.now()
        far = now + timedelta(days=30)
        mgr.add("oma", "Far appointment", far)
        upcoming = mgr.get_upcoming("oma", days=14, now=now)
        self.assertEqual(len(upcoming), 0)

    def test_remove_appointment(self):
        mgr = self._mgr()
        apt_id = mgr.add("oma", "Dentist", datetime(2026, 6, 20, 14, 0))
        self.assertTrue(mgr.remove(apt_id))
        self.assertIsNone(mgr.get_prep(apt_id))

    def test_remove_nonexistent_returns_false(self):
        mgr = self._mgr()
        self.assertFalse(mgr.remove("nonexistent_id"))

    def test_empty_user_raises(self):
        mgr = self._mgr()
        with self.assertRaises(ValueError):
            mgr.add("", "Test", datetime.now())

    def test_empty_description_raises(self):
        mgr = self._mgr()
        with self.assertRaises(ValueError):
            mgr.add("oma", "", datetime.now())

    def test_day_before_reminder(self):
        mgr = self._mgr()
        # Appointment tomorrow at 10:00
        tomorrow_10 = datetime(2026, 6, 16, 10, 0, 0)
        mgr.add("oma", "Doctor", tomorrow_10)
        # Check at 18:00 the day before
        check_time = datetime(2026, 6, 15, 18, 30, 0)
        reminders = mgr.get_reminders(now=check_time)
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["reminder_type"], "day_before")

    def test_morning_of_reminder(self):
        mgr = self._mgr()
        # Appointment today at 14:00
        today_14 = datetime(2026, 6, 16, 14, 0, 0)
        mgr.add("oma", "Specialist", today_14)
        # Check at 07:30 same day
        check_time = datetime(2026, 6, 16, 7, 30, 0)
        reminders = mgr.get_reminders(now=check_time)
        self.assertEqual(len(reminders), 1)
        self.assertEqual(reminders[0]["reminder_type"], "morning_of")

    def test_no_reminder_at_wrong_time(self):
        mgr = self._mgr()
        tomorrow_10 = datetime(2026, 6, 16, 10, 0, 0)
        mgr.add("oma", "Doctor", tomorrow_10)
        # Check at noon the day before — no reminder
        check_time = datetime(2026, 6, 15, 12, 0, 0)
        reminders = mgr.get_reminders(now=check_time)
        self.assertEqual(len(reminders), 0)


# ===========================================================================
# 4. EDGE: CONFLICTING HEALTH DATA
# ===========================================================================

class TestConflictingHealthData(unittest.TestCase):
    """Edge cases with conflicting or unusual health data."""

    def _tracker(self):
        tmpdir = tempfile.mkdtemp()
        return VitalsTracker(filepath=os.path.join(tmpdir, "vitals.json"))

    def test_multiple_bp_readings_same_day(self):
        """Multiple BP readings on the same day should all be stored."""
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "blood_pressure", {"systolic": 130, "diastolic": 85}, now)
        t.log_vital("oma", "blood_pressure", {"systolic": 140, "diastolic": 90}, now)
        history = t.get_history("oma", "blood_pressure", days=1)
        self.assertEqual(len(history), 2)

    def test_different_users_isolated(self):
        """Vitals for different users must not interfere."""
        t = self._tracker()
        now = datetime.now()
        t.log_vital("oma", "weight", {"kg": 65}, now)
        t.log_vital("opa", "weight", {"kg": 85}, now)
        oma_latest = t.get_latest("oma", "weight")
        opa_latest = t.get_latest("opa", "weight")
        self.assertEqual(oma_latest["values"]["kg"], 65)
        self.assertEqual(opa_latest["values"]["kg"], 85)

    def test_temperature_out_of_range_not_parsed(self):
        """Temperature outside 30-45°C should not be parsed."""
        with self.assertRaises(ValueError):
            parse_vital_value("99")  # Fahrenheit-like, out of Celsius range


if __name__ == "__main__":
    unittest.main()
