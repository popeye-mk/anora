"""Per-request and per-session thread-local state containers.

Extracted from anora.py to reduce file size.
Provides _ThreadLocalSlot and RequestContext used throughout the dispatcher
and voice listener pipeline.
"""
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, Optional


class _ThreadLocalSlot:
    """List-like thread-local slot used by existing runtime code paths.

    This preserves the old ``[0]`` access pattern while isolating values per
    thread, which prevents remote typed requests from leaking into the
    wake-word listener.
    """

    def __init__(self, default):
        self._default = default
        self._local = threading.local()

    def __getitem__(self, index):
        if index != 0:
            raise IndexError(index)
        return getattr(self._local, "value", self._default)

    def __setitem__(self, index, value):
        if index != 0:
            raise IndexError(index)
        self._local.value = value


@dataclass
class RequestContext:
    """Per-request state that flows through handle_command and into skill functions.

    Replaces the three separate module-level mutable thread-local slots
    (_active_typed_input, _active_response_language, _active_request_context).
    A new instance is created at the top of handle_command and the previous one
    is restored in the finally block so nested/recursive calls are safe.
    """

    typed_input: bool = False
    response_language: str = "english"
    user_id: str = "default"
    client_data: Dict[str, Any] = field(default_factory=dict)


def sanitize_client_location(raw_location: Any) -> Optional[Dict[str, Any]]:
    """Validate and sanitize a client-supplied location dict.

    Returns a cleaned dict with latitude/longitude (and optional accuracy,
    timestamp, source) or ``None`` if the input is invalid.
    """
    if not isinstance(raw_location, dict):
        return None
    try:
        latitude = float(raw_location.get("latitude"))
        longitude = float(raw_location.get("longitude"))
    except (TypeError, ValueError):
        return None

    if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
        return None

    sanitized: Dict[str, Any] = {
        "latitude": round(latitude, 7),
        "longitude": round(longitude, 7),
    }

    accuracy = raw_location.get("accuracy_m")
    try:
        if accuracy is not None:
            sanitized["accuracy_m"] = max(0, int(float(accuracy)))
    except (TypeError, ValueError):
        pass

    ts = raw_location.get("timestamp_ms")
    try:
        if ts is not None:
            sanitized["timestamp_ms"] = int(ts)
    except (TypeError, ValueError):
        pass

    source = str(raw_location.get("source", "")).strip()
    if source:
        sanitized["source"] = source[:64]

    return sanitized
