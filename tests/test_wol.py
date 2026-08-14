"""Tests for H1.1 — Wake-on-LAN skill."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from anora_core.network.wol import (
    build_magic_packet,
    parse_mac,
    send_wol,
)


class TestParseMac:
    """Tests for MAC address parsing."""

    def test_colon_separated(self):
        result = parse_mac("AA:BB:CC:DD:EE:FF")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])

    def test_dash_separated(self):
        result = parse_mac("AA-BB-CC-DD-EE-FF")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])

    def test_no_separator(self):
        result = parse_mac("AABBCCDDEEFF")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])

    def test_lowercase(self):
        result = parse_mac("aa:bb:cc:dd:ee:ff")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])

    def test_mixed_case(self):
        result = parse_mac("Aa:Bb:Cc:Dd:Ee:Ff")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])

    def test_invalid_returns_none(self):
        assert parse_mac("not-a-mac") is None
        assert parse_mac("") is None
        assert parse_mac("AA:BB:CC") is None
        assert parse_mac("GGHHIIJJKKLL") is None

    def test_whitespace_stripped(self):
        result = parse_mac("  AA:BB:CC:DD:EE:FF  ")
        assert result == bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])


class TestBuildMagicPacket:
    """Tests for magic packet construction."""

    def test_packet_length(self):
        mac = bytes([0xAA, 0xBB, 0xCC, 0xDD, 0xEE, 0xFF])
        packet = build_magic_packet(mac)
        assert len(packet) == 102  # 6 + 16*6

    def test_packet_starts_with_ff(self):
        mac = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06])
        packet = build_magic_packet(mac)
        assert packet[:6] == b"\xff\xff\xff\xff\xff\xff"

    def test_packet_contains_mac_16_times(self):
        mac = bytes([0x01, 0x02, 0x03, 0x04, 0x05, 0x06])
        packet = build_magic_packet(mac)
        payload = packet[6:]
        for i in range(16):
            assert payload[i * 6:(i + 1) * 6] == mac

    def test_invalid_mac_length_raises(self):
        with pytest.raises(ValueError, match="6 bytes"):
            build_magic_packet(b"\x01\x02\x03")


class TestSendWol:
    """Tests for sending WOL packets."""

    @patch("anora_core.network.wol.socket.socket")
    def test_sends_to_broadcast(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock

        result = send_wol("AA:BB:CC:DD:EE:FF")
        assert result is True
        mock_sock.setsockopt.assert_called_once()
        mock_sock.sendto.assert_called_once()
        # Check broadcast address and port
        call_args = mock_sock.sendto.call_args
        assert call_args[0][1] == ("255.255.255.255", 9)
        mock_sock.close.assert_called_once()

    @patch("anora_core.network.wol.socket.socket")
    def test_custom_broadcast_and_port(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock

        result = send_wol("AA:BB:CC:DD:EE:FF", broadcast="192.168.1.255", port=7)
        assert result is True
        call_args = mock_sock.sendto.call_args
        assert call_args[0][1] == ("192.168.1.255", 7)

    def test_invalid_mac_raises(self):
        with pytest.raises(ValueError, match="Invalid MAC"):
            send_wol("not-a-mac")

    @patch("anora_core.network.wol.socket.socket")
    def test_socket_error_returns_false(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_sock.sendto.side_effect = OSError("network error")
        mock_socket_cls.return_value = mock_sock

        result = send_wol("AA:BB:CC:DD:EE:FF")
        assert result is False

    @patch("anora_core.network.wol.socket.socket")
    def test_magic_packet_content(self, mock_socket_cls):
        mock_sock = MagicMock()
        mock_socket_cls.return_value = mock_sock

        send_wol("AA:BB:CC:DD:EE:FF")
        packet = mock_sock.sendto.call_args[0][0]
        assert len(packet) == 102
        assert packet[:6] == b"\xff" * 6
