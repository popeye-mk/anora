"""Wake-on-LAN (WOL) support (H1.1).

Send magic packets to wake up devices on the local network.

Functions
---------
send_wol(mac_address, broadcast, port)
    Send a Wake-on-LAN magic packet.
parse_mac(mac_str)
    Normalize a MAC address string.
"""

from __future__ import annotations

import logging
import re
import socket
import struct
from typing import Optional

logger = logging.getLogger(__name__)

# MAC address pattern (accepts : - . or no separator)
_MAC_RE = re.compile(
    r"^([0-9A-Fa-f]{2})[:\-.]?"
    r"([0-9A-Fa-f]{2})[:\-.]?"
    r"([0-9A-Fa-f]{2})[:\-.]?"
    r"([0-9A-Fa-f]{2})[:\-.]?"
    r"([0-9A-Fa-f]{2})[:\-.]?"
    r"([0-9A-Fa-f]{2})$"
)


def parse_mac(mac_str: str) -> Optional[bytes]:
    """Parse a MAC address string into 6 bytes.

    Accepts formats: ``AA:BB:CC:DD:EE:FF``, ``AA-BB-CC-DD-EE-FF``,
    ``AABB.CCDD.EEFF``, ``AABBCCDDEEFF``.

    Parameters
    ----------
    mac_str : str
        MAC address string.

    Returns
    -------
    bytes or None
        6-byte MAC address, or ``None`` if parsing fails.
    """
    cleaned = mac_str.strip().replace(".", "").replace(":", "").replace("-", "")
    m = _MAC_RE.match(mac_str.strip())
    if m:
        return bytes(int(g, 16) for g in m.groups())
    # Try cleaned hex string
    if len(cleaned) == 12:
        try:
            return bytes.fromhex(cleaned)
        except ValueError:
            pass
    return None


def build_magic_packet(mac_bytes: bytes) -> bytes:
    """Build a Wake-on-LAN magic packet.

    The magic packet consists of 6 bytes of ``0xFF`` followed by the
    target MAC address repeated 16 times (102 bytes total).

    Parameters
    ----------
    mac_bytes : bytes
        6-byte MAC address.

    Returns
    -------
    bytes
        102-byte magic packet.

    Raises
    ------
    ValueError
        If *mac_bytes* is not exactly 6 bytes.
    """
    if len(mac_bytes) != 6:
        raise ValueError(f"MAC address must be 6 bytes, got {len(mac_bytes)}")
    return b"\xff" * 6 + mac_bytes * 16


def send_wol(
    mac_address: str,
    broadcast: str = "255.255.255.255",
    port: int = 9,
) -> bool:
    """Send a Wake-on-LAN magic packet.

    Parameters
    ----------
    mac_address : str
        Target device MAC address (any common format).
    broadcast : str
        Broadcast address (default ``255.255.255.255``).
    port : int
        UDP port (default 9, standard WOL port).

    Returns
    -------
    bool
        ``True`` if the packet was sent successfully.

    Raises
    ------
    ValueError
        If the MAC address cannot be parsed.
    """
    mac_bytes = parse_mac(mac_address)
    if mac_bytes is None:
        raise ValueError(f"Invalid MAC address: {mac_address!r}")

    packet = build_magic_packet(mac_bytes)

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, (broadcast, port))
        sock.close()
        logger.info(
            "WOL magic packet sent to %s via %s:%d",
            mac_address, broadcast, port,
        )
        return True
    except OSError as exc:
        logger.error("Failed to send WOL packet to %s: %s", mac_address, exc)
        return False
