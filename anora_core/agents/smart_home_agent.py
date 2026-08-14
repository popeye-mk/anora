"""
Smart-home domain agent — wraps ``anora_core.smart_home`` for the coordinator.

Responsibilities:
- Device control (on/off, set temperature, lock/unlock)
- Device status queries
- Routine management (create, run, list, delete)
- Device registry lookups

The agent does **not** own the background device-poll loop or voice
interactions — those remain in the runtime layer.  This class is a thin
orchestration wrapper that the coordinator can dispatch to when a query
involves smart-home or IoT actions.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from anora_core.agents.base import AgentCapability, AgentContract
from anora_core.agents.types import AgentContext, AgentResult, AgentStatus

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lazy imports — keep startup cost low
# ---------------------------------------------------------------------------

_smart_home_loaded = False


def _ensure_smart_home():
    global _smart_home_loaded
    if _smart_home_loaded:
        return
    import anora_core.smart_home  # noqa: F401
    _smart_home_loaded = True


# ---------------------------------------------------------------------------
# Plan keys
# ---------------------------------------------------------------------------

_PLAN_DEVICE_ON = "device_on"
_PLAN_DEVICE_OFF = "device_off"
_PLAN_DEVICE_STATUS = "device_status"
_PLAN_SET_TEMP = "set_temperature"
_PLAN_LOCK = "lock"
_PLAN_UNLOCK = "unlock"
_PLAN_ROUTINE_RUN = "routine_run"
_PLAN_ROUTINE_CREATE = "routine_create"
_PLAN_ROUTINE_LIST = "routine_list"
_PLAN_ROUTINE_DELETE = "routine_delete"
_PLAN_DEVICE_LIST = "device_list"


# ---------------------------------------------------------------------------
# Keyword heuristics for can_handle
# ---------------------------------------------------------------------------

_SMART_HOME_KEYWORDS = (
    # English
    "turn on", "turn off", "switch on", "switch off",
    "lights on", "lights off", "light on", "light off",
    "set temperature", "set thermostat", "thermostat",
    "lock", "unlock", "lock the", "unlock the",
    "device", "devices", "smart home",
    "routine", "routines", "run routine", "create routine",
    "list routines", "delete routine", "scene",
    "is the", "status of",
    # Dutch
    "zet aan", "zet uit", "schakel aan", "schakel uit",
    "lichten aan", "lichten uit", "licht aan", "licht uit",
    "stel temperatuur", "thermostaat",
    "slot", "ontgrendel", "vergrendel",
    "apparaat", "apparaten", "slim huis",
    "routine", "routines",
    # French
    "allume", "éteins", "allumer", "éteindre",
    "lumière", "lumières",
    "température", "thermostat",
    "verrouille", "déverrouille",
    "appareil", "appareils", "maison intelligente",
)

# Prefixes that belong to other domains — smart home should not grab them.
_REJECT_PREFIXES = (
    "remember ", "recall ", "forget ",
    "add task", "add note", "set reminder", "remind me",
    "search the web", "google ",
    "what is ", "who is ", "tell me about",
    "how do ", "explain ",
    "play ", "navigate to",
    "block ", "unblock ",
    # Anti-collision: Workflow domain — tasks, reminders, notes
    "new task", "create task", "my tasks", "todo", "to-do",
    "delete task", "mark done", "task done",
    "show reminders", "my reminders", "delete reminder",
    "add note", "save note", "delete note", "search note",
    "voeg taak toe", "nieuwe taak", "mijn taken",
    "ajouter tâche", "nouvelle tâche",
    # Anti-collision: Care domain — medication, family
    "medication", "medicijn", "médicament",
    "took my pills", "pills taken",
    "shopping list", "boodschappenlijst", "liste de courses",
)


class SmartHomeAgent(AgentContract):
    """Domain agent wrapping the smart-home subsystem (devices, routines).

    Parameters
    ----------
    cfg : dict
        Global Anora runtime configuration dict.
    audit_fn : callable
        ``audit(event, **kw)`` for audit logging.
    device_control_fn : callable, optional
        ``(device_name, action, data) -> str`` — control a device.
    device_status_fn : callable, optional
        ``(device_name) -> str`` — query device status.
    device_list_fn : callable, optional
        ``() -> list[dict]`` — list all registered devices.
    routine_run_fn : callable, optional
        ``(routine_name) -> str`` — execute a routine.
    routine_create_fn : callable, optional
        ``(name, steps) -> str`` — create a new routine.
    routine_list_fn : callable, optional
        ``() -> list[dict]`` — list all routines.
    routine_delete_fn : callable, optional
        ``(name) -> str`` — delete a routine.
    """

    def __init__(
        self,
        cfg: dict,
        audit_fn: Callable,
        device_control_fn: Optional[Callable] = None,
        device_status_fn: Optional[Callable] = None,
        device_list_fn: Optional[Callable] = None,
        routine_run_fn: Optional[Callable] = None,
        routine_create_fn: Optional[Callable] = None,
        routine_list_fn: Optional[Callable] = None,
        routine_delete_fn: Optional[Callable] = None,
    ):
        self._cfg = cfg
        self._audit_fn = audit_fn
        self._device_control_fn = device_control_fn
        self._device_status_fn = device_status_fn
        self._device_list_fn = device_list_fn
        self._routine_run_fn = routine_run_fn
        self._routine_create_fn = routine_create_fn
        self._routine_list_fn = routine_list_fn
        self._routine_delete_fn = routine_delete_fn

    # ------------------------------------------------------------------
    # AgentContract metadata
    # ------------------------------------------------------------------

    @property
    def name(self) -> str:
        return "smart_home"

    @property
    def capability(self) -> AgentCapability:
        return AgentCapability(domains=("smart_home", "devices", "routines"), priority=8)

    # ------------------------------------------------------------------
    # Lifecycle: can_handle
    # ------------------------------------------------------------------

    def can_handle(self, ctx: AgentContext) -> bool:
        text = ctx.user_text.strip()
        if not text:
            return False
        lower = text.lower()

        # Fast reject: prefixes owned by other domains
        for prefix in _REJECT_PREFIXES:
            if lower.startswith(prefix):
                return False

        # Accept if any smart-home keyword matches
        for kw in _SMART_HOME_KEYWORDS:
            if kw in lower:
                return True

        return False

    # ------------------------------------------------------------------
    # Lifecycle: plan
    # ------------------------------------------------------------------

    def plan(self, ctx: AgentContext) -> Optional[Dict[str, Any]]:
        _ensure_smart_home()
        text = ctx.user_text.strip()
        lower = text.lower()
        plan: Dict[str, Any] = {}

        # Device on/off
        if any(kw in lower for kw in ("turn on", "switch on", "zet aan",
                                       "schakel aan", "allume", "allumer",
                                       "lights on", "light on",
                                       "lichten aan", "licht aan")):
            plan[_PLAN_DEVICE_ON] = True
        elif any(kw in lower for kw in ("turn off", "switch off", "zet uit",
                                         "schakel uit", "éteins", "éteindre",
                                         "lights off", "light off",
                                         "lichten uit", "licht uit")):
            plan[_PLAN_DEVICE_OFF] = True

        # Temperature
        if any(kw in lower for kw in ("set temperature", "set thermostat",
                                       "thermostat", "stel temperatuur",
                                       "température")):
            plan[_PLAN_SET_TEMP] = True

        # Lock/unlock
        if any(kw in lower for kw in ("unlock", "ontgrendel", "déverrouille")):
            plan[_PLAN_UNLOCK] = True
        elif any(kw in lower for kw in ("lock", "vergrendel", "verrouille")):
            plan[_PLAN_LOCK] = True

        # Routines
        if any(kw in lower for kw in ("run routine", "execute routine",
                                       "start routine")):
            plan[_PLAN_ROUTINE_RUN] = True
        elif any(kw in lower for kw in ("create routine", "new routine",
                                         "add routine")):
            plan[_PLAN_ROUTINE_CREATE] = True
        elif any(kw in lower for kw in ("list routine", "list routines",
                                         "show routine", "show routines",
                                         "my routines")):
            plan[_PLAN_ROUTINE_LIST] = True
        elif any(kw in lower for kw in ("delete routine", "remove routine")):
            plan[_PLAN_ROUTINE_DELETE] = True

        # Device listing / status
        if any(kw in lower for kw in ("list device", "list devices",
                                       "show devices", "my devices",
                                       "all devices")):
            plan[_PLAN_DEVICE_LIST] = True
        elif any(kw in lower for kw in ("is the", "status of",
                                         "is my")):
            plan[_PLAN_DEVICE_STATUS] = True

        return plan if plan else None

    # ------------------------------------------------------------------
    # Lifecycle: execute
    # ------------------------------------------------------------------

    def execute(self, ctx: AgentContext,
                plan: Optional[Dict[str, Any]] = None) -> AgentResult:
        if not plan:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No actionable smart-home request identified.",
                confidence=0.0,
            )

        text = ctx.user_text.strip()
        results: List[str] = []
        sources: List[str] = []

        # --- Device on ---
        if plan.get(_PLAN_DEVICE_ON):
            if self._device_control_fn:
                try:
                    msg = self._device_control_fn(text, "on", {})
                    results.append(msg or "Device turned on.")
                    sources.append("smart-home-control")
                except Exception as exc:
                    _log.warning("Device control (on) failed: %s", exc)
                    results.append(f"Failed to turn on device: {exc}")
            else:
                results.append("Device control is not configured.")

        # --- Device off ---
        if plan.get(_PLAN_DEVICE_OFF):
            if self._device_control_fn:
                try:
                    msg = self._device_control_fn(text, "off", {})
                    results.append(msg or "Device turned off.")
                    sources.append("smart-home-control")
                except Exception as exc:
                    _log.warning("Device control (off) failed: %s", exc)
                    results.append(f"Failed to turn off device: {exc}")
            else:
                results.append("Device control is not configured.")

        # --- Set temperature ---
        if plan.get(_PLAN_SET_TEMP):
            if self._device_control_fn:
                try:
                    msg = self._device_control_fn(text, "set_temperature", {})
                    results.append(msg or "Temperature set.")
                    sources.append("smart-home-control")
                except Exception as exc:
                    _log.warning("Set temperature failed: %s", exc)
                    results.append(f"Failed to set temperature: {exc}")
            else:
                results.append("Device control is not configured.")

        # --- Lock ---
        if plan.get(_PLAN_LOCK):
            if self._device_control_fn:
                try:
                    msg = self._device_control_fn(text, "lock", {})
                    results.append(msg or "Device locked.")
                    sources.append("smart-home-control")
                except Exception as exc:
                    _log.warning("Lock failed: %s", exc)
                    results.append(f"Failed to lock: {exc}")
            else:
                results.append("Device control is not configured.")

        # --- Unlock ---
        if plan.get(_PLAN_UNLOCK):
            if self._device_control_fn:
                try:
                    msg = self._device_control_fn(text, "unlock", {})
                    results.append(msg or "Device unlocked.")
                    sources.append("smart-home-control")
                except Exception as exc:
                    _log.warning("Unlock failed: %s", exc)
                    results.append(f"Failed to unlock: {exc}")
            else:
                results.append("Device control is not configured.")

        # --- Routine run ---
        if plan.get(_PLAN_ROUTINE_RUN):
            if self._routine_run_fn:
                try:
                    msg = self._routine_run_fn(text)
                    results.append(msg or "Routine executed.")
                    sources.append("routines")
                except Exception as exc:
                    _log.warning("Routine run failed: %s", exc)
                    results.append(f"Failed to run routine: {exc}")
            else:
                results.append("Routine system is not configured.")

        # --- Routine create ---
        if plan.get(_PLAN_ROUTINE_CREATE):
            if self._routine_create_fn:
                try:
                    msg = self._routine_create_fn(text, [])
                    results.append(msg or "Routine created.")
                    sources.append("routines")
                except Exception as exc:
                    _log.warning("Routine create failed: %s", exc)
                    results.append(f"Failed to create routine: {exc}")
            else:
                results.append("Routine system is not configured.")

        # --- Routine list ---
        if plan.get(_PLAN_ROUTINE_LIST):
            if self._routine_list_fn:
                try:
                    routines = self._routine_list_fn()
                    if routines:
                        names = [r.get("name", "?") for r in routines]
                        results.append(f"Routines: {', '.join(names)}")
                    else:
                        results.append("No routines defined.")
                    sources.append("routines")
                except Exception as exc:
                    _log.warning("Routine list failed: %s", exc)
                    results.append(f"Failed to list routines: {exc}")
            else:
                results.append("Routine system is not configured.")

        # --- Routine delete ---
        if plan.get(_PLAN_ROUTINE_DELETE):
            if self._routine_delete_fn:
                try:
                    msg = self._routine_delete_fn(text)
                    results.append(msg or "Routine deleted.")
                    sources.append("routines")
                except Exception as exc:
                    _log.warning("Routine delete failed: %s", exc)
                    results.append(f"Failed to delete routine: {exc}")
            else:
                results.append("Routine system is not configured.")

        # --- Device list ---
        if plan.get(_PLAN_DEVICE_LIST):
            if self._device_list_fn:
                try:
                    devices = self._device_list_fn()
                    if devices:
                        names = [d.get("name", "?") for d in devices]
                        results.append(f"Devices: {', '.join(names)}")
                    else:
                        results.append("No devices registered.")
                    sources.append("device-registry")
                except Exception as exc:
                    _log.warning("Device list failed: %s", exc)
                    results.append(f"Failed to list devices: {exc}")
            else:
                results.append("Device registry is not configured.")

        # --- Device status ---
        if plan.get(_PLAN_DEVICE_STATUS):
            if self._device_status_fn:
                try:
                    msg = self._device_status_fn(text)
                    results.append(msg or "Unknown device status.")
                    sources.append("device-registry")
                except Exception as exc:
                    _log.warning("Device status failed: %s", exc)
                    results.append(f"Failed to get device status: {exc}")
            else:
                results.append("Device status is not configured.")

        if not results:
            return AgentResult(
                status=AgentStatus.DECLINED,
                body="No smart-home action could be performed.",
                confidence=0.0,
            )

        body = " ".join(results)
        self._audit_fn("smart_home_agent_action", text=ctx.user_text,
                        actions=list(plan.keys()))
        return AgentResult(
            status=AgentStatus.SUCCESS,
            body=body,
            confidence=0.85,
            sources=sources,
            data={"plan": plan},
        )
