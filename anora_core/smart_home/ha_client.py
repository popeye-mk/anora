"""Home Assistant REST API client for Anora smart-home integration."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

import requests

logger = logging.getLogger(__name__)

_DEFAULT_TIMEOUT = 10  # seconds


@dataclass
class HAEntity:
    """Minimal representation of a Home Assistant entity state."""

    entity_id: str
    state: str
    attributes: Dict[str, Any] = field(default_factory=dict)


class HAClientError(Exception):
    """Raised when an HA API call fails."""


class HAClient:
    """Thin REST wrapper around the Home Assistant API.

    Args:
        base_url: HA instance URL, e.g. ``http://192.168.1.50:8123``.
        token: Long-lived access token for HA.
        timeout: HTTP request timeout in seconds (default 10).
    """

    def __init__(self, base_url: str, token: str, *, timeout: float = _DEFAULT_TIMEOUT) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._timeout = timeout
        self._headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

    # ── public API ────────────────────────────────────────────────

    def get_states(self) -> List[HAEntity]:
        """Return every entity currently known to Home Assistant."""
        data = self._get("/api/states")
        return [
            HAEntity(
                entity_id=item["entity_id"],
                state=item.get("state", "unknown"),
                attributes=item.get("attributes", {}),
            )
            for item in data
        ]

    def call_service(
        self,
        domain: str,
        service: str,
        entity_id: Optional[str] = None,
        data: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Call a Home Assistant service (e.g. ``light/turn_on``).

        Args:
            domain: Service domain, e.g. ``"light"``.
            service: Service name, e.g. ``"turn_on"``.
            entity_id: Optional target entity.
            data: Optional extra service-data dict.

        Returns:
            The list of affected state dicts returned by HA.
        """
        payload: Dict[str, Any] = dict(data) if data else {}
        if entity_id:
            payload["entity_id"] = entity_id
        return self._post(f"/api/services/{domain}/{service}", payload)

    # ── internals ─────────────────────────────────────────────────

    def _get(self, path: str) -> Any:
        url = f"{self._base_url}{path}"
        try:
            resp = requests.get(url, headers=self._headers, timeout=self._timeout)
            resp.raise_for_status()
            return resp.json()
        except requests.Timeout as exc:
            logger.error("HA request timed out: %s", url)
            raise HAClientError(f"Timeout contacting Home Assistant at {url}") from exc
        except requests.ConnectionError as exc:
            logger.error("HA connection error: %s", url)
            raise HAClientError(f"Cannot connect to Home Assistant at {url}") from exc
        except requests.HTTPError as exc:
            logger.error("HA HTTP error %s: %s", resp.status_code, url)
            raise HAClientError(
                f"Home Assistant returned {resp.status_code} for {url}"
            ) from exc

    def _post(self, path: str, payload: Dict[str, Any]) -> Any:
        url = f"{self._base_url}{path}"
        try:
            resp = requests.post(
                url, headers=self._headers, json=payload, timeout=self._timeout
            )
            resp.raise_for_status()
            return resp.json()
        except requests.Timeout as exc:
            logger.error("HA request timed out: %s", url)
            raise HAClientError(f"Timeout contacting Home Assistant at {url}") from exc
        except requests.ConnectionError as exc:
            logger.error("HA connection error: %s", url)
            raise HAClientError(f"Cannot connect to Home Assistant at {url}") from exc
        except requests.HTTPError as exc:
            logger.error("HA HTTP error %s: %s", resp.status_code, url)
            raise HAClientError(
                f"Home Assistant returned {resp.status_code} for {url}"
            ) from exc
