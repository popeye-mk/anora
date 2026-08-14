"""Tests for anora_core.smart_home.mqtt_client — MQTT client wrapper."""

from unittest.mock import MagicMock, patch, call
import pytest

from anora_core.smart_home.mqtt_client import MQTTClient, MQTTClientError


# ── Helpers ──────────────────────────────────────────────────────────────

BROKER_HOST = "192.168.1.100"
BROKER_PORT = 1883


def _make_client(**kwargs):
    with patch("anora_core.smart_home.mqtt_client.paho_mqtt.Client"):
        return MQTTClient(BROKER_HOST, BROKER_PORT, **kwargs)


def _make_connected_client(**kwargs):
    """Return an MQTTClient whose internal state is 'connected'."""
    client = _make_client(**kwargs)
    client._connected = True
    return client


# ── Construction ─────────────────────────────────────────────────────────

class TestConstruction:
    def test_default_port(self):
        client = _make_client()
        assert client._broker_host == BROKER_HOST
        assert client._broker_port == BROKER_PORT

    def test_custom_port(self):
        with patch("anora_core.smart_home.mqtt_client.paho_mqtt.Client"):
            client = MQTTClient(BROKER_HOST, 8883)
        assert client._broker_port == 8883  # noqa: PLR2004

    def test_not_connected_initially(self):
        client = _make_client()
        assert client.connected is False

    def test_username_password_set(self):
        client = _make_client(username="user", password="pass")
        client._client.username_pw_set.assert_called_once_with("user", "pass")

    def test_no_auth_by_default(self):
        client = _make_client()
        client._client.username_pw_set.assert_not_called()

    def test_custom_client_id(self):
        with patch("anora_core.smart_home.mqtt_client.paho_mqtt.Client") as mock_cls:
            MQTTClient(BROKER_HOST, client_id="anora-1")
            mock_cls.assert_called_once()
            _, kwargs = mock_cls.call_args
            assert kwargs.get("client_id") == "anora-1" or mock_cls.call_args[1].get("client_id") == "anora-1"


# ── connect ──────────────────────────────────────────────────────────────

class TestConnect:
    def test_connect_calls_paho(self):
        client = _make_client()
        client.connect()
        client._client.connect.assert_called_once_with(
            BROKER_HOST, BROKER_PORT, keepalive=60,
        )
        client._client.loop_start.assert_called_once()

    def test_connect_custom_keepalive(self):
        client = _make_client(keepalive=30)
        client.connect()
        client._client.connect.assert_called_once_with(
            BROKER_HOST, BROKER_PORT, keepalive=30,
        )

    def test_connect_failure_raises(self):
        client = _make_client()
        client._client.connect.side_effect = OSError("refused")
        with pytest.raises(MQTTClientError, match="Cannot connect"):
            client.connect()

    def test_connect_failure_does_not_start_loop(self):
        client = _make_client()
        client._client.connect.side_effect = OSError("refused")
        with pytest.raises(MQTTClientError):
            client.connect()
        client._client.loop_start.assert_not_called()


# ── disconnect ───────────────────────────────────────────────────────────

class TestDisconnect:
    def test_disconnect_stops_loop(self):
        client = _make_connected_client()
        client.disconnect()
        client._client.loop_stop.assert_called_once()
        client._client.disconnect.assert_called_once()
        assert client.connected is False


# ── publish ──────────────────────────────────────────────────────────────

class TestPublish:
    def test_publish_success(self):
        client = _make_connected_client()
        mock_result = MagicMock()
        mock_result.rc = 0  # MQTT_ERR_SUCCESS
        client._client.publish.return_value = mock_result

        client.publish("home/lights/living", "ON")
        client._client.publish.assert_called_once_with(
            "home/lights/living", "ON", qos=0, retain=False,
        )

    def test_publish_with_qos_and_retain(self):
        client = _make_connected_client()
        mock_result = MagicMock()
        mock_result.rc = 0
        client._client.publish.return_value = mock_result

        client.publish("home/temp", "21.5", qos=1, retain=True)
        client._client.publish.assert_called_once_with(
            "home/temp", "21.5", qos=1, retain=True,
        )

    def test_publish_not_connected_raises(self):
        client = _make_client()
        with pytest.raises(MQTTClientError, match="Not connected"):
            client.publish("topic", "payload")

    def test_publish_failure_raises(self):
        client = _make_connected_client()
        mock_result = MagicMock()
        mock_result.rc = 4  # some error code
        client._client.publish.return_value = mock_result

        with pytest.raises(MQTTClientError, match="Publish.*failed"):
            client.publish("topic", "payload")


# ── subscribe ────────────────────────────────────────────────────────────

class TestSubscribe:
    def test_subscribe_success(self):
        client = _make_connected_client()
        client._client.subscribe.return_value = (0, 1)  # (rc, mid)
        cb = MagicMock()

        client.subscribe("home/sensor/#", cb)
        client._client.subscribe.assert_called_once_with("home/sensor/#", qos=0)
        assert "home/sensor/#" in client._subscriptions

    def test_subscribe_with_qos(self):
        client = _make_connected_client()
        client._client.subscribe.return_value = (0, 1)
        cb = MagicMock()

        client.subscribe("home/sensor/#", cb, qos=2)
        client._client.subscribe.assert_called_once_with("home/sensor/#", qos=2)

    def test_subscribe_not_connected_raises(self):
        client = _make_client()
        with pytest.raises(MQTTClientError, match="Not connected"):
            client.subscribe("topic", lambda t, p: None)

    def test_subscribe_failure_raises(self):
        client = _make_connected_client()
        client._client.subscribe.return_value = (128, 1)  # 128 = failure

        with pytest.raises(MQTTClientError, match="Subscribe.*failed"):
            client.subscribe("topic", lambda t, p: None)


# ── on_connect callback ─────────────────────────────────────────────────

class TestOnConnect:
    def test_successful_connect_sets_flag(self):
        client = _make_client()
        client._on_connect(client._client, None, {}, 0)
        assert client.connected is True

    def test_failed_connect_clears_flag(self):
        client = _make_client()
        client._connected = True
        client._on_connect(client._client, None, {}, 1)
        assert client.connected is False

    def test_resubscribes_on_reconnect(self):
        client = _make_client()
        cb = MagicMock()
        client._subscriptions = {"home/lights/#": cb, "home/temp": cb}

        client._on_connect(client._client, None, {}, 0)

        calls = client._client.subscribe.call_args_list
        topics_resubscribed = {c[0][0] for c in calls}
        assert topics_resubscribed == {"home/lights/#", "home/temp"}


# ── on_disconnect callback ──────────────────────────────────────────────

class TestOnDisconnect:
    def test_clears_connected_flag(self):
        client = _make_client()
        client._connected = True
        client._on_disconnect(client._client, None, 0)
        assert client.connected is False

    def test_unexpected_disconnect(self):
        client = _make_client()
        client._connected = True
        client._on_disconnect(client._client, None, 1)
        assert client.connected is False


# ── on_message callback ─────────────────────────────────────────────────

class TestOnMessage:
    def _make_msg(self, topic="home/lights/living", payload=b"ON"):
        msg = MagicMock()
        msg.topic = topic
        msg.payload = payload
        return msg

    def test_exact_topic_callback_invoked(self):
        client = _make_client()
        cb = MagicMock()
        client._subscriptions["home/lights/living"] = cb

        msg = self._make_msg()
        client._on_message(client._client, None, msg)

        cb.assert_called_once_with("home/lights/living", b"ON")

    def test_wildcard_topic_callback_invoked(self):
        client = _make_client()
        cb = MagicMock()
        client._subscriptions["home/lights/#"] = cb

        msg = self._make_msg(topic="home/lights/bedroom")
        client._on_message(client._client, None, msg)

        cb.assert_called_once_with("home/lights/bedroom", msg.payload)

    def test_no_matching_subscription_no_error(self):
        client = _make_client()
        msg = self._make_msg(topic="unknown/topic")
        # Should not raise
        client._on_message(client._client, None, msg)

    def test_callback_exception_handled(self):
        client = _make_client()
        cb = MagicMock(side_effect=ValueError("boom"))
        client._subscriptions["home/err"] = cb

        msg = self._make_msg(topic="home/err")
        # Should not raise — error is logged
        client._on_message(client._client, None, msg)
        cb.assert_called_once()

    def test_wildcard_callback_exception_handled(self):
        client = _make_client()
        cb = MagicMock(side_effect=RuntimeError("oops"))
        client._subscriptions["home/#"] = cb

        msg = self._make_msg(topic="home/sensor/temp")
        # Should not raise
        client._on_message(client._client, None, msg)
        cb.assert_called_once()


# ── connected property ──────────────────────────────────────────────────

class TestConnectedProperty:
    def test_reflects_internal_state(self):
        client = _make_client()
        assert client.connected is False
        client._connected = True
        assert client.connected is True
