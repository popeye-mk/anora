"""Emergency protocol engine — trigger multi-step emergency responses."""

import json
import logging
import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------

@dataclass
class EmergencyStep:
    """Single step in an emergency protocol."""

    action: str  # "voice_alert", "smart_home", "send_alert", "log_event", "camera_snapshot"
    params: Dict[str, Any] = field(default_factory=dict)


@dataclass
class EmergencyProtocol:
    """Named sequence of emergency steps."""

    name: str
    severity: str  # "critical", "high", "medium", "low"
    steps: List[EmergencyStep] = field(default_factory=list)


# Valid action types for EmergencyStep
VALID_ACTIONS = frozenset(
    {"voice_alert", "smart_home", "send_alert", "log_event", "camera_snapshot"}
)


# ---------------------------------------------------------------------------
# EmergencyManager
# ---------------------------------------------------------------------------

class EmergencyManager:
    """Load protocols from JSON and execute them step-by-step.

    Callbacks are injected so the manager stays decoupled from subsystems:
    * ``speak_cb(message: str) -> None``
    * ``smart_home_cb(action_params: dict) -> None``
    * ``send_alert_cb(event: dict) -> None``
    * ``audit_cb(event: dict) -> None``
    * ``camera_cb(params: dict) -> None``   (optional, Stage F)
    """

    def __init__(
        self,
        protocols_path: str,
        contacts_path: str,
        *,
        speak_cb: Optional[Callable[[str], None]] = None,
        smart_home_cb: Optional[Callable[[dict], None]] = None,
        send_alert_cb: Optional[Callable[[dict], None]] = None,
        audit_cb: Optional[Callable[[dict], None]] = None,
        camera_cb: Optional[Callable[[dict], None]] = None,
    ) -> None:
        self._protocols_path = protocols_path
        self._contacts_path = contacts_path
        self._speak_cb = speak_cb
        self._smart_home_cb = smart_home_cb
        self._send_alert_cb = send_alert_cb
        self._audit_cb = audit_cb
        self._camera_cb = camera_cb

        self._protocols: Dict[str, EmergencyProtocol] = {}
        self._contacts: List[Dict[str, Any]] = []

        self._load_protocols()
        self._load_contacts()

    # ------------------------------------------------------------------
    # Loading helpers
    # ------------------------------------------------------------------

    def _load_protocols(self) -> None:
        """Load protocols from the JSON file on disk."""
        self._protocols = {}
        if not os.path.isfile(self._protocols_path):
            _log.warning("Protocols file not found: %s", self._protocols_path)
            return
        try:
            with open(self._protocols_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            for entry in data.get("protocols", []):
                name = entry.get("name", "")
                severity = entry.get("severity", "medium")
                steps = [
                    EmergencyStep(
                        action=s.get("action", ""),
                        params=s.get("params", {}),
                    )
                    for s in entry.get("steps", [])
                ]
                self._protocols[name] = EmergencyProtocol(
                    name=name, severity=severity, steps=steps
                )
        except (json.JSONDecodeError, OSError) as exc:
            _log.error("Failed to load protocols: %s", exc)

    def _load_contacts(self) -> None:
        """Load emergency contacts from the JSON file on disk."""
        self._contacts = []
        if not os.path.isfile(self._contacts_path):
            _log.warning("Contacts file not found: %s", self._contacts_path)
            return
        try:
            with open(self._contacts_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            self._contacts = list(data.get("contacts", []))
        except (json.JSONDecodeError, OSError) as exc:
            _log.error("Failed to load contacts: %s", exc)

    def reload(self) -> None:
        """Re-read protocols and contacts from disk."""
        self._load_protocols()
        self._load_contacts()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Contact management
    # ------------------------------------------------------------------

    def _save_contacts(self) -> None:
        """Persist current contacts list to disk."""
        data = {"contacts": self._contacts}
        with open(self._contacts_path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)

    def add_contact(
        self, name: str, email: str, phone: str = "", relationship: str = ""
    ) -> Dict[str, Any]:
        """Add an emergency contact.  Rejects duplicate names (case-insensitive)."""
        name_lower = name.strip().lower()
        for c in self._contacts:
            if c.get("name", "").lower() == name_lower:
                return {"ok": False, "error": f"Contact already exists: {name}"}
        contact: Dict[str, str] = {
            "name": name.strip(),
            "email": email.strip(),
            "phone": phone.strip(),
            "relationship": relationship.strip(),
        }
        self._contacts.append(contact)
        self._save_contacts()
        return {"ok": True, "contact": contact}

    def remove_contact(self, name: str) -> Dict[str, Any]:
        """Remove an emergency contact by name (case-insensitive)."""
        name_lower = name.strip().lower()
        for i, c in enumerate(self._contacts):
            if c.get("name", "").lower() == name_lower:
                removed = self._contacts.pop(i)
                self._save_contacts()
                return {"ok": True, "removed": removed}
        return {"ok": False, "error": f"Contact not found: {name}"}

    def list_contacts(self) -> List[Dict[str, Any]]:
        """Return all emergency contacts."""
        return list(self._contacts)

    # ------------------------------------------------------------------
    # Protocol queries
    # ------------------------------------------------------------------

    def list_protocols(self) -> List[str]:
        """Return the names of all loaded protocols."""
        return list(self._protocols.keys())

    def get_protocol(self, name: str) -> Optional[EmergencyProtocol]:
        """Return a protocol by name, or ``None``."""
        return self._protocols.get(name)

    def trigger(self, protocol_name: str) -> Dict[str, Any]:
        """Execute every step of *protocol_name* in order.

        Returns a result dict::

            {"ok": True, "protocol": "gas_leak", "steps_executed": 4}

        Or on error::

            {"ok": False, "error": "Unknown protocol: xyz"}
        """
        protocol = self._protocols.get(protocol_name)
        if protocol is None:
            return {"ok": False, "error": f"Unknown protocol: {protocol_name}"}

        if not protocol.steps:
            return {
                "ok": True,
                "protocol": protocol_name,
                "steps_executed": 0,
                "note": "Protocol has no steps.",
            }

        executed = 0
        errors: List[str] = []
        for step in protocol.steps:
            try:
                self._execute_step(step, protocol)
                executed += 1
            except Exception as exc:  # noqa: BLE001
                msg = f"Step {step.action} failed: {exc}"
                _log.error(msg)
                errors.append(msg)
                executed += 1  # count attempted

        result: Dict[str, Any] = {
            "ok": len(errors) == 0,
            "protocol": protocol_name,
            "steps_executed": executed,
        }
        if errors:
            result["errors"] = errors
        return result

    # ------------------------------------------------------------------
    # Step dispatch
    # ------------------------------------------------------------------

    def _execute_step(self, step: EmergencyStep, protocol: EmergencyProtocol) -> None:
        action = step.action

        if action == "voice_alert":
            self._do_voice_alert(step.params)
        elif action == "smart_home":
            self._do_smart_home(step.params)
        elif action == "send_alert":
            self._do_send_alert(step.params, protocol)
        elif action == "log_event":
            self._do_log_event(step.params, protocol)
        elif action == "camera_snapshot":
            self._do_camera_snapshot(step.params)
        else:
            _log.warning("Unknown action type: %s", action)

    def _do_voice_alert(self, params: dict) -> None:
        message = params.get("message", "Emergency alert!")
        if self._speak_cb:
            self._speak_cb(message)
        else:
            _log.warning("voice_alert: no speak callback configured")

    def _do_smart_home(self, params: dict) -> None:
        if self._smart_home_cb:
            self._smart_home_cb(params)
        else:
            _log.warning("smart_home: no smart-home callback configured")

    def _do_send_alert(self, params: dict, protocol: EmergencyProtocol) -> None:
        if not self._contacts:
            _log.warning("send_alert: no emergency contacts configured — alert has no recipients")
        if self._send_alert_cb:
            event = {
                "type": "emergency_alert",
                "protocol": protocol.name,
                "severity": protocol.severity,
                "contacts": self._contacts,
                **params,
            }
            self._send_alert_cb(event)
        else:
            _log.warning("send_alert: no alert callback configured")

    def _do_log_event(self, params: dict, protocol: EmergencyProtocol) -> None:
        event = {
            "type": "emergency_log",
            "protocol": protocol.name,
            "severity": protocol.severity,
            **params,
        }
        if self._audit_cb:
            self._audit_cb(event)
        else:
            _log.warning("log_event: no audit callback configured")

    def _do_camera_snapshot(self, params: dict) -> None:
        if self._camera_cb:
            self._camera_cb(params)
        else:
            _log.info("camera_snapshot: camera manager not available (Stage F)")
