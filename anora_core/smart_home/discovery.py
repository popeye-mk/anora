"""Smart-home device discovery and fingerprinting.

Goes beyond MAC vendor lookup by combining multiple signals to
identify what a device actually *is* (thermostat, doorbell, washer,
solar inverter, etc.):

1. **OUI vendor** — MAC prefix → manufacturer
2. **Reverse DNS** — DHCP hostname often reveals device type
3. **mDNS (Bonjour)** — service advertisements on the local network
4. **HTTP banner** — Server headers from web interfaces
5. **Open-port profile** — ports open reveal protocol capabilities
6. **Device-profile matching** — combine signals → known device type

All operations are local and non-invasive.
"""

from __future__ import annotations

import json
import logging
import os
import re
import socket
import struct
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# DNS/mDNS constants.
_MDNS_ADDR = "224.0.0.251"
_MDNS_PORT = 5353

# Common IoT service ports to probe.
_PROBE_PORTS: List[Tuple[int, str]] = [
    (80, "http"),
    (443, "https"),
    (8080, "http-alt"),
    (8443, "https-alt"),
    (1883, "mqtt"),
    (8883, "mqtt-tls"),
    (5353, "mdns"),
    (1400, "sonos"),
    (9197, "hue-bridge"),
    (8123, "home-assistant"),
    (554, "rtsp"),          # cameras
    (10000, "enphase"),     # Enphase solar
    (502, "modbus"),        # industrial / solar inverter
    (47808, "bacnet"),      # building automation (K100)
]

# Location of default device-profiles file.
_PROFILES_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        os.pardir,
        "data",
        "runtime",
        "device_profiles.json",
    )
)


# ── Data classes ─────────────────────────────────────────────────────


@dataclass
class DeviceFingerprint:
    """All signals collected for a single device."""

    ip: str
    mac: str
    vendor: str = "Unknown"
    hostname: str = ""
    mdns_services: List[str] = field(default_factory=list)
    mdns_name: str = ""
    http_server: str = ""
    http_title: str = ""
    open_ports: List[int] = field(default_factory=list)
    device_type: str = "unknown"
    device_model: str = ""
    friendly_name: str = ""
    confidence: float = 0.0


@dataclass
class DeviceProfile:
    """A known device profile used for matching."""

    name: str
    device_type: str          # e.g. "thermostat", "doorbell", "washer"
    match_rules: Dict[str, Any] = field(default_factory=dict)
    # match_rules keys:
    #   vendor_contains: str          — substring in OUI vendor
    #   hostname_contains: str        — substring in hostname
    #   hostname_regex: str           — regex for hostname
    #   mdns_service: str             — mDNS service type present
    #   http_server_contains: str     — substring in HTTP Server header
    #   http_title_contains: str      — substring in HTML <title>
    #   port_open: int                — specific port must be open
    #   mac_prefix: str               — exact MAC prefix (AA:BB:CC)


# ── Profile database ────────────────────────────────────────────────


def load_profiles(path: Optional[str] = None) -> List[DeviceProfile]:
    """Load device profiles from JSON file."""
    filepath = path or _PROFILES_PATH
    if not os.path.isfile(filepath):
        logger.debug("No device profiles file at %s", filepath)
        return []
    try:
        with open(filepath, encoding="utf-8") as fh:
            raw = json.load(fh)
        profiles = []
        for entry in raw.get("profiles", []):
            profiles.append(DeviceProfile(
                name=entry.get("name", ""),
                device_type=entry.get("device_type", "unknown"),
                match_rules=entry.get("match_rules", {}),
            ))
        return profiles
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not load device profiles: %s", exc)
        return []


# ── Reverse DNS ──────────────────────────────────────────────────────


def resolve_hostname(ip: str, timeout: float = 2.0) -> str:
    """Resolve IP → hostname via reverse DNS lookup.

    Returns the hostname string or ``""`` if resolution fails.
    """
    old_timeout = socket.getdefaulttimeout()
    try:
        socket.setdefaulttimeout(timeout)
        hostname, _, _ = socket.gethostbyaddr(ip)
        return hostname
    except (socket.herror, socket.gaierror, socket.timeout, OSError):
        return ""
    finally:
        socket.setdefaulttimeout(old_timeout)


# ── Port probing ─────────────────────────────────────────────────────


def probe_port(ip: str, port: int, timeout: float = 1.5) -> bool:
    """Check if a TCP port is open on *ip*."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            result = s.connect_ex((ip, port))
            return result == 0
    except (OSError, socket.timeout):
        return False


def probe_ports(
    ip: str,
    ports: Optional[List[Tuple[int, str]]] = None,
    timeout: float = 1.5,
) -> List[int]:
    """Probe common IoT ports and return list of open ports."""
    ports_to_scan = ports or _PROBE_PORTS
    open_ports: List[int] = []
    for port, _name in ports_to_scan:
        if probe_port(ip, port, timeout):
            open_ports.append(port)
    return open_ports


# ── HTTP banner grab ─────────────────────────────────────────────────


def grab_http_banner(
    ip: str,
    port: int = 80,
    timeout: float = 3.0,
) -> Tuple[str, str]:
    """Fetch the HTTP ``Server`` header and page ``<title>``.

    Returns:
        Tuple of ``(server_header, page_title)``.  Empty strings on failure.
    """
    try:
        import requests  # already in requirements.txt
    except ImportError:
        return ("", "")

    scheme = "https" if port in (443, 8443) else "http"
    url = f"{scheme}://{ip}:{port}/"
    try:
        resp = requests.get(
            url,
            timeout=timeout,
            verify=False,  # IoT devices use self-signed certs
            allow_redirects=True,
            headers={"User-Agent": "Anora/1.0 DeviceDiscovery"},
        )
        server = resp.headers.get("Server", "")
        title = ""
        # Extract <title> from HTML body.
        title_match = re.search(
            r"<title[^>]*>(.*?)</title>",
            resp.text[:4096],
            re.IGNORECASE | re.DOTALL,
        )
        if title_match:
            title = title_match.group(1).strip()
        return (server, title)
    except Exception:
        return ("", "")


# ── mDNS / DNS-SD ───────────────────────────────────────────────────


def mdns_query_hostname(ip: str, timeout: float = 2.0) -> str:
    """Send an mDNS reverse-lookup (PTR) for *ip* and return hostname.

    Uses raw UDP socket to ``224.0.0.251:5353``.
    Returns ``""`` on failure.
    """
    try:
        # Build reverse IP: 1.178.168.192.in-addr.arpa
        parts = ip.split(".")
        rev = ".".join(reversed(parts)) + ".in-addr.arpa"
        # Build DNS PTR query.
        query = _build_dns_query(rev, qtype=12)  # PTR = 12
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(timeout)
        try:
            sock.sendto(query, (_MDNS_ADDR, _MDNS_PORT))
            data, _ = sock.recvfrom(4096)
            name = _parse_mdns_ptr_response(data)
            return name
        finally:
            sock.close()
    except (socket.timeout, OSError):
        return ""


def _build_dns_query(name: str, qtype: int = 12) -> bytes:
    """Build a minimal DNS query packet for *name*."""
    # Transaction ID (0 for mDNS), flags=0x0000, 1 question.
    header = struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0)
    # Encode name labels.
    question = b""
    for label in name.split("."):
        encoded = label.encode("ascii")
        question += struct.pack("!B", len(encoded)) + encoded
    question += b"\x00"  # root label
    question += struct.pack("!HH", qtype, 1)  # QTYPE, QCLASS=IN
    return header + question


def _parse_mdns_ptr_response(data: bytes) -> str:
    """Parse a DNS response and extract the first PTR record name."""
    try:
        # Skip header (12 bytes).
        offset = 12
        # Skip question section.
        while offset < len(data) and data[offset] != 0:
            length = data[offset]
            if length & 0xC0 == 0xC0:  # pointer
                offset += 2
                break
            offset += 1 + length
        else:
            offset += 1  # skip root label
        offset += 4  # skip QTYPE + QCLASS

        # Parse first answer.
        if offset >= len(data):
            return ""

        # Name field (may be pointer).
        if data[offset] & 0xC0 == 0xC0:
            offset += 2
        else:
            while offset < len(data) and data[offset] != 0:
                offset += 1 + data[offset]
            offset += 1

        # TYPE(2) + CLASS(2) + TTL(4) + RDLENGTH(2)
        if offset + 10 > len(data):
            return ""
        _type, _cls, _ttl, rdlength = struct.unpack_from(
            "!HHIH", data, offset,
        )
        offset += 10

        if _type != 12:  # Not PTR
            return ""

        # Read the PTR target name.
        return _read_dns_name(data, offset)
    except (struct.error, IndexError):
        return ""


def _read_dns_name(data: bytes, offset: int) -> str:
    """Read a DNS-encoded name from *data* at *offset*."""
    labels: List[str] = []
    seen_offsets: set = set()
    while offset < len(data):
        if offset in seen_offsets:
            break
        seen_offsets.add(offset)
        length = data[offset]
        if length == 0:
            break
        if length & 0xC0 == 0xC0:
            # Pointer.
            pointer = struct.unpack_from("!H", data, offset)[0] & 0x3FFF
            rest = _read_dns_name(data, pointer)
            if rest:
                labels.append(rest)
            break
        offset += 1
        label = data[offset:offset + length].decode("ascii", errors="replace")
        labels.append(label)
        offset += length
    return ".".join(labels)


# ── Device classifier ────────────────────────────────────────────────


# Built-in heuristic rules for device classification when no profile
# matches.  Keyed by signal → device_type.
_HOSTNAME_HINTS: List[Tuple[str, str, str]] = [
    # (pattern, device_type, model_hint)
    (r"^fritz[!.]?box$", "router", "Fritz!Box"),
    (r"fritz\.?repeater", "network_device", "Fritz!Box Repeater"),
    (r"tado", "thermostat", "tado"),
    (r"nest", "thermostat", "Nest"),
    (r"ecobee", "thermostat", "ecobee"),
    (r"honeywell|lyric|t[0-9].*therm", "thermostat", "Honeywell"),
    (r"k[- ]?100|kieback", "thermostat", "Kieback&Peter K100"),
    (r"nefit|bosch.*therm", "thermostat", "Bosch/Nefit"),
    (r"\bring\b", "doorbell", "Ring"),
    (r"eufy", "doorbell", "Eufy"),
    (r"doorbird", "doorbell", "DoorBird"),
    (r"reolink", "camera", "Reolink"),
    (r"hikvision|hikv", "camera", "Hikvision"),
    (r"dahua", "camera", "Dahua"),
    (r"unifi.*protect|ubnt.*cam", "camera", "UniFi Protect"),
    (r"sonos", "speaker", "Sonos"),
    (r"samsung.*wash|wa[0-9]|ww[0-9]", "washing_machine", "Samsung"),
    (r"lg.*wash", "washing_machine", "LG"),
    (r"bosch.*wash|wax|wan", "washing_machine", "Bosch"),
    (r"samsung.*dry|dv[0-9]", "dryer", "Samsung"),
    (r"lg.*dry", "dryer", "LG"),
    (r"bosch.*dry|wtx|wth", "dryer", "Bosch"),
    (r"solar|pv|inverter", "solar_inverter", ""),
    (r"solaredge", "solar_inverter", "SolarEdge"),
    (r"enphase|envoy", "solar_inverter", "Enphase"),
    (r"fronius", "solar_inverter", "Fronius"),
    (r"sma[- ]", "solar_inverter", "SMA"),
    (r"huawei.*solar|sun2000", "solar_inverter", "Huawei"),
    (r"growatt", "solar_inverter", "Growatt"),
    (r"hue.*bridge|philips.*hue", "light_bridge", "Philips Hue"),
    (r"ikea.*tradfri|dirigera", "light_bridge", "IKEA"),
    (r"shelly", "smart_switch", "Shelly"),
    (r"tasmota", "smart_switch", "Tasmota"),
    (r"tuya|smartlife", "smart_switch", "Tuya"),
    (r"alarm|ajax|visonic|texecom|dsc|paradox", "alarm_system", ""),
    (r"synology|nas|qnap", "nas", ""),
    (r"printer|brother|canon|epson|hp[\- ]", "printer", ""),
    (r"chromecast|google.*home|google.*nest", "smart_speaker", "Google"),
    (r"amazon|alexa|echo", "smart_speaker", "Amazon"),
    (r"apple.*tv", "media_player", "Apple TV"),
    (r"roku", "media_player", "Roku"),
    (r"nvidia.*shield", "media_player", "NVIDIA Shield"),
    (r"playstation|ps[45]", "game_console", "PlayStation"),
    (r"xbox", "game_console", "Xbox"),
    (r"nintendo|switch", "game_console", "Nintendo"),
    (r"iphone", "smartphone", "iPhone"),
    (r"galaxy|samsung.*phone", "smartphone", "Samsung"),
    (r"mi\s*tv|xiaomi.*tv", "media_player", "Xiaomi TV"),
    (r"xiaomi|redmi|poco", "smartphone", "Xiaomi"),
    (r"pixel|android", "smartphone", "Android"),
    (r"ipad", "tablet", "iPad"),
    (r"macbook|mac[\- ]?pro|imac", "computer", "Apple Mac"),
    (r"windows|desktop|laptop", "computer", ""),
    (r"unifi|ubiquiti|ubnt", "network_device", "UniFi"),
    (r"mikrotik", "network_device", "MikroTik"),
    (r"tp[\- ]?link", "network_device", "TP-Link"),
    (r"netgear", "network_device", "Netgear"),
    (r"bpost|postbox", "smart_mailbox", ""),
]

_VENDOR_DEVICE_MAP: Dict[str, Tuple[str, str]] = {
    # vendor substring → (device_type, model_hint)
    "ring": ("doorbell", "Ring"),
    "eufy": ("doorbell", "Eufy"),
    "nest": ("thermostat", "Nest"),
    "tado": ("thermostat", "tado"),
    "ecobee": ("thermostat", "ecobee"),
    "kieback": ("thermostat", "Kieback&Peter"),
    "honeywell": ("thermostat", "Honeywell"),
    "nefit": ("thermostat", "Nefit/Bosch"),
    "sonos": ("speaker", "Sonos"),
    "philips lighting": ("light_bridge", "Philips Hue"),
    "signify": ("light_bridge", "Philips Hue"),
    "ikea": ("light_bridge", "IKEA"),
    "shelly": ("smart_switch", "Shelly"),
    "tuya": ("smart_switch", "Tuya"),
    "solaredge": ("solar_inverter", "SolarEdge"),
    "enphase": ("solar_inverter", "Enphase"),
    "fronius": ("solar_inverter", "Fronius"),
    "sma solar": ("solar_inverter", "SMA"),
    "huawei": ("solar_inverter", "Huawei"),
    "growatt": ("solar_inverter", "Growatt"),
    "samsung electronics": ("smart_appliance", "Samsung"),
    "lg electronics": ("smart_appliance", "LG"),
    "bsh hausgeräte": ("smart_appliance", "Bosch/Siemens"),
    "bosch": ("smart_appliance", "Bosch"),
    "siemens": ("smart_appliance", "Siemens"),
    "hikvision": ("camera", "Hikvision"),
    "dahua": ("camera", "Dahua"),
    "reolink": ("camera", "Reolink"),
    "ajax systems": ("alarm_system", "Ajax"),
    "raspberry pi": ("single_board_computer", "Raspberry Pi"),
    "synology": ("nas", "Synology"),
    "qnap": ("nas", "QNAP"),
    "brother": ("printer", "Brother"),
    "hp inc": ("printer", "HP"),
    "canon": ("printer", "Canon"),
    "epson": ("printer", "Epson"),
    "avm": ("router", "Fritz!Box"),
    "google": ("smart_speaker", "Google"),
    "amazon": ("smart_speaker", "Amazon"),
    "apple": ("computer", "Apple"),
    "ubiquiti": ("network_device", "UniFi"),
    "tp-link": ("network_device", "TP-Link"),
    "netgear": ("network_device", "Netgear"),
    "asus": ("network_device", "ASUS"),
    "espressif": ("iot_module", "ESP32/ESP8266"),
}

# Port-based device type hints.
_PORT_DEVICE_HINTS: Dict[int, Tuple[str, str]] = {
    554: ("camera", "RTSP camera"),
    9197: ("light_bridge", "Hue Bridge"),
    1400: ("speaker", "Sonos"),
    8123: ("home_automation", "Home Assistant"),
    502: ("solar_inverter", "Modbus device"),
    47808: ("building_automation", "BACnet device"),
    10000: ("solar_inverter", "Enphase Envoy"),
    631: ("printer", "IPP printer"),
    9100: ("printer", "raw print"),
    1883: ("iot_device", "MQTT device"),
}

# Device type display names (for friendly output).
DEVICE_TYPE_LABELS: Dict[str, str] = {
    "unknown": "Unknown Device",
    "router": "Router",
    "thermostat": "Thermostat / Heating",
    "doorbell": "Video Doorbell",
    "camera": "Security Camera",
    "speaker": "Smart Speaker",
    "smart_speaker": "Smart Speaker",
    "washing_machine": "Washing Machine",
    "dryer": "Dryer",
    "smart_appliance": "Smart Appliance",
    "solar_inverter": "Solar Panel Inverter",
    "light_bridge": "Smart Light Bridge",
    "smart_switch": "Smart Switch/Plug",
    "alarm_system": "Alarm System",
    "nas": "Network Storage (NAS)",
    "printer": "Printer",
    "media_player": "Media Player",
    "game_console": "Game Console",
    "smartphone": "Smartphone",
    "tablet": "Tablet",
    "computer": "Computer",
    "network_device": "Network Equipment",
    "single_board_computer": "Single-Board Computer",
    "iot_module": "IoT Module",
    "iot_device": "IoT Device",
    "smart_mailbox": "Smart Mailbox",
    "home_automation": "Home Automation Hub",
    "building_automation": "Building Automation",
}


def is_locally_administered_mac(mac: str) -> bool:
    """Return True if *mac* is a locally administered (randomized) address.

    Modern phones/tablets randomize their MAC, making OUI lookup useless.
    The second hex digit is 2, 6, A, or E for locally administered MACs.
    """
    clean = mac.replace(":", "").replace("-", "").upper()
    if len(clean) < 2:
        return False
    second_nibble = int(clean[1], 16)
    return (second_nibble & 0x02) != 0


# ── Main fingerprint function ────────────────────────────────────────


def fingerprint_device(
    ip: str,
    mac: str,
    vendor: str = "Unknown",
    *,
    profiles: Optional[List[DeviceProfile]] = None,
    probe_http: bool = True,
    probe_mdns: bool = True,
    port_timeout: float = 1.5,
    http_timeout: float = 3.0,
) -> DeviceFingerprint:
    """Collect all available signals for a single device and classify it.

    Args:
        ip: Device IP address.
        mac: Device MAC address.
        vendor: OUI vendor name (already resolved).
        profiles: Optional device profiles for matching.
        probe_http: Whether to try HTTP banner grabbing.
        probe_mdns: Whether to try mDNS hostname resolution.
        port_timeout: Timeout per port probe (seconds).
        http_timeout: Timeout for HTTP requests (seconds).

    Returns:
        A :class:`DeviceFingerprint` with all collected signals and
        the best-guess device type.
    """
    fp = DeviceFingerprint(ip=ip, mac=mac, vendor=vendor)

    # 1. Reverse DNS hostname.
    hostname = resolve_hostname(ip, timeout=2.0)
    fp.hostname = hostname

    # 2. mDNS hostname (if reverse DNS failed).
    if probe_mdns and not hostname:
        mdns_name = mdns_query_hostname(ip, timeout=2.0)
        fp.mdns_name = mdns_name

    # 3. Port probing.
    fp.open_ports = probe_ports(ip, timeout=port_timeout)

    # 4. HTTP banner (if port 80 or 443 or 8080 is open).
    if probe_http:
        for port in (80, 443, 8080, 8443):
            if port in fp.open_ports:
                server, title = grab_http_banner(ip, port, timeout=http_timeout)
                if server or title:
                    fp.http_server = server
                    fp.http_title = title
                    break

    # 5. Classify.
    _classify(fp, profiles or [])

    return fp


def fingerprint_devices(
    devices: List[Tuple[str, str, str]],
    *,
    profiles: Optional[List[DeviceProfile]] = None,
    max_workers: int = 8,
    probe_http: bool = True,
    probe_mdns: bool = True,
) -> List[DeviceFingerprint]:
    """Fingerprint multiple devices in parallel.

    Args:
        devices: List of ``(ip, mac, vendor)`` tuples.
        profiles: Device profiles for matching.
        max_workers: Concurrent fingerprint threads.
        probe_http: Whether to do HTTP banner grabs.
        probe_mdns: Whether to try mDNS.

    Returns:
        List of :class:`DeviceFingerprint` results.
    """
    results: List[DeviceFingerprint] = []
    profs = profiles if profiles is not None else load_profiles()

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {}
        for ip, mac, vendor in devices:
            fut = pool.submit(
                fingerprint_device,
                ip,
                mac,
                vendor,
                profiles=profs,
                probe_http=probe_http,
                probe_mdns=probe_mdns,
            )
            futures[fut] = (ip, mac)

        for fut in as_completed(futures):
            ip, mac = futures[fut]
            try:
                fp = fut.result()
                results.append(fp)
            except Exception as exc:
                logger.warning(
                    "Fingerprint failed for %s (%s): %s", ip, mac, exc,
                )
                results.append(DeviceFingerprint(ip=ip, mac=mac))

    return results


# ── Classification logic ─────────────────────────────────────────────


def _classify(fp: DeviceFingerprint, profiles: List[DeviceProfile]) -> None:
    """Classify the device using all collected signals.

    Sets ``fp.device_type``, ``fp.device_model``, ``fp.friendly_name``,
    and ``fp.confidence`` in-place.
    """
    best_type = "unknown"
    best_model = ""
    best_confidence = 0.0

    # ── Pass 1: match against device profiles ────────────────────
    for profile in profiles:
        score = _match_profile(fp, profile)
        if score > best_confidence:
            best_type = profile.device_type
            best_model = profile.name
            best_confidence = score

    # ── Pass 2: hostname heuristics ──────────────────────────────
    # Strip common router-assigned domain suffixes so that e.g.
    # "Xiaomi-13T-Pro.fritz.box" becomes "Xiaomi-13T-Pro" before
    # matching.  The suffix is the router's domain, not a device hint.
    _stripped_hostname = re.sub(
        r"\.(fritz\.box|home|lan|local|localdomain)$",
        "",
        fp.hostname,
        flags=re.IGNORECASE,
    )
    combined_name = (
        f"{_stripped_hostname} {fp.mdns_name} {fp.http_title}"
    ).lower()
    for pattern, dtype, model in _HOSTNAME_HINTS:
        if re.search(pattern, combined_name, re.IGNORECASE):
            score = 0.7
            if best_confidence < score:
                best_type = dtype
                best_model = model
                best_confidence = score
            break

    # ── Pass 3: vendor-based classification ──────────────────────
    if best_confidence < 0.6:
        vendor_lower = fp.vendor.lower()
        for vendor_key, (dtype, model) in _VENDOR_DEVICE_MAP.items():
            if vendor_key in vendor_lower:
                score = 0.5
                if best_confidence < score:
                    best_type = dtype
                    best_model = model
                    best_confidence = score
                break

    # ── Pass 4: port-based hints ─────────────────────────────────
    if best_confidence < 0.4:
        for port in fp.open_ports:
            if port in _PORT_DEVICE_HINTS:
                dtype, model = _PORT_DEVICE_HINTS[port]
                score = 0.3
                if best_confidence < score:
                    best_type = dtype
                    best_model = model
                    best_confidence = score
                break

    # ── Pass 5: HTTP Server header heuristics ────────────────────
    if best_confidence < 0.5 and fp.http_server:
        server_lower = fp.http_server.lower()
        for pattern, dtype, model in _HOSTNAME_HINTS:
            if re.search(pattern, server_lower, re.IGNORECASE):
                score = 0.45
                if best_confidence < score:
                    best_type = dtype
                    best_model = model
                    best_confidence = score
                break

    # ── Locally administered MAC = likely phone/tablet ───────────
    if best_confidence < 0.3 and is_locally_administered_mac(fp.mac):
        best_type = "smartphone"
        best_model = "Phone/Tablet (randomized MAC)"
        best_confidence = 0.2

    fp.device_type = best_type
    fp.device_model = best_model
    fp.confidence = best_confidence
    fp.friendly_name = _make_friendly_name(fp)


def _match_profile(fp: DeviceFingerprint, profile: DeviceProfile) -> float:
    """Score how well *fp* matches *profile*.  Returns 0.0–1.0."""
    rules = profile.match_rules
    if not rules:
        return 0.0

    total_rules = 0
    matched = 0

    # MAC prefix match.
    if "mac_prefix" in rules:
        total_rules += 1
        prefix = rules["mac_prefix"].upper().replace("-", ":")
        if fp.mac.upper().startswith(prefix):
            matched += 1

    # Vendor substring.
    if "vendor_contains" in rules:
        total_rules += 1
        if rules["vendor_contains"].lower() in fp.vendor.lower():
            matched += 1

    # Hostname substring.
    if "hostname_contains" in rules:
        total_rules += 1
        needle = rules["hostname_contains"].lower()
        haystack = f"{fp.hostname} {fp.mdns_name}".lower()
        if needle in haystack:
            matched += 1

    # Hostname regex.
    if "hostname_regex" in rules:
        total_rules += 1
        haystack = f"{fp.hostname} {fp.mdns_name}"
        if re.search(rules["hostname_regex"], haystack, re.IGNORECASE):
            matched += 1

    # HTTP Server header.
    if "http_server_contains" in rules:
        total_rules += 1
        if rules["http_server_contains"].lower() in fp.http_server.lower():
            matched += 1

    # HTML title.
    if "http_title_contains" in rules:
        total_rules += 1
        if rules["http_title_contains"].lower() in fp.http_title.lower():
            matched += 1

    # mDNS service.
    if "mdns_service" in rules:
        total_rules += 1
        svc = rules["mdns_service"].lower()
        if any(svc in s.lower() for s in fp.mdns_services):
            matched += 1

    # Port open.
    if "port_open" in rules:
        total_rules += 1
        if rules["port_open"] in fp.open_ports:
            matched += 1

    if total_rules == 0:
        return 0.0
    # Weighted: profile matches get a base of 0.6 + up to 0.4 for rule coverage.
    ratio = matched / total_rules
    return 0.6 + (0.4 * ratio) if matched > 0 else 0.0


def _make_friendly_name(fp: DeviceFingerprint) -> str:
    """Generate a friendly display name from the fingerprint."""
    label = DEVICE_TYPE_LABELS.get(fp.device_type, fp.device_type.replace("_", " ").title())

    if fp.device_model:
        return f"{fp.device_model} ({label})"
    if fp.vendor and fp.vendor != "Unknown":
        return f"{fp.vendor} {label}"
    if fp.hostname:
        return f"{fp.hostname} ({label})"
    return label
