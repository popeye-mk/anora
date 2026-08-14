"""Guardian configuration engine — manage guardian relationships for elderly users.

A guardian is a trusted person (family member, caretaker) who receives alerts
when Anora detects risky situations for an elderly user.  Alert levels control
the urgency threshold:

* ``"low"``    — daily digest of events
* ``"medium"`` — immediate notification for high-risk events only
* ``"high"``   — immediate notification for *every* flagged event
"""

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Defaults
# ---------------------------------------------------------------------------

DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), os.pardir, os.pardir, "data", "runtime", "guardian_config.json"
)
DEFAULT_CONFIG_PATH = os.path.normpath(DEFAULT_CONFIG_PATH)

VALID_ALERT_LEVELS = ("low", "medium", "high")

# Numeric weight so we can compare thresholds easily
_LEVEL_WEIGHT: Dict[str, int] = {"low": 1, "medium": 2, "high": 3}


def _default_config() -> dict:
    """Return an empty guardian configuration."""
    return {"guardians": {}}


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def _load_config(path: str) -> dict:
    """Load guardian config from *path*, creating defaults if missing."""
    if not os.path.isfile(path):
        cfg = _default_config()
        _save_config(path, cfg)
        return cfg
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if "guardians" not in data or not isinstance(data.get("guardians"), dict):
        data["guardians"] = {}
    return data


def _save_config(path: str, config: dict) -> None:
    """Atomically write *config* to *path*."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    _log.debug("Guardian config saved → %s", path)


# ---------------------------------------------------------------------------
# GuardianManager
# ---------------------------------------------------------------------------

class GuardianManager:
    """Manage guardian relationships for elderly users.

    Parameters
    ----------
    config_path : str, optional
        Path to the JSON persistence file.  Defaults to
        ``data/runtime/guardian_config.json``.
    """

    def __init__(self, config_path: Optional[str] = None) -> None:
        self._path = config_path or DEFAULT_CONFIG_PATH
        self._config = _load_config(self._path)

    # -- public API ---------------------------------------------------------

    def enable_guardian(
        self,
        elderly_user: str,
        guardian_user: str,
        guardian_email: str,
        guardian_phone: str,
        alert_level: str = "medium",
    ) -> Dict[str, Any]:
        """Establish a guardian relationship for *elderly_user*.

        Parameters
        ----------
        elderly_user : str
            Username / identifier of the person being watched over.
        guardian_user : str
            Username / identifier of the guardian.
        guardian_email : str
            E-mail address for alert delivery.
        guardian_phone : str
            Phone number for SMS / call alerts.
        alert_level : str
            One of ``"low"``, ``"medium"``, ``"high"``.

        Returns
        -------
        dict
            The stored guardian configuration entry.

        Raises
        ------
        ValueError
            If *alert_level* is not one of the valid levels.
        """
        if alert_level not in VALID_ALERT_LEVELS:
            raise ValueError(
                f"Invalid alert_level {alert_level!r}; must be one of {VALID_ALERT_LEVELS}"
            )

        entry: Dict[str, Any] = {
            "guardian_user": guardian_user,
            "guardian_email": guardian_email,
            "guardian_phone": guardian_phone,
            "alert_level": alert_level,
            "enabled_at": datetime.now(timezone.utc).isoformat(),
        }
        self._config["guardians"][elderly_user] = entry
        self._persist()
        _log.info(
            "Guardian enabled: %s → %s (level=%s)", elderly_user, guardian_user, alert_level
        )
        return dict(entry)

    def disable_guardian(self, elderly_user: str) -> bool:
        """Remove the guardian relationship for *elderly_user*.

        Returns ``True`` if a relationship existed and was removed,
        ``False`` otherwise.
        """
        removed = self._config["guardians"].pop(elderly_user, None) is not None
        if removed:
            self._persist()
            _log.info("Guardian disabled for %s", elderly_user)
        else:
            _log.debug("No guardian config found for %s — nothing to disable", elderly_user)
        return removed

    def list_guardians(self) -> List[Dict[str, Any]]:
        """Return all active guardian configurations.

        Each dict contains the *elderly_user* key plus the stored fields.
        """
        result: List[Dict[str, Any]] = []
        for elderly_user, entry in self._config["guardians"].items():
            item = {"elderly_user": elderly_user}
            item.update(entry)
            result.append(item)
        return result

    def get_guardian(self, elderly_user: str) -> Optional[Dict[str, Any]]:
        """Return the guardian config for *elderly_user*, or ``None``."""
        entry = self._config["guardians"].get(elderly_user)
        if entry is None:
            return None
        result = {"elderly_user": elderly_user}
        result.update(entry)
        return result

    def should_alert(self, elderly_user: str, risk_level: str) -> bool:
        """Decide whether an alert should be sent for *elderly_user*.

        Compares the incoming *risk_level* against the guardian's configured
        ``alert_level`` threshold.

        * ``"high"`` threshold → alert on **every** risk level
        * ``"medium"`` threshold → alert on ``"medium"`` and ``"high"`` risk
        * ``"low"`` threshold → alert only on ``"high"`` risk (daily digest
          handles the rest)

        Returns ``False`` if no guardian is configured.
        """
        entry = self._config["guardians"].get(elderly_user)
        if entry is None:
            return False

        threshold = entry.get("alert_level", "medium")
        risk_weight = _LEVEL_WEIGHT.get(risk_level, 0)
        threshold_weight = _LEVEL_WEIGHT.get(threshold, 2)

        # Higher threshold weight means the guardian wants MORE alerts.
        # "high" (3) → alert for risk >= 1 (everything)
        # "medium" (2) → alert for risk >= 2
        # "low" (1) → alert for risk >= 3 (only high-risk)
        required_risk = 4 - threshold_weight  # high→1, medium→2, low→3
        return risk_weight >= required_risk

    # -- internal -----------------------------------------------------------

    def _persist(self) -> None:
        """Write current in-memory config to disk."""
        _save_config(self._path, self._config)
