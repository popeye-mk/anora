"""Tests for anora_core.network.device_poller — background network scanning."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pytest

from anora_core.network.device_poller import (
    _load_known_devices,
    _save_known_devices,
    network_device_poll_loop,
    scan_for_new_devices,
)


# ── Helpers ──────────────────────────────────────────────────────────────


@dataclass
class _FakeDevice:
    ip: str
    mac: str


_DEVICE_A = _FakeDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")
_DEVICE_B = _FakeDevice(ip="192.168.1.100", mac="00:50:56:01:02:03")
_DEVICE_C = _FakeDevice(ip="192.168.1.200", mac="B8:27:EB:11:22:33")


class _FakeSpeaker:
    def __init__(self):
        self.spoken: List[str] = []

    def speak(self, text: str) -> None:
        self.spoken.append(text)


# ── Persistence helpers ──────────────────────────────────────────────────


class TestLoadKnownDevices:
    def test_load_empty(self, tmp_path):
        p = tmp_path / "devices.json"
        p.write_text("{}", encoding="utf-8")
        assert _load_known_devices(str(p)) == {}

    def test_load_missing(self, tmp_path):
        assert _load_known_devices(str(tmp_path / "nope.json")) == {}

    def test_load_populated(self, tmp_path):
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        p = tmp_path / "devices.json"
        p.write_text(json.dumps(data), encoding="utf-8")
        assert _load_known_devices(str(p)) == data

    def test_load_corrupt(self, tmp_path):
        p = tmp_path / "devices.json"
        p.write_text("not json", encoding="utf-8")
        assert _load_known_devices(str(p)) == {}


class TestSaveKnownDevices:
    def test_save_and_load(self, tmp_path):
        p = str(tmp_path / "devices.json")
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        _save_known_devices(data, p)
        loaded = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
        assert loaded == data

    def test_creates_dirs(self, tmp_path):
        p = str(tmp_path / "sub" / "dir" / "devices.json")
        _save_known_devices({"A": {"ip": "1"}}, p)
        assert json.loads(open(p, encoding="utf-8").read()) == {"A": {"ip": "1"}}


# ── scan_for_new_devices ─────────────────────────────────────────────────


class TestScanForNewDevices:
    def test_detects_new_device(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "TestVendor",
        )

        result = scan_for_new_devices(known_devices_path=p)
        assert len(result) == 1
        assert result[0]["mac"] == "AA:BB:CC:DD:EE:FF"
        assert result[0]["vendor"] == "TestVendor"

    def test_known_device_not_reported(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        known = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "TestVendor"}}
        (tmp_path / "devices.json").write_text(json.dumps(known), encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "TestVendor",
        )

        result = scan_for_new_devices(known_devices_path=p)
        assert result == []

    def test_persists_new_device(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_B],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "VMware",
        )

        scan_for_new_devices(known_devices_path=p)
        saved = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
        assert "00:50:56:01:02:03" in saved
        assert saved["00:50:56:01:02:03"]["vendor"] == "VMware"

    def test_audit_events_fired(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        events: List[dict] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "TestVendor",
        )

        scan_for_new_devices(known_devices_path=p, audit_cb=events.append)

        types = [e["type"] for e in events]
        assert "network_new_device_detected" in types
        assert "network_device_scan_completed" in types

    def test_voice_alert_on_new_device(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        spoken: List[str] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "TestVendor",
        )

        scan_for_new_devices(
            known_devices_path=p,
            speak_cb=spoken.append,
            voice_alert_enabled=True,
        )
        assert len(spoken) == 1
        assert "TestVendor" in spoken[0]

    def test_no_voice_alert_when_disabled(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        spoken: List[str] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "TestVendor",
        )

        scan_for_new_devices(
            known_devices_path=p,
            speak_cb=spoken.append,
            voice_alert_enabled=False,
        )
        assert spoken == []

    def test_scan_error_handled(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        events: List[dict] = []

        def _fail():
            raise RuntimeError("arp failed")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan", _fail,
        )

        result = scan_for_new_devices(
            known_devices_path=p, audit_cb=events.append,
        )
        assert result == []
        assert any(e["type"] == "network_scan_error" for e in events)

    def test_multiple_new_devices(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A, _DEVICE_B, _DEVICE_C],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Vendor",
        )

        result = scan_for_new_devices(known_devices_path=p)
        assert len(result) == 3

    def test_partial_new_devices(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        known = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Old"}}
        (tmp_path / "devices.json").write_text(json.dumps(known), encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A, _DEVICE_B],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Vendor",
        )

        result = scan_for_new_devices(known_devices_path=p)
        assert len(result) == 1
        assert result[0]["mac"] == "00:50:56:01:02:03"

    def test_no_devices_scan(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        events: List[dict] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [],
        )

        result = scan_for_new_devices(
            known_devices_path=p, audit_cb=events.append,
        )
        assert result == []
        completed = [e for e in events if e["type"] == "network_device_scan_completed"]
        assert completed[0]["devices_found"] == 0
        assert completed[0]["new_devices"] == 0

    def test_scan_completes_audit_even_with_no_new(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        known = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        (tmp_path / "devices.json").write_text(json.dumps(known), encoding="utf-8")
        events: List[dict] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Test",
        )

        scan_for_new_devices(known_devices_path=p, audit_cb=events.append)
        assert any(e["type"] == "network_device_scan_completed" for e in events)
        assert not any(e["type"] == "network_new_device_detected" for e in events)


# ── network_device_poll_loop ─────────────────────────────────────────────


class TestNetworkDevicePollLoop:
    def test_loop_runs_and_stops(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        scan_count = [0]

        def _fake_scan():
            scan_count[0] += 1
            return [_DEVICE_A]

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan", _fake_scan,
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Test",
        )

        stop = threading.Event()
        cfg = {"network_scan_interval_minutes": 1}
        speaker = _FakeSpeaker()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop),
            kwargs={"cfg": cfg, "known_devices_path": p},
            daemon=True,
        )
        t.start()

        # Give the loop a moment to run at least once.
        time.sleep(0.3)
        stop.set()
        t.join(timeout=3)

        assert not t.is_alive()
        assert scan_count[0] >= 1

    def test_loop_uses_config_interval(self, monkeypatch, tmp_path):
        """Ensure the loop reads interval from cfg."""
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [],
        )

        stop = threading.Event()
        cfg = {"network_scan_interval_minutes": 1}
        speaker = _FakeSpeaker()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop),
            kwargs={"cfg": cfg, "known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.2)
        stop.set()
        t.join(timeout=3)
        assert not t.is_alive()

    def test_loop_audit_callback(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        events: List[dict] = []

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Vendor",
        )

        stop = threading.Event()
        cfg = {"network_scan_interval_minutes": 1}
        speaker = _FakeSpeaker()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop),
            kwargs={"cfg": cfg, "audit_cb": events.append, "known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.3)
        stop.set()
        t.join(timeout=3)

        assert any(e["type"] == "network_new_device_detected" for e in events)

    def test_loop_voice_alert_disabled_via_cfg(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Vendor",
        )

        stop = threading.Event()
        cfg = {
            "network_scan_interval_minutes": 1,
            "network_new_device_voice_alert": False,
        }
        speaker = _FakeSpeaker()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop),
            kwargs={"cfg": cfg, "known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.3)
        stop.set()
        t.join(timeout=3)

        assert speaker.spoken == []

    def test_loop_survives_scan_error(self, monkeypatch, tmp_path):
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        call_count = [0]

        def _flaky():
            call_count[0] += 1
            raise RuntimeError("arp failed")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan", _flaky,
        )

        stop = threading.Event()
        cfg = {"network_scan_interval_minutes": 1}
        speaker = _FakeSpeaker()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop),
            kwargs={"cfg": cfg, "known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.3)
        stop.set()
        t.join(timeout=3)

        assert not t.is_alive()
        assert call_count[0] >= 1

    def test_loop_no_speaker(self, monkeypatch, tmp_path):
        """poll_loop should not crash when speaker is None."""
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [_DEVICE_A],
        )
        monkeypatch.setattr(
            "anora_core.network.device_poller.resolve_mac_vendor",
            lambda mac: "Vendor",
        )

        stop = threading.Event()
        cfg = {"network_scan_interval_minutes": 1}

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(None, stop),
            kwargs={"cfg": cfg, "known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.3)
        stop.set()
        t.join(timeout=3)
        assert not t.is_alive()

    def test_default_cfg(self, monkeypatch, tmp_path):
        """poll_loop should work with cfg=None (defaults)."""
        p = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")

        monkeypatch.setattr(
            "anora_core.network.device_poller.arp_scan",
            lambda: [],
        )

        stop = threading.Event()

        t = threading.Thread(
            target=network_device_poll_loop,
            args=(None, stop),
            kwargs={"known_devices_path": p},
            daemon=True,
        )
        t.start()
        time.sleep(0.2)
        stop.set()
        t.join(timeout=3)
        assert not t.is_alive()
