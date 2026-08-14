"""
Anora Voice Operations Module
=============================

Voice input/output helpers extracted from anora.py.

Public API:
- powershell_single_quote(text)
- powershell_array(values)
- get_tts_diagnostics()
- accepted_wake_words()
- strip_wake_word_prefix(text)
- Speaker
- listen_voice_once(timeout_s=None, phrase_time_limit_s=None, retries=None)
"""

import queue
import re
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from anora_services.stt_service import VoiceResult


def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import (
        CFG,
        _ANORA_SERVICES_AVAILABLE,
        _svc_get_windows_tts_diagnostics,
        _svc_listen_voice_once,
        _svc_speak_with_powershell,
        audit,
        get_language_profile,
        resolve_language_name,
        stt_language_candidates_for_session,
    )

    state = {
        "CFG": CFG,
        "_ANORA_SERVICES_AVAILABLE": _ANORA_SERVICES_AVAILABLE,
        "_svc_get_windows_tts_diagnostics": _svc_get_windows_tts_diagnostics,
        "_svc_listen_voice_once": _svc_listen_voice_once,
        "_svc_speak_with_powershell": _svc_speak_with_powershell,
    }
    deps = {
        "audit": audit,
        "get_language_profile": get_language_profile,
        "resolve_language_name": resolve_language_name,
        "stt_language_candidates_for_session": stt_language_candidates_for_session,
    }
    return state, deps


def powershell_single_quote(text: str) -> str:
    return "'" + (text or "").replace("'", "''") + "'"


def powershell_array(values: List[str]) -> str:
    return "@(" + ", ".join(powershell_single_quote(value) for value in values) + ")"


def get_tts_diagnostics() -> Dict[str, Any]:
    state, deps = _runtime()
    language_profile = deps["get_language_profile"]()
    payload: Dict[str, Any] = {
        "language": str(state["CFG"].get("speech_language", "english")),
        "display": str(language_profile.get("display", state["CFG"].get("speech_language", "english"))),
        "tts_cultures": list(language_profile.get("tts_cultures", [])),
        "voice_keywords": list(language_profile.get("voice_keywords", [])),
        "sapi_lcid_hints": list(language_profile.get("sapi_lcid_hints", [])),
        "effective_backend": "none",
        "effective_voice": "",
        "effective_reason": "none",
    }

    if state["_ANORA_SERVICES_AVAILABLE"] and state["_svc_get_windows_tts_diagnostics"] is not None:
        try:
            diagnostics = state["_svc_get_windows_tts_diagnostics"](
                state["CFG"],
                deps["get_language_profile"],
                powershell_array,
            )
            if isinstance(diagnostics, dict):
                payload.update(diagnostics)
            return payload
        except Exception as exc:
            payload["error"] = str(exc)
            return payload

    payload["error"] = "tts diagnostics service is unavailable"
    return payload


def accepted_wake_words() -> List[str]:
    state, _ = _runtime()
    primary = str(state["CFG"].get("assistant_name", "Anora")).strip().lower()
    legacy_raw = state["CFG"].get("legacy_wake_words", [])
    legacy = [str(item).strip().lower() for item in legacy_raw if str(item).strip()]
    words: List[str] = []
    if primary:
        words.append(primary)
    for item in legacy:
        if item and item not in words:
            words.append(item)
    return words


def strip_wake_word_prefix(text: str) -> Tuple[bool, str]:
    raw = (text or "").strip()
    lowered = raw.lower()
    for wake_word in accepted_wake_words():
        if lowered.startswith(wake_word):
            return True, raw[len(wake_word):].strip(" ,:.-")
    return False, raw


class Speaker:
    # ── ACCESSIBILITY NOTE ──────────────────────────────────────────────
    # Speaker operates in a Dual-Mode architecture (TTS + Text) so that
    # blind and visually-impaired users always receive audio feedback.
    # The ``mode`` attribute tracks the current interaction mode:
    #   "dual"  – both TTS voice output and text are active (default)
    #   "text"  – voice muted; text-only output for quiet environments
    # Mute/unmute toggle ``enabled`` without breaking the security
    # handshake — the Speaker continues to queue and print responses
    # even when muted, so no approval or safety prompts are lost.
    # ────────────────────────────────────────────────────────────────────

    def __init__(self, enabled: bool = True):
        state, deps = _runtime()
        self.enabled = enabled
        self.mode: str = "dual" if enabled else "text"
        self._tts_response_end = object()
        self._tts_shutdown = object()
        self._tts_queue: "queue.Queue[Any]" = queue.Queue()
        self._tts_ready = threading.Event()
        self._barge_in_event = threading.Event()
        self._tts_thread = None
        self._init_error = None
        if enabled:
            self._tts_thread = threading.Thread(target=self._tts_worker, daemon=True)
            self._tts_thread.start()
            # Don't block main thread — the worker will finish its TTS probe in
            # the background and start consuming any queued speech items as soon
            # as it's ready.  This saves up to 10 s of startup latency.
            print("[TTS] Worker thread started (probing in background).")

    def _speak_with_powershell(self, text: str, speech_language: Optional[str] = None) -> bool:
        state, deps = _runtime()

        if state["_ANORA_SERVICES_AVAILABLE"]:
            try:
                return state["_svc_speak_with_powershell"](
                    text,
                    state["CFG"],
                    deps["get_language_profile"],
                    powershell_array,
                    deps["audit"],
                    interrupt_event=self._barge_in_event,
                    speech_language_override=speech_language,
                )
            except Exception:
                pass  # fall back to inline

        cleaned = (text or "").strip()
        if not cleaned:
            return False

        # PowerShell single-quoted string escaping.
        escaped = cleaned.replace("'", "''")
        language_profile = deps["get_language_profile"]()
        voice_keywords = powershell_array(language_profile.get("voice_keywords", []))
        sapi_lcid_hints = powershell_array(language_profile.get("sapi_lcid_hints", []))
        tts_cultures = powershell_array(language_profile.get("tts_cultures", []))

        # Try COM SAPI first, then .NET System.Speech as fallback.
        sapi_script = (
            f"$voiceKeywords = {voice_keywords}; "
            f"$lcidHints = {sapi_lcid_hints}; "
            "$v = New-Object -ComObject SAPI.SpVoice; "
            "$v.Volume = 100; "
            "$v.Rate = 0; "
            "$voices = $v.GetVoices(); "
            "foreach ($candidate in $voices) { "
            "  $description = ''; $langAttr = ''; "
            "  try { $description = $candidate.GetDescription() } catch {} "
            "  try { $langAttr = $candidate.GetAttribute('Language') } catch {} "
            "  $descriptionLower = ('' + $description).ToLowerInvariant(); "
            "  $langLower = ('' + $langAttr).ToLowerInvariant(); "
            "  $matched = $false; "
            "  foreach ($keyword in $voiceKeywords) { if ($descriptionLower.Contains($keyword)) { $matched = $true; break } } "
            "  if (-not $matched) { foreach ($lcid in $lcidHints) { if ($langLower.Contains($lcid)) { $matched = $true; break } } } "
            "  if ($matched) { $v.Voice = $candidate; break } "
            "} "
            f"[void]$v.Speak('{escaped}');"
        )
        dotnet_script = (
            f"$desiredCultures = {tts_cultures}; "
            f"$voiceKeywords = {voice_keywords}; "
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 0; $s.Volume = 100; "
            "$voices = $s.GetInstalledVoices(); "
            "foreach ($installed in $voices) { "
            "  $info = $installed.VoiceInfo; $cultureName = ''; $voiceName = ''; "
            "  try { $cultureName = $info.Culture.Name } catch {} "
            "  try { $voiceName = $info.Name } catch {} "
            "  $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
            "  $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
            "  $matched = $false; "
            "  foreach ($desiredCulture in $desiredCultures) { "
            "    $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
            "    $desiredPrefix = $desiredCultureLower.Split('-')[0]; "
            "    if ($cultureLower -eq $desiredCultureLower -or $cultureLower.StartsWith($desiredPrefix + '-')) { $matched = $true; break } "
            "  } "
            "  if (-not $matched) { foreach ($keyword in $voiceKeywords) { if ($voiceNameLower.Contains($keyword)) { $matched = $true; break } } } "
            "  if ($matched -and $voiceName) { $s.SelectVoice($voiceName); break } "
            "} "
            f"$s.Speak('{escaped}'); "
            "$s.Dispose()"
        )

        scripts = [
            ("sapi", sapi_script),
            ("system_speech", dotnet_script),
        ]

        last_err = "unknown"
        for backend, script in scripts:
            try:
                result = subprocess.run(
                    ["powershell", "-NoProfile", "-Command", script],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                if result.returncode == 0:
                    deps["audit"]({
                        "type": "tts_speak_ok",
                        "text_len": len(cleaned),
                        "backend": backend,
                        "language": state["CFG"].get("speech_language", "english"),
                    })
                    print(f"[TTS OK] {len(cleaned)} chars ({backend})")
                    return True
                last_err = (result.stderr or result.stdout or "unknown error").strip()[:300]
                deps["audit"]({"type": "tts_backend_failed", "backend": backend, "error": last_err})
                print(f"[TTS backend failed] {backend}: {last_err}")
            except Exception as exc:
                last_err = str(exc)
                deps["audit"]({"type": "tts_backend_failed", "backend": backend, "error": last_err})
                print(f"[TTS backend failed] {backend}: {last_err}")

        deps["audit"]({"type": "tts_error", "error": last_err, "backend": "all"})
        print(f"[TTS error] all backends failed: {last_err}")
        return False

    def _tts_worker(self) -> None:
        _, deps = _runtime()
        # Do not block queue consumption with a startup probe.
        # First utterance can otherwise wait several seconds before any audio starts.
        self._tts_ready.set()
        deps["audit"]({"type": "tts_init_success", "backend": "lazy_windows_tts"})

        while True:
            item = self._tts_queue.get()
            if item is self._tts_shutdown:
                break
            if item is self._tts_response_end:
                continue
            # Items are (text, language) tuples so the voice matches the
            # language chosen when the utterance was queued — not whatever the
            # (possibly since-restored) cfg says now.
            if isinstance(item, tuple):
                seg_text, seg_lang = item
            else:
                seg_text, seg_lang = item, None
            text = (seg_text or "").strip()
            if not self.enabled or not text:
                continue
            ok = self._speak_with_powershell(text, seg_lang)
            if not ok:
                # On interruption, discard remainder of the current response only.
                self._drain_tts_until_response_end()

    def _drain_tts_until_response_end(self) -> None:
        while True:
            try:
                item = self._tts_queue.get_nowait()
            except queue.Empty:
                break
            if item is self._tts_response_end or item is self._tts_shutdown:
                break

    def shutdown(self) -> None:
        if self._tts_thread and self._tts_thread.is_alive():
            self._barge_in_event.set()
            self._tts_queue.put(self._tts_shutdown)
            self._tts_thread.join(timeout=1)

    def stop_speaking_now(self) -> None:
        # Used by voice barge-in: stop current speech and clear queued speech.
        _, deps = _runtime()
        self._barge_in_event.set()
        try:
            while True:
                self._tts_queue.get_nowait()
        except queue.Empty:
            pass
        deps["audit"]({"type": "tts_barge_in_stop"})

    def mute(self) -> None:
        _, deps = _runtime()
        self.enabled = False
        self.mode = "text"
        deps["audit"]({"type": "tts_muted"})

    def unmute(self) -> None:
        _, deps = _runtime()
        self.enabled = True
        self.mode = "dual"
        deps["audit"]({"type": "tts_unmuted"})

    def speak(self, text: str) -> None:
        state, deps = _runtime()

        if not text:
            return

        def _sanitize_for_tts(raw: str) -> str:
            cleaned = (raw or "").strip()
            if not cleaned:
                return ""
            # Remove dangling unmatched quote at the end (common model artifact)
            if cleaned.endswith('"') and cleaned.count('"') % 2 == 1:
                cleaned = cleaned[:-1].rstrip()
            return cleaned

        def _split_for_tts(raw: str, max_len: int) -> List[str]:
            cleaned = _sanitize_for_tts(raw)
            if len(cleaned) <= max_len:
                return [cleaned] if cleaned else []

            chunks: List[str] = []
            parts = re.split(r"(?<=[.!?])\s+", cleaned)
            current = ""
            for part in parts:
                segment = part.strip()
                if not segment:
                    continue
                candidate = (current + " " + segment).strip() if current else segment
                if len(candidate) <= max_len:
                    current = candidate
                    continue

                if current:
                    chunks.append(current)
                if len(segment) <= max_len:
                    current = segment
                    continue

                words = segment.split()
                rolling = ""
                for word in words:
                    test = (rolling + " " + word).strip() if rolling else word
                    if len(test) <= max_len:
                        rolling = test
                    else:
                        if rolling:
                            chunks.append(rolling)
                        rolling = word
                current = rolling

            if current:
                chunks.append(current)
            return chunks

        cleaned_text = _sanitize_for_tts(text)
        if not cleaned_text:
            return

        default_max_len = int(state["CFG"].get("tts_segment_max_chars", 220))
        speech_language = str(state["CFG"].get("speech_language", "english")).strip().lower()
        piper_enabled = bool(state["CFG"].get("piper_enabled", False))
        piper_prefer_for_dutch = bool(state["CFG"].get("piper_prefer_for_dutch", True))
        piper_prefer_for_french = bool(state["CFG"].get("piper_prefer_for_french", True))
        piper_prefer_for_english = bool(state["CFG"].get("piper_prefer_for_english", True))
        using_piper = piper_enabled and (
            (speech_language == "dutch" and piper_prefer_for_dutch)
            or (speech_language == "french" and piper_prefer_for_french)
            or (speech_language == "english" and piper_prefer_for_english)
        )
        if using_piper:
            # Smaller first chunk for Piper makes audio begin noticeably faster.
            max_len = int(state["CFG"].get("tts_segment_max_chars_piper", 90))
            if max_len <= 0:
                max_len = 90
            max_len = min(default_max_len, max_len)
        else:
            max_len = default_max_len
        if max_len <= 0:
            max_len = 220

        # SECURITY GATE: Text output is ALWAYS printed regardless of mute state,
        # ensuring blind-accessible prompts (link-approval, safety warnings) are
        # never silently suppressed.  Voice output follows only when enabled.
        print(f"{state['CFG']['assistant_name']}: {cleaned_text}")
        if self.enabled:
            self._barge_in_event.clear()
            if not self._tts_thread or not self._tts_thread.is_alive():
                deps["audit"]({"type": "tts_worker_dead", "text_len": len(cleaned_text)})
                print(f"[TTS worker dead] Attempting direct speak: {cleaned_text[:50]}")
                ok = True
                for segment in _split_for_tts(cleaned_text, max_len=max_len):
                    if not self._speak_with_powershell(segment, speech_language):
                        ok = False
                        break
                if ok:
                    deps["audit"]({"type": "tts_direct_speak_success", "backend": "powershell"})
                else:
                    deps["audit"]({"type": "tts_direct_speak_failed", "backend": "powershell"})
                return
            segments = _split_for_tts(cleaned_text, max_len=max_len)
            for segment in segments:
                self._tts_queue.put((segment, speech_language))
            self._tts_queue.put(self._tts_response_end)


def listen_voice_once(
    timeout_s: Optional[int] = None,
    phrase_time_limit_s: Optional[int] = None,
    retries: Optional[int] = None,
) -> VoiceResult:
    state, deps = _runtime()

    if state["_ANORA_SERVICES_AVAILABLE"]:
        try:
            effective_cfg = dict(state["CFG"])
            if timeout_s is not None:
                effective_cfg["listen_timeout_seconds"] = timeout_s
            if phrase_time_limit_s is not None:
                effective_cfg["listen_phrase_time_limit_seconds"] = phrase_time_limit_s
            if retries is not None:
                effective_cfg["listen_retries"] = retries
            return state["_svc_listen_voice_once"](
                effective_cfg,
                deps["stt_language_candidates_for_session"],
                deps["resolve_language_name"],
                deps["audit"],
            )
        except Exception:
            pass  # fall back to inline

    try:
        import speech_recognition as sr
    except Exception:
        return VoiceResult(status="error")

    timeout_s = timeout_s if timeout_s is not None else int(state["CFG"].get("listen_timeout_seconds", 6))
    phrase_time_limit_s = phrase_time_limit_s if phrase_time_limit_s is not None else int(state["CFG"].get("listen_phrase_time_limit_seconds", 10))
    retries = retries if retries is not None else int(state["CFG"].get("listen_retries", 2))
    ambient_dur = float(state["CFG"].get("ambient_noise_duration", 0.5))

    recognizer = sr.Recognizer()
    # Dynamic energy threshold adapts to room noise automatically
    recognizer.dynamic_energy_threshold = True
    recognizer.pause_threshold = 0.8  # seconds of silence to end phrase

    def recognize_with_fallback(audio_blob) -> str:
        providers = state["CFG"].get("stt_provider_order", ["google", "sphinx"])
        for provider in providers:
            try:
                if provider == "google":
                    text = ""
                    for language_code in deps["stt_language_candidates_for_session"]():
                        try:
                            text = recognizer.recognize_google(audio_blob, language=language_code)
                            if text:
                                deps["audit"]({"type": "stt_recognized", "provider": provider, "language": language_code})
                                return text
                        except sr.UnknownValueError:
                            continue
                elif provider == "sphinx":
                    if deps["resolve_language_name"](str(state["CFG"].get("speech_language", "english"))) != "english":
                        continue
                    text = recognizer.recognize_sphinx(audio_blob)
                else:
                    continue
                if text:
                    return text
            except sr.UnknownValueError:
                continue
            except Exception as exc:
                deps["audit"]({"type": "stt_provider_error", "provider": provider, "error": str(exc)})
                continue
        return ""

    for attempt in range(max(1, retries)):
        try:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source, duration=ambient_dur)
                audio = recognizer.listen(
                    source,
                    timeout=timeout_s,
                    phrase_time_limit=phrase_time_limit_s,
                )
            text = recognize_with_fallback(audio)
            if text:
                return VoiceResult(text=text, status="ok")
        except sr.WaitTimeoutError:
            return VoiceResult(status="timeout")
        except sr.UnknownValueError:
            if attempt < retries - 1:
                time.sleep(0.3)
                continue  # retry if speech was heard but not understood
        except OSError:
            deps["audit"]({"type": "stt_no_microphone"})
            return VoiceResult(status="no_microphone")
        except Exception:
            return VoiceResult(status="error")
    return VoiceResult(status="recognition_failed")
