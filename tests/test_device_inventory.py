"""Tests for anora_core.network.device_inventory — ARP scan & MAC vendor."""

import json
import os

import pytest

from anora_core.network.device_inventory import (
    NetworkDevice,
    _normalise_mac,
    _parse_arp_output,
    arp_scan,
    reset_oui_cache,
    resolve_mac_vendor,
)


# ── Fixtures ─────────────────────────────────────────────────────────────


@pytest.fixture(autouse=True)
def _clear_oui_cache():
    """Reset the OUI cache before and after every test."""
    reset_oui_cache()
    yield
    reset_oui_cache()


@pytest.fixture()
def oui_file(tmp_path):
    """Write a small OUI prefix file and return its path."""
    data = {
        "AA:BB:CC": "TestVendor",
        "00:50:56": "VMware",
        "B8:27:EB": "Raspberry Pi Foundation",
    }
    path = tmp_path / "oui.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return str(path)


# ── _normalise_mac ───────────────────────────────────────────────────────


class TestNormaliseMac:
    def test_colon_uppercase(self):
        assert _normalise_mac("aa:bb:cc:dd:ee:ff") == "AA:BB:CC:DD:EE:FF"

    def test_dash_to_colon(self):
        assert _normalise_mac("aa-bb-cc-dd-ee-ff") == "AA:BB:CC:DD:EE:FF"

    def test_already_normalised(self):
        assert _normalise_mac("AA:BB:CC:DD:EE:FF") == "AA:BB:CC:DD:EE:FF"

    def test_mixed_case(self):
        assert _normalise_mac("Aa:Bb:Cc:Dd:Ee:Ff") == "AA:BB:CC:DD:EE:FF"


# ── _parse_arp_output ────────────────────────────────────────────────────


WINDOWS_ARP_OUTPUT = """\
Interface: 192.168.1.50 --- 0x4
  Internet Address      Physical Address      Type
  192.168.1.1           aa-bb-cc-dd-ee-ff     dynamic
  192.168.1.100         00-50-56-01-02-03     dynamic
  192.168.1.255         ff-ff-ff-ff-ff-ff     static
"""

LINUX_ARP_OUTPUT = """\
? (192.168.1.1) at aa:bb:cc:dd:ee:ff [ether] on eth0
? (192.168.1.100) at 00:50:56:01:02:03 [ether] on eth0
? (192.168.1.200) at <incomplete> on eth0
"""

MACOS_ARP_OUTPUT = """\
? (192.168.1.1) at aa:bb:cc:dd:ee:ff on en0 ifscope [ethernet]
? (192.168.1.50) at b8:27:eb:11:22:33 on en0 ifscope [ethernet]
? (224.0.0.251) at 01:00:5e:00:00:fb on en0 ifscope permanent [ethernet]
"""


class TestParseArpOutput:
    def test_windows_output(self):
        devices = _parse_arp_output(WINDOWS_ARP_OUTPUT)
        assert len(devices) == 2
        assert devices[0] == NetworkDevice(ip="192.168.1.1", mac="AA:BB:CC:DD:EE:FF")
        assert devices[1] == NetworkDevice(ip="192.168.1.100", mac="00:50:56:01:02:03")

    def test_linux_output(self):
        devices = _parse_arp_output(LINUX_ARP_OUTPUT)
        assert len(devices) == 2
        assert devices[0].ip == "192.168.1.1"
        assert devices[1].mac == "00:50:56:01:02:03"

    def test_macos_output(self):
        devices = _parse_arp_output(MACOS_ARP_OUTPUT)
        # 224.0.0.251 (multicast) is now filtered out.
        assert len(devices) == 2
        assert devices[0].ip == "192.168.1.1"
        assert devices[1].mac == "B8:27:EB:11:22:33"

    def test_skips_broadcast(self):
        output = "192.168.1.255  ff-ff-ff-ff-ff-ff  static\n"
        assert _parse_arp_output(output) == []

    def test_skips_zero_mac(self):
        output = "192.168.1.1  00-00-00-00-00-00  invalid\n"
        assert _parse_arp_output(output) == []

    def test_empty_output(self):
        assert _parse_arp_output("") == []

    def test_deduplicate_macs(self):
        output = (
            "192.168.1.1  aa:bb:cc:dd:ee:ff  dynamic\n"
            "192.168.1.2  aa:bb:cc:dd:ee:ff  dynamic\n"
        )
        devices = _parse_arp_output(output)
        assert len(devices) == 1

    def test_no_ip_line_skipped(self):
        output = "some random text with aa:bb:cc:dd:ee:ff in it\n"
        assert _parse_arp_output(output) == []

    def test_incomplete_entries_skipped(self):
        output = "? (192.168.1.200) at <incomplete> on eth0\n"
        assert _parse_arp_output(output) == []

    def test_skips_multicast_ips(self):
        output = (
            "224.0.0.22    01:00:5e:00:00:16  static\n"
            "224.0.0.251   01:00:5e:00:00:fb  static\n"
            "239.255.255.250  01:00:5e:7f:ff:fa  static\n"
        )
        assert _parse_arp_output(output) == []

    def test_skips_multicast_mac(self):
        """Multicast MACs (first octet LSB=1) are filtered."""
        output = "192.168.1.50  01:00:5e:00:00:16  dynamic\n"
        assert _parse_arp_output(output) == []

    def test_skips_link_local_ips(self):
        output = "169.254.1.5  aa:bb:cc:dd:ee:ff  dynamic\n"
        assert _parse_arp_output(output) == []

    def test_keeps_unicast_devices(self):
        """Normal unicast devices pass all filters."""
        output = "192.168.1.42  aa:bb:cc:dd:ee:ff  dynamic\n"
        devices = _parse_arp_output(output)
        assert len(devices) == 1
        assert devices[0].ip == "192.168.1.42"


# ── arp_scan (mocked subprocess) ─────────────────────────────────────────


class TestArpScan:
    def test_arp_scan_returns_devices(self, monkeypatch):
        monkeypatch.setattr(
            "anora_core.network.device_inventory._populate_arp_cache",
            lambda: None,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory._run_arp_command",
            lambda interface=None: WINDOWS_ARP_OUTPUT,
        )
        devices = arp_scan()
        assert len(devices) == 2
        assert all(isinstance(d, NetworkDevice) for d in devices)

    def test_arp_scan_passes_interface(self, monkeypatch):
        captured = {}

        def fake_run(interface=None):
            captured["interface"] = interface
            return LINUX_ARP_OUTPUT

        monkeypatch.setattr(
            "anora_core.network.device_inventory._populate_arp_cache",
            lambda: None,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory._run_arp_command", fake_run,
        )
        arp_scan(interface="eth0")
        assert captured["interface"] == "eth0"

    def test_arp_scan_runtime_error(self, monkeypatch):
        def fail(interface=None):
            raise RuntimeError("arp not found")

        monkeypatch.setattr(
            "anora_core.network.device_inventory._populate_arp_cache",
            lambda: None,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory._run_arp_command", fail,
        )
        with pytest.raises(RuntimeError, match="arp not found"):
            arp_scan()

    def test_arp_scan_calls_populate_cache(self, monkeypatch):
        """arp_scan should call _populate_arp_cache before scanning."""
        called = {"populate": False}

        def fake_populate():
            called["populate"] = True

        monkeypatch.setattr(
            "anora_core.network.device_inventory._populate_arp_cache",
            fake_populate,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory._run_arp_command",
            lambda interface=None: "",
        )
        arp_scan()
        assert called["populate"] is True


# ── _run_arp_command (mocked subprocess.run) ─────────────────────────────


class TestRunArpCommand:
    def test_success(self, monkeypatch):
        class FakeResult:
            returncode = 0
            stdout = LINUX_ARP_OUTPUT
            stderr = ""

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run",
            lambda *a, **kw: FakeResult(),
        )
        from anora_core.network.device_inventory import _run_arp_command

        out = _run_arp_command()
        assert "192.168.1.1" in out

    def test_command_not_found(self, monkeypatch):
        def raise_fnf(*a, **kw):
            raise FileNotFoundError

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run", raise_fnf,
        )
        from anora_core.network.device_inventory import _run_arp_command

        with pytest.raises(RuntimeError, match="not found"):
            _run_arp_command()

    def test_command_timeout(self, monkeypatch):
        import subprocess as sp

        def raise_timeout(*a, **kw):
            raise sp.TimeoutExpired(cmd="arp", timeout=30)

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run",
            raise_timeout,
        )
        from anora_core.network.device_inventory import _run_arp_command

        with pytest.raises(RuntimeError, match="timed out"):
            _run_arp_command()

    def test_nonzero_exit(self, monkeypatch):
        class FakeResult:
            returncode = 1
            stdout = ""
            stderr = "some error"

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run",
            lambda *a, **kw: FakeResult(),
        )
        from anora_core.network.device_inventory import _run_arp_command

        with pytest.raises(RuntimeError, match="failed"):
            _run_arp_command()

    def test_interface_passed_on_linux(self, monkeypatch):
        captured_args = {}

        class FakeResult:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(cmd, **kw):
            captured_args["cmd"] = cmd
            return FakeResult()

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run", fake_run,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory.platform.system",
            lambda: "Linux",
        )
        from anora_core.network.device_inventory import _run_arp_command

        _run_arp_command(interface="eth0")
        assert captured_args["cmd"] == ["arp", "-a", "-i", "eth0"]

    def test_interface_ignored_on_windows(self, monkeypatch):
        captured_args = {}

        class FakeResult:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(cmd, **kw):
            captured_args["cmd"] = cmd
            return FakeResult()

        monkeypatch.setattr(
            "anora_core.network.device_inventory.subprocess.run", fake_run,
        )
        monkeypatch.setattr(
            "anora_core.network.device_inventory.platform.system",
            lambda: "Windows",
        )
        from anora_core.network.device_inventory import _run_arp_command

        _run_arp_command(interface="eth0")
        assert captured_args["cmd"] == ["arp", "-a"]


# ── resolve_mac_vendor ───────────────────────────────────────────────────


class TestResolveMacVendor:
    def test_known_vendor(self, oui_file):
        result = resolve_mac_vendor("aa:bb:cc:dd:ee:ff", oui_path=oui_file)
        assert result == "TestVendor"

    def test_unknown_vendor(self, oui_file):
        result = resolve_mac_vendor("11:22:33:dd:ee:ff", oui_path=oui_file)
        assert result == "Unknown"

    def test_dash_separated_mac(self, oui_file):
        result = resolve_mac_vendor("00-50-56-01-02-03", oui_path=oui_file)
        assert result == "VMware"

    def test_case_insensitive_lookup(self, oui_file):
        result = resolve_mac_vendor("b8:27:eb:11:22:33", oui_path=oui_file)
        assert result == "Raspberry Pi Foundation"

    def test_missing_oui_file_returns_unknown(self, tmp_path):
        bad_path = str(tmp_path / "nonexistent.json")
        result = resolve_mac_vendor("aa:bb:cc:dd:ee:ff", oui_path=bad_path)
        assert result == "Unknown"

    def test_corrupt_oui_file_returns_unknown(self, tmp_path):
        bad_file = tmp_path / "bad.json"
        bad_file.write_text("not json", encoding="utf-8")
        result = resolve_mac_vendor("aa:bb:cc:dd:ee:ff", oui_path=str(bad_file))
        assert result == "Unknown"

    def test_oui_cache_is_reused(self, oui_file):
        """Second call should use cached data (no file read)."""
        result1 = resolve_mac_vendor("aa:bb:cc:dd:ee:ff", oui_path=oui_file)
        # Remove the file — should still work from cache.
        os.remove(oui_file)
        result2 = resolve_mac_vendor("aa:bb:cc:dd:ee:ff", oui_path=oui_file)
        assert result1 == result2 == "TestVendor"
