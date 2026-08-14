"""Tests for skills.smart_home — lights, temperature, device status."""

from __future__ import annotations

import types
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from skills.smart_home import (
    SKILLS,
    _extract_device_name,
    _extract_status_device,
    _extract_temperature,
    skill_device_status,
    skill_lights_off,
    skill_lights_on,
    skill_set_temperature,
)


# ── Helpers ──────────────────────────────────────────────────────────────

@dataclass
class _FakeDevice:
    device_id: str
    name: str
    type: str
    protocol: str
    room: str
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class _FakeEntity:
    """Stand-in for HAEntity."""
    entity_id: str
    state: str
    attributes: Dict[str, Any] = field(default_factory=dict)


class _FakeResult:
    """Stand-in for anora.CommandResult."""
    def __init__(self, success: bool, message: str):
        self.success = success
        self.message = message


class _FakeRegistry:
    """Minimal DeviceRegistry mock."""
    def __init__(self, devices: Optional[List[_FakeDevice]] = None):
        self._devices = devices or []

    def get_by_name(self, name: str) -> List[_FakeDevice]:
        lower = name.lower()
        return [d for d in self._devices if d.name.lower() == lower]


class _FakeHAClient:
    """Minimal HAClient mock — records calls."""
    def __init__(self, states: Optional[List[_FakeEntity]] = None):
        self.calls: list = []
        self._states = states or []

    def call_service(self, domain, service, entity_id, data=None):
        self.calls.append((domain, service, entity_id, data))
        return []

    def get_states(self) -> List[_FakeEntity]:
        return self._states


def _build_anora_stub(cfg: Optional[dict] = None):
    """Return a fake ``anora`` module with CFG and CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = cfg or {}
    mod.CommandResult = _FakeResult
    return mod


# ── _extract_device_name ─────────────────────────────────────────────────

class TestExtractDeviceName:
    @pytest.mark.parametrize("raw, expected", [
        ("turn on the kitchen light", "kitchen light"),
        ("turn on kitchen light", "kitchen light"),
        ("turn off the bedroom lamp", "bedroom lamp"),
        ("turn off bedroom lamp", "bedroom lamp"),
        ("zet de lamp aan", "lamp aan"),
        ("zet het licht aan", "licht aan"),
        ("allume la lampe", "lampe"),
        ("éteins le salon", "salon"),
        ("eteins la lampe", "lampe"),
        ("kitchen light", "kitchen light"),
        ("", ""),
    ])
    def test_strips_prefixes(self, raw, expected):
        assert _extract_device_name(raw) == expected

    def test_none_args(self):
        assert _extract_device_name(None) == ""


# ── skill_lights_on ──────────────────────────────────────────────────────

class TestSkillLightsOn:
    def _run(self, args, *, cfg=None, devices=None, ha_client=None):
        anora_stub = _build_anora_stub(cfg or {
            "home_assistant_url": "http://ha.local:8123",
            "ha_token": "tok",
        })
        registry = _FakeRegistry(devices)
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.smart_home._get_device_registry", return_value=registry), \
             patch("skills.smart_home._get_ha_client", return_value=ha_client):
            return skill_lights_on(args, speaker=None)

    def test_no_device_name(self):
        result = self._run("")
        assert not result.success
        assert "which" in result.message.lower()

    def test_device_not_found(self):
        result = self._run("turn on the porch light", devices=[])
        assert not result.success
        assert "porch light" in result.message

    def test_ha_not_configured(self):
        dev = _FakeDevice("light.lr", "Living room", "light", "ha", "living_room")
        result = self._run("turn on the Living room", devices=[dev], ha_client=None)
        assert not result.success
        assert "not connected" in result.message.lower()

    def test_success_light(self):
        dev = _FakeDevice(
            "light.lr", "Living room", "light", "ha", "living_room",
            extra={"entity_id": "light.living_room"},
        )
        client = _FakeHAClient()
        result = self._run("turn on the Living room", devices=[dev], ha_client=client)
        assert result.success
        assert "Living room" in result.message
        assert len(client.calls) == 1
        domain, service, eid, _ = client.calls[0]
        assert domain == "light"
        assert service == "turn_on"
        assert eid == "light.living_room"

    def test_success_switch_domain(self):
        dev = _FakeDevice(
            "switch.fan", "Fan", "switch", "ha", "bedroom",
            extra={"entity_id": "switch.bedroom_fan"},
        )
        client = _FakeHAClient()
        result = self._run("turn on the Fan", devices=[dev], ha_client=client)
        assert result.success
        assert client.calls[0][0] == "switch"

    def test_fallback_entity_id(self):
        dev = _FakeDevice("light.lr", "Living room", "light", "ha", "living_room")
        client = _FakeHAClient()
        result = self._run("turn on the Living room", devices=[dev], ha_client=client)
        assert result.success
        assert client.calls[0][2] == "light.lr"

    def test_ha_error(self):
        dev = _FakeDevice("light.lr", "Living room", "light", "ha", "living_room")
        client = MagicMock()
        client.call_service.side_effect = RuntimeError("connection refused")
        result = self._run("turn on the Living room", devices=[dev], ha_client=client)
        assert not result.success
        assert "could not reach" in result.message.lower()


# ── skill_lights_off ─────────────────────────────────────────────────────

class TestSkillLightsOff:
    def _run(self, args, *, cfg=None, devices=None, ha_client=None):
        anora_stub = _build_anora_stub(cfg or {
            "home_assistant_url": "http://ha.local:8123",
            "ha_token": "tok",
        })
        registry = _FakeRegistry(devices)
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.smart_home._get_device_registry", return_value=registry), \
             patch("skills.smart_home._get_ha_client", return_value=ha_client):
            return skill_lights_off(args, speaker=None)

    def test_no_device_name(self):
        result = self._run("")
        assert not result.success

    def test_device_not_found(self):
        result = self._run("turn off mystery device", devices=[])
        assert not result.success

    def test_ha_not_configured(self):
        dev = _FakeDevice("light.lr", "Hallway", "light", "ha", "hall")
        result = self._run("turn off the Hallway", devices=[dev], ha_client=None)
        assert not result.success
        assert "not connected" in result.message.lower()

    def test_success(self):
        dev = _FakeDevice(
            "light.bed", "Bedroom light", "light", "ha", "bedroom",
            extra={"entity_id": "light.bedroom"},
        )
        client = _FakeHAClient()
        result = self._run("turn off the Bedroom light", devices=[dev], ha_client=client)
        assert result.success
        assert "Bedroom light" in result.message
        assert client.calls[0][1] == "turn_off"

    def test_fan_domain(self):
        dev = _FakeDevice("fan.lr", "Living fan", "fan", "ha", "living_room")
        client = _FakeHAClient()
        result = self._run("turn off the Living fan", devices=[dev], ha_client=client)
        assert result.success
        assert client.calls[0][0] == "fan"

    def test_ha_error(self):
        dev = _FakeDevice("light.lr", "Hallway", "light", "ha", "hall")
        client = MagicMock()
        client.call_service.side_effect = ConnectionError("timeout")
        result = self._run("turn off the Hallway", devices=[dev], ha_client=client)
        assert not result.success
        assert "could not reach" in result.message.lower()


# ── SKILLS registration ──────────────────────────────────────────────────

class TestSkillsRegistration:
    def test_skills_list_exists(self):
        assert isinstance(SKILLS, list)
        assert len(SKILLS) == 2

    def test_lights_on_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "lights_on")
        assert entry["fn"] is skill_lights_on
        assert isinstance(entry["aliases"], list)
        assert "turn on" in entry["aliases"]

    def test_lights_off_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "lights_off")
        assert entry["fn"] is skill_lights_off
        assert isinstance(entry["aliases"], list)
        assert "turn off" in entry["aliases"]

    def test_trilingual_aliases(self):
        on_aliases = next(s for s in SKILLS if s["name"] == "lights_on")["aliases"]
        off_aliases = next(s for s in SKILLS if s["name"] == "lights_off")["aliases"]
        # Dutch
        assert any("aan" in a for a in on_aliases)
        assert any("uit" in a for a in off_aliases)
        # French
        assert any("allume" in a for a in on_aliases)
        assert any("teins" in a for a in off_aliases)


# ── _extract_temperature ─────────────────────────────────────────────────

class TestExtractTemperature:
    @pytest.mark.parametrize("raw, dev, temp", [
        ("thermostat to 21", "thermostat", 21.0),
        ("set the thermostat to 19.5", "thermostat", 19.5),
        ("set thermostat to 22", "thermostat", 22.0),
        ("thermostaat op 20", "thermostaat", 20.0),
        ("zet de thermostaat op 18", "thermostaat", 18.0),
        ("thermostat à 21", "thermostat", 21.0),
        ("living room heater to 23", "living room heater", 23.0),
        ("heater 25°", "heater", 25.0),
    ])
    def test_parses_temperature(self, raw, dev, temp):
        d, t = _extract_temperature(raw)
        assert d == dev
        assert t == temp

    def test_no_match(self):
        d, t = _extract_temperature("do something")
        assert d is None
        assert t is None

    def test_empty(self):
        d, t = _extract_temperature("")
        assert d is None
        assert t is None


# ── _extract_status_device ───────────────────────────────────────────────

class TestExtractStatusDevice:
    @pytest.mark.parametrize("raw, expected", [
        ("is the kitchen light on?", "kitchen light"),
        ("is the heater off?", "heater"),
        ("is de lamp aan?", "lamp"),
        ("staat de verwarming aan?", "verwarming"),
        ("kitchen light", "kitchen light"),
        ("", ""),
    ])
    def test_extracts_device(self, raw, expected):
        assert _extract_status_device(raw) == expected


# ── skill_set_temperature ────────────────────────────────────────────────

class TestSkillSetTemperature:
    def _run(self, args, *, devices=None, ha_client=None):
        anora_stub = _build_anora_stub({
            "home_assistant_url": "http://ha.local:8123",
            "ha_token": "tok",
        })
        registry = _FakeRegistry(devices)
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.smart_home._get_device_registry", return_value=registry), \
             patch("skills.smart_home._get_ha_client", return_value=ha_client):
            return skill_set_temperature(args, speaker=None)

    def test_no_parseable_input(self):
        result = self._run("do something")
        assert not result.success
        assert "specify" in result.message.lower()

    def test_device_not_found(self):
        result = self._run("thermostat to 21", devices=[])
        assert not result.success
        assert "thermostat" in result.message

    def test_ha_not_configured(self):
        dev = _FakeDevice("climate.lr", "thermostat", "climate", "ha", "living_room")
        result = self._run("thermostat to 21", devices=[dev], ha_client=None)
        assert not result.success
        assert "not connected" in result.message.lower()

    def test_success_climate(self):
        dev = _FakeDevice(
            "climate.lr", "thermostat", "climate", "ha", "living_room",
            extra={"entity_id": "climate.living_room_thermostat"},
        )
        client = _FakeHAClient()
        result = self._run("thermostat to 21", devices=[dev], ha_client=client)
        assert result.success
        assert "21" in result.message
        assert len(client.calls) == 1
        domain, service, eid, data = client.calls[0]
        assert domain == "climate"
        assert service == "set_temperature"
        assert eid == "climate.living_room_thermostat"
        assert data == {"temperature": 21.0}

    def test_success_thermostat_type(self):
        dev = _FakeDevice("climate.br", "Bedroom heater", "thermostat", "ha", "bedroom")
        client = _FakeHAClient()
        result = self._run("Bedroom heater to 19.5", devices=[dev], ha_client=client)
        assert result.success
        assert client.calls[0][0] == "climate"

    def test_fallback_entity_id(self):
        dev = _FakeDevice("climate.lr", "thermostat", "climate", "ha", "living_room")
        client = _FakeHAClient()
        result = self._run("thermostat to 20", devices=[dev], ha_client=client)
        assert result.success
        assert client.calls[0][2] == "climate.lr"

    def test_ha_error(self):
        dev = _FakeDevice("climate.lr", "thermostat", "climate", "ha", "living_room")
        client = MagicMock()
        client.call_service.side_effect = RuntimeError("service unavailable")
        result = self._run("thermostat to 21", devices=[dev], ha_client=client)
        assert not result.success
        assert "could not reach" in result.message.lower()


# ── skill_device_status ──────────────────────────────────────────────────

class TestSkillDeviceStatus:
    def _run(self, args, *, devices=None, ha_client=None):
        anora_stub = _build_anora_stub({
            "home_assistant_url": "http://ha.local:8123",
            "ha_token": "tok",
        })
        registry = _FakeRegistry(devices)
        with patch.dict("sys.modules", {"anora": anora_stub}), \
             patch("skills.smart_home._get_device_registry", return_value=registry), \
             patch("skills.smart_home._get_ha_client", return_value=ha_client):
            return skill_device_status(args, speaker=None)

    def test_no_device_name(self):
        result = self._run("")
        assert not result.success
        assert "which" in result.message.lower()

    def test_device_not_found(self):
        result = self._run("is the ghost lamp on?", devices=[])
        assert not result.success
        assert "ghost lamp" in result.message

    def test_ha_not_configured(self):
        dev = _FakeDevice("light.lr", "Hallway", "light", "ha", "hall")
        result = self._run("is the Hallway on?", devices=[dev], ha_client=None)
        assert not result.success
        assert "not connected" in result.message.lower()

    def test_success_simple(self):
        dev = _FakeDevice(
            "light.lr", "Living room", "light", "ha", "living_room",
            extra={"entity_id": "light.living_room"},
        )
        entities = [_FakeEntity("light.living_room", "on")]
        client = _FakeHAClient(states=entities)
        result = self._run("is the Living room on?", devices=[dev], ha_client=client)
        assert result.success
        assert "Living room is on" in result.message

    def test_success_with_brightness(self):
        dev = _FakeDevice(
            "light.lr", "Living room", "light", "ha", "living_room",
            extra={"entity_id": "light.living_room"},
        )
        entities = [_FakeEntity("light.living_room", "on", {"brightness": 127})]
        client = _FakeHAClient(states=entities)
        result = self._run("is the Living room on?", devices=[dev], ha_client=client)
        assert result.success
        assert "50%" in result.message

    def test_success_with_temperature_attr(self):
        dev = _FakeDevice(
            "climate.lr", "thermostat", "climate", "ha", "living_room",
            extra={"entity_id": "climate.lr"},
        )
        entities = [_FakeEntity("climate.lr", "heat", {"temperature": 21})]
        client = _FakeHAClient(states=entities)
        result = self._run("is the thermostat on?", devices=[dev], ha_client=client)
        assert result.success
        assert "21" in result.message

    def test_entity_not_found_in_ha(self):
        dev = _FakeDevice(
            "light.lr", "Living room", "light", "ha", "living_room",
            extra={"entity_id": "light.living_room"},
        )
        client = _FakeHAClient(states=[])  # no matching entities
        result = self._run("is the Living room on?", devices=[dev], ha_client=client)
        assert not result.success
        assert "could not find" in result.message.lower()

    def test_ha_error(self):
        dev = _FakeDevice("light.lr", "Living room", "light", "ha", "living_room")
        client = MagicMock()
        client.get_states.side_effect = ConnectionError("unreachable")
        result = self._run("is the Living room on?", devices=[dev], ha_client=client)
        assert not result.success
        assert "could not reach" in result.message.lower()


# ── SKILLS registration ──────────────────────────────────────────────────

class TestSkillsRegistration:
    def test_skills_list_exists(self):
        assert isinstance(SKILLS, list)
        assert len(SKILLS) == 5

    def test_lights_on_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "lights_on")
        assert entry["fn"] is skill_lights_on
        assert isinstance(entry["aliases"], list)
        assert "turn on" in entry["aliases"]

    def test_lights_off_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "lights_off")
        assert entry["fn"] is skill_lights_off
        assert isinstance(entry["aliases"], list)
        assert "turn off" in entry["aliases"]

    def test_set_temperature_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "set_temperature")
        assert entry["fn"] is skill_set_temperature
        assert "set thermostat" in entry["aliases"]
        # Dutch
        assert any("thermostaat" in a for a in entry["aliases"])
        # French
        assert any("thermostat" in a for a in entry["aliases"])

    def test_device_status_entry(self):
        entry = next(s for s in SKILLS if s["name"] == "device_status")
        assert entry["fn"] is skill_device_status
        assert "device status" in entry["aliases"]
        # Dutch
        assert any("staat" in a for a in entry["aliases"])

    def test_trilingual_aliases(self):
        on_aliases = next(s for s in SKILLS if s["name"] == "lights_on")["aliases"]
        off_aliases = next(s for s in SKILLS if s["name"] == "lights_off")["aliases"]
        # Dutch
        assert any("aan" in a for a in on_aliases)
        assert any("uit" in a for a in off_aliases)
        # French
        assert any("allume" in a for a in on_aliases)
        assert any("teins" in a for a in off_aliases)
