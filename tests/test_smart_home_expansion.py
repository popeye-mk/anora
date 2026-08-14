"""Step 2.5 — SMART HOME test expansion (35 tests).

Covers:
  • Device registry (register, get, remove, query by room/protocol)
  • Routine creation and execution
  • HA client error handling
  • Edge: device not found
  • Edge: Home Assistant unreachable
  • Edge: routine with failing steps
"""

import json
import os
import tempfile
import unittest
from dataclasses import asdict
from unittest.mock import MagicMock, patch

from anora_core.smart_home.device_registry import (
    Device,
    DeviceRegistry,
    VALID_PROTOCOLS,
)
from anora_core.smart_home.routines import (
    Routine,
    RoutineManager,
    RoutineStep,
)
from anora_core.smart_home.ha_client import HAClient, HAClientError, HAEntity


# ===========================================================================
# 1. DEVICE REGISTRY
# ===========================================================================

class TestDeviceRegistryBasic(unittest.TestCase):
    """Device registry CRUD operations."""

    def _registry(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "devices.json")
        # Create empty file so load doesn't fail
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({}, fh)
        return DeviceRegistry(path)

    def test_register_device(self):
        reg = self._registry()
        dev = reg.register("light_1", "Kitchen Light", "light", "ha", "kitchen")
        self.assertEqual(dev.name, "Kitchen Light")
        self.assertEqual(dev.room, "kitchen")

    def test_register_updates_existing(self):
        reg = self._registry()
        reg.register("light_1", "Kitchen Light", "light", "ha", "kitchen")
        reg.register("light_1", "Kitchen Lamp", "light", "ha", "kitchen")
        dev = reg.get("light_1")
        self.assertEqual(dev.name, "Kitchen Lamp")

    def test_get_device_by_id(self):
        reg = self._registry()
        reg.register("switch_1", "Fan", "switch", "mqtt", "bedroom")
        dev = reg.get("switch_1")
        self.assertIsNotNone(dev)
        self.assertEqual(dev.name, "Fan")

    def test_get_nonexistent_returns_none(self):
        reg = self._registry()
        self.assertIsNone(reg.get("nonexistent"))

    def test_get_by_name(self):
        reg = self._registry()
        reg.register("light_1", "Kitchen Light", "light", "ha", "kitchen")
        reg.register("light_2", "Bedroom Light", "light", "ha", "bedroom")
        results = reg.get_by_name("Kitchen Light")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].device_id, "light_1")

    def test_get_by_name_case_insensitive(self):
        reg = self._registry()
        reg.register("light_1", "Kitchen Light", "light", "ha", "kitchen")
        results = reg.get_by_name("kitchen light")
        self.assertEqual(len(results), 1)

    def test_get_by_room(self):
        reg = self._registry()
        reg.register("light_1", "Light", "light", "ha", "kitchen")
        reg.register("switch_1", "Fan", "switch", "ha", "kitchen")
        reg.register("light_2", "Lamp", "light", "ha", "bedroom")
        results = reg.get_by_room("kitchen")
        self.assertEqual(len(results), 2)

    def test_get_by_protocol(self):
        reg = self._registry()
        reg.register("d1", "D1", "light", "ha", "room1")
        reg.register("d2", "D2", "switch", "mqtt", "room2")
        reg.register("d3", "D3", "sensor", "ha", "room3")
        results = reg.get_by_protocol("ha")
        self.assertEqual(len(results), 2)

    def test_remove_device(self):
        reg = self._registry()
        reg.register("light_1", "Light", "light", "ha", "kitchen")
        self.assertTrue(reg.remove("light_1"))
        self.assertIsNone(reg.get("light_1"))

    def test_remove_nonexistent_returns_false(self):
        reg = self._registry()
        self.assertFalse(reg.remove("nonexistent"))

    def test_list_all(self):
        reg = self._registry()
        reg.register("d1", "D1", "light", "ha", "room1")
        reg.register("d2", "D2", "switch", "mqtt", "room2")
        all_devs = reg.list_all()
        self.assertEqual(len(all_devs), 2)

    def test_invalid_protocol_raises(self):
        reg = self._registry()
        with self.assertRaises(ValueError):
            reg.register("d1", "D1", "light", "invalid_proto", "room1")

    def test_valid_protocols(self):
        self.assertIn("ha", VALID_PROTOCOLS)
        self.assertIn("mqtt", VALID_PROTOCOLS)
        self.assertIn("http", VALID_PROTOCOLS)

    def test_device_with_extra_data(self):
        reg = self._registry()
        dev = reg.register("d1", "Thermostat", "thermostat", "ha", "living_room",
                           extra={"min_temp": 15, "max_temp": 30})
        self.assertEqual(dev.extra["min_temp"], 15)


# ===========================================================================
# 2. ROUTINE MANAGER
# ===========================================================================

class TestRoutineManager(unittest.TestCase):
    """Routine creation, execution, and deletion."""

    def _mgr(self):
        tmpdir = tempfile.mkdtemp()
        path = os.path.join(tmpdir, "routines.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"routines": []}, fh)
        return RoutineManager(path)

    def test_create_routine(self):
        mgr = self._mgr()
        routine = mgr.create("goodnight", [
            {"action": "turn_off", "target": "light.living_room"},
            {"action": "lock", "target": "lock.front_door"},
        ])
        self.assertEqual(routine.name, "goodnight")
        self.assertEqual(len(routine.steps), 2)

    def test_create_empty_name_raises(self):
        mgr = self._mgr()
        with self.assertRaises(ValueError):
            mgr.create("", [{"action": "turn_off", "target": "light.1"}])

    def test_create_empty_steps_raises(self):
        mgr = self._mgr()
        with self.assertRaises(ValueError):
            mgr.create("test", [])

    def test_run_routine(self):
        mgr = self._mgr()
        mgr.create("test", [
            {"action": "turn_off", "target": "light.1"},
            {"action": "lock", "target": "lock.1"},
        ])
        dispatch = MagicMock(return_value="ok")
        results = mgr.run("test", dispatch)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r["ok"] for r in results))

    def test_run_nonexistent_raises(self):
        mgr = self._mgr()
        with self.assertRaises(KeyError):
            mgr.run("nonexistent", lambda s: None)

    def test_run_with_failing_step(self):
        mgr = self._mgr()
        mgr.create("test", [
            {"action": "turn_off", "target": "light.1"},
            {"action": "lock", "target": "lock.1"},
        ])

        call_count = [0]
        def dispatch(step):
            call_count[0] += 1
            if call_count[0] == 2:
                raise RuntimeError("Lock offline")
            return "ok"

        results = mgr.run("test", dispatch)
        self.assertTrue(results[0]["ok"])
        self.assertFalse(results[1]["ok"])
        self.assertIn("Lock offline", results[1]["error"])

    def test_delete_routine(self):
        mgr = self._mgr()
        mgr.create("test", [{"action": "turn_off", "target": "light.1"}])
        self.assertTrue(mgr.delete("test"))
        self.assertIsNone(mgr.get("test"))

    def test_delete_nonexistent_returns_false(self):
        mgr = self._mgr()
        self.assertFalse(mgr.delete("nonexistent"))

    def test_list_all_routines(self):
        mgr = self._mgr()
        mgr.create("morning", [{"action": "turn_on", "target": "light.1"}])
        mgr.create("night", [{"action": "turn_off", "target": "light.1"}])
        all_routines = mgr.list_all()
        self.assertEqual(len(all_routines), 2)

    def test_get_routine(self):
        mgr = self._mgr()
        mgr.create("test", [{"action": "turn_off", "target": "light.1"}])
        routine = mgr.get("test")
        self.assertIsNotNone(routine)
        self.assertEqual(routine.name, "test")

    def test_routine_name_case_insensitive(self):
        mgr = self._mgr()
        mgr.create("GoodNight", [{"action": "turn_off", "target": "light.1"}])
        routine = mgr.get("goodnight")
        self.assertIsNotNone(routine)


# ===========================================================================
# 3. HA CLIENT — ERROR HANDLING
# ===========================================================================

class TestHAClientErrors(unittest.TestCase):
    """HA client error handling when Home Assistant is unreachable."""

    def test_ha_entity_dataclass(self):
        entity = HAEntity(entity_id="light.kitchen", state="on",
                          attributes={"brightness": 255})
        self.assertEqual(entity.entity_id, "light.kitchen")
        self.assertEqual(entity.state, "on")
        self.assertEqual(entity.attributes["brightness"], 255)

    def test_ha_client_error_is_exception(self):
        self.assertTrue(issubclass(HAClientError, Exception))

    @patch("anora_core.smart_home.ha_client.requests.get")
    def test_timeout_raises_ha_error(self, mock_get):
        import requests
        mock_get.side_effect = requests.Timeout("Connection timed out")
        client = HAClient("http://192.168.1.50:8123", "fake_token")
        with self.assertRaises(HAClientError) as ctx:
            client.get_states()
        self.assertIn("Timeout", str(ctx.exception))

    @patch("anora_core.smart_home.ha_client.requests.get")
    def test_connection_error_raises_ha_error(self, mock_get):
        import requests
        mock_get.side_effect = requests.ConnectionError("Connection refused")
        client = HAClient("http://192.168.1.50:8123", "fake_token")
        with self.assertRaises(HAClientError) as ctx:
            client.get_states()
        self.assertIn("Cannot connect", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
