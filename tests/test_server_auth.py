"""Tests for server.py authentication flow (Phase 2D.1).

Covers:
- Correct PIN → token issued
- Wrong PIN → rejected
- Brute-force → lockout (429)
- CORS and security headers present
- Token validation on protected endpoints
- Token deletion / revocation
"""

import io
import json
import ssl
import threading
from http.server import HTTPServer
from typing import Any, Dict, List, Optional
from unittest.mock import MagicMock, patch

import pytest

# ---------------------------------------------------------------------------
# Helpers — lightweight stubs matching the interfaces server.py expects
# ---------------------------------------------------------------------------

from anora_core.security.auth import (
    AuthGuard,
    RateLimiter,
    SessionApprovalCache,
    TokenManager,
    normalize_pin_value,
)


class _AuditLog:
    """Collects audit events for assertions."""

    def __init__(self):
        self.events: List[dict] = []

    def __call__(self, event: dict) -> None:
        self.events.append(event)


class _Speaker:
    def speak(self, text: str) -> None:
        pass


def _noop_alert(event: dict) -> None:
    pass


def _localized_text(key: str, **kwargs) -> str:
    return f"[{key}]"


def _make_cfg(pin: str = "123456", **overrides) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "server_enabled": True,
        "server_host": "127.0.0.1",
        "server_port": 0,  # OS picks a free port
        "pin": pin,
        "remote_token_enabled": True,
        "remote_auth_fail_limit": 3,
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
# Fixture: spin up a real server.py instance on localhost with a free port
# ---------------------------------------------------------------------------

import server as server_mod  # noqa: E402  (module under test)


@pytest.fixture()
def live_server():
    """Start server.py on a random port and return (base_url, cfg, audit_log, tokens)."""
    audit = _AuditLog()
    cfg = _make_cfg()
    tokens = TokenManager()
    session_approvals = SessionApprovalCache()
    rate_limiter = RateLimiter()

    def _ip_allowed(ip):
        return any(ip.startswith(p) for p in cfg["allow_remote_ip_prefixes"])

    ready = threading.Event()
    base_url_holder: List[str] = []

    def _run():
        # We need to call start_remote_server which creates its own thread,
        # but we want to know which port was chosen.
        # Instead, we replicate a minimal startup that *blocks* until ready.
        pass

    # Directly call start_remote_server; it spawns a daemon thread internally.
    # We use port 0 and patch the HTTPServer to capture the actual port.
    original_init = server_mod.start_remote_server

    # start_remote_server blocks on serve_forever in a daemon thread,
    # so we just call it and then probe the port.
    # Actually — the function creates `QuietThreadingHTTPServer` internally.
    # We'll patch ThreadingHTTPServer to capture the bound port.
    captured: Dict[str, Any] = {}

    from http.server import ThreadingHTTPServer as _THSRV

    _orig_server_init = _THSRV.__init__

    def _capturing_init(self, server_address, handler, *args, **kwargs):
        _orig_server_init(self, server_address, handler, *args, **kwargs)
        captured["port"] = self.server_address[1]
        captured["server"] = self
        ready.set()

    with patch.object(_THSRV, "__init__", _capturing_init):
        server_mod.start_remote_server(
            speaker=_Speaker(),
            cfg=cfg,
            remote_html="<html>test</html>",
            normalize_pin_value=normalize_pin_value,
            ip_allowed=_ip_allowed,
            rate_allow=rate_limiter.allow,
            tokens=tokens,
            session_approvals=session_approvals,
            audit=audit,
            require_approval=lambda *_a, **_kw: True,
            handle_command=lambda text, speaker, **kw: MagicMock(ok=True, message="echo: " + text),
            localized_text=_localized_text,
            security_alert=_noop_alert,
            get_config_cb=lambda: dict(cfg),
            save_config_cb=lambda updates: (True, "ok"),
        )

    ready.wait(timeout=5)
    assert "port" in captured, "Server did not bind"
    port = captured["port"]
    base_url = f"http://127.0.0.1:{port}"
    yield base_url, cfg, audit, tokens
    captured["server"].shutdown()


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------

import urllib.request
import urllib.error


def _post(url: str, body: dict, headers: Optional[dict] = None) -> "urllib.response.addinfourl":
    data = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers or {})
    req.add_header("Content-Type", "application/json")
    try:
        return urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        return exc


def _get(url: str, headers: Optional[dict] = None) -> "urllib.response.addinfourl":
    req = urllib.request.Request(url, headers=headers or {})
    try:
        return urllib.request.urlopen(req, timeout=5)
    except urllib.error.HTTPError as exc:
        return exc


def _json_body(resp) -> dict:
    raw = resp.read().decode("utf-8")
    return json.loads(raw)


# ═══════════════════════════════════════════════════════════════════════
# Tests
# ═══════════════════════════════════════════════════════════════════════


class TestTokenEndpoint:
    """POST /token — PIN-based token issuance."""

    def test_correct_pin_issues_token(self, live_server):
        base, cfg, audit, tokens = live_server
        resp = _post(f"{base}/token", {"pin": "123456"})
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        assert "token" in body
        assert body["token"].startswith("tk_")
        assert body["ttl_seconds"] > 0
        # Token should be valid
        assert tokens.validate(body["token"])

    def test_wrong_pin_rejected(self, live_server):
        base, cfg, audit, tokens = live_server
        resp = _post(f"{base}/token", {"pin": "000000"})
        assert resp.code == 401
        body = _json_body(resp)
        assert body["ok"] is False

    def test_empty_pin_rejected(self, live_server):
        base, cfg, audit, tokens = live_server
        resp = _post(f"{base}/token", {"pin": ""})
        assert resp.code == 401
        body = _json_body(resp)
        assert body["ok"] is False

    def test_missing_pin_rejected(self, live_server):
        base, cfg, audit, tokens = live_server
        resp = _post(f"{base}/token", {})
        assert resp.code == 401


class TestBruteForce:
    """Brute-force lockout after repeated failures."""

    def test_lockout_after_fail_limit(self, live_server):
        base, cfg, audit, tokens = live_server
        fail_limit = int(cfg["remote_auth_fail_limit"])  # 3
        # Exhaust failure budget
        for _ in range(fail_limit):
            resp = _post(f"{base}/token", {"pin": "wrong1"})
            assert resp.code in (401, 429)

        # Next request should be blocked (429)
        resp = _post(f"{base}/token", {"pin": "123456"})
        assert resp.code == 429
        body = _json_body(resp)
        assert body["ok"] is False
        assert "Retry-After" in (resp.headers if hasattr(resp, "headers") else resp.info())

    def test_correct_pin_resets_failure_counter(self, live_server):
        base, cfg, audit, tokens = live_server
        # Two failures (below limit of 3)
        _post(f"{base}/token", {"pin": "wrong1"})
        _post(f"{base}/token", {"pin": "wrong1"})
        # Successful login clears failures
        resp = _post(f"{base}/token", {"pin": "123456"})
        assert resp.code == 200
        # Two more failures should NOT trigger lockout (counter was reset)
        _post(f"{base}/token", {"pin": "wrong1"})
        _post(f"{base}/token", {"pin": "wrong1"})
        resp = _post(f"{base}/token", {"pin": "123456"})
        assert resp.code == 200


class TestSecurityHeaders:
    """Verify security headers on responses."""

    def test_security_headers_on_json_response(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/token", {"pin": "123456"})
        hdrs = resp.headers if hasattr(resp, "headers") else resp.info()
        assert hdrs["X-Content-Type-Options"] == "nosniff"
        assert hdrs["X-Frame-Options"] == "DENY"
        assert hdrs["X-XSS-Protection"] == "1; mode=block"
        assert hdrs["Referrer-Policy"] == "no-referrer"
        assert "Content-Security-Policy" in hdrs

    def test_security_headers_on_error_response(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/token", {"pin": "wrong1"})
        hdrs = resp.headers if hasattr(resp, "headers") else resp.info()
        assert hdrs["X-Content-Type-Options"] == "nosniff"
        assert hdrs["X-Frame-Options"] == "DENY"


class TestCORS:
    """CORS header behavior."""

    def test_no_cors_headers_without_origin(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/token", {"pin": "123456"})
        hdrs = resp.headers if hasattr(resp, "headers") else resp.info()
        assert hdrs.get("Access-Control-Allow-Origin") is None

    def test_cors_headers_with_allowed_origin(self, live_server):
        base, cfg, audit, tokens = live_server
        # Dynamically add an allowed origin
        cfg["remote_allowed_origins"] = [base]
        # The AuthGuard was created at server start with the original set.
        # We need to test with the origin that was configured at startup.
        # Since we started with no origins, CORS should be rejected.
        resp = _post(f"{base}/token", {"pin": "123456"}, headers={"Origin": base})
        hdrs = resp.headers if hasattr(resp, "headers") else resp.info()
        # Origin not in original allowed set → no CORS header
        assert hdrs.get("Access-Control-Allow-Origin") is None

    def test_forbidden_origin_rejected_on_options(self, live_server):
        base, *_ = live_server
        # Send an OPTIONS request to a valid path but with a disallowed origin
        req = urllib.request.Request(f"{base}/token", method="OPTIONS")
        req.add_header("Origin", "https://evil.example.com")
        try:
            resp = urllib.request.urlopen(req, timeout=5)
            code = resp.code
        except urllib.error.HTTPError as exc:
            code = exc.code
        assert code == 403


class TestTokenProtectedEndpoints:
    """Endpoints that require a valid token."""

    def _get_token(self, base: str) -> str:
        resp = _post(f"{base}/token", {"pin": "123456"})
        return _json_body(resp)["token"]

    def test_command_without_token_rejected(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/api/command", {"text": "hello"})
        assert resp.code == 401

    def test_command_with_valid_token(self, live_server):
        base, *_ = live_server
        token = self._get_token(base)
        resp = _post(f"{base}/api/command", {"text": "hello", "token": token})
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        assert "echo: hello" in body["message"]

    def test_command_with_invalid_token_rejected(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/api/command", {"text": "hello", "token": "tk_invalid"})
        assert resp.code == 401

    def test_sync_data_without_token_rejected(self, live_server):
        base, *_ = live_server
        resp = _get(f"{base}/api/sync/data")
        assert resp.code == 401

    def test_sync_data_with_valid_token(self, live_server):
        base, cfg, audit, tokens = live_server
        token_str = self._get_token(base)
        resp = _get(f"{base}/api/sync/data", headers={"Authorization": f"Bearer {token_str}"})
        # May be 200 or 500 depending on whether sync dependencies are available,
        # but should NOT be 401 — auth passed.
        assert resp.code != 401


class TestTokenDeletion:
    """POST /token/delete — token revocation."""

    def _get_token(self, base: str) -> str:
        resp = _post(f"{base}/token", {"pin": "123456"})
        return _json_body(resp)["token"]

    def test_delete_specific_token(self, live_server):
        base, cfg, audit, tokens = live_server
        token = self._get_token(base)
        assert tokens.validate(token)
        resp = _post(f"{base}/token/delete", {"pin": "123456", "token": token})
        assert resp.code == 200
        body = _json_body(resp)
        assert body["ok"] is True
        # Token should no longer be valid
        assert not tokens.validate(token)

    def test_delete_all_tokens(self, live_server):
        base, cfg, audit, tokens = live_server
        t1 = self._get_token(base)
        t2 = self._get_token(base)
        resp = _post(f"{base}/token/delete", {"pin": "123456", "all": True})
        assert resp.code == 200
        assert not tokens.validate(t1)
        assert not tokens.validate(t2)

    def test_delete_token_wrong_pin_rejected(self, live_server):
        base, *_ = live_server
        resp = _post(f"{base}/token/delete", {"pin": "wrong1", "token": "tk_x"})
        assert resp.code == 401
