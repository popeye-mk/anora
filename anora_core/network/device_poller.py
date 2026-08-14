"""Background network device poller — periodic ARP scans for new devices.

Runs as a daemon thread, scanning the local network at a configurable
interval.  When a previously-unseen MAC address appears, it logs an
audit event and optionally speaks a voice alert.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from typing import Any, Callable, Dict, List, Optional

from anora_core.network.device_inventory import NetworkDevice, arp_scan, resolve_mac_vendor

logger = logging.getLogger(__name__)

# Default path for persisted known-devices file.
_KNOWN_DEVICES_PATH = os.path.normpath(
    os.path.join(
        os.path.dirname(__file__),
        os.pardir,
        os.pardir,
        "data",
        "runtime",
        "network_devices.json",
    )
)


# ── Persistence helpers (shared logic with skills/network_admin.py) ──────

def _load_known_devices(path: str | None = None) -> Dict[str, Dict[str, str]]:
    """Load known devices from the JSON file."""
    filepath = path or _KNOWN_DEVICES_PATH
    if not os.path.isfile(filepath):
        return {}
    try:
        with open(filepath, encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {}
        return data
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("Could not load known devices from %s: %s", filepath, exc)
        return {}


def _save_known_devices(
    devices: Dict[str, Dict[str, str]],
    path: str | None = None,
) -> None:
    """Persist known devices to the JSON file (atomic write)."""
    filepath = path or _KNOWN_DEVICES_PATH
    tmp = filepath + ".tmp"
    try:
        os.makedirs(os.path.dirname(filepath), exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(devices, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, filepath)
    except OSError as exc:
        logger.error("Failed to save known devices to %s: %s", filepath, exc)
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


# ── Single scan pass ─────────────────────────────────────────────────────

def scan_for_new_devices(
    *,
    known_devices_path: str | None = None,
    audit_cb: Optional[Callable[[dict], None]] = None,
    speak_cb: Optional[Callable[[str], None]] = None,
    voice_alert_enabled: bool = True,
) -> List[Dict[str, str]]:
    """Run one ARP scan and report any new (unknown) devices.

    *   Compares scan results against the persisted known-devices file.
    *   Logs an audit event per new device.
    *   Optionally speaks a voice alert for each new device.
    *   Adds newly-discovered devices to the known-devices file.

    Returns a list of dicts for each new device found::

        [{"ip": "192.168.1.50", "mac": "AA:BB:CC:DD:EE:FF", "vendor": "Netgear"}]
    """
    try:
        devices = arp_scan()
    except RuntimeError as exc:
        logger.warning("Network scan failed: %s", exc)
        if audit_cb:
            audit_cb({"type": "network_scan_error", "error": str(exc)})
        return []

    known = _load_known_devices(known_devices_path)
    new_devices: List[Dict[str, str]] = []

    for dev in devices:
        if dev.mac not in known:
            vendor = resolve_mac_vendor(dev.mac)
            new_devices.append({"ip": dev.ip, "mac": dev.mac, "vendor": vendor})
            known[dev.mac] = {"ip": dev.ip, "vendor": vendor}

    if new_devices:
        _save_known_devices(known, known_devices_path)

        for nd in new_devices:
            if audit_cb:
                audit_cb({
                    "type": "network_new_device_detected",
                    "mac": nd["mac"],
                    "ip": nd["ip"],
                    "vendor": nd["vendor"],
                })
            if voice_alert_enabled and speak_cb:
                speak_cb(
                    f"New device detected on the network: "
                    f"{nd['vendor']} at {nd['ip']}."
                )

    if audit_cb:
        audit_cb({
            "type": "network_device_scan_completed",
            "devices_found": len(devices),
            "new_devices": len(new_devices),
        })

    return new_devices


# ── Background poll loop ─────────────────────────────────────────────────

def network_device_poll_loop(
    speaker: Any,
    stop_event: threading.Event,
    *,
    cfg: Optional[dict] = None,
    audit_cb: Optional[Callable[[dict], None]] = None,
    known_devices_path: str | None = None,
) -> None:
    """Main polling loop — scan for new network devices periodically.

    Runs until *stop_event* is set.  Interval is read from
    ``cfg["network_scan_interval_minutes"]`` (default 5).

    Args:
        speaker: Object with a ``.speak(text)`` method for voice alerts.
        stop_event: ``threading.Event`` used to signal graceful shutdown.
        cfg: Configuration dict (usually ``anora.CFG``).  If *None*, the
            interval defaults to 5 minutes.
        audit_cb: Callable accepting an audit-event dict.
        known_devices_path: Override path for the known-devices JSON file.
    """
    _cfg = cfg or {}

    def _get_interval_seconds() -> float:
        minutes = max(1, int(_cfg.get("network_scan_interval_minutes", 5)))
        return float(minutes * 60)

    speak_cb = getattr(speaker, "speak", None) if speaker else None

    while not stop_event.is_set():
        try:
            voice_alert = bool(_cfg.get("network_new_device_voice_alert", True))
            scan_for_new_devices(
                known_devices_path=known_devices_path,
                audit_cb=audit_cb,
                speak_cb=speak_cb,
                voice_alert_enabled=voice_alert,
            )
        except Exception as exc:
            logger.error("Network device poll error: %s", exc)
            if audit_cb:
                try:
                    audit_cb({"type": "network_device_poll_error", "error": str(exc)})
                except Exception:
                    pass

        stop_event.wait(_get_interval_seconds())
