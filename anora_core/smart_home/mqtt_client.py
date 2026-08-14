"""MQTT client for Anora smart-home integration (DIY / advanced users)."""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, Optional

import paho.mqtt.client as paho_mqtt

logger = logging.getLogger(__name__)

_DEFAULT_PORT = 1883
_DEFAULT_KEEPALIVE = 60


class MQTTClientError(Exception):
    """Raised when an MQTT operation fails."""


class MQTTClient:
    """Thin wrapper around paho-mqtt for Anora smart-home MQTT devices.

    Args:
        broker_host: MQTT broker hostname or IP.
        broker_port: MQTT broker port (default 1883).
        client_id: Optional MQTT client identifier.
        keepalive: Connection keepalive interval in seconds.
        username: Optional broker username.
        password: Optional broker password.
    """

    def __init__(
        self,
        broker_host: str,
        broker_port: int = _DEFAULT_PORT,
        *,
        client_id: Optional[str] = None,
        keepalive: int = _DEFAULT_KEEPALIVE,
        username: Optional[str] = None,
        password: Optional[str] = None,
    ) -> None:
        self._broker_host = broker_host
        self._broker_port = broker_port
        self._keepalive = keepalive
        self._connected = False
        self._subscriptions: Dict[str, Callable[[str, Any], None]] = {}
        self._lock = threading.Lock()

        self._client = paho_mqtt.Client(
            client_id=client_id or "",
            protocol=paho_mqtt.MQTTv311,
        )
        if username:
            self._client.username_pw_set(username, password)

        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    # ── public API ────────────────────────────────────────────────

    @property
    def connected(self) -> bool:
        """Whether the client is currently connected to the broker."""
        return self._connected

    def connect(self) -> None:
        """Connect to the MQTT broker and start the network loop."""
        try:
            self._client.connect(
                self._broker_host,
                self._broker_port,
                keepalive=self._keepalive,
            )
            self._client.loop_start()
        except Exception as exc:
            logger.error("MQTT connect failed: %s", exc)
            raise MQTTClientError(
                f"Cannot connect to MQTT broker at "
                f"{self._broker_host}:{self._broker_port}"
            ) from exc

    def disconnect(self) -> None:
        """Disconnect from the MQTT broker and stop the network loop."""
        self._client.loop_stop()
        self._client.disconnect()
        self._connected = False
        logger.info("MQTT disconnected from %s", self._broker_host)

    def publish(self, topic: str, payload: Any, *, qos: int = 0, retain: bool = False) -> None:
        """Publish a message to a topic.

        Args:
            topic: MQTT topic string.
            payload: Message payload (string or bytes).
            qos: Quality of service level (0, 1, or 2).
            retain: Whether the broker should retain the message.
        """
        if not self._connected:
            raise MQTTClientError("Not connected to MQTT broker")
        result = self._client.publish(topic, payload, qos=qos, retain=retain)
        if result.rc != paho_mqtt.MQTT_ERR_SUCCESS:
            raise MQTTClientError(f"Publish to '{topic}' failed with rc={result.rc}")
        logger.debug("MQTT published to %s: %s", topic, payload)

    def subscribe(self, topic: str, callback: Callable[[str, Any], None], *, qos: int = 0) -> None:
        """Subscribe to a topic with a callback.

        The callback receives ``(topic: str, payload: bytes)``.

        Args:
            topic: MQTT topic pattern (supports ``+`` and ``#`` wildcards).
            callback: Function called for each incoming message.
            qos: Quality of service level.
        """
        if not self._connected:
            raise MQTTClientError("Not connected to MQTT broker")
        with self._lock:
            self._subscriptions[topic] = callback
        result, _ = self._client.subscribe(topic, qos=qos)
        if result != paho_mqtt.MQTT_ERR_SUCCESS:
            raise MQTTClientError(f"Subscribe to '{topic}' failed with rc={result}")
        logger.debug("MQTT subscribed to %s", topic)

    # ── paho callbacks ────────────────────────────────────────────

    def _on_connect(self, client: Any, userdata: Any, flags: Any, rc: int) -> None:
        if rc == 0:
            self._connected = True
            logger.info("MQTT connected to %s:%s", self._broker_host, self._broker_port)
            # Re-subscribe on reconnect
            with self._lock:
                for topic in self._subscriptions:
                    client.subscribe(topic)
        else:
            self._connected = False
            logger.error("MQTT connection refused, rc=%s", rc)

    def _on_disconnect(self, client: Any, userdata: Any, rc: int) -> None:
        self._connected = False
        if rc != 0:
            logger.warning("MQTT unexpected disconnect, rc=%s", rc)

    def _on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        with self._lock:
            cb = self._subscriptions.get(msg.topic)
        if cb:
            try:
                cb(msg.topic, msg.payload)
            except Exception:
                logger.exception("Error in MQTT callback for topic %s", msg.topic)
        else:
            # Try wildcard matches – paho already filters, so any
            # delivered message has a matching subscription.  Walk
            # registered patterns to find the right callback.
            with self._lock:
                for pattern, cb in self._subscriptions.items():
                    if paho_mqtt.topic_matches_sub(pattern, msg.topic):
                        try:
                            cb(msg.topic, msg.payload)
                        except Exception:
                            logger.exception(
                                "Error in MQTT callback for topic %s (pattern %s)",
                                msg.topic,
                                pattern,
                            )
                        break
