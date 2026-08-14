"""Health trend analysis — detect rising / stable / falling patterns.

Given a list of vital-sign entries (as returned by
:meth:`~anora_core.health.vitals.VitalsTracker.get_history`), compute
direction, statistical summary and optional health warnings.

Usage::

    from anora_core.health.trends import analyze_trend

    entries = tracker.get_history("oma", "blood_pressure", days=30)
    report = analyze_trend(entries, window_days=30)
    print(report.direction, report.warning)
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_TS_FMT = "%Y-%m-%dT%H:%M:%S"

# ---------------------------------------------------------------------------
# Default warning thresholds (can be overridden via *thresholds* arg)
# ---------------------------------------------------------------------------

DEFAULT_THRESHOLDS: Dict[str, Any] = {
    "blood_pressure_high_systolic": 140,
    "blood_pressure_high_diastolic": 90,
    "blood_pressure_low_systolic": 90,
    "blood_pressure_low_diastolic": 60,
    "weight_change_kg_7d": 3.0,
    "heart_rate_high": 100,
    "heart_rate_low": 50,
    "glucose_high": 180,
}

# Minimum percentage change to count as rising/falling (absolute value).
_DIRECTION_THRESHOLD_PCT = 3.0


# ---------------------------------------------------------------------------
# TrendReport dataclass
# ---------------------------------------------------------------------------

@dataclass
class TrendReport:
    """Result of :func:`analyze_trend`."""

    direction: str  # "rising", "stable", or "falling"
    average: float
    min: float
    max: float
    change_pct: float  # signed percentage change first → last
    warning: Optional[str] = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _extract_scalar(entry: Dict[str, Any]) -> Optional[float]:
    """Return a single representative numeric value from *entry['values']*.

    Blood pressure → systolic (primary clinical metric).
    Weight → kg.  Heart rate → bpm.  Temperature → celsius.
    Glucose → mg_dl.
    """
    vals = entry.get("values", {})
    for key in ("systolic", "kg", "bpm", "celsius", "mg_dl"):
        if key in vals:
            try:
                return float(vals[key])
            except (TypeError, ValueError):
                continue
    # Fallback: first numeric value
    for v in vals.values():
        try:
            return float(v)
        except (TypeError, ValueError):
            continue
    return None


def _parse_ts(entry: Dict[str, Any]) -> Optional[datetime]:
    try:
        return datetime.strptime(entry["timestamp"], _TS_FMT)
    except (KeyError, ValueError):
        return None


def _compute_direction(change_pct: float) -> str:
    if change_pct > _DIRECTION_THRESHOLD_PCT:
        return "rising"
    if change_pct < -_DIRECTION_THRESHOLD_PCT:
        return "falling"
    return "stable"


# ---------------------------------------------------------------------------
# Warning evaluation
# ---------------------------------------------------------------------------

def _check_warnings(
    entries: List[Dict[str, Any]],
    thresholds: Dict[str, Any],
) -> Optional[str]:
    """Return a warning string if latest values exceed thresholds."""
    if not entries:
        return None

    latest = entries[-1]
    vals = latest.get("values", {})
    vtype = latest.get("vital_type", "")

    # --- Blood pressure ---------------------------------------------------
    if vtype == "blood_pressure":
        sys_val = vals.get("systolic")
        dia_val = vals.get("diastolic")
        if sys_val is not None and dia_val is not None:
            if (sys_val > thresholds.get("blood_pressure_high_systolic", 140)
                    or dia_val > thresholds.get("blood_pressure_high_diastolic", 90)):
                return "elevated BP"
            if (sys_val < thresholds.get("blood_pressure_low_systolic", 90)
                    or dia_val < thresholds.get("blood_pressure_low_diastolic", 60)):
                return "low BP"

    # --- Heart rate -------------------------------------------------------
    if vtype == "heart_rate":
        bpm = vals.get("bpm")
        if bpm is not None:
            if bpm > thresholds.get("heart_rate_high", 100):
                return "elevated heart rate"
            if bpm < thresholds.get("heart_rate_low", 50):
                return "low heart rate"

    # --- Glucose ----------------------------------------------------------
    if vtype == "glucose":
        mg = vals.get("mg_dl")
        if mg is not None and mg > thresholds.get("glucose_high", 180):
            return "high glucose"

    # --- Weight change (last 7 days) --------------------------------------
    if vtype == "weight":
        now_ts = _parse_ts(latest)
        if now_ts is not None:
            cutoff = now_ts - timedelta(days=7)
            recent_kg = [
                e["values"]["kg"]
                for e in entries
                if e.get("vital_type") == "weight"
                and "kg" in e.get("values", {})
                and (_parse_ts(e) or datetime.min) >= cutoff
            ]
            if len(recent_kg) >= 2:
                change = abs(recent_kg[-1] - recent_kg[0])
                if change > thresholds.get("weight_change_kg_7d", 3.0):
                    return "significant weight change"

    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def analyze_trend(
    entries: List[Dict[str, Any]],
    window_days: int = 30,
    thresholds: Optional[Dict[str, Any]] = None,
) -> TrendReport:
    """Analyse a list of vital-sign entries and return a :class:`TrendReport`.

    Parameters
    ----------
    entries : list[dict]
        Vital entries as returned by
        :meth:`~anora_core.health.vitals.VitalsTracker.get_history`.
        Each dict must have ``values`` and ``timestamp`` keys.
    window_days : int
        Only consider entries within the last *window_days* from the
        most recent entry timestamp.  Defaults to 30.
    thresholds : dict, optional
        Override :data:`DEFAULT_THRESHOLDS`.

    Returns
    -------
    TrendReport

    Raises
    ------
    ValueError
        If fewer than 2 usable entries are provided.
    """
    eff_thresholds = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        eff_thresholds.update(thresholds)

    # --- Extract (timestamp, scalar) pairs --------------------------------
    pairs: List[tuple] = []
    for entry in entries:
        ts = _parse_ts(entry)
        val = _extract_scalar(entry)
        if ts is not None and val is not None:
            pairs.append((ts, val, entry))

    if len(pairs) < 2:
        raise ValueError(
            f"Insufficient data for trend analysis (need >= 2 entries, got {len(pairs)})"
        )

    pairs.sort(key=lambda p: p[0])

    # --- Apply window filter ----------------------------------------------
    latest_ts = pairs[-1][0]
    cutoff = latest_ts - timedelta(days=window_days)
    pairs = [(ts, val, e) for ts, val, e in pairs if ts >= cutoff]

    if len(pairs) < 2:
        raise ValueError(
            f"Insufficient data within {window_days}-day window "
            f"(need >= 2 entries, got {len(pairs)})"
        )

    # --- Statistics -------------------------------------------------------
    values = [val for _, val, _ in pairs]
    avg = sum(values) / len(values)
    min_val = min(values)
    max_val = max(values)

    first_val = values[0]
    last_val = values[-1]
    if first_val != 0:
        change_pct = ((last_val - first_val) / abs(first_val)) * 100.0
    else:
        change_pct = 0.0 if last_val == 0 else 100.0

    change_pct = round(change_pct, 2)

    direction = _compute_direction(change_pct)

    # --- Warnings ---------------------------------------------------------
    # Pass all windowed entries to warning checker
    windowed_entries = [e for _, _, e in pairs]
    warning = _check_warnings(windowed_entries, eff_thresholds)

    return TrendReport(
        direction=direction,
        average=round(avg, 2),
        min=round(min_val, 2),
        max=round(max_val, 2),
        change_pct=change_pct,
        warning=warning,
    )
