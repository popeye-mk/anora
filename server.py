import json
import os
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, Optional
from urllib.parse import parse_qs, urlparse

from anora_core.runtime.app_facade import resolve_language_name
from anora_core.runtime.request_context import sanitize_client_location
from anora_core.runtime.sync import assemble_sync_data
from anora_core.security.auth import AuthGuard
from anora_services.tts_service import synthesize_piper_wav_bytes
from languages.response_translations import localize_response_message


def _speak_gui_result(speaker: Any, result: Any, cfg: Dict[str, Any]) -> None:
    """Optionally speak a GUI-originated command result on the HOST machine.

    GUI voice output has two paths, selected by ``cfg["gui_voice_output"]``:

    * ``"browser"`` (**default** — Option B): the browser client synthesizes and
      plays the reply itself (server Piper WAV for NL/FR via ``/api/tts``, the
      Web Speech API for English), so audio plays on whatever device has the GUI
      open — including a remote phone/laptop. The host stays **silent** here, so
      we do not double up with the browser.
    * ``"host"`` (Option A): speak through the host machine's own speakers —
      useful only when the GUI is open on the same machine as Anora.
    * ``"off"``: no host-side GUI speech at all.

    Only called for ``gui_client`` requests. Never raises — a TTS failure must
    not break the HTTP response to the browser.
    """
    mode = str(cfg.get("gui_voice_output", "browser")).strip().lower()
    if mode != "host":
        # Browser handles its own audio (Option B), or GUI voice is off.
        return
    message = str(getattr(result, "message", "") or "")
    if not message or message == "Listening.":
        return
    try:
        tts_lang = resolve_language_name(str(cfg.get("speech_language", "english"))) or "english"
        speaker.speak(localize_response_message(message, tts_lang))
    except Exception:
        try:
            speaker.speak(message)
        except Exception:
            pass


def start_remote_server(
    *,
    speaker: Any,
    cfg: Dict[str, Any],
    remote_html: str,
    normalize_pin_value: Callable[[str], str],
    ip_allowed: Callable[[str], bool],
    rate_allow: Callable[[int], bool],
    tokens: Any,
    session_approvals: Any,
    audit: Callable[[dict], None],
    require_approval: Callable[[str, str, Any], bool],
    handle_command: Callable[..., Any],
    localized_text: Callable[..., str],
    security_alert: Callable[[dict], None],
    brute_force_shutdown: Optional[Callable[[dict], None]] = None,
    get_config_cb: Optional[Callable[[], Dict[str, Any]]] = None,
    save_config_cb: Optional[Callable[[Dict[str, Any]], tuple]] = None,
) -> None:
    if not cfg.get("server_enabled", True):
        return

    host = cfg.get("server_host", "0.0.0.0")
    port = int(cfg.get("server_port", 8787))
    pin = normalize_pin_value(str(cfg.get("pin", "")))
    token_enabled = bool(cfg.get("remote_token_enabled", True))
    fail_limit = max(1, int(cfg.get("remote_auth_fail_limit", 8)))
    fail_window_seconds = max(30, int(cfg.get("remote_auth_fail_window_seconds", 300)))
    block_duration_seconds = max(60, int(cfg.get("remote_block_duration_seconds", 900)))

    allowed_origins = {
        str(origin).strip().rstrip("/").lower()
        for origin in cfg.get("remote_allowed_origins", [])
        if str(origin).strip()
    }

    serving_https = False

    auth_guard = AuthGuard(
        allowed_origins=allowed_origins,
        fail_limit=fail_limit,
        fail_window_seconds=fail_window_seconds,
        block_duration_seconds=block_duration_seconds,
        audit_fn=audit,
        security_alert_fn=security_alert,
        brute_force_shutdown_fn=brute_force_shutdown,
    )

    class Handler(BaseHTTPRequestHandler):
        def _send_security_headers(self) -> None:
            # Security headers to reduce XSS/clickjacking/sniffing risks.
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("X-XSS-Protection", "1; mode=block")
            if serving_https:
                self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Permissions-Policy", "geolocation=(self), microphone=(self)")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )

        def _send_cors_headers(self) -> None:
            # Browser clients must originate from configured allowlist.
            origin = str(self.headers.get("Origin", "")).strip()
            if not origin or not auth_guard.is_origin_allowed(origin):
                return
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization, X-GUI-Client")

        def _send_blocked(self, seconds_left: float) -> None:
            retry_after = max(1, int(seconds_left))
            self.send_response(429)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Retry-After", str(retry_after))
            self._send_security_headers()
            self._send_cors_headers()
            payload = json.dumps(
                {"ok": False, "message": "Too many authentication failures. Try again later."},
                ensure_ascii=False,
            ).encode("utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError, ssl.SSLError):
                return

        def _send_json(self, code: int, payload: dict) -> None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self._send_security_headers()
            self._send_cors_headers()
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError, ssl.SSLError):
                # Client disconnected before receiving the response.
                return

        def _send_audio(self, code: int, wav_bytes: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("Content-Length", str(len(wav_bytes)))
            self.send_header("Cache-Control", "no-store")
            self._send_security_headers()
            self._send_cors_headers()
            self.end_headers()
            try:
                self.wfile.write(wav_bytes)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError, ssl.SSLError):
                return

        def _start_stream(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self._send_security_headers()
            self._send_cors_headers()
            self.end_headers()

        def _stream_event(self, payload: dict) -> bool:
            try:
                line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
                self.wfile.write(line)
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError, ssl.SSLError):
                return False

        def do_OPTIONS(self) -> None:
            if self.path not in ("/command", "/api/command", "/api/command/stream", "/api/tts", "/api/stop", "/token", "/token/delete", "/api/config", "/api/sync/data"):
                self.send_response(404)
                self._send_security_headers()
                self._send_cors_headers()
                self.end_headers()
                return

            origin = str(self.headers.get("Origin", "")).strip()
            if origin and not auth_guard.is_origin_allowed(origin):
                audit({"type": "remote_cors_rejected", "origin": origin, "path": self.path})
                self.send_response(403)
                self._send_security_headers()
                self.end_headers()
                return

            self.send_response(204)
            self._send_security_headers()
            self._send_cors_headers()
            self.end_headers()

        def do_GET(self) -> None:
            path_without_query = self.path.split("?")[0]
            if path_without_query in ("/", "/remote"):
                payload = remote_html.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.send_header("Cache-Control", "no-store")
                self._send_security_headers()
                self.end_headers()
                try:
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, ssl.SSLEOFError, ssl.SSLError):
                    pass
                return
            
            # New endpoint: GET /api/config - return current configuration
            if path_without_query == "/api/config":
                if not get_config_cb:
                    return self._send_json(503, {"ok": False, "message": "Config API unavailable"})

                ip = self.client_address[0]
                if not ip_allowed(ip):
                    audit({"type": "remote_ip_blocked", "ip": ip, "path": self.path})
                    return self._send_json(403, {"ok": False, "message": "Forbidden"})

                seconds_left = auth_guard.is_ip_blocked(ip)
                if seconds_left > 0:
                    audit({"type": "remote_block_active", "ip": ip, "seconds_left": int(seconds_left), "path": self.path})
                    return self._send_blocked(seconds_left)

                origin = str(self.headers.get("Origin", "")).strip()
                if origin and not auth_guard.is_origin_allowed(origin):
                    audit({"type": "remote_cors_rejected", "origin": origin, "path": self.path, "ip": ip})
                    return self._send_json(403, {"ok": False, "message": "Forbidden origin"})

                auth_header = str(self.headers.get("Authorization", "")).strip()
                provided_token = ""
                if auth_header.lower().startswith("bearer "):
                    provided_token = auth_header[7:].strip()

                if not provided_token:
                    parsed = urlparse(self.path)
                    provided_token = str(parse_qs(parsed.query).get("token", [""])[0]).strip()

                token_ok = (not token_enabled) or bool(provided_token and tokens.validate(provided_token))
                gui_bypass_ok = bool(cfg.get("remote_gui_test_no_auth", False)) and str(self.headers.get("X-GUI-Client", "")).strip() == "1"
                if not token_ok and not gui_bypass_ok:
                    audit({
                        "type": "remote_denied",
                        "ip": ip,
                        "token_ok": bool(token_ok),
                        "gui_bypass_ok": bool(gui_bypass_ok),
                        "path": self.path,
                    })
                    auth_guard.register_auth_failure(ip, self.path, "invalid_or_missing_token")
                    return self._send_json(401, {"ok": False, "message": "Unauthorized"})

                auth_guard.clear_auth_failures(ip)
                try:
                    config_data = get_config_cb()
                    return self._send_json(200, {"ok": True, "config": config_data})
                except Exception as exc:
                    return self._send_json(500, {"ok": False, "message": f"Config error: {exc}"})
            
            # GET /api/sync/data - return all user data for offline mobile sync
            if path_without_query == "/api/sync/data":
                ip = self.client_address[0]
                if not ip_allowed(ip):
                    return self._send_json(403, {"ok": False, "message": "Forbidden"})
                seconds_left = auth_guard.is_ip_blocked(ip)
                if seconds_left > 0:
                    return self._send_blocked(seconds_left)
                origin = str(self.headers.get("Origin", "")).strip()
                if origin and not auth_guard.is_origin_allowed(origin):
                    return self._send_json(403, {"ok": False, "message": "Forbidden origin"})
                auth_header = str(self.headers.get("Authorization", "")).strip()
                provided_token = ""
                if auth_header.lower().startswith("bearer "):
                    provided_token = auth_header[7:].strip()
                if not provided_token:
                    parsed = urlparse(self.path)
                    provided_token = str(parse_qs(parsed.query).get("token", [""])[0]).strip()
                token_ok = (not token_enabled) or bool(provided_token and tokens.validate(provided_token))
                gui_bypass_ok = bool(cfg.get("remote_gui_test_no_auth", False)) and str(self.headers.get("X-GUI-Client", "")).strip() == "1"
                if not token_ok and not gui_bypass_ok:
                    auth_guard.register_auth_failure(ip, self.path, "invalid_or_missing_token")
                    return self._send_json(401, {"ok": False, "message": "Unauthorized"})
                auth_guard.clear_auth_failures(ip)
                try:
                    sync_data = assemble_sync_data(get_config_cb=get_config_cb)
                    return self._send_json(200, sync_data)
                except Exception as exc:
                    return self._send_json(500, {"ok": False, "message": f"Sync error: {exc}"})

            self._send_json(404, {"ok": False, "message": "Not found"})

        def do_POST(self) -> None:
            ip = self.client_address[0]
            if not ip_allowed(ip):
                audit({"type": "remote_ip_blocked", "ip": ip})
                self._send_json(403, {"ok": False, "message": "Forbidden"})
                return

            seconds_left = auth_guard.is_ip_blocked(ip)
            if seconds_left > 0:
                audit({"type": "remote_block_active", "ip": ip, "seconds_left": int(seconds_left)})
                self._send_blocked(seconds_left)
                return

            origin = str(self.headers.get("Origin", "")).strip()
            if origin and not auth_guard.is_origin_allowed(origin):
                audit({"type": "remote_cors_rejected", "origin": origin, "path": self.path, "ip": ip})
                self._send_json(403, {"ok": False, "message": "Forbidden origin"})
                return

            if not rate_allow(int(cfg["rate_limit_per_minute"])):
                audit({"type": "remote_rate_limited", "ip": ip})
                self._send_json(429, {"ok": False, "message": "Rate limited"})
                return

            if self.path not in ("/command", "/api/command", "/api/command/stream", "/api/tts", "/api/stop", "/token", "/token/delete", "/api/config", "/api/sync/data"):
                self._send_json(404, {"ok": False, "message": "Not found"})
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length).decode("utf-8")
                body = json.loads(raw) if raw else {}
            except Exception:
                self._send_json(400, {"ok": False, "message": "Bad JSON"})
                return

            tokens.purge()
            
            # New endpoint: POST /api/config - update configuration
            if self.path == "/api/config":
                if not save_config_cb or not get_config_cb:
                    self._send_json(503, {"ok": False, "message": "Config API unavailable"})
                    return

                provided_token = str(body.get("token", "")).strip()
                token_ok = token_enabled and provided_token and tokens.validate(provided_token)
                gui_bypass_ok = bool(cfg.get("remote_gui_test_no_auth", False)) and bool(body.get("gui_client", False))
                if not token_ok and not gui_bypass_ok:
                    audit({
                        "type": "remote_denied",
                        "ip": ip,
                        "token_ok": bool(token_ok),
                        "gui_bypass_ok": bool(gui_bypass_ok),
                        "path": self.path,
                    })
                    auth_guard.register_auth_failure(ip, self.path, "invalid_or_missing_token")
                    self._send_json(401, {"ok": False, "message": "Unauthorized"})
                    return

                # ── RBAC: config changes require admin role (7A.3) ────
                try:
                    from anora_core.users.access_guard import check_admin
                    req_user_id = str(body.get("user_id", "default")).strip()
                    # Temporarily set context so check_admin reads the right user
                    from anora_core.users.user_manager import UserManager
                    mgr = UserManager()
                    rec = mgr.get(req_user_id)
                    if rec is None or rec.role != "admin":
                        audit({"type": "config_blocked", "ip": ip, "user_id": req_user_id, "reason": "not_admin"})
                        self._send_json(403, {"ok": False, "message": "Admin access required to change config."})
                        return
                except ImportError:
                    pass  # Guard not available — allow (backward compat)
                # ──────────────────────────────────────────────────────

                try:
                    updates = body.get("config", {})
                    if not isinstance(updates, dict):
                        self._send_json(400, {"ok": False, "message": "Invalid config payload"})
                        return
                    success, message = save_config_cb(updates)
                    self._send_json(200 if success else 400, {
                        "ok": success,
                        "message": message,
                        "config": get_config_cb() if success else None,
                    })
                except Exception as exc:
                    self._send_json(500, {"ok": False, "message": f"Config update failed: {exc}"})
                return

            if self.path == "/token":
                if not pin:
                    audit({"type": "remote_token_denied", "ip": ip, "reason": "pin_not_configured"})
                    self._send_json(503, {"ok": False, "message": "Server PIN is not configured"})
                    return
                if normalize_pin_value(str(body.get("pin", ""))) != pin:
                    audit({"type": "remote_token_denied", "ip": ip})
                    auth_guard.register_auth_failure(ip, self.path, "invalid_pin")
                    self._send_json(401, {"ok": False, "message": "Unauthorized"})
                    return
                ttl = int(cfg.get("remote_token_ttl_seconds", 300))
                session_ttl = int(cfg.get("session_approval_ttl_seconds", 3600))
                token = tokens.issue(ttl)
                session_approvals.approve(ip, ttl_seconds=session_ttl)
                auth_guard.clear_auth_failures(ip)
                audit({
                    "type": "remote_token_issued",
                    "ip": ip,
                    "ttl": ttl,
                    "session_approval_ttl": session_ttl,
                })
                self._send_json(200, {"ok": True, "token": token, "ttl_seconds": ttl})
                return

            if self.path == "/token/delete":
                if not pin:
                    audit({"type": "remote_token_delete_denied", "ip": ip, "reason": "pin_not_configured"})
                    self._send_json(503, {"ok": False, "message": "Server PIN is not configured"})
                    return
                if normalize_pin_value(str(body.get("pin", ""))) != pin:
                    audit({"type": "remote_token_delete_denied", "ip": ip, "reason": "invalid_pin"})
                    auth_guard.register_auth_failure(ip, self.path, "invalid_pin")
                    self._send_json(401, {"ok": False, "message": "Unauthorized"})
                    return

                delete_all = bool(body.get("all", False))
                provided_token = str(body.get("token", "")).strip()
                revoked = False
                revoked_count = 0

                if delete_all:
                    revoke_all = getattr(tokens, "revoke_all", None)
                    if callable(revoke_all):
                        revoked_count = int(revoke_all())
                    else:
                        # Backward compatibility for token stores without revoke_all().
                        tokens.purge()
                        revoked_count = 0
                else:
                    if not provided_token:
                        self._send_json(400, {"ok": False, "message": "Missing token"})
                        return
                    revoke_one = getattr(tokens, "revoke", None)
                    if callable(revoke_one):
                        revoked = bool(revoke_one(provided_token))
                    else:
                        # Best effort fallback for legacy token stores.
                        revoked = False

                auth_guard.clear_auth_failures(ip)
                audit(
                    {
                        "type": "remote_token_deleted",
                        "ip": ip,
                        "all": delete_all,
                        "revoked": bool(revoked),
                        "revoked_count": int(revoked_count),
                    }
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "deleted": bool(revoked),
                        "deleted_count": int(revoked_count),
                    },
                )
                return

            provided_token = str(body.get("token", "")).strip()
            token_ok = token_enabled and provided_token and tokens.validate(provided_token)
            gui_bypass_ok = bool(cfg.get("remote_gui_test_no_auth", False)) and bool(body.get("gui_client", False))

            if not token_ok and not gui_bypass_ok:
                audit({
                    "type": "remote_denied",
                    "ip": ip,
                    "token_ok": bool(token_ok),
                    "gui_bypass_ok": bool(gui_bypass_ok),
                    "pin_fallback_enabled": bool(cfg.get("remote_allow_pin_fallback", False)),
                })
                auth_guard.register_auth_failure(ip, self.path, "invalid_or_missing_token")
                self._send_json(401, {"ok": False, "message": "Unauthorized"})
                return

            session_ttl = int(cfg.get("session_approval_ttl_seconds", 3600))
            session_approvals.approve(ip, ttl_seconds=session_ttl)
            auth_guard.clear_auth_failures(ip)

            if self.path == "/api/stop":
                # Reset button: immediately silence host speech. The GUI
                # separately aborts its own stream/browser audio; this stops
                # the host-side Piper/espeak voice mid-sentence.
                try:
                    speaker.stop_speaking_now()
                    audit({"type": "remote_stop_speech", "ip": ip})
                    self._send_json(200, {"ok": True, "message": "Stopped."})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "message": f"Stop failed: {exc}"})
                return

            if self.path == "/api/tts":
                text = str(body.get("text", "")).strip()
                if not text:
                    self._send_json(400, {"ok": False, "message": "Missing 'text'"})
                    return

                req_language = str(body.get("speech_language", "")).strip().lower()
                if req_language not in ("dutch", "french", "english"):
                    self._send_json(400, {"ok": False, "message": "Piper web TTS is only available for Dutch/French/English."})
                    return

                wav_bytes, synth_error = synthesize_piper_wav_bytes(text, cfg, req_language)
                if not wav_bytes:
                    audit(
                        {
                            "type": "remote_tts_error",
                            "ip": ip,
                            "language": req_language,
                            "error": synth_error,
                        }
                    )
                    self._send_json(500, {"ok": False, "message": f"TTS error: {synth_error}"})
                    return

                audit(
                    {
                        "type": "remote_tts_ok",
                        "ip": ip,
                        "language": req_language,
                        "text_len": len(text),
                        "bytes": len(wav_bytes),
                    }
                )
                self._send_audio(200, wav_bytes)
                return

            text = str(body.get("text", "")).strip()
            if not text:
                self._send_json(400, {"ok": False, "message": "Missing 'text'"})
                return

            is_gui_client = bool(body.get("gui_client", False))
            gui_fast_requested = bool(body.get("fast_mode", False))
            if is_gui_client and bool(cfg.get("gui_fast_mode", True)):
                gui_fast_requested = True

            audit({"type": "remote_command", "ip": ip, "text": text})

            client_location = sanitize_client_location(body.get("client_location"))
            request_context: Dict[str, Any] = {"ip": ip}
            # Authenticated remote/GUI sessions count as approval consent for
            # low/medium-risk skill actions (weather, search, open, ...):
            # there is no terminal attached, so the interactive input() prompt
            # in require_approval can never be answered from the GUI — every
            # such skill used to auto-fail with "Cancelled.".
            if session_approvals.is_approved(ip):
                request_context["session_approved"] = True
            if client_location:
                request_context["client_location"] = client_location
            req_user_id = str(body.get("user_id", "default")).strip()
            if req_user_id:
                request_context["user_id"] = req_user_id

            if cfg["remote_require_approval"] and not session_approvals.is_approved(ip):
                if not require_approval("remote_command", text[:120], speaker):
                    self._send_json(200, {"ok": False, "message": "Remote command cancelled locally."})
                    return

            # Extract and apply language if specified
            req_language = str(body.get("speech_language", "")).strip().lower()
            prev_language = cfg.get("speech_language", "english")
            prev_typed_language = cfg.get("typed_language", "english")
            if req_language in ("english", "dutch", "french"):
                cfg["speech_language"] = req_language
                cfg["typed_language"] = req_language

            if self.path == "/api/command/stream":
                self._start_stream()
                stream_closed = False

                def _emit_chunk(chunk: str) -> None:
                    nonlocal stream_closed
                    if stream_closed:
                        return
                    if not self._stream_event({"type": "chunk", "text": str(chunk)}):
                        stream_closed = True

                try:
                    kwargs: Dict[str, Any] = {
                        "typed_input": True,
                        "bypass_wake_word": True,
                        "gui_fast": gui_fast_requested,
                        "on_chunk": _emit_chunk,
                        "request_context": request_context,
                    }
                    try:
                        result = handle_command(text, speaker, **kwargs)
                    except TypeError as exc:
                        if "request_context" not in str(exc):
                            raise
                        kwargs.pop("request_context", None)
                        result = handle_command(text, speaker, **kwargs)
                    if not stream_closed:
                        self._stream_event(
                            {
                                "type": "done",
                                "ok": bool(result.ok),
                                "message": str(result.message),
                            }
                        )
                    if is_gui_client:
                        _speak_gui_result(speaker, result, cfg)
                except Exception as exc:
                    audit({"type": "remote_error", "error": str(exc)})
                    if not stream_closed:
                        self._stream_event(
                            {
                                "type": "error",
                                "ok": False,
                                "message": f"Server error: {exc}",
                            }
                        )
                finally:
                    # Restore previous language
                    cfg["speech_language"] = prev_language
                    cfg["typed_language"] = prev_typed_language
                return

            try:
                kwargs = {
                    "typed_input": True,
                    "bypass_wake_word": True,
                    "gui_fast": gui_fast_requested,
                    "request_context": request_context,
                }
                try:
                    result = handle_command(text, speaker, **kwargs)
                except TypeError as exc:
                    if "request_context" not in str(exc):
                        raise
                    kwargs.pop("request_context", None)
                    result = handle_command(text, speaker, **kwargs)
                if is_gui_client:
                    _speak_gui_result(speaker, result, cfg)
                self._send_json(200, {"ok": bool(result.ok), "message": str(result.message)})
            except Exception as exc:
                audit({"type": "remote_error", "error": str(exc)})
                self._send_json(500, {"ok": False, "message": f"Server error: {exc}"})
            finally:
                # Restore previous language
                cfg["speech_language"] = prev_language
                cfg["typed_language"] = prev_typed_language

        def log_message(self, format, *args) -> None:
            del format, args
            return

    class QuietThreadingHTTPServer(ThreadingHTTPServer):
        daemon_threads = True

        def handle_error(self, request, client_address):
            exc_type, _, _ = sys.exc_info()
            if exc_type and issubclass(
                exc_type,
                (ConnectionResetError, BrokenPipeError, ConnectionAbortedError, TimeoutError, ssl.SSLEOFError, ssl.SSLError),
            ):
                return
            super().handle_error(request, client_address)

    httpd = QuietThreadingHTTPServer((host, port), Handler)
    
    # Setup HTTPS with SSL/TLS for encrypted remote communication
    cert_path = os.path.join(os.path.dirname(__file__), "data", "security", "cert.pem")
    key_path = os.path.join(os.path.dirname(__file__), "data", "security", "key.pem")
    
    https_enabled = bool(cfg.get("server_https_enabled", False))

    if https_enabled and os.path.isfile(cert_path) and os.path.isfile(key_path):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert_path, key_path)
        # Enforce modern TLS only (TLS 1.2+)
        context.options |= ssl.OP_NO_TLSv1 | ssl.OP_NO_TLSv1_1
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
        serving_https = True
        protocol = "HTTPS"
    else:
        serving_https = False
        protocol = "HTTP"
        if https_enabled:
            audit({"type": "server_ssl_missing", "cert_path": cert_path, "key_path": key_path})
        else:
            audit({"type": "server_ssl_disabled", "reason": "server_https_enabled_false"})
    
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    speaker.speak(localized_text("remote_server_running", host=host, port=port) + f" [{protocol}]")
