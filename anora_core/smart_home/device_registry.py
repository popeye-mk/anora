"""Device registry for Anora smart-home integration.

Tracks every known smart-home device (HA, MQTT, HTTP) with room
assignments and friendly names.  Persists to JSON via atomic writes.
"""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from anora_core.utils import load_json, save_json

logger = logging.getLogger(__name__)

VALID_PROTOCOLS = ("ha", "mqtt", "http")


@dataclass
class Device:
    """Single smart-home device entry."""

    device_id: str
    name: str
    type: str  # e.g. "light", "switch", "sensor", "lock", "thermostat"
    protocol: str  # "ha", "mqtt", "http"
    room: str  # e.g. "living_room", "bedroom"
    extra: Dict[str, Any] = field(default_factory=dict)


class DeviceRegistry:
    """In-memory registry backed by a JSON file.

    Args:
        filepath: Path (relative to data dir or absolute) to the
            JSON persistence file, e.g.
            ``"data/runtime/device_registry.json"``.
    """

    def __init__(self, filepath: str) -> None:
        self._filepath = filepath
        self._devices: Dict[str, Device] = {}
        self._load()

    # ── public API ────────────────────────────────────────────────

    def register(
        self,
        device_id: str,
        name: str,
        type: str,
        protocol: str,
        room: str,
        *,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Device:
        """Add or update a device in the registry and persist.

        Raises:
            ValueError: If *protocol* is not one of ``VALID_PROTOCOLS``.
        """
        if protocol not in VALID_PROTOCOLS:
            raise ValueError(
                f"Invalid protocol {protocol!r}; "
                f"must be one of {VALID_PROTOCOLS}"
            )
        dev = Device(
            device_id=device_id,
            name=name,
            type=type,
            protocol=protocol,
            room=room,
            extra=extra or {},
        )
        self._devices[device_id] = dev
        self._save()
        logger.info("Registered device %s (%s) in %s", device_id, name, room)
        return dev

    def get(self, device_id: str) -> Optional[Device]:
        """Return a single device by its ID, or ``None``."""
        return self._devices.get(device_id)

    def get_by_name(self, name: str) -> List[Device]:
        """Return all devices whose name matches (case-insensitive)."""
        lower = name.lower()
        return [d for d in self._devices.values() if d.name.lower() == lower]

    def get_by_room(self, room: str) -> List[Device]:
        """Return all devices assigned to *room* (case-insensitive)."""
        lower = room.lower()
        return [d for d in self._devices.values() if d.room.lower() == lower]

    def get_by_protocol(self, protocol: str) -> List[Device]:
        """Return all devices using *protocol* (case-insensitive)."""
        lower = protocol.lower()
        return [d for d in self._devices.values() if d.protocol.lower() == lower]

    def list_all(self) -> List[Device]:
        """Return every registered device."""
        return list(self._devices.values())

    def remove(self, device_id: str) -> bool:
        """Remove a device. Returns ``True`` if it existed."""
        if device_id in self._devices:
            del self._devices[device_id]
            self._save()
            logger.info("Removed device %s", device_id)
            return True
        return False

    # ── persistence ───────────────────────────────────────────────

    def _load(self) -> None:
        raw: Dict[str, Any] = load_json(self._filepath, {})
        for did, entry in raw.items():
            try:
                self._devices[did] = Device(
                    device_id=entry.get("device_id", did),
                    name=entry["name"],
                    type=entry["type"],
                    protocol=entry["protocol"],
                    room=entry["room"],
                    extra=entry.get("extra", {}),
                )
            except (KeyError, TypeError) as exc:
                logger.warning("Skipping corrupt device entry %s: %s", did, exc)

    def _save(self) -> None:
        data = {did: asdict(dev) for did, dev in self._devices.items()}
        save_json(self._filepath, data)
