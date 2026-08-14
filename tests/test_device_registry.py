"""Tests for anora_core.smart_home.device_registry — device inventory."""

import json
import os

import pytest

from anora_core.smart_home.device_registry import Device, DeviceRegistry


# ── Fixtures ─────────────────────────────────────────────────────────────

@pytest.fixture()
def reg_file(tmp_path):
    """Return an absolute path to a fresh registry JSON file."""
    return str(tmp_path / "device_registry.json")


@pytest.fixture()
def registry(reg_file):
    """Return an empty DeviceRegistry backed by a temp file."""
    return DeviceRegistry(reg_file)


# ── register ─────────────────────────────────────────────────────────────

class TestRegister:
    def test_register_returns_device(self, registry):
        dev = registry.register("light.lr", "Living room light", "light", "ha", "living_room")
        assert isinstance(dev, Device)
        assert dev.device_id == "light.lr"
        assert dev.name == "Living room light"
        assert dev.type == "light"
        assert dev.protocol == "ha"
        assert dev.room == "living_room"

    def test_register_overwrites_existing(self, registry):
        registry.register("light.lr", "Old name", "light", "ha", "living_room")
        registry.register("light.lr", "New name", "light", "ha", "living_room")
        assert registry.get("light.lr").name == "New name"
        assert len(registry.list_all()) == 1

    def test_register_with_extra(self, registry):
        dev = registry.register(
            "sensor.temp", "Temperature", "sensor", "mqtt", "bedroom",
            extra={"unit": "°C"},
        )
        assert dev.extra == {"unit": "°C"}

    def test_register_extra_defaults_to_empty(self, registry):
        dev = registry.register("sw.1", "Switch", "switch", "ha", "garage")
        assert dev.extra == {}


# ── get ──────────────────────────────────────────────────────────────────

class TestGet:
    def test_get_existing(self, registry):
        registry.register("light.lr", "LR Light", "light", "ha", "living_room")
        dev = registry.get("light.lr")
        assert dev is not None
        assert dev.name == "LR Light"

    def test_get_missing_returns_none(self, registry):
        assert registry.get("nonexistent") is None


# ── get_by_name ──────────────────────────────────────────────────────────

class TestGetByName:
    def test_case_insensitive(self, registry):
        registry.register("light.lr", "Living Room Light", "light", "ha", "living_room")
        assert len(registry.get_by_name("living room light")) == 1
        assert len(registry.get_by_name("LIVING ROOM LIGHT")) == 1

    def test_multiple_devices_same_name(self, registry):
        registry.register("light.lr1", "Lamp", "light", "ha", "living_room")
        registry.register("light.br1", "Lamp", "light", "ha", "bedroom")
        assert len(registry.get_by_name("Lamp")) == 2

    def test_no_match(self, registry):
        registry.register("light.lr", "LR Light", "light", "ha", "living_room")
        assert registry.get_by_name("Kitchen Light") == []


# ── get_by_room ──────────────────────────────────────────────────────────

class TestGetByRoom:
    def test_returns_devices_in_room(self, registry):
        registry.register("light.lr", "LR Light", "light", "ha", "living_room")
        registry.register("switch.lr", "LR Fan", "switch", "ha", "living_room")
        registry.register("light.br", "BR Light", "light", "ha", "bedroom")
        result = registry.get_by_room("living_room")
        assert len(result) == 2
        ids = {d.device_id for d in result}
        assert ids == {"light.lr", "switch.lr"}

    def test_case_insensitive(self, registry):
        registry.register("light.lr", "Light", "light", "ha", "Living_Room")
        assert len(registry.get_by_room("living_room")) == 1

    def test_empty_room(self, registry):
        assert registry.get_by_room("attic") == []


# ── list_all ─────────────────────────────────────────────────────────────

class TestListAll:
    def test_empty_registry(self, registry):
        assert registry.list_all() == []

    def test_returns_all(self, registry):
        registry.register("a", "A", "light", "ha", "r1")
        registry.register("b", "B", "switch", "mqtt", "r2")
        registry.register("c", "C", "sensor", "http", "r3")
        assert len(registry.list_all()) == 3


# ── remove ───────────────────────────────────────────────────────────────

class TestRemove:
    def test_remove_existing(self, registry):
        registry.register("light.lr", "Light", "light", "ha", "living_room")
        assert registry.remove("light.lr") is True
        assert registry.get("light.lr") is None

    def test_remove_missing_returns_false(self, registry):
        assert registry.remove("nonexistent") is False

    def test_remove_persists(self, reg_file):
        reg = DeviceRegistry(reg_file)
        reg.register("x", "X", "light", "ha", "room")
        reg.remove("x")
        reg2 = DeviceRegistry(reg_file)
        assert reg2.get("x") is None


# ── Persistence ──────────────────────────────────────────────────────────

class TestPersistence:
    def test_register_persists_to_disk(self, reg_file):
        reg = DeviceRegistry(reg_file)
        reg.register("light.lr", "LR Light", "light", "ha", "living_room", extra={"brightness": 200})

        reg2 = DeviceRegistry(reg_file)
        dev = reg2.get("light.lr")
        assert dev is not None
        assert dev.name == "LR Light"
        assert dev.protocol == "ha"
        assert dev.extra == {"brightness": 200}

    def test_loads_empty_file_gracefully(self, reg_file):
        with open(reg_file, "w") as f:
            f.write("{}")
        reg = DeviceRegistry(reg_file)
        assert reg.list_all() == []

    def test_loads_missing_file_gracefully(self, tmp_path):
        path = str(tmp_path / "does_not_exist.json")
        reg = DeviceRegistry(path)
        assert reg.list_all() == []

    def test_skips_corrupt_entries(self, reg_file):
        data = {
            "good": {"name": "Lamp", "type": "light", "protocol": "ha", "room": "lr"},
            "bad": {"name": "Broken"},  # missing required fields
        }
        with open(reg_file, "w") as f:
            json.dump(data, f)
        reg = DeviceRegistry(reg_file)
        assert len(reg.list_all()) == 1
        assert reg.get("good") is not None

    def test_atomic_write_json_valid(self, reg_file):
        reg = DeviceRegistry(reg_file)
        reg.register("a", "A", "light", "ha", "room")
        reg.register("b", "B", "switch", "mqtt", "room")
        with open(reg_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        assert "a" in data
        assert "b" in data


# ── Protocol support ─────────────────────────────────────────────────────

class TestProtocol:
    def test_register_ha_protocol(self, registry):
        dev = registry.register("light.lr", "Light", "light", "ha", "room")
        assert dev.protocol == "ha"

    def test_register_mqtt_protocol(self, registry):
        dev = registry.register("mqtt.sensor", "Temp", "sensor", "mqtt", "room")
        assert dev.protocol == "mqtt"

    def test_register_http_protocol(self, registry):
        dev = registry.register("http.cam", "Camera", "sensor", "http", "room")
        assert dev.protocol == "http"

    def test_invalid_protocol_raises(self, registry):
        with pytest.raises(ValueError, match="Invalid protocol"):
            registry.register("x", "X", "light", "zigbee", "room")

    def test_protocol_persists(self, reg_file):
        reg = DeviceRegistry(reg_file)
        reg.register("m1", "MQTT Light", "light", "mqtt", "bedroom",
                      extra={"command_topic": "home/bedroom/light/set"})
        reg2 = DeviceRegistry(reg_file)
        dev = reg2.get("m1")
        assert dev is not None
        assert dev.protocol == "mqtt"
        assert dev.extra["command_topic"] == "home/bedroom/light/set"

    def test_mqtt_device_extra_fields(self, registry):
        dev = registry.register(
            "mqtt.led", "LED Strip", "light", "mqtt", "living_room",
            extra={
                "command_topic": "home/living_room/led/set",
                "status_topic": "home/living_room/led/state",
                "on_payload": "ON",
                "off_payload": "OFF",
            },
        )
        assert dev.extra["command_topic"] == "home/living_room/led/set"
        assert dev.extra["on_payload"] == "ON"

    def test_mixed_protocols_in_registry(self, registry):
        registry.register("ha.1", "HA Light", "light", "ha", "room")
        registry.register("mqtt.1", "MQTT Sensor", "sensor", "mqtt", "room")
        registry.register("http.1", "HTTP Cam", "sensor", "http", "room")
        assert len(registry.list_all()) == 3
        protocols = {d.protocol for d in registry.list_all()}
        assert protocols == {"ha", "mqtt", "http"}

    def test_overwrite_changes_protocol(self, registry):
        registry.register("light.1", "Light", "light", "ha", "room")
        assert registry.get("light.1").protocol == "ha"
        registry.register("light.1", "Light", "light", "mqtt", "room")
        assert registry.get("light.1").protocol == "mqtt"
        assert len(registry.list_all()) == 1


# ── get_by_protocol ──────────────────────────────────────────────────────

class TestGetByProtocol:
    def test_returns_matching_devices(self, registry):
        registry.register("ha.1", "HA Light", "light", "ha", "room")
        registry.register("ha.2", "HA Switch", "switch", "ha", "room")
        registry.register("mqtt.1", "MQTT Sensor", "sensor", "mqtt", "room")
        result = registry.get_by_protocol("ha")
        assert len(result) == 2
        ids = {d.device_id for d in result}
        assert ids == {"ha.1", "ha.2"}

    def test_case_insensitive(self, registry):
        registry.register("mqtt.1", "Sensor", "sensor", "mqtt", "room")
        assert len(registry.get_by_protocol("MQTT")) == 1
        assert len(registry.get_by_protocol("Mqtt")) == 1

    def test_empty_for_unused_protocol(self, registry):
        registry.register("ha.1", "Light", "light", "ha", "room")
        assert registry.get_by_protocol("mqtt") == []

    def test_empty_registry(self, registry):
        assert registry.get_by_protocol("ha") == []

    def test_filters_correctly_with_mixed(self, registry):
        registry.register("ha.1", "A", "light", "ha", "r1")
        registry.register("mqtt.1", "B", "sensor", "mqtt", "r2")
        registry.register("http.1", "C", "sensor", "http", "r3")
        registry.register("mqtt.2", "D", "light", "mqtt", "r4")
        assert len(registry.get_by_protocol("mqtt")) == 2
        assert len(registry.get_by_protocol("http")) == 1
        assert len(registry.get_by_protocol("ha")) == 1
