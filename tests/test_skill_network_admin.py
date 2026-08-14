"""Tests for skills.network_admin — network device scanning, alerts & DNS management."""

from __future__ import annotations

import json
import os
import types
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import pytest

import skills.network_admin as _net_mod

from skills.network_admin import (
    SKILLS,
    _extract_domain,
    _load_known_devices,
    _save_known_devices,
    skill_block_domain,
    skill_check_network_threats,
    skill_dns_stats,
    skill_identify_devices,
    skill_name_device,
    skill_network_devices,
    skill_new_device_alert,
    skill_show_device_types,
    skill_unblock_domain,
)


# ── Helpers ──────────────────────────────────────────────────────────────


@dataclass
class _FakeNetworkDevice:
    """Stand-in for device_inventory.NetworkDevice."""
    ip: str
    mac: str


class _FakeResult:
    """Stand-in for anora.CommandResult."""
    def __init__(self, success: bool, message: str):
        self.success = success
        self.message = message


def _build_anora_stub():
    """Return a fake ``anora`` module with CommandResult."""
    mod = types.ModuleType("anora")
    mod.CFG = {}
    mod.CommandResult = _FakeResult
    return mod


# Reusable device lists for tests.
_DEVICES_TWO = [
    _FakeNetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF"),
    _FakeNetworkDevice(ip="192.168.1.100", mac="00:50:56:01:02:03"),
]

_DEVICES_THREE = _DEVICES_TWO + [
    _FakeNetworkDevice(ip="192.168.1.200", mac="B8:27:EB:11:22:33"),
]


# ── Persistence tests ───────────────────────────────────────────────────


class TestLoadKnownDevices:
    def test_load_empty_file(self, tmp_path):
        path = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        result = _load_known_devices(path)
        assert result == {}

    def test_load_populated_file(self, tmp_path):
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        path = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text(
            json.dumps(data), encoding="utf-8",
        )
        result = _load_known_devices(path)
        assert result == data

    def test_load_missing_file(self, tmp_path):
        path = str(tmp_path / "nonexistent.json")
        result = _load_known_devices(path)
        assert result == {}

    def test_load_corrupt_file(self, tmp_path):
        path = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("not json", encoding="utf-8")
        result = _load_known_devices(path)
        assert result == {}

    def test_load_non_dict_json(self, tmp_path):
        path = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("[1, 2, 3]", encoding="utf-8")
        result = _load_known_devices(path)
        assert result == {}


class TestSaveKnownDevices:
    def test_save_creates_file(self, tmp_path):
        path = str(tmp_path / "devices.json")
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        _save_known_devices(data, path)
        loaded = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
        assert loaded == data

    def test_save_overwrites_existing(self, tmp_path):
        path = str(tmp_path / "devices.json")
        (tmp_path / "devices.json").write_text("{}", encoding="utf-8")
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        _save_known_devices(data, path)
        loaded = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
        assert loaded == data

    def test_save_creates_parent_dirs(self, tmp_path):
        path = str(tmp_path / "sub" / "dir" / "devices.json")
        data = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        _save_known_devices(data, path)
        loaded = json.loads(
            (tmp_path / "sub" / "dir" / "devices.json").read_text(encoding="utf-8"),
        )
        assert loaded == data

    def test_save_empty_dict(self, tmp_path):
        path = str(tmp_path / "devices.json")
        _save_known_devices({}, path)
        loaded = json.loads((tmp_path / "devices.json").read_text(encoding="utf-8"))
        assert loaded == {}


# ── skill_network_devices ────────────────────────────────────────────────


class TestSkillNetworkDevices:
    def _run(self, monkeypatch, tmp_path, devices, vendor_map=None):
        """Helper: run skill_network_devices with mocked dependencies."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        known_path = str(tmp_path / "network_devices.json")
        (tmp_path / "network_devices.json").write_text("{}", encoding="utf-8")
        monkeypatch.setattr(_net_mod, "_KNOWN_DEVICES_PATH", known_path)

        _vendor_map = vendor_map or {}

        monkeypatch.setattr(_net_mod, "arp_scan", lambda: devices)
        monkeypatch.setattr(
            _net_mod, "resolve_mac_vendor",
            lambda mac: _vendor_map.get(mac, "Unknown"),
        )
        # Mock fingerprint_devices to return basic fingerprints.
        from anora_core.smart_home.discovery import DeviceFingerprint
        def _mock_fingerprint(devs, **kw):
            return [
                DeviceFingerprint(
                    ip=ip, mac=mac,
                    vendor=_vendor_map.get(mac, "Unknown"),
                )
                for ip, mac, vendor in devs
            ]
        monkeypatch.setattr(_net_mod, "fingerprint_devices", _mock_fingerprint)

        result = skill_network_devices("", None)
        return result, known_path

    def test_returns_device_list(self, monkeypatch, tmp_path):
        result, _ = self._run(monkeypatch, tmp_path, _DEVICES_TWO)
        assert result.success is True
        assert "2 device(s)" in result.message
        assert "192.168.1.1" in result.message
        assert "AA:BB:CC:DD:EE:FF" in result.message

    def test_includes_vendor(self, monkeypatch, tmp_path):
        vendors = {"AA:BB:CC:DD:EE:FF": "Netgear", "00:50:56:01:02:03": "VMware"}
        result, _ = self._run(monkeypatch, tmp_path, _DEVICES_TWO, vendors)
        assert "Netgear" in result.message
        assert "VMware" in result.message

    def test_no_devices_found(self, monkeypatch, tmp_path):
        result, _ = self._run(monkeypatch, tmp_path, [])
        assert result.success is True
        assert "No devices found" in result.message

    def test_persists_devices_to_json(self, monkeypatch, tmp_path):
        vendors = {"AA:BB:CC:DD:EE:FF": "Netgear"}
        _, known_path = self._run(
            monkeypatch, tmp_path,
            [_FakeNetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")],
            vendors,
        )
        saved = json.loads(open(known_path, encoding="utf-8").read())
        assert "AA:BB:CC:DD:EE:FF" in saved
        assert saved["AA:BB:CC:DD:EE:FF"]["ip"] == "192.168.1.1"
        assert saved["AA:BB:CC:DD:EE:FF"]["vendor"] == "Netgear"
        # New enriched fields should be present.
        assert "device_type" in saved["AA:BB:CC:DD:EE:FF"]
        assert "friendly_name" in saved["AA:BB:CC:DD:EE:FF"]

    def test_scan_failure(self, monkeypatch, tmp_path):
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)
        monkeypatch.setattr(
            _net_mod, "_KNOWN_DEVICES_PATH",
            str(tmp_path / "nd.json"),
        )

        def _fail():
            raise RuntimeError("arp not found")

        monkeypatch.setattr(_net_mod, "arp_scan", _fail)
        result = skill_network_devices("", None)
        assert result.success is False
        assert "scan failed" in result.message.lower()

    def test_updates_existing_known_devices(self, monkeypatch, tmp_path):
        # Pre-populate with one device.
        known_path = str(tmp_path / "network_devices.json")
        existing = {"11:22:33:44:55:66": {"ip": "10.0.0.1", "vendor": "Old"}}
        (tmp_path / "network_devices.json").write_text(
            json.dumps(existing), encoding="utf-8",
        )

        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)
        monkeypatch.setattr(_net_mod, "_KNOWN_DEVICES_PATH", known_path)
        monkeypatch.setattr(
            _net_mod, "arp_scan",
            lambda: [_FakeNetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")],
        )
        monkeypatch.setattr(
            _net_mod, "resolve_mac_vendor",
            lambda mac: "Netgear",
        )
        from anora_core.smart_home.discovery import DeviceFingerprint
        monkeypatch.setattr(
            _net_mod, "fingerprint_devices",
            lambda devs, **kw: [
                DeviceFingerprint(ip=ip, mac=mac, vendor=v)
                for ip, mac, v in devs
            ],
        )

        skill_network_devices("", None)

        saved = json.loads(open(known_path, encoding="utf-8").read())
        # Old device is still there, new one is added.
        assert "11:22:33:44:55:66" in saved
        assert "AA:BB:CC:DD:EE:FF" in saved


# ── skill_new_device_alert ───────────────────────────────────────────────


class TestSkillNewDeviceAlert:
    def _run(self, monkeypatch, tmp_path, devices, known=None, vendor_map=None):
        """Helper: run skill_new_device_alert with mocked dependencies."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        known_path = str(tmp_path / "network_devices.json")
        (tmp_path / "network_devices.json").write_text(
            json.dumps(known or {}), encoding="utf-8",
        )
        monkeypatch.setattr(_net_mod, "_KNOWN_DEVICES_PATH", known_path)

        _vendor_map = vendor_map or {}

        monkeypatch.setattr(_net_mod, "arp_scan", lambda: devices)
        monkeypatch.setattr(
            _net_mod, "resolve_mac_vendor",
            lambda mac: _vendor_map.get(mac, "Unknown"),
        )
        # Mock fingerprint_devices for new-device alert.
        from anora_core.smart_home.discovery import DeviceFingerprint
        def _mock_fingerprint(devs, **kw):
            return [
                DeviceFingerprint(
                    ip=ip, mac=mac,
                    vendor=_vendor_map.get(mac, vendor),
                )
                for ip, mac, vendor in devs
            ]
        monkeypatch.setattr(_net_mod, "fingerprint_devices", _mock_fingerprint)

        result = skill_new_device_alert("", None)
        return result, known_path

    def test_all_known_no_alert(self, monkeypatch, tmp_path):
        known = {
            "AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Netgear"},
            "00:50:56:01:02:03": {"ip": "192.168.1.100", "vendor": "VMware"},
        }
        result, _ = self._run(monkeypatch, tmp_path, _DEVICES_TWO, known)
        assert result.success is True
        assert "No new devices" in result.message

    def test_detects_new_device(self, monkeypatch, tmp_path):
        known = {
            "AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Netgear"},
        }
        vendors = {"00:50:56:01:02:03": "VMware"}
        result, _ = self._run(
            monkeypatch, tmp_path, _DEVICES_TWO, known, vendors,
        )
        assert result.success is True
        assert "1 new device(s)" in result.message
        assert "00:50:56:01:02:03" in result.message
        assert "VMware" in result.message

    def test_detects_multiple_new_devices(self, monkeypatch, tmp_path):
        result, _ = self._run(monkeypatch, tmp_path, _DEVICES_TWO, {})
        assert result.success is True
        assert "2 new device(s)" in result.message

    def test_new_devices_persisted(self, monkeypatch, tmp_path):
        vendors = {"AA:BB:CC:DD:EE:FF": "Netgear", "00:50:56:01:02:03": "VMware"}
        _, known_path = self._run(
            monkeypatch, tmp_path, _DEVICES_TWO, {}, vendors,
        )
        saved = json.loads(open(known_path, encoding="utf-8").read())
        assert "AA:BB:CC:DD:EE:FF" in saved
        assert "00:50:56:01:02:03" in saved
        assert saved["AA:BB:CC:DD:EE:FF"]["vendor"] == "Netgear"

    def test_existing_devices_preserved(self, monkeypatch, tmp_path):
        known = {
            "11:22:33:44:55:66": {"ip": "10.0.0.1", "vendor": "OldDevice"},
        }
        vendors = {"AA:BB:CC:DD:EE:FF": "Netgear"}
        _, known_path = self._run(
            monkeypatch, tmp_path,
            [_FakeNetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")],
            known, vendors,
        )
        saved = json.loads(open(known_path, encoding="utf-8").read())
        assert "11:22:33:44:55:66" in saved
        assert "AA:BB:CC:DD:EE:FF" in saved

    def test_no_save_when_no_new_devices(self, monkeypatch, tmp_path):
        known = {
            "AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Netgear"},
        }
        _, known_path = self._run(
            monkeypatch, tmp_path,
            [_FakeNetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")],
            known,
        )
        # File should not have been rewritten — content unchanged.
        saved = json.loads(open(known_path, encoding="utf-8").read())
        assert saved == known

    def test_scan_failure(self, monkeypatch, tmp_path):
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)
        monkeypatch.setattr(
            _net_mod, "_KNOWN_DEVICES_PATH",
            str(tmp_path / "nd.json"),
        )

        def _fail():
            raise RuntimeError("arp not available")

        monkeypatch.setattr(_net_mod, "arp_scan", _fail)
        result = skill_new_device_alert("", None)
        assert result.success is False
        assert "scan failed" in result.message.lower()

    def test_empty_scan_all_known(self, monkeypatch, tmp_path):
        """If ARP scan returns nothing, report no new devices."""
        known = {"AA:BB:CC:DD:EE:FF": {"ip": "192.168.1.1", "vendor": "Test"}}
        result, _ = self._run(monkeypatch, tmp_path, [], known)
        assert result.success is True
        assert "No new devices" in result.message


# ── SKILLS registration ─────────────────────────────────────────────────


class TestSkillsRegistration:
    def test_skills_list_has_entries(self):
        assert len(SKILLS) == 11

    def test_network_devices_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "network_devices")
        assert entry["fn"] is skill_network_devices
        assert "who's on my network" in entry["aliases"]
        assert "scan network" in entry["aliases"]

    def test_new_device_alert_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "new_device_alert")
        assert entry["fn"] is skill_new_device_alert
        assert "new device alert" in entry["aliases"]
        assert "new devices" in entry["aliases"]

    def test_block_domain_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "block_domain")
        assert entry["fn"] is skill_block_domain
        assert "block domain" in entry["aliases"]
        assert "blokkeer domein" in entry["aliases"]
        assert "bloquer domaine" in entry["aliases"]

    def test_unblock_domain_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "unblock_domain")
        assert entry["fn"] is skill_unblock_domain
        assert "unblock domain" in entry["aliases"]
        assert "deblokkeer domein" in entry["aliases"]
        assert "débloquer domaine" in entry["aliases"]

    def test_dns_stats_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "dns_stats")
        assert entry["fn"] is skill_dns_stats
        assert "dns stats" in entry["aliases"]
        assert "how many sites blocked" in entry["aliases"]

    def test_check_network_threats_skill(self):
        entry = next(s for s in SKILLS if s["name"] == "check_network_threats")
        assert entry["fn"] is skill_check_network_threats
        assert "check threats" in entry["aliases"]
        assert "controleer bedreigingen" in entry["aliases"]
        assert "vérifier menaces" in entry["aliases"]

    def test_dutch_aliases_present(self):
        all_aliases = []
        for s in SKILLS:
            all_aliases.extend(s["aliases"])
        assert "wie zit op mijn netwerk" in all_aliases
        assert "nieuwe apparaten" in all_aliases
        assert "blokkeer domein" in all_aliases
        assert "deblokkeer domein" in all_aliases
        assert "dns statistieken" in all_aliases
        assert "controleer bedreigingen" in all_aliases

    def test_french_aliases_present(self):
        all_aliases = []
        for s in SKILLS:
            all_aliases.extend(s["aliases"])
        assert "qui est sur mon réseau" in all_aliases
        assert "nouveaux appareils" in all_aliases
        assert "bloquer domaine" in all_aliases
        assert "débloquer domaine" in all_aliases
        assert "statistiques dns" in all_aliases
        assert "vérifier menaces" in all_aliases


# ── _extract_domain ──────────────────────────────────────────────────────


class TestExtractDomain:
    def test_simple_domain(self):
        assert _extract_domain("block facebook.com") == "facebook.com"

    def test_subdomain(self):
        assert _extract_domain("block www.facebook.com") == "www.facebook.com"

    def test_no_domain(self):
        assert _extract_domain("block something") is None

    def test_empty_string(self):
        assert _extract_domain("") is None

    def test_trailing_dot(self):
        assert _extract_domain("block facebook.com.") == "facebook.com"

    def test_mixed_case(self):
        assert _extract_domain("block FaceBook.COM") == "facebook.com"

    def test_domain_only(self):
        assert _extract_domain("example.org") == "example.org"


# ── skill_block_domain ──────────────────────────────────────────────────


class TestSkillBlockDomain:
    def _setup_filter(self, monkeypatch, tmp_path):
        """Set up a fresh DNSFilter backed by tmp_path."""
        from anora_core.network.dns_filter import DNSFilter

        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir, exist_ok=True)
        allowlist_path = os.path.join(bl_dir, "allowlist.txt")
        custom_path = os.path.join(bl_dir, "custom.txt")

        filt = DNSFilter(
            allowlist_path=allowlist_path,
            custom_blocklist_path=custom_path,
        )
        monkeypatch.setattr(_net_mod, "_dns_filter", filt)
        return filt, custom_path

    def test_block_domain_success(self, monkeypatch, tmp_path):
        filt, custom_path = self._setup_filter(monkeypatch, tmp_path)
        result = skill_block_domain("block facebook.com", None)
        assert result.success is True
        assert "facebook.com" in result.message
        assert filt.should_block("facebook.com")

    def test_block_domain_persists(self, monkeypatch, tmp_path):
        filt, custom_path = self._setup_filter(monkeypatch, tmp_path)
        skill_block_domain("block facebook.com", None)
        assert os.path.isfile(custom_path)
        content = open(custom_path, encoding="utf-8").read()
        assert "facebook.com" in content

    def test_block_domain_no_domain(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_block_domain("block something", None)
        assert result.success is False
        assert "specify" in result.message.lower()

    def test_block_domain_empty_args(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_block_domain("", None)
        assert result.success is False

    def test_block_subdomain(self, monkeypatch, tmp_path):
        filt, _ = self._setup_filter(monkeypatch, tmp_path)
        result = skill_block_domain("block ads.example.com", None)
        assert result.success is True
        assert filt.should_block("ads.example.com")


# ── skill_unblock_domain ────────────────────────────────────────────────


class TestSkillUnblockDomain:
    def _setup_filter(self, monkeypatch, tmp_path, blocked_domains=None):
        from anora_core.network.dns_filter import DNSFilter

        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir, exist_ok=True)
        allowlist_path = os.path.join(bl_dir, "allowlist.txt")
        custom_path = os.path.join(bl_dir, "custom.txt")

        blocklists = {}
        if blocked_domains:
            blocklists["custom"] = set(blocked_domains)

        filt = DNSFilter(
            blocklists,
            allowlist_path=allowlist_path,
            custom_blocklist_path=custom_path,
        )
        monkeypatch.setattr(_net_mod, "_dns_filter", filt)
        return filt, allowlist_path

    def test_unblock_removes_and_allowlists(self, monkeypatch, tmp_path):
        filt, allowlist_path = self._setup_filter(
            monkeypatch, tmp_path, blocked_domains=["facebook.com"],
        )
        assert filt.should_block("facebook.com")
        result = skill_unblock_domain("unblock facebook.com", None)
        assert result.success is True
        assert "facebook.com" in result.message
        assert not filt.should_block("facebook.com")
        assert "facebook.com" in filt.allowlist

    def test_unblock_persists_allowlist(self, monkeypatch, tmp_path):
        filt, allowlist_path = self._setup_filter(
            monkeypatch, tmp_path, blocked_domains=["facebook.com"],
        )
        skill_unblock_domain("unblock facebook.com", None)
        assert os.path.isfile(allowlist_path)
        content = open(allowlist_path, encoding="utf-8").read()
        assert "facebook.com" in content

    def test_unblock_no_domain(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_unblock_domain("unblock stuff", None)
        assert result.success is False
        assert "specify" in result.message.lower()

    def test_unblock_empty_args(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_unblock_domain("", None)
        assert result.success is False

    def test_unblock_already_allowed(self, monkeypatch, tmp_path):
        filt, _ = self._setup_filter(monkeypatch, tmp_path)
        result = skill_unblock_domain("unblock example.com", None)
        assert result.success is True
        assert "example.com" in filt.allowlist


# ── skill_dns_stats ─────────────────────────────────────────────────────


class TestSkillDnsStats:
    def _setup_filter(self, monkeypatch, tmp_path, blocklists=None):
        from anora_core.network.dns_filter import DNSFilter

        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        bl_dir = str(tmp_path / "blocklists")
        os.makedirs(bl_dir, exist_ok=True)

        filt = DNSFilter(blocklists or {})
        monkeypatch.setattr(_net_mod, "_dns_filter", filt)
        return filt

    def test_stats_empty_filter(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_dns_stats("", None)
        assert result.success is True
        assert "0 domains blocked" in result.message
        assert "0 categories" in result.message

    def test_stats_with_blocklists(self, monkeypatch, tmp_path):
        blocklists = {
            "ads": {"ad1.com", "ad2.com", "ad3.com"},
            "malware": {"bad.com"},
        }
        self._setup_filter(monkeypatch, tmp_path, blocklists)
        result = skill_dns_stats("", None)
        assert result.success is True
        assert "4 domains blocked" in result.message
        assert "2 categories" in result.message
        assert "ads" in result.message
        assert "malware" in result.message

    def test_stats_single_category(self, monkeypatch, tmp_path):
        blocklists = {"phishing": {"phish1.com", "phish2.com"}}
        self._setup_filter(monkeypatch, tmp_path, blocklists)
        result = skill_dns_stats("", None)
        assert result.success is True
        assert "2 domains blocked" in result.message
        assert "1 categories" in result.message
        assert "phishing" in result.message

    def test_stats_shows_per_category_count(self, monkeypatch, tmp_path):
        blocklists = {
            "ads": {"a.com", "b.com"},
            "trackers": {"t1.com", "t2.com", "t3.com"},
        }
        self._setup_filter(monkeypatch, tmp_path, blocklists)
        result = skill_dns_stats("", None)
        assert "2" in result.message  # ads count
        assert "3" in result.message  # trackers count

    def test_stats_ignores_speaker_and_args(self, monkeypatch, tmp_path):
        self._setup_filter(monkeypatch, tmp_path)
        result = skill_dns_stats("random args", "random speaker")
        assert result.success is True


# ── skill_check_network_threats ───────────────────────────────────────────


class TestSkillCheckNetworkThreats:
    """Tests for the network threat detection skill."""

    @staticmethod
    def _mock_connections():
        from anora_core.network.traffic_monitor import ConnectionInfo
        return [
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=49762,
                remote_ip="93.184.216.34", remote_port=443,
                pid=1234, process_name="firefox.exe", state="ESTABLISHED",
            ),
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=50100,
                remote_ip="1.2.3.4", remote_port=8080,
                pid=5678, process_name="malware.exe", state="ESTABLISHED",
            ),
        ]

    def test_returns_threat_summary(self, monkeypatch):
        """Skill returns a summary when suspicious connections are found."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        connections = self._mock_connections()
        threat_ips = {"1.2.3.4"}

        monkeypatch.setattr(
            _net_mod, "get_active_connections", lambda: connections,
        )
        monkeypatch.setattr(
            _net_mod, "load_threat_ips", lambda: threat_ips,
        )
        monkeypatch.setattr(
            _net_mod, "_load_known_devices", lambda path=None: {},
        )

        result = skill_check_network_threats("", None)
        assert result.success is True
        assert "suspicious" in result.message.lower()
        assert "1.2.3.4" in result.message
        assert "5678" in result.message or "malware.exe" in result.message

    def test_returns_clean_when_no_threats(self, monkeypatch):
        """Skill reports no threats when connections are clean."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.network.traffic_monitor import ConnectionInfo
        clean_connections = [
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=49762,
                remote_ip="192.168.1.1", remote_port=80,
                pid=1234, process_name="browser.exe", state="ESTABLISHED",
            ),
        ]

        monkeypatch.setattr(
            _net_mod, "get_active_connections", lambda: clean_connections,
        )
        monkeypatch.setattr(
            _net_mod, "load_threat_ips", lambda: set(),
        )
        monkeypatch.setattr(
            _net_mod, "_load_known_devices", lambda path=None: {},
        )

        # Pin time to normal hours so odd-hour heuristic doesn't trigger
        from unittest.mock import patch
        from datetime import datetime
        normal_time = datetime(2026, 4, 20, 12, 0, 0)
        with patch("anora_core.network.traffic_monitor.datetime") as mock_dt:
            mock_dt.now.return_value = normal_time
            mock_dt.side_effect = lambda *a, **kw: datetime(*a, **kw)
            result = skill_check_network_threats("", None)
        assert result.success is True
        assert "no suspicious" in result.message.lower()
        assert "1 connections scanned" in result.message
        """Skill returns failure when connection scan raises."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        def _fail():
            raise RuntimeError("netstat not found")

        monkeypatch.setattr(_net_mod, "get_active_connections", _fail)

        result = skill_check_network_threats("", None)
        assert result.success is False
        assert "failed" in result.message.lower()

    def test_uses_known_devices_as_trusted(self, monkeypatch):
        """Known devices IPs should be treated as trusted."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.network import traffic_monitor as _tm
        from anora_core.network.traffic_monitor import ConnectionInfo
        from datetime import datetime as _real_dt

        # Pin the clock to mid-afternoon: the odd-hour heuristic flags any
        # connection outside normal_hours, so this test used to fail
        # whenever the suite ran at night.
        class _FrozenDatetime(_real_dt):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 7, 24, 14, 0, 0)

        monkeypatch.setattr(_tm, "datetime", _FrozenDatetime)

        connections = [
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=49762,
                remote_ip="8.8.8.8", remote_port=443,
                pid=100, process_name="dns.exe", state="ESTABLISHED",
            ),
        ]
        known = {"AA:BB:CC:DD:EE:FF": {"ip": "8.8.8.8", "vendor": "Google"}}

        monkeypatch.setattr(
            _net_mod, "get_active_connections", lambda: connections,
        )
        monkeypatch.setattr(_net_mod, "load_threat_ips", lambda: set())
        monkeypatch.setattr(
            _net_mod, "_load_known_devices", lambda path=None: known,
        )

        result = skill_check_network_threats("", None)
        assert result.success is True
        assert "no suspicious" in result.message.lower()

    def test_multiple_threats_sorted_by_severity(self, monkeypatch):
        """Multiple alerts should be sorted with critical first."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.network.traffic_monitor import ConnectionInfo
        connections = [
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=49762,
                remote_ip="1.2.3.4", remote_port=443,
                pid=100, process_name="bad.exe", state="ESTABLISHED",
            ),
            ConnectionInfo(
                local_ip="192.168.1.5", local_port=50000,
                remote_ip="5.6.7.8", remote_port=80,
                pid=200, process_name="other.exe", state="ESTABLISHED",
            ),
        ]

        monkeypatch.setattr(
            _net_mod, "get_active_connections", lambda: connections,
        )
        monkeypatch.setattr(
            _net_mod, "load_threat_ips", lambda: {"1.2.3.4", "5.6.7.8"},
        )
        monkeypatch.setattr(
            _net_mod, "_load_known_devices", lambda path=None: {},
        )

        result = skill_check_network_threats("", None)
        assert result.success is True
        assert "2 suspicious" in result.message
        # Both threat IPs appear
        assert "1.2.3.4" in result.message
        assert "5.6.7.8" in result.message


# ── skill_check_network_threats ── SKILLS registration ─────────────────────


class TestCheckNetworkThreatsRegistration:
    def test_skill_registered(self):
        entry = next(s for s in SKILLS if s["name"] == "check_network_threats")
        assert entry["fn"] is skill_check_network_threats

    def test_english_aliases(self):
        entry = next(s for s in SKILLS if s["name"] == "check_network_threats")
        assert "check threats" in entry["aliases"]
        assert "suspicious connections" in entry["aliases"]

    def test_dutch_aliases(self):
        entry = next(s for s in SKILLS if s["name"] == "check_network_threats")
        assert "controleer bedreigingen" in entry["aliases"]
        assert "verdachte verbindingen" in entry["aliases"]

    def test_french_aliases(self):
        entry = next(s for s in SKILLS if s["name"] == "check_network_threats")
        assert "vérifier menaces" in entry["aliases"]
        assert "connexions suspectes" in entry["aliases"]


# ── auto_discover_skills() finds threat skill aliases ────────────────────


class TestAutoDiscoverThreatSkill:
    def test_auto_discover_finds_check_threats(self, monkeypatch):
        """auto_discover_skills() registers the check_network_threats skill."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        registry = SkillRegistry()
        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        count = auto_discover_skills(registry, skills_dir)
        assert count > 0

        name, _ = registry.resolve("check threats")
        assert name is not None, "check_network_threats not found via 'check threats'"

    def test_auto_discover_finds_dutch_threat_alias(self, monkeypatch):
        """Dutch alias 'controleer bedreigingen' should resolve."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        registry = SkillRegistry()
        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        auto_discover_skills(registry, skills_dir)
        name, _ = registry.resolve("controleer bedreigingen")
        assert name is not None

    def test_auto_discover_finds_french_threat_alias(self, monkeypatch):
        """French alias 'vérifier menaces' should resolve."""
        anora_stub = _build_anora_stub()
        monkeypatch.setitem(__import__("sys").modules, "anora", anora_stub)

        from anora_core.skill_registry import SkillRegistry, auto_discover_skills

        registry = SkillRegistry()
        skills_dir = os.path.normpath(
            os.path.join(os.path.dirname(__file__), os.pardir, "skills")
        )
        auto_discover_skills(registry, skills_dir)
        name, _ = registry.resolve("vérifier menaces")
        assert name is not None
