"""
tests/test_shell_sanitizer.py

Tests for anora_core/security/shell_sanitizer.py

Covers:
  - Device name: shell metacharacters, command substitution, null bytes,
    newline injection, argument injection, length limits
  - Domain: invalid chars, path traversal, length
  - IP: valid/invalid IPv4/IPv6, CIDR, metachar in IP
  - MAC: valid/invalid, normalization, metachar
  - File paths: traversal, null byte, shell expansion, base_dir escape
  - Subprocess args: strict metachar blocking
  - Legitimate values that must NOT be rejected
"""

import pytest

from anora_core.security.shell_sanitizer import ShellSanitizer, get_sanitizer


@pytest.fixture
def san():
    return ShellSanitizer()


# ===========================================================================
# Device names
# ===========================================================================

class TestDeviceName:

    def test_clean_name_passes(self, san):
        r = san.sanitize_device_name("Kitchen Light")
        assert r.clean
        assert r.value == "Kitchen Light"

    def test_semicolon_blocked(self, san):
        r = san.sanitize_device_name("lamp; rm -rf /")
        assert not r.clean
        assert "invalid_chars_device_name" in r.threats

    def test_pipe_blocked(self, san):
        r = san.sanitize_device_name("lamp | cat /etc/passwd")
        assert not r.clean

    def test_ampersand_blocked(self, san):
        r = san.sanitize_device_name("lamp & evil")
        assert not r.clean

    def test_backtick_blocked(self, san):
        r = san.sanitize_device_name("lamp`id`")
        assert not r.clean

    def test_dollar_subshell_blocked(self, san):
        r = san.sanitize_device_name("lamp$(whoami)")
        assert not r.clean
        assert "command_substitution" in r.threats

    def test_dollar_brace_blocked(self, san):
        r = san.sanitize_device_name("lamp${HOME}")
        assert not r.clean

    def test_null_byte_blocked(self, san):
        r = san.sanitize_device_name("lamp\x00evil")
        assert not r.clean
        assert "null_byte" in r.threats

    def test_newline_injection_blocked(self, san):
        r = san.sanitize_device_name("lamp\nINJECTED LOG ENTRY")
        assert not r.clean
        assert "newline_injection" in r.threats

    def test_argument_injection_blocked(self, san):
        r = san.sanitize_device_name("--malicious-flag")
        assert not r.clean
        assert "argument_injection" in r.threats

    def test_max_length_enforced(self, san):
        r = san.sanitize_device_name("a" * 100)
        assert len(r.value) <= 64
        assert "too_long" in r.threats

    def test_accented_chars_allowed(self, san):
        r = san.sanitize_device_name("Slaapkamer Licht")
        assert r.clean

    def test_hyphen_allowed(self, san):
        r = san.sanitize_device_name("living-room-lamp")
        assert r.clean

    def test_dot_allowed(self, san):
        r = san.sanitize_device_name("sensor.bedroom")
        assert r.clean

    def test_empty_name(self, san):
        r = san.sanitize_device_name("")
        assert r.value == ""


# ===========================================================================
# Domain names
# ===========================================================================

class TestDomain:

    def test_clean_domain_passes(self, san):
        r = san.sanitize_domain("facebook.com")
        assert r.clean
        assert r.value == "facebook.com"

    def test_subdomain_passes(self, san):
        r = san.sanitize_domain("ads.tracking.evil.com")
        assert r.clean

    def test_semicolon_in_domain_stripped(self, san):
        r = san.sanitize_domain("facebook.com;rm -rf /")
        assert not r.clean
        assert ";" not in r.value

    def test_path_traversal_in_domain_blocked(self, san):
        r = san.sanitize_domain("../etc/passwd")
        assert not r.clean
        assert "path_traversal" in r.threats

    def test_domain_too_long_trimmed(self, san):
        r = san.sanitize_domain("a" * 300 + ".com")
        assert len(r.value) <= 253

    def test_domain_lowercased(self, san):
        r = san.sanitize_domain("FACEBOOK.COM")
        assert r.value == "facebook.com"

    def test_belgian_domain_passes(self, san):
        r = san.sanitize_domain("safeonweb.be")
        assert r.clean

    def test_gov_domain_passes(self, san):
        r = san.sanitize_domain("belgium.be")
        assert r.clean


# ===========================================================================
# IP addresses
# ===========================================================================

class TestIP:

    def test_valid_ipv4_passes(self, san):
        r = san.sanitize_ip("192.168.1.1")
        assert r.clean
        assert r.value == "192.168.1.1"

    def test_valid_ipv6_passes(self, san):
        r = san.sanitize_ip("2001:db8::1")
        assert r.clean

    def test_valid_cidr_passes(self, san):
        r = san.sanitize_ip("10.0.0.0/8")
        assert r.clean
        assert "/8" in r.value

    def test_invalid_ip_rejected(self, san):
        r = san.sanitize_ip("999.999.999.999")
        assert not r.clean
        assert r.value == ""

    def test_shell_char_in_ip_rejected(self, san):
        r = san.sanitize_ip("1.2.3.4; rm -rf /")
        assert not r.clean
        assert "shell_metachar_in_ip" in r.threats
        assert r.value == ""

    def test_command_substitution_in_ip_rejected(self, san):
        r = san.sanitize_ip("$(cat /etc/passwd)")
        assert not r.clean
        assert r.value == ""

    def test_empty_ip_rejected(self, san):
        r = san.sanitize_ip("")
        assert not r.clean

    def test_text_not_ip_rejected(self, san):
        r = san.sanitize_ip("not-an-ip")
        assert not r.clean

    def test_loopback_passes(self, san):
        r = san.sanitize_ip("127.0.0.1")
        assert r.clean

    def test_private_ip_passes(self, san):
        r = san.sanitize_ip("192.168.0.100")
        assert r.clean


# ===========================================================================
# MAC addresses
# ===========================================================================

class TestMAC:

    def test_valid_mac_colon_passes(self, san):
        r = san.sanitize_mac("AA:BB:CC:DD:EE:FF")
        assert r.clean
        assert r.value == "AA:BB:CC:DD:EE:FF"

    def test_valid_mac_hyphen_normalized(self, san):
        r = san.sanitize_mac("aa-bb-cc-dd-ee-ff")
        assert r.clean
        assert ":" in r.value

    def test_valid_mac_dot_normalized(self, san):
        r = san.sanitize_mac("aabb.ccdd.eeff")
        assert r.clean

    def test_shell_char_in_mac_rejected(self, san):
        r = san.sanitize_mac("AA:BB:CC:DD:EE:FF; evil")
        assert not r.clean
        assert r.value == ""

    def test_invalid_length_rejected(self, san):
        r = san.sanitize_mac("AA:BB:CC")
        assert not r.clean

    def test_non_hex_chars_rejected(self, san):
        r = san.sanitize_mac("ZZ:BB:CC:DD:EE:FF")
        assert not r.clean


# ===========================================================================
# File paths
# ===========================================================================

class TestFilePath:

    def test_clean_path_passes(self, san):
        r = san.sanitize_filepath("data/memory/facts.json")
        assert r.clean

    def test_null_byte_blocked(self, san):
        r = san.sanitize_filepath("data/file\x00.exe")
        assert not r.clean
        assert "null_byte" in r.threats

    def test_path_traversal_blocked(self, san):
        r = san.sanitize_filepath("../../etc/passwd")
        assert not r.clean
        assert "path_traversal" in r.threats

    def test_command_substitution_blocked(self, san):
        r = san.sanitize_filepath("data/$(whoami)/file.json")
        assert not r.clean
        assert "command_substitution" in r.threats

    def test_newline_injection_blocked(self, san):
        r = san.sanitize_filepath("data/file\nmalicious.json")
        assert not r.clean
        assert "newline_injection" in r.threats

    def test_base_dir_escape_blocked(self, san):
        r = san.sanitize_filepath("/etc/passwd", base_dir="/home/claude/data")
        assert not r.clean
        assert "outside_base_dir" in r.threats

    def test_path_within_base_dir_passes(self, san):
        r = san.sanitize_filepath(
            "/home/claude/data/memory/facts.json",
            base_dir="/home/claude/data"
        )
        assert r.clean


# ===========================================================================
# Subprocess args
# ===========================================================================

class TestSubprocessArg:

    def test_clean_arg_passes(self, san):
        r = san.sanitize_subprocess_arg("192.168.1.1")
        assert r.clean

    def test_semicolon_blocked(self, san):
        r = san.sanitize_subprocess_arg("192.168.1.1; rm -rf /")
        assert not r.clean
        assert "shell_metachar" in r.threats

    def test_pipe_blocked(self, san):
        r = san.sanitize_subprocess_arg("192.168.1.1 | cat /etc/passwd")
        assert not r.clean

    def test_backtick_blocked(self, san):
        r = san.sanitize_subprocess_arg("`id`")
        assert not r.clean

    def test_null_byte_blocked(self, san):
        r = san.sanitize_subprocess_arg("arg\x00")
        assert not r.clean

    def test_newline_blocked(self, san):
        r = san.sanitize_subprocess_arg("arg\nmalicious")
        assert not r.clean

    def test_command_substitution_blocked(self, san):
        r = san.sanitize_subprocess_arg("$(whoami)")
        assert not r.clean


# ===========================================================================
# Singleton
# ===========================================================================

class TestSingleton:

    def test_get_sanitizer_returns_instance(self):
        s = get_sanitizer()
        assert isinstance(s, ShellSanitizer)

    def test_get_sanitizer_is_reused(self):
        s1 = get_sanitizer()
        s2 = get_sanitizer()
        assert s1 is s2
