"""Health vitals tracking — log, retrieve and query vital signs.

Supports blood_pressure, weight, heart_rate, temperature and glucose.
State is persisted to ``data/runtime/health/vitals.json`` by default.

Usage::

    tracker = VitalsTracker()
    tracker.log_vital("oma", "blood_pressure",
                      {"systolic": 130, "diastolic": 85},
                      datetime.now())
    latest = tracker.get_latest("oma", "blood_pressure")
    history = tracker.get_history("oma", "blood_pressure", days=30)
"""

import json
import logging
import os
import re
import threading
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Natural-language vital-value parsing
# ---------------------------------------------------------------------------

# Blood pressure: "130/85", "130 over 85"
_BP_SLASH_RE = re.compile(r"(\d{2,3})\s*/\s*(\d{2,3})")
_BP_OVER_RE = re.compile(r"(\d{2,3})\s+over\s+(\d{2,3})", re.IGNORECASE)

# Weight: "78 kg", "78 kilos", "78.5kg", "172 lbs", "172 pounds"
_WEIGHT_KG_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:kg|kilo|kilos|kilogram|kilograms)\b", re.IGNORECASE
)
_WEIGHT_LBS_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:lbs|lb|pounds?)\b", re.IGNORECASE
)

# Heart rate: "72 bpm", "72bpm"
_HR_RE = re.compile(r"(\d+)\s*bpm\b", re.IGNORECASE)

# Temperature: standalone decimal like "37.5" (with optional °C / celsius)
_TEMP_RE = re.compile(
    r"(\d{2,3}(?:\.\d+)?)\s*(?:°?\s*(?:c|celsius))?\s*$", re.IGNORECASE
)

# Glucose: "120 mg/dl", "120mg/dl"
_GLUCOSE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*mg\s*/\s*dl\b", re.IGNORECASE)

_LBS_TO_KG = 0.45359237


def parse_vital_value(text: str) -> Tuple[str, Dict[str, Any]]:
    """Parse a natural-language vital measurement string.

    Returns a ``(vital_type, value_dict)`` tuple suitable for passing
    straight to :meth:`VitalsTracker.log_vital`.

    Raises :class:`ValueError` when the text cannot be understood.
    """
    text = text.strip()
    if not text:
        raise ValueError("Empty vital value text")

    # --- Blood pressure ---------------------------------------------------
    m = _BP_SLASH_RE.search(text)
    if m:
        return "blood_pressure", {
            "systolic": int(m.group(1)),
            "diastolic": int(m.group(2)),
        }
    m = _BP_OVER_RE.search(text)
    if m:
        return "blood_pressure", {
            "systolic": int(m.group(1)),
            "diastolic": int(m.group(2)),
        }

    # --- Weight -----------------------------------------------------------
    m = _WEIGHT_KG_RE.search(text)
    if m:
        return "weight", {"kg": round(float(m.group(1)), 2)}
    m = _WEIGHT_LBS_RE.search(text)
    if m:
        kg = round(float(m.group(1)) * _LBS_TO_KG, 2)
        return "weight", {"kg": kg}

    # --- Heart rate -------------------------------------------------------
    m = _HR_RE.search(text)
    if m:
        return "heart_rate", {"bpm": int(m.group(1))}

    # --- Glucose ----------------------------------------------------------
    m = _GLUCOSE_RE.search(text)
    if m:
        return "glucose", {"mg_dl": round(float(m.group(1)), 2)}

    # --- Temperature (checked last — least specific pattern) --------------
    m = _TEMP_RE.search(text)
    if m:
        val = float(m.group(1))
        # Sanity: human body temperature range 30–45 °C
        if 30.0 <= val <= 45.0:
            return "temperature", {"celsius": val}

    raise ValueError(f"Could not parse vital value from: {text!r}")

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

_DEFAULT_STATE_PATH = os.path.join("data", "runtime", "health", "vitals.json")

VALID_VITAL_TYPES = frozenset({
    "blood_pressure",
    "weight",
    "heart_rate",
    "temperature",
    "glucose",
})

_TS_FMT = "%Y-%m-%dT%H:%M:%S"


class VitalsTracker:
    """Log and retrieve health vitals for one or more users.

    Parameters
    ----------
    filepath : str
        Path to the JSON file that persists vital entries.
        Relative paths are resolved from the project root.
    """

    def __init__(self, filepath: str = _DEFAULT_STATE_PATH) -> None:
        self._state_path = self._resolve(filepath)
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Path resolution
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve(path: str) -> str:
        """Resolve *path* relative to the project base directory."""
        if os.path.isabs(path):
            return path
        # BASE_DIR = three levels up from this file
        # (anora_core/health/vitals.py → anora_core/health → anora_core → project root)
        base = os.path.dirname(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        )
        return os.path.join(base, path)

    # ------------------------------------------------------------------
    # State I/O (atomic write)
    # ------------------------------------------------------------------

    def _load_state(self) -> Dict[str, Any]:
        """Load persisted state; return empty skeleton on any error."""
        try:
            with open(self._state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
                data.setdefault("entries", [])
                return data
        except Exception:
            return {"entries": []}

    def _save_state(self, data: Dict[str, Any]) -> None:
        """Persist *data* atomically (write-tmp then replace)."""
        os.makedirs(os.path.dirname(self._state_path), exist_ok=True)
        tmp = self._state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, self._state_path)

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def log_vital(
        self,
        user: str,
        vital_type: str,
        value_dict: Dict[str, Any],
        timestamp: Optional[datetime] = None,
    ) -> bool:
        """Log a vital measurement.

        Parameters
        ----------
        user : str
            User identifier (e.g. ``"oma"``).
        vital_type : str
            One of :data:`VALID_VITAL_TYPES`.
        value_dict : dict
            The measurement values, e.g. ``{"systolic": 130, "diastolic": 85}``.
        timestamp : datetime, optional
            Measurement time. Defaults to now.

        Returns
        -------
        bool
            ``True`` on success.

        Raises
        ------
        ValueError
            If *vital_type* is not recognised or *value_dict* is empty.
        """
        if vital_type not in VALID_VITAL_TYPES:
            raise ValueError(
                f"Unknown vital type '{vital_type}'. "
                f"Valid types: {', '.join(sorted(VALID_VITAL_TYPES))}"
            )
        if not value_dict:
            raise ValueError("value_dict must not be empty")

        ts = timestamp or datetime.now()
        entry = {
            "user": user,
            "vital_type": vital_type,
            "values": value_dict,
            "timestamp": ts.strftime(_TS_FMT),
        }

        with self._lock:
            data = self._load_state()
            data["entries"].append(entry)
            self._save_state(data)

        logger.info("Logged %s for %s: %s", vital_type, user, value_dict)
        return True

    def get_history(
        self,
        user: str,
        vital_type: str,
        days: int = 30,
    ) -> List[Dict[str, Any]]:
        """Return vital entries for *user* and *vital_type* within the last *days*.

        Entries are returned in chronological order (oldest first).
        """
        cutoff = datetime.now() - timedelta(days=days)
        with self._lock:
            data = self._load_state()

        results: List[Dict[str, Any]] = []
        for entry in data["entries"]:
            if entry["user"] != user or entry["vital_type"] != vital_type:
                continue
            try:
                ts = datetime.strptime(entry["timestamp"], _TS_FMT)
            except (ValueError, KeyError):
                continue
            if ts >= cutoff:
                results.append(entry)

        # Ensure chronological order
        results.sort(key=lambda e: e["timestamp"])
        return results

    def get_latest(
        self,
        user: str,
        vital_type: str,
    ) -> Optional[Dict[str, Any]]:
        """Return the most recent entry for *user* and *vital_type*, or ``None``."""
        with self._lock:
            data = self._load_state()

        best: Optional[Dict[str, Any]] = None
        best_ts = ""
        for entry in data["entries"]:
            if entry["user"] != user or entry["vital_type"] != vital_type:
                continue
            ts_str = entry.get("timestamp", "")
            if ts_str > best_ts:
                best = entry
                best_ts = ts_str

        return best
