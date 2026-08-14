"""Tests for anora_core.smart_home.discovery — device fingerprinting & classification."""

from __future__ import annotations

import json
import struct

import pytest

from anora_core.smart_home.discovery import (
    DEVICE_TYPE_LABELS,
    DeviceFingerprint,
    DeviceProfile,
    _build_dns_query,
    _classify,
    _make_friendly_name,
    _match_profile,
    _read_dns_name,
    fingerprint_device,
    fingerprint_devices,
    grab_http_banner,
    is_locally_administered_mac,
    load_profiles,
    probe_port,
    probe_ports,
    resolve_hostname,
)


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture()
def profiles_file(tmp_path):
    """Write a small device profiles JSON and return its path."""
    data = {
        "profiles": [
            {
                "name": "Test Router",
                "device_type": "router",
                "match_rules": {
                    "vendor_contains": "AVM",
                    "hostname_contains": "fritz.box",
                },
            },
            {
                "name": "Test Thermostat",
                "device_type": "thermostat",
                "match_rules": {
                    "vendor_contains": "tado",
                },
            },
            {
                "name": "Test Camera",
                "device_type": "camera",
                "match_rules": {
                    "port_open": 554,
                    "vendor_contains": "Hikvision",
                },
            },
        ],
    }
    path = tmp_path / "device_profiles.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


# ── is_locally_administered_mac ──────────────────────────────────────────


class TestIsLocallyAdministeredMac:
    def test_normal_mac_not_local(self):
        assert is_locally_administered_mac("0C:72:74:FA:53:5F") is False

    def test_randomized_mac_detected(self):
        # Second nibble = 2 → locally administered
        assert is_locally_administered_mac("12:72:74:43:24:2E") is True

    def test_randomized_mac_6(self):
        assert is_locally_administered_mac("66:B5:8D:B2:B4:48") is True

    def test_randomized_mac_A(self):
        assert is_locally_administered_mac("AA:BB:CC:DD:EE:FF") is True

    def test_randomized_mac_E(self):
        assert is_locally_administered_mac("EE:BB:CC:DD:EE:FF") is True

    def test_dash_format(self):
        assert is_locally_administered_mac("12-72-74-43-24-2E") is True

    def test_non_local_second_nibble_0(self):
        assert is_locally_administered_mac("00:50:56:01:02:03") is False

    def test_non_local_second_nibble_4(self):
        assert is_locally_administered_mac("04:50:56:01:02:03") is False

    def test_empty_string(self):
        assert is_locally_administered_mac("") is False

    def test_short_string(self):
        assert is_locally_administered_mac("A") is False


# ── load_profiles ────────────────────────────────────────────────────────


class TestLoadProfiles:
    def test_load_valid_profiles(self, profiles_file):
        profiles = load_profiles(profiles_file)
        assert len(profiles) == 3
        assert profiles[0].name == "Test Router"
        assert profiles[0].device_type == "router"
        assert profiles[0].match_rules["vendor_contains"] == "AVM"

    def test_load_missing_file(self, tmp_path):
        path = str(tmp_path / "nonexistent.json")
        profiles = load_profiles(path)
        assert profiles == []

    def test_load_corrupt_file(self, tmp_path):
        path = str(tmp_path / "bad.json")
        (tmp_path / "bad.json").write_text("not json", encoding="utf-8")
        profiles = load_profiles(path)
        assert profiles == []

    def test_load_empty_profiles(self, tmp_path):
        path = str(tmp_path / "empty.json")
        (tmp_path / "empty.json").write_text('{"profiles": []}', encoding="utf-8")
        profiles = load_profiles(path)
        assert profiles == []


# ── resolve_hostname ─────────────────────────────────────────────────────


class TestResolveHostname:
    def test_resolve_localhost(self):
        """Resolving 127.0.0.1 should return something (platform-dependent)."""
        result = resolve_hostname("127.0.0.1", timeout=2.0)
        # On most systems, this resolves to 'localhost' or similar.
        assert isinstance(result, str)

    def test_resolve_bogus_ip(self):
        result = resolve_hostname("192.0.2.1", timeout=0.5)
        # Should fail gracefully (RFC 5737 TEST-NET, won't resolve).
        assert result == "" or isinstance(result, str)


# ── probe_port ───────────────────────────────────────────────────────────


class TestProbePort:
    def test_probe_closed_port(self):
        """Probing a port on TEST-NET should return False."""
        result = probe_port("192.0.2.1", 61111, timeout=0.3)
        assert result is False

    def test_probe_invalid_host(self):
        result = probe_port("999.999.999.999", 80, timeout=0.3)
        assert result is False


# ── _build_dns_query ─────────────────────────────────────────────────────


class TestBuildDnsQuery:
    def test_query_structure(self):
        query = _build_dns_query("1.178.168.192.in-addr.arpa", qtype=12)
        assert isinstance(query, bytes)
        # Header is 12 bytes.
        assert len(query) > 12
        # Transaction ID = 0, flags = 0, questions = 1.
        tid, flags, qdcount = struct.unpack_from("!HHH", query, 0)
        assert tid == 0
        assert flags == 0
        assert qdcount == 1

    def test_query_contains_name_labels(self):
        query = _build_dns_query("test.local", qtype=12)
        # Should contain the label "test" somewhere.
        assert b"\x04test" in query
        assert b"\x05local" in query


# ── _read_dns_name ───────────────────────────────────────────────────────


class TestReadDnsName:
    def test_simple_name(self):
        # Encode "test.local" → \x04test\x05local\x00
        data = b"\x04test\x05local\x00"
        result = _read_dns_name(data, 0)
        assert result == "test.local"

    def test_empty_at_root(self):
        data = b"\x00"
        result = _read_dns_name(data, 0)
        assert result == ""

    def test_single_label(self):
        data = b"\x03foo\x00"
        result = _read_dns_name(data, 0)
        assert result == "foo"


# ── _classify ────────────────────────────────────────────────────────────


class TestClassify:
    def test_classify_by_hostname_fritzbox(self):
        fp = DeviceFingerprint(
            ip="192.168.1.1",
            mac="0C:72:74:FA:53:5F",
            vendor="AVM Audiovisuelles",
            hostname="fritz.box",
        )
        _classify(fp, [])
        assert fp.device_type == "router"
        assert "Fritz!Box" in fp.device_model

    def test_classify_by_hostname_tado(self):
        fp = DeviceFingerprint(
            ip="192.168.1.2",
            mac="AA:BB:CC:DD:EE:01",
            hostname="tado-gateway-12345",
        )
        _classify(fp, [])
        assert fp.device_type == "thermostat"

    def test_classify_by_hostname_ring(self):
        fp = DeviceFingerprint(
            ip="192.168.1.3",
            mac="AA:BB:CC:DD:EE:02",
            hostname="ring-doorbell-pro",
        )
        _classify(fp, [])
        assert fp.device_type == "doorbell"

    def test_classify_by_hostname_solaredge(self):
        fp = DeviceFingerprint(
            ip="192.168.1.4",
            mac="AA:BB:CC:DD:EE:03",
            hostname="solaredge-inverter",
        )
        _classify(fp, [])
        assert fp.device_type == "solar_inverter"

    def test_classify_by_hostname_k100(self):
        fp = DeviceFingerprint(
            ip="192.168.1.5",
            mac="AA:BB:CC:DD:EE:04",
            hostname="K100-controller",
        )
        _classify(fp, [])
        assert fp.device_type == "thermostat"
        assert "K100" in fp.device_model

    def test_classify_by_vendor_tuya(self):
        fp = DeviceFingerprint(
            ip="192.168.1.6",
            mac="50:8B:B9:03:BE:57",
            vendor="Tuya Smart Inc.",
        )
        _classify(fp, [])
        assert fp.device_type == "smart_switch"

    def test_classify_by_vendor_huawei(self):
        fp = DeviceFingerprint(
            ip="192.168.1.7",
            mac="94:00:B0:9B:1D:43",
            vendor="HUAWEI TECHNOLOGIES CO.,LTD",
        )
        _classify(fp, [])
        assert fp.device_type == "solar_inverter"

    def test_classify_by_vendor_tp_link(self):
        fp = DeviceFingerprint(
            ip="192.168.1.8",
            mac="CC:BA:BD:0B:33:6B",
            vendor="TP-Link Systems Inc.",
        )
        _classify(fp, [])
        assert fp.device_type == "network_device"

    def test_classify_by_vendor_samsung(self):
        fp = DeviceFingerprint(
            ip="192.168.1.9",
            mac="AA:BB:CC:DD:EE:05",
            vendor="Samsung Electronics Co., Ltd.",
        )
        _classify(fp, [])
        assert fp.device_type == "smart_appliance"

    def test_classify_by_vendor_sonos(self):
        fp = DeviceFingerprint(
            ip="192.168.1.10",
            mac="AA:BB:CC:DD:EE:06",
            vendor="Sonos Inc.",
        )
        _classify(fp, [])
        assert fp.device_type == "speaker"

    def test_classify_by_port_554_camera(self):
        fp = DeviceFingerprint(
            ip="192.168.1.11",
            mac="AA:BB:CC:DD:EE:07",
            open_ports=[554],
        )
        _classify(fp, [])
        assert fp.device_type == "camera"

    def test_classify_by_port_1400_sonos(self):
        fp = DeviceFingerprint(
            ip="192.168.1.12",
            mac="AA:BB:CC:DD:EE:08",
            open_ports=[1400],
        )
        _classify(fp, [])
        assert fp.device_type == "speaker"

    def test_classify_by_port_8123_ha(self):
        fp = DeviceFingerprint(
            ip="192.168.1.13",
            mac="AA:BB:CC:DD:EE:09",
            open_ports=[8123],
        )
        _classify(fp, [])
        assert fp.device_type == "home_automation"

    def test_classify_by_http_title(self):
        fp = DeviceFingerprint(
            ip="192.168.1.14",
            mac="AA:BB:CC:DD:EE:0A",
            http_title="SolarEdge Monitoring",
        )
        _classify(fp, [])
        assert fp.device_type == "solar_inverter"

    def test_classify_randomized_mac(self):
        fp = DeviceFingerprint(
            ip="192.168.1.15",
            mac="12:72:74:43:24:2E",  # locally administered
        )
        _classify(fp, [])
        assert fp.device_type == "smartphone"

    def test_classify_unknown_stays_unknown(self):
        fp = DeviceFingerprint(
            ip="192.168.1.99",
            mac="00:AA:00:BB:00:CC",  # not locally administered
        )
        _classify(fp, [])
        assert fp.device_type == "unknown"

    def test_classify_with_profile_match(self):
        profile = DeviceProfile(
            name="My Custom Camera",
            device_type="camera",
            match_rules={
                "vendor_contains": "Hikvision",
                "port_open": 554,
            },
        )
        fp = DeviceFingerprint(
            ip="192.168.1.20",
            mac="AA:BB:CC:DD:EE:0B",
            vendor="Hikvision Digital",
            open_ports=[554, 80],
        )
        _classify(fp, [profile])
        assert fp.device_type == "camera"
        assert fp.device_model == "My Custom Camera"
        assert fp.confidence >= 0.8

    def test_profile_beats_vendor_heuristic(self):
        """Profile match (higher confidence) should win over vendor guess."""
        profile = DeviceProfile(
            name="Custom Thermostat",
            device_type="thermostat",
            match_rules={"hostname_contains": "thermo"},
        )
        fp = DeviceFingerprint(
            ip="192.168.1.21",
            mac="AA:BB:CC:DD:EE:0C",
            vendor="Samsung Electronics",
            hostname="thermo-unit-1",
        )
        _classify(fp, [profile])
        assert fp.device_type == "thermostat"

    def test_hostname_beats_vendor(self):
        """Hostname hint (0.7) should beat vendor guess (0.5)."""
        fp = DeviceFingerprint(
            ip="192.168.1.22",
            mac="AA:BB:CC:DD:EE:0D",
            vendor="Samsung Electronics",
            hostname="samsung-washer-ww90",
        )
        _classify(fp, [])
        assert fp.device_type == "washing_machine"

    def test_classify_by_mdns_name(self):
        fp = DeviceFingerprint(
            ip="192.168.1.23",
            mac="AA:BB:CC:DD:EE:0E",
            mdns_name="shelly1pm-AABBCC.local",
        )
        _classify(fp, [])
        assert fp.device_type == "smart_switch"

    def test_classify_by_hostname_printer(self):
        fp = DeviceFingerprint(
            ip="192.168.1.24",
            mac="AA:BB:CC:DD:EE:0F",
            hostname="BrotherHL-L2350DW",
        )
        _classify(fp, [])
        assert fp.device_type == "printer"


# ── _match_profile ───────────────────────────────────────────────────────


class TestMatchProfile:
    def test_all_rules_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="router",
            match_rules={
                "vendor_contains": "AVM",
                "hostname_contains": "fritz",
            },
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            vendor="AVM GmbH", hostname="fritz.box",
        )
        score = _match_profile(fp, profile)
        assert score == 1.0  # 0.6 base + 0.4 * (2/2)

    def test_partial_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="router",
            match_rules={
                "vendor_contains": "AVM",
                "hostname_contains": "netgear",
            },
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            vendor="AVM GmbH", hostname="fritz.box",
        )
        score = _match_profile(fp, profile)
        assert 0.6 < score < 1.0

    def test_no_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="router",
            match_rules={"vendor_contains": "Netgear"},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            vendor="AVM GmbH",
        )
        score = _match_profile(fp, profile)
        assert score == 0.0

    def test_empty_rules(self):
        profile = DeviceProfile(
            name="Test",
            device_type="router",
            match_rules={},
        )
        fp = DeviceFingerprint(ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF")
        score = _match_profile(fp, profile)
        assert score == 0.0

    def test_mac_prefix_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="router",
            match_rules={"mac_prefix": "AA:BB:CC"},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
        )
        score = _match_profile(fp, profile)
        assert score == 1.0

    def test_hostname_regex_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="thermostat",
            match_rules={"hostname_regex": r"k[- ]?100"},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            hostname="K100-unit-5",
        )
        score = _match_profile(fp, profile)
        assert score == 1.0

    def test_port_open_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="camera",
            match_rules={"port_open": 554},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            open_ports=[80, 554],
        )
        score = _match_profile(fp, profile)
        assert score == 1.0

    def test_http_server_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="light_bridge",
            match_rules={"http_server_contains": "hue"},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            http_server="Hue Personal Wireless Lighting",
        )
        score = _match_profile(fp, profile)
        assert score == 1.0

    def test_http_title_match(self):
        profile = DeviceProfile(
            name="Test",
            device_type="solar_inverter",
            match_rules={"http_title_contains": "solaredge"},
        )
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            http_title="SolarEdge Monitoring Portal",
        )
        score = _match_profile(fp, profile)
        assert score == 1.0


# ── _make_friendly_name ──────────────────────────────────────────────────


class TestMakeFriendlyName:
    def test_with_model_and_type(self):
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            device_type="thermostat", device_model="tado",
        )
        name = _make_friendly_name(fp)
        assert "tado" in name
        assert "Thermostat" in name

    def test_with_vendor_no_model(self):
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            vendor="TP-Link", device_type="network_device",
        )
        name = _make_friendly_name(fp)
        assert "TP-Link" in name

    def test_with_hostname_only(self):
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            hostname="my-device", device_type="unknown",
        )
        name = _make_friendly_name(fp)
        assert "my-device" in name

    def test_unknown_everything(self):
        fp = DeviceFingerprint(
            ip="1.2.3.4", mac="AA:BB:CC:DD:EE:FF",
            device_type="unknown",
        )
        name = _make_friendly_name(fp)
        assert "Unknown" in name


# ── fingerprint_device ───────────────────────────────────────────────────


class TestFingerprintDevice:
    def test_basic_fingerprint_no_network(self, monkeypatch):
        """Fingerprint with all network calls mocked out."""
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.resolve_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.mdns_query_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.probe_ports",
            lambda ip, ports=None, timeout=1.5: [],
        )

        fp = fingerprint_device(
            "192.168.1.1", "0C:72:74:FA:53:5F", "AVM GmbH",
            profiles=[], probe_http=False, probe_mdns=False,
        )
        assert fp.ip == "192.168.1.1"
        assert fp.mac == "0C:72:74:FA:53:5F"
        assert fp.vendor == "AVM GmbH"

    def test_fingerprint_with_hostname(self, monkeypatch):
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.resolve_hostname",
            lambda ip, timeout=2.0: "fritz.box",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.probe_ports",
            lambda ip, ports=None, timeout=1.5: [80],
        )

        fp = fingerprint_device(
            "192.168.1.1", "0C:72:74:FA:53:5F", "AVM GmbH",
            profiles=[], probe_http=False, probe_mdns=False,
        )
        assert fp.hostname == "fritz.box"
        assert fp.device_type == "router"

    def test_fingerprint_falls_back_to_mdns(self, monkeypatch):
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.resolve_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.mdns_query_hostname",
            lambda ip, timeout=2.0: "shelly1-AABB.local",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.probe_ports",
            lambda ip, ports=None, timeout=1.5: [80],
        )

        fp = fingerprint_device(
            "192.168.1.50", "AA:BB:CC:DD:EE:FF", "Unknown",
            profiles=[], probe_http=False, probe_mdns=True,
        )
        assert fp.mdns_name == "shelly1-AABB.local"
        assert fp.device_type == "smart_switch"


# ── fingerprint_devices (parallel) ───────────────────────────────────────


class TestFingerprintDevices:
    def test_parallel_fingerprint(self, monkeypatch):
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.resolve_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.mdns_query_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.probe_ports",
            lambda ip, ports=None, timeout=1.5: [],
        )

        devices = [
            ("192.168.1.1", "0C:72:74:FA:53:5F", "AVM GmbH"),
            ("192.168.1.2", "50:8B:B9:03:BE:57", "Tuya Smart Inc."),
            ("192.168.1.3", "12:72:74:43:24:2E", "Unknown"),
        ]
        results = fingerprint_devices(
            devices, profiles=[], probe_http=False, probe_mdns=False,
        )
        assert len(results) == 3
        # Check that all IPs are present.
        ips = {fp.ip for fp in results}
        assert ips == {"192.168.1.1", "192.168.1.2", "192.168.1.3"}

    def test_parallel_handles_exceptions(self, monkeypatch):
        """If one device fingerprint fails, others still succeed."""
        call_count = 0

        def _mock_hostname(ip, timeout=2.0):
            nonlocal call_count
            call_count += 1
            if ip == "192.168.1.2":
                raise RuntimeError("mock failure")
            return ""

        monkeypatch.setattr(
            "anora_core.smart_home.discovery.resolve_hostname",
            _mock_hostname,
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.mdns_query_hostname",
            lambda ip, timeout=2.0: "",
        )
        monkeypatch.setattr(
            "anora_core.smart_home.discovery.probe_ports",
            lambda ip, ports=None, timeout=1.5: [],
        )

        devices = [
            ("192.168.1.1", "AA:BB:CC:DD:EE:01", "Vendor1"),
            ("192.168.1.2", "AA:BB:CC:DD:EE:02", "Vendor2"),
        ]
        results = fingerprint_devices(
            devices, profiles=[], probe_http=False, probe_mdns=False,
        )
        assert len(results) == 2


# ── DEVICE_TYPE_LABELS ───────────────────────────────────────────────────


class TestDeviceTypeLabels:
    def test_common_types_have_labels(self):
        for dtype in [
            "router", "thermostat", "doorbell", "camera",
            "washing_machine", "dryer", "solar_inverter",
            "smart_switch", "alarm_system", "printer",
            "smartphone", "computer", "unknown",
        ]:
            assert dtype in DEVICE_TYPE_LABELS

    def test_labels_are_human_readable(self):
        for label in DEVICE_TYPE_LABELS.values():
            assert isinstance(label, str)
            assert len(label) > 2


# ── grab_http_banner ─────────────────────────────────────────────────────


class TestGrabHttpBanner:
    def test_grab_from_unreachable_host(self):
        """Should return empty strings, not raise."""
        server, title = grab_http_banner("192.0.2.1", 80, timeout=0.5)
        assert server == ""
        assert title == ""
