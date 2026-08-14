"""Tests for server.py API endpoints (Phase 2D.2).

Covers:
- /api/command (POST): valid query returns answer, missing auth returns 401.
- /api/sync/data (GET): returns expected keys (notes, tasks, reminders, memory).
- /api/config (GET): returns current config with auth.
- /api/config (POST): valid update, invalid payload, callback-driven rejection.
- GET unknown path returns 404.
"""

import json
import threading
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

from anora_core.security.auth import (
    AuthGuard,
    RateLimiter,
    SessionApprovalCache,
    TokenManager,
    normalize_pin_value,
)

# ---------------------------------------------------------------------------
# Helpers — same lightweight stubs as test_server_auth.py
# ---------------------------------------------------------------------------


class _AuditLog:
    def __init__(self):
        self.events: List[dict] = []

    def __call__(self, event: dict) -> None:
        self.events.append(event)


class _Speaker:
    def __init__(self):
        self.spoken: List[str] = []

    def speak(self, text: str) -> None:
        self.spoken.append(text)


def _noop_alert(event: dict) -> None:
    pass


def _localized_text(key: str, **kwargs) -> str:
    return f"[{key}]"


def _make_cfg(pin: str = "123456", **overrides) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "server_enabled": True,
        "server_host": "127.0.0.1",
        "server_port": 0,
        "pin": pin,
        "remote_token_enabled": True,
        "remote_auth_fail_limit": 5,
        "remote_auth_fail_window_seconds": 300,
        "remote_block_duration_seconds": 900,
        "remote_allowed_origins": [],
        "remote_token_ttl_seconds": 300,
        "session_approval_ttl_seconds": 3600,
        "rate_limit_per_minute": 60,
        "remote_require_approval": False,
        "remote_gui_test_no_auth": False,
        "server_https_enabled": False,
        "speech_language": "english",
        "typed_language": "english",
        "gui_fast_mode": True,
        "allow_remote_ip_prefixes": ["127.", "192.168.", "10."],
    }
    cfg.update(overrides)
    return cfg


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------


def _post(url: str, body: dict, headers: Optional[dict] = None):
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers or {})
    req.add_header("Content-Type", "application/json")
    try:
        return urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        return exc


def _get(url: str, headers: Optional[dict] = None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        return urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        return exc


def _json_body(resp) -> dict:
    raw = resp.read().decode("utf-8")
    return json.loads(raw)


# ---------------------------------------------------------------------------
# Shared config state for /api/config tests
# ---------------------------------------------------------------------------

_saved_config: Dict[str, Any] = {}


def _get_config_cb() -> Dict[str, Any]:
    return dict(_saved_config)


def _save_config_cb(updates: Dict[str, Any]):
    """Accept all updates unless a key starts with 'protected_'."""
    rejected = [k for k in updates if k.startswith("protected_")]
    if rejected:
        return (False, f"Protected keys cannot be changed: {', '.join(rejected)}")
    _saved_config.update(updates)
    return (True, "ok")


# ---------------------------------------------------------------------------
# Fixture: spin up a real server.py on localhost with a free port
# ---------------------------------------------------------------------------

import server as server_mod  # noqa: E402


@pytest.fixture()
def live_server():
    """Start server.py on a random port; yields (base_url, cfg, audit, tokens)."""
    global _saved_config
    audit = _AuditLog()
    cfg = _make_cfg()
    _saved_config = dict(cfg)  # reset shared config state
    tokens = TokenManager()
    session_approvals = SessionApprovalCache()
    rate_limiter = RateLimiter()

    def _ip_allowed(ip):
        return any(ip.startswith(p) for p in cfg["allow_remote_ip_prefixes"])

    ready = threading.Event()
    captured: Dict[str, Any] = {}
    speaker = _Speaker()

    from http.server import ThreadingHTTPServer as _THSRV

    _orig_server_init = _THSRV.__init__

    def _capturing_init(self, server_address, handler, *args, **kwargs):
        _orig_server_init(self, server_address, handler, *args, **kwargs)
        captured["port"] = self.server_address[1]
        captured["server"] = self
        ready.set()

    with patch.object(_THSRV, "__init__", _capturing_init):
        server_mod.start_remote_server(
            speaker=speaker,
            cfg=cfg,
            remote_html="<html>test</html>",
            normalize_pin_value=normalize_pin_value,
            ip_allowed=_ip_allowed,
            rate_allow=rate_limiter.allow,
            tokens=tokens,
            session_approvals=session_approvals,
            audit=audit,
            require_approval=lambda *_a, **_kw: True,
            handle_command=lambda text, speaker, **kw: MagicMock(
                ok=True,
                message="Listening." if text == "__listening_sentinel__" else "echo: " + text,
            ),
            localized_text=_localized_text,
            security_alert=_noop_alert,
            get_config_cb=_get_config_cb,
            save_config_cb=_save_config_cb,
        )

    ready.wait(timeout=5)
    assert "port" in captured, "Server did not bind"
    base_url = f"http://127.0.0.1:{captured['port']}"
    speaker.spoken.clear()  # drop the "server running" startup announcement
    yield base_url, cfg, audit, tokens, speaker
    captured["server"].shutdown()


def _get_token(base: str) -> str:
    resp = _post(f"{base}/token", {"pin": "123456"})
    return _json_body(resp)["token"]


# ═══════════════════════════════════════════════════════════════════════
# Tests — /api/command
# ═══════════════════════════════════════════════════════════════════════


class TestCommandEndpoint:
    """POST /api/command — send a query and get an answer."""

    def test_valid_query_returns_answer(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/command", {"text": "what time is it", "token": token})
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        assert "echo: what time is it" in body["message"]

    def test_missing_auth_returns_401(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/api/command", {"text": "hello"})
        assert resp.code == 401
        body = _json_body(resp)
        assert body["ok"] is False

    def test_missing_text_returns_400(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/command", {"token": token})
        assert resp.code == 400
        body = _json_body(resp)
        assert body["ok"] is False
        assert "Missing" in body["message"]

    def test_empty_text_returns_400(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/command", {"text": "", "token": token})
        assert resp.code == 400
        body = _json_body(resp)
        assert body["ok"] is False


class TestGuiVoice:
    """POST /api/command — GUI voice output modes (gui_voice_output).

    Default is "browser" (Option B): the browser client plays the audio, so the
    host stays silent. "host" (Option A) speaks through the host's speakers.
    """

    def test_default_browser_mode_host_stays_silent(self, live_server):
        # No gui_voice_output set -> default "browser" -> host does NOT speak
        # (the browser client handles audio on whatever device has the GUI open).
        base, cfg, audit, tokens, speaker = live_server
        token = _get_token(base)
        resp = _post(
            f"{base}/api/command",
            {"text": "what time is it", "token": token, "gui_client": True},
        )
        assert resp.code == 200
        assert speaker.spoken == []

    def test_host_mode_speaks_on_host(self, live_server):
        base, cfg, audit, tokens, speaker = live_server
        cfg["gui_voice_output"] = "host"  # Option A
        token = _get_token(base)
        resp = _post(
            f"{base}/api/command",
            {"text": "what time is it", "token": token, "gui_client": True},
        )
        assert resp.code == 200
        assert speaker.spoken == ["echo: what time is it"]

    def test_non_gui_client_does_not_speak_even_in_host_mode(self, live_server):
        base, cfg, audit, tokens, speaker = live_server
        cfg["gui_voice_output"] = "host"
        token = _get_token(base)
        resp = _post(f"{base}/api/command", {"text": "what time is it", "token": token})
        assert resp.code == 200
        assert speaker.spoken == []

    def test_host_mode_suppresses_listening_message(self, live_server):
        base, cfg, audit, tokens, speaker = live_server
        cfg["gui_voice_output"] = "host"
        token = _get_token(base)
        # Fixture returns message="Listening." for this input; must not be spoken.
        resp = _post(
            f"{base}/api/command",
            {"text": "__listening_sentinel__", "token": token, "gui_client": True},
        )
        assert resp.code == 200
        assert speaker.spoken == []

    def test_off_mode_silent(self, live_server):
        base, cfg, audit, tokens, speaker = live_server
        cfg["gui_voice_output"] = "off"
        token = _get_token(base)
        resp = _post(
            f"{base}/api/command",
            {"text": "what time is it", "token": token, "gui_client": True},
        )
        assert resp.code == 200
        assert speaker.spoken == []


class TestSpeakGuiResultModes:
    """Direct unit tests of _speak_gui_result — the gui_voice_output modes.

    (The streaming endpoint's host-speak is covered here rather than over HTTP,
    where asserting a post-stream server-side side-effect is racy.)
    """

    @staticmethod
    def _result(message):
        return MagicMock(ok=True, message=message)

    def test_browser_mode_silent(self):
        sp = _Speaker()
        server_mod._speak_gui_result(sp, self._result("hi"), {"gui_voice_output": "browser"})
        assert sp.spoken == []

    def test_default_is_browser_silent(self):
        sp = _Speaker()
        server_mod._speak_gui_result(sp, self._result("hi"), {})  # no key -> browser
        assert sp.spoken == []

    def test_off_mode_silent(self):
        sp = _Speaker()
        server_mod._speak_gui_result(sp, self._result("hi"), {"gui_voice_output": "off"})
        assert sp.spoken == []

    def test_host_mode_speaks(self):
        sp = _Speaker()
        server_mod._speak_gui_result(
            sp, self._result("echo: hello"),
            {"gui_voice_output": "host", "speech_language": "english"},
        )
        assert sp.spoken == ["echo: hello"]

    def test_host_mode_suppresses_listening(self):
        sp = _Speaker()
        server_mod._speak_gui_result(
            sp, self._result("Listening."),
            {"gui_voice_output": "host", "speech_language": "english"},
        )
        assert sp.spoken == []

    def test_host_mode_empty_message_silent(self):
        sp = _Speaker()
        server_mod._speak_gui_result(
            sp, self._result(""), {"gui_voice_output": "host"})
        assert sp.spoken == []


# ═══════════════════════════════════════════════════════════════════════
# Tests — /api/sync/data
# ═══════════════════════════════════════════════════════════════════════


class TestSyncEndpoint:
    """GET /api/sync/data — returns all user data for offline sync."""

    def test_sync_returns_expected_keys(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        fake_sync = {
            "ok": True,
            "notes": [],
            "tasks": [],
            "reminders": [],
            "memory": {},
            "config": {},
        }
        # The handler class inside start_remote_server() reads
        # ``assemble_sync_data`` from the *server* module's global namespace
        # at call-time, so patching the module-level name is sufficient.
        original = server_mod.assemble_sync_data
        server_mod.assemble_sync_data = lambda **kw: fake_sync
        try:
            resp = _get(
                f"{base}/api/sync/data",
                headers={"Authorization": f"Bearer {token}"},
            )
        finally:
            server_mod.assemble_sync_data = original
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        for key in ("notes", "tasks", "reminders", "memory"):
            assert key in body, f"Missing key: {key}"

    def test_sync_without_auth_returns_401(self, live_server):
        base, *_ = live_server
        resp = _get(f"{base}/api/sync/data")
        assert resp.code == 401


# ═══════════════════════════════════════════════════════════════════════
# Tests — /api/config (GET + POST)
# ═══════════════════════════════════════════════════════════════════════


class TestConfigEndpoint:
    """GET and POST /api/config — read and update configuration."""

    def test_get_config_returns_200(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _get(
            f"{base}/api/config",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        assert "config" in body
        assert isinstance(body["config"], dict)

    def test_get_config_without_auth_returns_401(self, live_server):
        base, *_ = live_server
        resp = _get(f"{base}/api/config")
        assert resp.code == 401

    def test_post_config_valid_update(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/config", {
            "token": token,
            "config": {"gui_fast_mode": False},
        })
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        assert body["config"]["gui_fast_mode"] is False

    def test_post_config_protected_key_rejected(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/config", {
            "token": token,
            "config": {"protected_secret": "hacked"},
        })
        assert resp.code == 400
        body = _json_body(resp)
        assert body["ok"] is False
        assert "protected" in body["message"].lower()

    def test_post_config_invalid_payload_returns_400(self, live_server):
        base, *_ = live_server
        token = _get_token(base)
        resp = _post(f"{base}/api/config", {
            "token": token,
            "config": "not-a-dict",
        })
        assert resp.code == 400
        body = _json_body(resp)
        assert body["ok"] is False

    def test_post_config_without_auth_returns_401(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/api/config", {
            "config": {"gui_fast_mode": False},
        })
        assert resp.code == 401


# ═══════════════════════════════════════════════════════════════════════
# Tests — Unknown paths
# ═══════════════════════════════════════════════════════════════════════


class TestUnknownPaths:
    """Unknown GET paths return 404."""

    def test_unknown_get_returns_404(self, live_server):
        base, *_ = live_server
        resp = _get(f"{base}/api/nonexistent")
        assert resp.code == 404
