"""Tests for anora_core.smart_home.ha_client — Home Assistant REST client."""

import pytest
import requests

from anora_core.smart_home.ha_client import HAClient, HAClientError, HAEntity


# ── Helpers ──────────────────────────────────────────────────────────────

FAKE_URL = "http://ha.local:8123"
FAKE_TOKEN = "test-token-abc123"


def _make_client(**kwargs):
    return HAClient(FAKE_URL, FAKE_TOKEN, **kwargs)


class _FakeResponse:
    """Minimal stand-in for ``requests.Response``."""

    def __init__(self, json_data, status_code=200):
        self._json = json_data
        self.status_code = status_code

    def json(self):
        return self._json

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


# ── get_states ───────────────────────────────────────────────────────────

class TestGetStates:
    def test_returns_entities(self, monkeypatch):
        payload = [
            {
                "entity_id": "light.living_room",
                "state": "on",
                "attributes": {"brightness": 200},
            },
            {
                "entity_id": "sensor.temperature",
                "state": "21.5",
                "attributes": {"unit_of_measurement": "°C"},
            },
        ]

        def mock_get(url, *, headers=None, timeout=None):
            assert "/api/states" in url
            assert headers["Authorization"] == f"Bearer {FAKE_TOKEN}"
            return _FakeResponse(payload)

        monkeypatch.setattr(requests, "get", mock_get)
        entities = _make_client().get_states()

        assert len(entities) == 2
        assert isinstance(entities[0], HAEntity)
        assert entities[0].entity_id == "light.living_room"
        assert entities[0].state == "on"
        assert entities[0].attributes["brightness"] == 200
        assert entities[1].entity_id == "sensor.temperature"

    def test_empty_list(self, monkeypatch):
        monkeypatch.setattr(
            requests, "get", lambda *a, **kw: _FakeResponse([])
        )
        assert _make_client().get_states() == []

    def test_missing_attributes_defaults_to_empty(self, monkeypatch):
        payload = [{"entity_id": "switch.x", "state": "off"}]
        monkeypatch.setattr(
            requests, "get", lambda *a, **kw: _FakeResponse(payload)
        )
        entities = _make_client().get_states()
        assert entities[0].attributes == {}

    def test_missing_state_defaults_to_unknown(self, monkeypatch):
        payload = [{"entity_id": "switch.x"}]
        monkeypatch.setattr(
            requests, "get", lambda *a, **kw: _FakeResponse(payload)
        )
        entities = _make_client().get_states()
        assert entities[0].state == "unknown"


# ── call_service ─────────────────────────────────────────────────────────

class TestCallService:
    def test_basic_call(self, monkeypatch):
        captured = {}

        def mock_post(url, *, headers=None, json=None, timeout=None):
            captured["url"] = url
            captured["json"] = json
            return _FakeResponse([{"entity_id": "light.living_room", "state": "on"}])

        monkeypatch.setattr(requests, "post", mock_post)
        result = _make_client().call_service("light", "turn_on", entity_id="light.living_room")

        assert "/api/services/light/turn_on" in captured["url"]
        assert captured["json"]["entity_id"] == "light.living_room"
        assert len(result) == 1

    def test_extra_data_merged(self, monkeypatch):
        captured = {}

        def mock_post(url, *, headers=None, json=None, timeout=None):
            captured["json"] = json
            return _FakeResponse([])

        monkeypatch.setattr(requests, "post", mock_post)
        _make_client().call_service(
            "light", "turn_on",
            entity_id="light.bedroom",
            data={"brightness": 128, "color_name": "blue"},
        )
        assert captured["json"]["entity_id"] == "light.bedroom"
        assert captured["json"]["brightness"] == 128
        assert captured["json"]["color_name"] == "blue"

    def test_no_entity_id(self, monkeypatch):
        captured = {}

        def mock_post(url, *, headers=None, json=None, timeout=None):
            captured["json"] = json
            return _FakeResponse([])

        monkeypatch.setattr(requests, "post", mock_post)
        _make_client().call_service("homeassistant", "restart")
        assert "entity_id" not in captured["json"]

    def test_original_data_dict_not_mutated(self, monkeypatch):
        monkeypatch.setattr(
            requests, "post", lambda *a, **kw: _FakeResponse([])
        )
        original = {"brightness": 50}
        _make_client().call_service("light", "turn_on", entity_id="light.x", data=original)
        assert "entity_id" not in original


# ── Error handling ───────────────────────────────────────────────────────

class TestErrorHandling:
    def test_timeout_raises(self, monkeypatch):
        def mock_get(*a, **kw):
            raise requests.Timeout("timed out")

        monkeypatch.setattr(requests, "get", mock_get)
        with pytest.raises(HAClientError, match="Timeout"):
            _make_client().get_states()

    def test_connection_error_raises(self, monkeypatch):
        def mock_get(*a, **kw):
            raise requests.ConnectionError("refused")

        monkeypatch.setattr(requests, "get", mock_get)
        with pytest.raises(HAClientError, match="Cannot connect"):
            _make_client().get_states()

    def test_http_error_raises(self, monkeypatch):
        monkeypatch.setattr(
            requests, "get", lambda *a, **kw: _FakeResponse({}, status_code=401)
        )
        with pytest.raises(HAClientError, match="401"):
            _make_client().get_states()

    def test_post_timeout_raises(self, monkeypatch):
        def mock_post(*a, **kw):
            raise requests.Timeout("timed out")

        monkeypatch.setattr(requests, "post", mock_post)
        with pytest.raises(HAClientError, match="Timeout"):
            _make_client().call_service("light", "turn_on")

    def test_post_connection_error_raises(self, monkeypatch):
        def mock_post(*a, **kw):
            raise requests.ConnectionError("refused")

        monkeypatch.setattr(requests, "post", mock_post)
        with pytest.raises(HAClientError, match="Cannot connect"):
            _make_client().call_service("light", "turn_on")

    def test_post_http_error_raises(self, monkeypatch):
        monkeypatch.setattr(
            requests, "post", lambda *a, **kw: _FakeResponse({}, status_code=500)
        )
        with pytest.raises(HAClientError, match="500"):
            _make_client().call_service("light", "turn_on")


# ── Construction / config ────────────────────────────────────────────────

class TestConstruction:
    def test_trailing_slash_stripped(self, monkeypatch):
        captured = {}

        def mock_get(url, **kw):
            captured["url"] = url
            return _FakeResponse([])

        monkeypatch.setattr(requests, "get", mock_get)
        HAClient("http://ha.local:8123/", FAKE_TOKEN).get_states()
        assert captured["url"] == "http://ha.local:8123/api/states"

    def test_custom_timeout_forwarded(self, monkeypatch):
        captured = {}

        def mock_get(url, *, headers=None, timeout=None):
            captured["timeout"] = timeout
            return _FakeResponse([])

        monkeypatch.setattr(requests, "get", mock_get)
        HAClient(FAKE_URL, FAKE_TOKEN, timeout=30).get_states()
        assert captured["timeout"] == 30

    def test_bearer_header_set(self, monkeypatch):
        captured = {}

        def mock_get(url, *, headers=None, timeout=None):
            captured["headers"] = headers
            return _FakeResponse([])

        monkeypatch.setattr(requests, "get", mock_get)
        _make_client().get_states()
        assert captured["headers"]["Authorization"] == f"Bearer {FAKE_TOKEN}"
        assert captured["headers"]["Content-Type"] == "application/json"
