"""Smart-home skills: lights on/off, temperature control, device status."""

from __future__ import annotations

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def _get_ha_client():
    """Build an HAClient from current config, or return ``None``."""
    rt = _rt()
    url = rt.CFG.get("home_assistant_url", "")
    token = rt.CFG.get("ha_token", "")
    if not url or not token:
        return None
    from anora_core.smart_home.ha_client import HAClient
    return HAClient(url, token)


def _get_mqtt_client():
    """Build an MQTTClient from current config, or return ``None``."""
    rt = _rt()
    host = rt.CFG.get("mqtt_broker_host", "")
    if not host:
        return None
    port = int(rt.CFG.get("mqtt_broker_port", 1883))
    username = rt.CFG.get("mqtt_username")
    password = rt.CFG.get("mqtt_password")
    from anora_core.smart_home.mqtt_client import MQTTClient
    return MQTTClient(host, port, username=username, password=password)


def _get_client_for_device(device):
    """Return the appropriate client for *device* based on its protocol.

    Returns ``(client, error_message)`` — *client* is ``None`` when the
    protocol's backend is not configured.
    """
    proto = device.protocol.lower()
    if proto == "ha":
        client = _get_ha_client()
        if client is None:
            return None, (
                "Smart home is not connected. "
                "Please configure Home Assistant to control devices."
            )
        return client, None
    if proto == "mqtt":
        client = _get_mqtt_client()
        if client is None:
            return None, (
                "Smart home is not connected. "
                "Please configure the MQTT broker to control devices."
            )
        return client, None
    if proto == "http":
        return None, (
            f"HTTP protocol for {device.name} is not yet supported."
        )
    return None, f"Unknown protocol {device.protocol!r} on device {device.name}."


def _get_device_registry():
    """Return a DeviceRegistry backed by the default data file."""
    from anora_core.smart_home.device_registry import DeviceRegistry
    return DeviceRegistry("data/runtime/device_registry.json")


def _resolve_device(name: str):
    """Find a device by friendly name in the registry.

    Returns the first matching ``Device`` or ``None``.
    """
    registry = _get_device_registry()
    matches = registry.get_by_name(name)
    return matches[0] if matches else None


def _extract_device_name(args: str) -> str:
    """Strip common filler words to isolate the device name."""
    text = (args or "").strip()
    for prefix in (
        "turn on the ", "turn on ", "turn off the ", "turn off ",
        "zet de ", "zet het ", "zet ", "doe de ", "doe het ", "doe ",
        "allume le ", "allume la ", "allume les ", "allume l'", "allume ",
        "éteins le ", "éteins la ", "éteins les ", "éteins l'", "éteins ",
        "eteins le ", "eteins la ", "eteins les ", "eteins l'", "eteins ",
    ):
        lower = text.lower()
        if lower.startswith(prefix):
            text = text[len(prefix):]
            break
    # Strip French "du/de la/de l'/des" after room-related verbs
    # e.g. "lumières du salon" → "salon"
    import re as _re
    text = _re.sub(
        r"^(?:lumi[e\xe8]res?|lampes?)\s+(?:du|de\s+la|de\s+l['\u2019]|des)\s+",
        "", text, flags=_re.IGNORECASE,
    )
    # Strip Dutch "van de/van het" similarly
    text = _re.sub(
        r"^(?:lichten?|lampen?)\s+(?:van\s+de|van\s+het|in\s+de|in\s+het)\s+",
        "", text, flags=_re.IGNORECASE,
    )
    return text.strip()


def _extract_temperature(args: str):
    """Parse a target temperature from natural-language input.

    Returns ``(device_name, temperature_float)`` or ``(None, None)``.
    """
    text = (args or "").strip()
    # Strip leading verbs / filler
    for prefix in (
        "set the ", "set ",
        "zet de ", "zet het ", "zet ",
        "règle le ", "règle la ", "règle ",
        "regle le ", "regle la ", "regle ",
    ):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break

    # Pattern: "{device} to {N}" / "{device} op {N}" / "{device} à {N}"
    m = re.search(r'(.+?)\s+(?:to|op|à|a|auf)\s+(\d+(?:\.\d+)?)', text, re.IGNORECASE)
    if m:
        return m.group(1).strip(), float(m.group(2))

    # Fallback: just a bare number at the end
    m = re.search(r'(.+?)\s+(\d+(?:\.\d+)?)\s*°?\s*$', text)
    if m:
        return m.group(1).strip(), float(m.group(2))

    return None, None


def _extract_status_device(args: str) -> str:
    """Extract device name from a status query."""
    text = (args or "").strip()
    for prefix in (
        "is the ",
        "is de ", "is het ", "staat de ", "staat het ",
        "est-ce que le ", "est-ce que la ", "est-ce que l'",
        "is ",
        "le ", "la ", "l'",
    ):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    # Strip trailing "on?", "off?", "aan?", "uit?", "allumé?", etc.
    text = re.sub(
        r'\s+(?:on|off|aan|uit|allumé|allume|éteint|eteint)\s*\??\s*$',
        '', text, flags=re.IGNORECASE,
    )
    return text.strip().rstrip('?')


# ---------------------------------------------------------------------------
# Skill implementations
# ---------------------------------------------------------------------------

def skill_lights_on(args, speaker):
    """Turn on a light device via Home Assistant or MQTT."""
    del speaker
    rt = _rt()
    device_name = _extract_device_name(args)
    if not device_name:
        return rt.CommandResult(False, "Which device should I turn on?")

    device = _resolve_device(device_name)
    if device is None:
        return rt.CommandResult(
            False,
            f"I don't know a device called \"{device_name}\". "
            "You can register it with 'add device'.",
        )

    client, err = _get_client_for_device(device)
    if client is None:
        return rt.CommandResult(False, err)

    entity_id = device.extra.get("entity_id", device.device_id)

    try:
        if device.protocol == "mqtt":
            topic = device.extra.get("command_topic", f"{entity_id}/set")
            client.publish(topic, device.extra.get("on_payload", "ON"))
        else:
            domain = device.type if device.type in ("light", "switch", "fan") else "light"
            client.call_service(domain, "turn_on", entity_id)
        logger.info("Turned on %s (%s) via %s", device.name, entity_id, device.protocol)
        return rt.CommandResult(True, f"Turned on {device.name}.")
    except Exception as exc:
        logger.error("Failed to turn on %s: %s", device.name, exc)
        return rt.CommandResult(
            False, f"Could not reach Home Assistant to turn on {device.name}."
        )


def skill_lights_off(args, speaker):
    """Turn off a light device via Home Assistant or MQTT."""
    del speaker
    rt = _rt()
    device_name = _extract_device_name(args)
    if not device_name:
        return rt.CommandResult(False, "Which device should I turn off?")

    device = _resolve_device(device_name)
    if device is None:
        return rt.CommandResult(
            False,
            f"I don't know a device called \"{device_name}\". "
            "You can register it with 'add device'.",
        )

    client, err = _get_client_for_device(device)
    if client is None:
        return rt.CommandResult(False, err)

    entity_id = device.extra.get("entity_id", device.device_id)

    try:
        if device.protocol == "mqtt":
            topic = device.extra.get("command_topic", f"{entity_id}/set")
            client.publish(topic, device.extra.get("off_payload", "OFF"))
        else:
            domain = device.type if device.type in ("light", "switch", "fan") else "light"
            client.call_service(domain, "turn_off", entity_id)
        logger.info("Turned off %s (%s) via %s", device.name, entity_id, device.protocol)
        return rt.CommandResult(True, f"Turned off {device.name}.")
    except Exception as exc:
        logger.error("Failed to turn off %s: %s", device.name, exc)
        return rt.CommandResult(
            False, f"Could not reach Home Assistant to turn off {device.name}."
        )


def skill_set_temperature(args, speaker):
    """Set a thermostat / climate device to a target temperature."""
    del speaker
    rt = _rt()
    device_name, temp = _extract_temperature(args)
    if device_name is None or temp is None:
        return rt.CommandResult(
            False,
            "Please specify a device and temperature, "
            'e.g. "set thermostat to 21".',
        )

    device = _resolve_device(device_name)
    if device is None:
        return rt.CommandResult(
            False,
            f'I don\'t know a device called "{device_name}". '
            "You can register it with 'add device'.",
        )

    client, err = _get_client_for_device(device)
    if client is None:
        return rt.CommandResult(False, err)

    entity_id = device.extra.get("entity_id", device.device_id)

    try:
        if device.protocol == "mqtt":
            topic = device.extra.get("command_topic", f"{entity_id}/set")
            client.publish(topic, str(temp))
        else:
            domain = "climate" if device.type in ("climate", "thermostat") else device.type
            client.call_service(
                domain, "set_temperature", entity_id,
                data={"temperature": temp},
            )
        logger.info("Set %s (%s) to %.1f° via %s", device.name, entity_id, temp, device.protocol)
        return rt.CommandResult(True, f"Set {device.name} to {temp:.0f}°.")
    except Exception as exc:
        logger.error("Failed to set temperature on %s: %s", device.name, exc)
        return rt.CommandResult(
            False,
            f"Could not reach Home Assistant to set {device.name} temperature.",
        )


def skill_device_status(args, speaker):
    """Check whether a device is on or off via Home Assistant."""
    del speaker
    rt = _rt()
    device_name = _extract_status_device(args)
    if not device_name:
        return rt.CommandResult(False, "Which device should I check?")

    device = _resolve_device(device_name)
    if device is None:
        return rt.CommandResult(
            False,
            f'I don\'t know a device called "{device_name}". '
            "You can register it with 'add device'.",
        )

    if device.protocol == "mqtt":
        # MQTT devices don't support synchronous state queries the same way.
        # If a status_topic is configured, we note it; otherwise best-effort.
        status_topic = device.extra.get("status_topic")
        if status_topic:
            return rt.CommandResult(
                True,
                f"{device.name} is an MQTT device. "
                f"Subscribe to '{status_topic}' for live state.",
            )
        return rt.CommandResult(
            True,
            f"{device.name} is an MQTT device. "
            "No status topic configured — check device directly.",
        )

    client, err = _get_client_for_device(device)
    if client is None:
        return rt.CommandResult(False, err)

    entity_id = device.extra.get("entity_id", device.device_id)

    try:
        states = client.get_states()
        for entity in states:
            if entity.entity_id == entity_id:
                state = entity.state
                attrs = entity.attributes
                # Build a human-friendly status line
                parts = [f"{device.name} is {state}"]
                if "temperature" in attrs:
                    parts.append(f"temperature {attrs['temperature']}°")
                if "brightness" in attrs:
                    pct = round(attrs["brightness"] / 255 * 100)
                    parts.append(f"brightness {pct}%")
                return rt.CommandResult(True, ", ".join(parts) + ".")
        return rt.CommandResult(
            False,
            f"Could not find {device.name} in Home Assistant.",
        )
    except Exception as exc:
        logger.error("Failed to get status for %s: %s", device.name, exc)
        return rt.CommandResult(
            False,
            f"Could not reach Home Assistant to check {device.name}.",
        )


# ---------------------------------------------------------------------------
# Wake-on-LAN skill (H1.1)
# ---------------------------------------------------------------------------

def skill_wol(args, speaker):
    """Wake a device on the local network via Wake-on-LAN magic packet."""
    del speaker
    rt = _rt()
    from anora_core.network.wol import send_wol

    device_name = (args or "").strip().lower()
    if not device_name:
        return rt.CommandResult(False, "Which device should I wake up? e.g. 'wake up desktop'.")

    # Strip common filler
    for prefix in (
        "wake up ", "wake ", "turn on my ", "turn on the ", "turn on ",
        "start ", "start my ", "start the ",
        "zet aan ", "start mijn ", "maak wakker ",
        "réveille ", "démarre ", "allume ",
    ):
        if device_name.startswith(prefix):
            device_name = device_name[len(prefix):]
            break

    device_name = device_name.strip().rstrip(".")

    # Look up in config
    wol_devices = rt.CFG.get("wol_devices", [])
    target = None
    for dev in wol_devices:
        if dev.get("name", "").lower() == device_name:
            target = dev
            break

    if target is None:
        if wol_devices:
            names = ", ".join(d.get("name", "?") for d in wol_devices)
            return rt.CommandResult(
                False,
                f"I don't have a WOL device called \"{device_name}\". "
                f"Available: {names}. Configure in anora_config.json → wol_devices.",
            )
        return rt.CommandResult(
            False,
            "No Wake-on-LAN devices configured. "
            "Add them to anora_config.json → wol_devices: "
            '[{"name": "desktop", "mac": "AA:BB:CC:DD:EE:FF"}].',
        )

    mac = target.get("mac", "")
    broadcast = target.get("broadcast", "255.255.255.255")

    try:
        ok = send_wol(mac, broadcast=broadcast)
        if ok:
            return rt.CommandResult(
                True,
                f"Wake-on-LAN magic packet sent to {target['name']} ({mac}). "
                "The device should start in a few seconds.",
            )
        return rt.CommandResult(False, f"Failed to send WOL packet to {target['name']}.")
    except ValueError as exc:
        return rt.CommandResult(False, str(exc))
    except Exception as exc:
        logger.error("WOL error: %s", exc)
        return rt.CommandResult(False, f"Error sending WOL packet: {exc}")


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "lights_on",
        "fn": skill_lights_on,
        "aliases": [
            "turn on", "turn on the", "switch on",
            # Dutch
            "zet aan", "doe aan", "zet de lamp aan", "licht aan",
            # French
            "allume", "allumer",
        ],
    },
    {
        "name": "lights_off",
        "fn": skill_lights_off,
        "aliases": [
            "turn off", "turn off the", "switch off",
            # Dutch
            "zet uit", "doe uit", "zet de lamp uit", "licht uit",
            # French
            "éteins", "éteindre", "eteins",
        ],
    },
    {
        "name": "set_temperature",
        "fn": skill_set_temperature,
        "aliases": [
            "set thermostat", "set temperature", "thermostat to",
            "set the thermostat", "set the temperature",
            # Dutch
            "zet thermostaat", "thermostaat op", "temperatuur op",
            "zet de thermostaat", "zet de temperatuur",
            # French
            "règle le thermostat", "thermostat à", "température à",
            "regle le thermostat",
        ],
    },
    {
        "name": "device_status",
        "fn": skill_device_status,
        "aliases": [
            "is the light on", "is the heater on",
            "is the thermostat on", "is the door locked",
            "is it on or off",
            "device status", "check device",
            "is it off",
            "what devices are connected",
            "list connected devices", "list devices",
            # Dutch
            "staat de", "is de", "is het",
            "welke apparaten zijn verbonden", "toon mijn apparaten",
            # French
            "est-ce que le", "est-ce que la",
            "quels appareils sont connectés",
            # NOTE: "show my devices" removed (kept in show_device_types to resolve collision)
        ],
    },
    {
        "name": "wol",
        "fn": skill_wol,
        "aliases": [
            "wake on lan", "wake up", "wake up my",
            "turn on my desktop", "turn on my pc", "turn on my computer",
            "wake my desktop", "wake my pc", "wake my computer",
            "wake desktop", "wake pc", "wake computer",
            "start my desktop", "start my pc", "start my computer",
            # Dutch
            "maak wakker", "start mijn desktop", "start mijn pc",
            "zet mijn desktop aan", "zet mijn pc aan",
            "zet mijn computer aan",
            # French
            "réveille", "démarre mon pc", "démarre mon ordinateur",
            "allume mon pc", "allume mon ordinateur",
        ],
    },
]
