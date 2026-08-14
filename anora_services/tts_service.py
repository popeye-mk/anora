import locale
import os
import json
import math
import subprocess
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

try:
    import winsound
except Exception:
    winsound = None


def _play_wav_crossplatform(wav_path: str) -> None:
    """Play a WAV file using the best available backend.

    Windows: winsound.PlaySound (blocking).
    Linux/macOS: tries aplay, paplay, ffplay, then afplay in order.
    """
    if winsound is not None:
        winsound.PlaySound(wav_path, winsound.SND_FILENAME)
        return

    import shutil

    for player_cmd in (
        ["aplay", "-q", wav_path],           # ALSA (most Linux)
        ["paplay", wav_path],                # PulseAudio
        ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", wav_path],  # FFmpeg
        ["afplay", wav_path],                # macOS
    ):
        exe = shutil.which(player_cmd[0])
        if exe:
            subprocess.run(player_cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return

    raise RuntimeError("No audio player found (install aplay, paplay, or ffplay)")


_WINDOWS_BACKEND_PREFERENCE: Dict[str, str] = {}


def _resolve_cfg_path(path_value: Any) -> str:
    raw = str(path_value or "").strip()
    if not raw:
        return ""
    return os.path.abspath(raw)


def _resolve_piper_config(
    cfg: Dict[str, Any],
    speech_language: str,
) -> Tuple[List[str], str]:
    """Resolve Piper TTS config and return (base_cmd, error_str).

    base_cmd is [exe, --model, model, optionally --length_scale and --speaker].
    The caller must append ["--output_file", wav_path] before running.
    Returns ([], error_str) on misconfiguration or missing files.
    """
    piper_exe = _resolve_cfg_path(cfg.get("piper_executable_path", ""))
    lang = str(speech_language or "").strip().lower()
    if lang == "french":
        piper_model = _resolve_cfg_path(cfg.get("piper_model_fr_be_path", ""))
    elif lang == "dutch":
        piper_model = _resolve_cfg_path(cfg.get("piper_model_nl_be_path", ""))
    else:
        # English (and any other language) uses the English voice model.
        # If it isn't installed, the caller falls back to espeak.
        piper_model = _resolve_cfg_path(cfg.get("piper_model_en_path", ""))
        if not piper_model:
            return [], "language_not_supported_by_piper"
    piper_speaker = str(cfg.get("piper_speaker_id", "")).strip()
    # Language-specific speeds (piper_speed_en/fr/nl); fallback to global piper_speed.
    if lang == "french":
        piper_speed = cfg.get("piper_speed_fr", None) or cfg.get("piper_speed", None)
    elif lang == "dutch":
        piper_speed = cfg.get("piper_speed_nl", None) or cfg.get("piper_speed", None)
    else:
        piper_speed = cfg.get("piper_speed_en", None) or cfg.get("piper_speed", None)
    piper_length_scale = cfg.get("piper_length_scale", None)

    if not piper_exe or not piper_model:
        return [], "not_configured"
    if not os.path.isfile(piper_exe):
        return [], f"missing_executable: {piper_exe}"
    if not os.path.isfile(piper_model):
        return [], f"missing_model: {piper_model}"

    if piper_speed is not None:
        try:
            speed = float(piper_speed)
        except Exception:
            speed = 0.9
        if speed <= 0:
            speed = 0.9
        length_scale = 1.0 / speed
    else:
        try:
            length_scale = 1.0 / 0.9 if piper_length_scale is None else float(piper_length_scale)
        except Exception:
            length_scale = 1.0 / 0.9

    cmd: List[str] = [piper_exe, "--model", piper_model]
    if length_scale > 0:
        cmd.extend(["--length_scale", str(length_scale)])
    if piper_speaker:
        cmd.extend(["--speaker", piper_speaker])
    return cmd, ""


def _speak_with_piper(
    text: str,
    cfg: Dict[str, Any],
    speech_language: str,
    audit_cb: Callable[[dict], None],
    interrupt_event: Optional[threading.Event],
) -> Tuple[bool, str]:

    speech_language = str(speech_language or "").strip().lower()
    cmd_base, piper_err = _resolve_piper_config(cfg, speech_language)
    if piper_err:
        return False, piper_err

    fd, wav_path = tempfile.mkstemp(prefix="anora_tts_", suffix=".wav")
    os.close(fd)
    cmd = cmd_base + ["--output_file", wav_path]

    try:
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        if proc.stdin is not None:
            try:
                proc.stdin.write(text)
                proc.stdin.close()
            except OSError:
                # Piper may have exited early (e.g. bad model) → broken pipe.
                pass
            finally:
                # Detach stdin so the proc.communicate() call below does not
                # re-flush an already-closed handle. communicate() only
                # catches BrokenPipeError there, so a flush on a closed
                # stdin otherwise raises "ValueError: I/O operation on
                # closed file" and aborts an otherwise-successful synth.
                proc.stdin = None

        started = time.time()
        timeout_seconds = int(cfg.get("piper_timeout_seconds", 18))
        while True:
            if interrupt_event is not None and interrupt_event.is_set():
                try:
                    proc.terminate()
                except Exception:
                    pass
                return False, "interrupted"

            if proc.poll() is not None:
                break

            if time.time() - started > timeout_seconds:
                try:
                    proc.kill()
                except Exception:
                    pass
                return False, "timeout"

            time.sleep(0.05)

        stdout, stderr = proc.communicate(timeout=timeout_seconds)
        if proc.returncode != 0:
            return False, (stderr or stdout or "piper failed").strip()[:300]
        if not os.path.exists(wav_path) or os.path.getsize(wav_path) == 0:
            return False, "piper produced no audio"

        _play_wav_crossplatform(wav_path)
        return True, ""
    except Exception as exc:
        return False, str(exc)
    finally:
        try:
            os.remove(wav_path)
        except Exception:
            pass


def synthesize_piper_wav_bytes(
    text: str,
    cfg: Dict[str, Any],
    speech_language: str,
) -> Tuple[Optional[bytes], str]:
    cleaned = (text or "").strip()
    if not cleaned:
        return None, "empty_text"

    speech_language = str(speech_language or "").strip().lower()
    cmd_base, piper_err = _resolve_piper_config(cfg, speech_language)
    if piper_err:
        return None, piper_err

    fd, wav_path = tempfile.mkstemp(prefix="anora_tts_web_", suffix=".wav")
    os.close(fd)
    cmd = cmd_base + ["--output_file", wav_path]

    timeout_seconds = int(cfg.get("piper_timeout_seconds", 18))

    try:
        proc = subprocess.run(
            cmd,
            input=cleaned,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
        if proc.returncode != 0:
            return None, (proc.stderr or proc.stdout or "piper failed").strip()[:300]
        if not os.path.exists(wav_path) or os.path.getsize(wav_path) == 0:
            return None, "piper produced no audio"
        with open(wav_path, "rb") as wav_file:
            wav_bytes = wav_file.read()
        if not wav_bytes:
            return None, "piper produced empty audio"
        return wav_bytes, ""
    except subprocess.TimeoutExpired:
        return None, "timeout"
    except Exception as exc:
        return None, str(exc)
    finally:
        try:
            os.remove(wav_path)
        except Exception:
            pass


def _run_powershell_interruptible(
    script: str,
    timeout_seconds: int,
    interrupt_event: Optional[threading.Event],
) -> Tuple[bool, str]:
    # Pipe the script via stdin instead of the command line to avoid
    # Windows command-line escaping issues with apostrophes, quotes,
    # parentheses, and other characters in TTS text.
    proc = subprocess.Popen(
        ["powershell", "-NoProfile", "-Command", "-"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    if proc.stdin is not None:
        try:
            proc.stdin.write(script)
            proc.stdin.close()
        except OSError:
            pass
        finally:
            # See _speak_with_piper: prevent communicate() below from
            # re-flushing a closed stdin ("ValueError: I/O operation on
            # closed file").
            proc.stdin = None

    started = time.time()
    while True:
        if interrupt_event is not None and interrupt_event.is_set():
            try:
                proc.terminate()
            except Exception:
                pass
            return False, "interrupted"

        if proc.poll() is not None:
            break

        if time.time() - started > timeout_seconds:
            try:
                proc.kill()
            except Exception:
                pass
            return False, "timeout"

        time.sleep(0.05)

    stdout, stderr = proc.communicate(timeout=timeout_seconds)
    if proc.returncode == 0:
        return True, ""
    return False, (stderr or stdout or "unknown error").strip()[:300]


def _compute_windows_tts_timeout_seconds(text: str, cfg: Dict[str, Any]) -> int:
    # Keep backwards compatibility with a fixed override if user explicitly sets it.
    fixed = cfg.get("windows_tts_timeout_seconds", None)
    try:
        if fixed is not None:
            fixed_int = int(fixed)
            if fixed_int > 0:
                return fixed_int
    except Exception:
        pass

    text_len = len(str(text or ""))
    min_seconds = int(cfg.get("windows_tts_timeout_min_seconds", 12))
    max_seconds = int(cfg.get("windows_tts_timeout_max_seconds", 120))
    chars_per_second = float(cfg.get("windows_tts_chars_per_second", 13.0))
    if chars_per_second <= 0:
        chars_per_second = 13.0

    # Estimate utterance duration and add startup/selection buffer.
    estimated_speech_seconds = float(text_len) / chars_per_second
    timeout = int(math.ceil(estimated_speech_seconds + 10.0))
    if timeout < min_seconds:
        timeout = min_seconds
    if timeout > max_seconds:
        timeout = max_seconds
    return timeout


def speak_with_powershell(
    text: str,
    cfg: Dict[str, Any],
    get_language_profile_cb: Callable[[], Dict[str, Any]],
    powershell_array_cb: Callable[[Any], str],
    audit_cb: Callable[[dict], None],
    interrupt_event: Optional[threading.Event] = None,
    *,
    simplified_mode: bool = False,
    speech_language_override: Optional[str] = None,
) -> bool:
    cleaned = (text or "").strip()
    if not cleaned:
        return False

    # ── Simplified-mode TTS adjustments ───────────────────────────────
    from anora_core.voice.simplified_mode import apply_tts_params, simplify_text

    if simplified_mode:
        cleaned = simplify_text(cleaned, simplified=True)

    tts_params = apply_tts_params(1.0, 100.0, simplified=simplified_mode)
    _sapi_rate = int(tts_params["rate"])       # SAPI Rate is integer -10..10; 1 normal
    _sapi_volume = min(int(tts_params["volume"]), 100)  # SAPI Volume caps at 100
    _dotnet_rate = int(tts_params["rate"])
    _dotnet_volume = min(int(tts_params["volume"]), 100)

    if simplified_mode:
        # For SAPI, Rate is -10..10 scale; -3 is noticeably slower
        _sapi_rate = -3
        _dotnet_rate = -3
        _sapi_volume = 100
        _dotnet_volume = 100

    # Prefer an explicit per-utterance language (captured when this speech was
    # queued) over the live cfg — the cfg language may have already been
    # restored by the caller (e.g. the remote server) before the async TTS
    # worker actually speaks, which otherwise yields the wrong voice.
    speech_language = str(
        speech_language_override or cfg.get("speech_language", "english")
    ).strip().lower()
    piper_enabled = bool(cfg.get("piper_enabled", False))
    piper_prefer_for_dutch = bool(cfg.get("piper_prefer_for_dutch", True))
    piper_prefer_for_french = bool(cfg.get("piper_prefer_for_french", True))
    piper_prefer_for_english = bool(cfg.get("piper_prefer_for_english", True))
    should_try_piper = piper_enabled and (
        (speech_language == "dutch" and piper_prefer_for_dutch)
        or (speech_language == "french" and piper_prefer_for_french)
        or (speech_language == "english" and piper_prefer_for_english)
    )
    if should_try_piper:
        ok, piper_err = _speak_with_piper(cleaned, cfg, speech_language, audit_cb, interrupt_event)
        if ok:
            audit_cb(
                {
                    "type": "tts_speak_ok",
                    "text_len": len(cleaned),
                    "backend": "piper",
                    "language": speech_language,
                }
            )
            print(f"[TTS OK] {len(cleaned)} chars (piper)")
            return True
        if piper_err == "interrupted":
            audit_cb({"type": "tts_interrupted", "backend": "piper", "text_len": len(cleaned)})
            return False
        if piper_err != "not_configured":
            audit_cb({"type": "tts_backend_failed", "backend": "piper", "error": piper_err})
            print(f"[TTS backend failed] piper: {piper_err}")

    # ── Linux / macOS: use espeak-ng (or espeak) when SAPI is unavailable ──
    if os.name != "nt":
        import shutil

        _ESPEAK_LANG_MAP = {
            "english": "en", "dutch": "nl", "french": "fr",
        }
        espeak_bin = shutil.which("espeak-ng") or shutil.which("espeak")
        if espeak_bin:
            espeak_lang = _ESPEAK_LANG_MAP.get(speech_language, "en")
            try:
                proc = subprocess.run(
                    [espeak_bin, "-v", espeak_lang, cleaned],
                    capture_output=True, timeout=60,
                )
                if proc.returncode == 0:
                    audit_cb({
                        "type": "tts_speak_ok", "text_len": len(cleaned),
                        "backend": "espeak", "language": speech_language,
                    })
                    print(f"[TTS OK] {len(cleaned)} chars (espeak)")
                    return True
                audit_cb({"type": "tts_backend_failed", "backend": "espeak",
                           "error": (proc.stderr or b"").decode(errors="replace")[:200]})
            except Exception as exc:
                audit_cb({"type": "tts_backend_failed", "backend": "espeak", "error": str(exc)})
                print(f"[TTS backend failed] espeak: {exc}")
        else:
            audit_cb({"type": "tts_error", "error": "no_tts_backend", "backend": "linux"})
            print("[TTS error] No TTS backend available on Linux (install espeak-ng)")
        return False

    # ── Windows: SAPI / System.Speech via PowerShell ──
    # Sanitize for PowerShell single-quoted string embedding:
    # - backtick is PowerShell's escape char and breaks parsing even inside single quotes
    # - normalize newlines to spaces so the one-liner script stays on one logical line
    # - strip null bytes and control characters that can corrupt PS parsing
    # - strip characters that can't be encoded by the system's charmap codec
    #   (e.g. emoji from weather APIs) — TTS engines can't speak them anyway
    ps_safe = (
        cleaned
        .replace("`", "")
        .replace("\x00", "")
        .replace("\r\n", " ")
        .replace("\r", " ")
        .replace("\n", " ")
    )
    _ps_enc = locale.getpreferredencoding(False) or "utf-8"
    try:
        ps_safe = ps_safe.encode(_ps_enc, errors="ignore").decode(_ps_enc)
    except Exception:
        ps_safe = ps_safe.encode("ascii", errors="ignore").decode("ascii")
    escaped = ps_safe.replace("'", "''")
    language_profile = get_language_profile_cb()
    voice_keywords = powershell_array_cb(language_profile.get("voice_keywords", []))
    sapi_lcid_hints = powershell_array_cb(language_profile.get("sapi_lcid_hints", []))
    tts_cultures = powershell_array_cb(language_profile.get("tts_cultures", []))

    sapi_script = (
        f"$voiceKeywords = {voice_keywords}; "
        f"$lcidHints = {sapi_lcid_hints}; "
        "$v = New-Object -ComObject SAPI.SpVoice; "
        f"$v.Volume = {_sapi_volume}; "
        f"$v.Rate = {_sapi_rate}; "
        "$voices = $v.GetVoices(); "
        "$selected = $null; "
        "$preferred = $null; "
        "foreach ($lcid in $lcidHints) { "
        "  foreach ($candidate in $voices) { "
        "    $langAttr = ''; "
        "    $description = ''; "
        "    try { $langAttr = $candidate.GetAttribute('Language') } catch {} "
        "    try { $description = $candidate.GetDescription() } catch {} "
        "    $langLower = ('' + $langAttr).ToLowerInvariant(); "
        "    $descriptionLower = ('' + $description).ToLowerInvariant(); "
        "    if (-not $langLower.Contains($lcid)) { continue } "
        "    foreach ($keyword in $voiceKeywords) { "
        "      if ($descriptionLower.Contains($keyword)) { $preferred = $candidate; break } "
        "    } "
        "    if ($preferred) { break } "
        "  } "
        "  if ($preferred) { break } "
        "} "
        "if ($preferred) { $selected = $preferred } "
        "if (-not $selected) { "
        "foreach ($lcid in $lcidHints) { "
        "  foreach ($candidate in $voices) { "
        "    $langAttr = ''; "
        "    try { $langAttr = $candidate.GetAttribute('Language') } catch {} "
        "    $langLower = ('' + $langAttr).ToLowerInvariant(); "
        "    if ($langLower.Contains($lcid)) { $selected = $candidate; break } "
        "  } "
        "  if ($selected) { break } "
        "} "
        "} "
        "if (-not $selected) { "
        "  foreach ($candidate in $voices) { "
        "    $description = ''; "
        "    try { $description = $candidate.GetDescription() } catch {} "
        "    $descriptionLower = ('' + $description).ToLowerInvariant(); "
        "    foreach ($keyword in $voiceKeywords) { "
        "      if ($descriptionLower.Contains($keyword)) { $selected = $candidate; break } "
        "    } "
        "    if ($selected) { break } "
        "  } "
        "} "
        "if ($selected) { $v.Voice = $selected } "
        f"[void]$v.Speak('{escaped}');"
    )

    dotnet_script = (
        f"$desiredCultures = {tts_cultures}; "
        f"$voiceKeywords = {voice_keywords}; "
        "Add-Type -AssemblyName System.Speech; "
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        f"$s.Rate = {_dotnet_rate}; $s.Volume = {_dotnet_volume}; "
        "$voices = $s.GetInstalledVoices(); "
        "$selectedVoice = ''; "
        "foreach ($desiredCulture in $desiredCultures) { "
        "  $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "  foreach ($installed in $voices) { "
        "    $info = $installed.VoiceInfo; $cultureName = ''; $voiceName = ''; "
        "    try { $cultureName = $info.Culture.Name } catch {} "
        "    try { $voiceName = $info.Name } catch {} "
        "    $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "    $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "    if ($cultureLower -ne $desiredCultureLower -or -not $voiceName) { continue } "
        "    foreach ($keyword in $voiceKeywords) { "
        "      if ($voiceNameLower.Contains($keyword)) { $selectedVoice = $voiceName; break } "
        "    } "
        "    if ($selectedVoice) { break } "
        "  } "
        "  if ($selectedVoice) { break } "
        "} "
        "foreach ($desiredCulture in $desiredCultures) { "
        "  $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "  foreach ($installed in $voices) { "
        "    $info = $installed.VoiceInfo; $cultureName = ''; $voiceName = ''; "
        "    try { $cultureName = $info.Culture.Name } catch {} "
        "    try { $voiceName = $info.Name } catch {} "
        "    $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "    if ($cultureLower -eq $desiredCultureLower -and $voiceName) { $selectedVoice = $voiceName; break } "
        "  } "
        "  if ($selectedVoice) { break } "
        "} "
        "if (-not $selectedVoice) { "
        "  foreach ($desiredCulture in $desiredCultures) { "
        "    $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "    $desiredPrefix = $desiredCultureLower.Split('-')[0]; "
        "    foreach ($installed in $voices) { "
        "      $info = $installed.VoiceInfo; $cultureName = ''; $voiceName = ''; "
        "      try { $cultureName = $info.Culture.Name } catch {} "
        "      try { $voiceName = $info.Name } catch {} "
        "      $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "      $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "      if (-not $cultureLower.StartsWith($desiredPrefix + '-') -or -not $voiceName) { continue } "
        "      foreach ($keyword in $voiceKeywords) { "
        "        if ($voiceNameLower.Contains($keyword)) { $selectedVoice = $voiceName; break } "
        "      } "
        "      if ($selectedVoice) { break } "
        "    } "
        "    if ($selectedVoice) { break } "
        "  } "
        "} "
        "if (-not $selectedVoice) { "
        "  foreach ($desiredCulture in $desiredCultures) { "
        "    $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "    $desiredPrefix = $desiredCultureLower.Split('-')[0]; "
        "    foreach ($installed in $voices) { "
        "      $info = $installed.VoiceInfo; $cultureName = ''; $voiceName = ''; "
        "      try { $cultureName = $info.Culture.Name } catch {} "
        "      try { $voiceName = $info.Name } catch {} "
        "      $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "      if ($cultureLower.StartsWith($desiredPrefix + '-') -and $voiceName) { $selectedVoice = $voiceName; break } "
        "    } "
        "    if ($selectedVoice) { break } "
        "  } "
        "} "
        "if (-not $selectedVoice) { "
        "  foreach ($installed in $voices) { "
        "    $info = $installed.VoiceInfo; $voiceName = ''; "
        "    try { $voiceName = $info.Name } catch {} "
        "    $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "    foreach ($keyword in $voiceKeywords) { "
        "      if ($voiceNameLower.Contains($keyword) -and $voiceName) { $selectedVoice = $voiceName; break } "
        "    } "
        "    if ($selectedVoice) { break } "
        "  } "
        "} "
        "if ($selectedVoice) { $s.SelectVoice($selectedVoice) } "
        f"$s.Speak('{escaped}'); "
        "$s.Dispose()"
    )

    scripts_by_backend = {
        "sapi": sapi_script,
        "system_speech": dotnet_script,
    }
    preferred_backend = _WINDOWS_BACKEND_PREFERENCE.get(speech_language, "")
    ordered_backends = ["sapi", "system_speech"]
    if preferred_backend in scripts_by_backend:
        ordered_backends = [preferred_backend] + [b for b in ordered_backends if b != preferred_backend]

    scripts = [(backend, scripts_by_backend[backend]) for backend in ordered_backends]
    last_err = "unknown"
    backend_timeout_seconds = _compute_windows_tts_timeout_seconds(cleaned, cfg)

    for backend, script in scripts:
        try:
            ok, err_text = _run_powershell_interruptible(script, backend_timeout_seconds, interrupt_event)
            if ok:
                _WINDOWS_BACKEND_PREFERENCE[speech_language] = backend
                audit_cb(
                    {
                        "type": "tts_speak_ok",
                        "text_len": len(cleaned),
                        "backend": backend,
                        "language": cfg.get("speech_language", "english"),
                    }
                )
                print(f"[TTS OK] {len(cleaned)} chars ({backend})")
                return True
            if err_text == "interrupted":
                audit_cb({"type": "tts_interrupted", "backend": backend, "text_len": len(cleaned)})
                return False

            last_err = err_text or "unknown error"
            audit_cb({"type": "tts_backend_failed", "backend": backend, "error": last_err})
            print(f"[TTS backend failed] {backend}: {last_err}")
        except Exception as exc:
            last_err = str(exc)
            audit_cb({"type": "tts_backend_failed", "backend": backend, "error": last_err})
            print(f"[TTS backend failed] {backend}: {last_err}")

    audit_cb({"type": "tts_error", "error": last_err, "backend": "all"})
    print(f"[TTS error] all backends failed: {last_err}")
    return False


def get_windows_tts_diagnostics(
    cfg: Dict[str, Any],
    get_language_profile_cb: Callable[[], Dict[str, Any]],
    powershell_array_cb: Callable[[Any], str],
) -> Dict[str, Any]:
    language_profile = get_language_profile_cb()
    language_name = str(cfg.get("speech_language", "english"))
    voice_keywords = list(language_profile.get("voice_keywords", []))
    sapi_lcid_hints = list(language_profile.get("sapi_lcid_hints", []))
    tts_cultures = list(language_profile.get("tts_cultures", []))

    payload: Dict[str, Any] = {
        "language": language_name,
        "display": str(language_profile.get("display", language_name)),
        "tts_cultures": tts_cultures,
        "sapi_lcid_hints": sapi_lcid_hints,
        "voice_keywords": voice_keywords,
        "sapi_selected_name": "",
        "sapi_selected_language": "",
        "sapi_reason": "none",
        "sapi_error": "",
        "system_speech_selected_name": "",
        "system_speech_selected_culture": "",
        "system_speech_reason": "none",
        "system_speech_error": "",
        "effective_backend": "none",
        "effective_voice": "",
        "effective_reason": "none",
    }

    voice_keywords_ps = powershell_array_cb(voice_keywords)
    sapi_lcid_hints_ps = powershell_array_cb(sapi_lcid_hints)
    tts_cultures_ps = powershell_array_cb(tts_cultures)

    script = (
        f"$voiceKeywords = {voice_keywords_ps}; "
        f"$lcidHints = {sapi_lcid_hints_ps}; "
        f"$desiredCultures = {tts_cultures_ps}; "
        "$payload = [ordered]@{ "
        "  sapi_selected_name=''; sapi_selected_language=''; sapi_reason='none'; sapi_error=''; "
        "  system_speech_selected_name=''; system_speech_selected_culture=''; system_speech_reason='none'; system_speech_error=''; "
        "}; "
        "try { "
        "  $v = New-Object -ComObject SAPI.SpVoice; "
        "  $voices = $v.GetVoices(); "
        "  $selected = $null; $reason = ''; "
        "  foreach ($lcid in $lcidHints) { "
        "    foreach ($candidate in $voices) { "
        "      $langAttr=''; $desc=''; "
        "      try { $langAttr = $candidate.GetAttribute('Language') } catch {} "
        "      try { $desc = $candidate.GetDescription() } catch {} "
        "      $langLower = ('' + $langAttr).ToLowerInvariant(); "
        "      if (-not $langLower.Contains($lcid)) { continue } "
        "      $descLower = ('' + $desc).ToLowerInvariant(); "
        "      foreach ($keyword in $voiceKeywords) { "
        "        if ($descLower.Contains($keyword)) { $selected = $candidate; $reason = 'lcid+keyword'; break } "
        "      } "
        "      if ($selected) { break } "
        "    } "
        "    if ($selected) { break } "
        "  } "
        "  if (-not $selected) { "
        "    foreach ($lcid in $lcidHints) { "
        "      foreach ($candidate in $voices) { "
        "        $langAttr=''; "
        "        try { $langAttr = $candidate.GetAttribute('Language') } catch {} "
        "        $langLower = ('' + $langAttr).ToLowerInvariant(); "
        "        if ($langLower.Contains($lcid)) { $selected = $candidate; $reason = 'lcid'; break } "
        "      } "
        "      if ($selected) { break } "
        "    } "
        "  } "
        "  if (-not $selected) { "
        "    foreach ($candidate in $voices) { "
        "      $desc=''; "
        "      try { $desc = $candidate.GetDescription() } catch {} "
        "      $descLower = ('' + $desc).ToLowerInvariant(); "
        "      foreach ($keyword in $voiceKeywords) { "
        "        if ($descLower.Contains($keyword)) { $selected = $candidate; $reason = 'keyword'; break } "
        "      } "
        "      if ($selected) { break } "
        "    } "
        "  } "
        "  if ($selected) { "
        "    $desc=''; $langAttr=''; "
        "    try { $desc = $selected.GetDescription() } catch {} "
        "    try { $langAttr = $selected.GetAttribute('Language') } catch {} "
        "    $payload.sapi_selected_name = '' + $desc; "
        "    $payload.sapi_selected_language = '' + $langAttr; "
        "    $payload.sapi_reason = $reason; "
        "  } "
        "} catch { $payload.sapi_error = $_.Exception.Message } "
        "try { "
        "  Add-Type -AssemblyName System.Speech; "
        "  $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
        "  $voices = $s.GetInstalledVoices(); "
        "  $selectedName = ''; $selectedCulture = ''; $reason = ''; "
        "  foreach ($desiredCulture in $desiredCultures) { "
        "    $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "    foreach ($installed in $voices) { "
        "      $info = $installed.VoiceInfo; $cultureName=''; $voiceName=''; "
        "      try { $cultureName = $info.Culture.Name } catch {} "
        "      try { $voiceName = $info.Name } catch {} "
        "      if (-not $voiceName) { continue } "
        "      $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "      if ($cultureLower -ne $desiredCultureLower) { continue } "
        "      $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "      foreach ($keyword in $voiceKeywords) { "
        "        if ($voiceNameLower.Contains($keyword)) { $selectedName = $voiceName; $selectedCulture = $cultureName; $reason = 'exact+keyword'; break } "
        "      } "
        "      if ($selectedName) { break } "
        "    } "
        "    if ($selectedName) { break } "
        "  } "
        "  if (-not $selectedName) { "
        "    foreach ($desiredCulture in $desiredCultures) { "
        "      $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "      foreach ($installed in $voices) { "
        "        $info = $installed.VoiceInfo; $cultureName=''; $voiceName=''; "
        "        try { $cultureName = $info.Culture.Name } catch {} "
        "        try { $voiceName = $info.Name } catch {} "
        "        if (-not $voiceName) { continue } "
        "        $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "        if ($cultureLower -eq $desiredCultureLower) { $selectedName = $voiceName; $selectedCulture = $cultureName; $reason = 'exact'; break } "
        "      } "
        "      if ($selectedName) { break } "
        "    } "
        "  } "
        "  if (-not $selectedName) { "
        "    foreach ($desiredCulture in $desiredCultures) { "
        "      $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "      $desiredPrefix = $desiredCultureLower.Split('-')[0]; "
        "      foreach ($installed in $voices) { "
        "        $info = $installed.VoiceInfo; $cultureName=''; $voiceName=''; "
        "        try { $cultureName = $info.Culture.Name } catch {} "
        "        try { $voiceName = $info.Name } catch {} "
        "        if (-not $voiceName) { continue } "
        "        $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "        if (-not $cultureLower.StartsWith($desiredPrefix + '-')) { continue } "
        "        $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "        foreach ($keyword in $voiceKeywords) { "
        "          if ($voiceNameLower.Contains($keyword)) { $selectedName = $voiceName; $selectedCulture = $cultureName; $reason = 'prefix+keyword'; break } "
        "        } "
        "        if ($selectedName) { break } "
        "      } "
        "      if ($selectedName) { break } "
        "    } "
        "  } "
        "  if (-not $selectedName) { "
        "    foreach ($desiredCulture in $desiredCultures) { "
        "      $desiredCultureLower = ('' + $desiredCulture).ToLowerInvariant(); "
        "      $desiredPrefix = $desiredCultureLower.Split('-')[0]; "
        "      foreach ($installed in $voices) { "
        "        $info = $installed.VoiceInfo; $cultureName=''; $voiceName=''; "
        "        try { $cultureName = $info.Culture.Name } catch {} "
        "        try { $voiceName = $info.Name } catch {} "
        "        if (-not $voiceName) { continue } "
        "        $cultureLower = ('' + $cultureName).ToLowerInvariant(); "
        "        if ($cultureLower.StartsWith($desiredPrefix + '-')) { $selectedName = $voiceName; $selectedCulture = $cultureName; $reason = 'prefix'; break } "
        "      } "
        "      if ($selectedName) { break } "
        "    } "
        "  } "
        "  if (-not $selectedName) { "
        "    foreach ($installed in $voices) { "
        "      $info = $installed.VoiceInfo; $cultureName=''; $voiceName=''; "
        "      try { $cultureName = $info.Culture.Name } catch {} "
        "      try { $voiceName = $info.Name } catch {} "
        "      if (-not $voiceName) { continue } "
        "      $voiceNameLower = ('' + $voiceName).ToLowerInvariant(); "
        "      foreach ($keyword in $voiceKeywords) { "
        "        if ($voiceNameLower.Contains($keyword)) { $selectedName = $voiceName; $selectedCulture = $cultureName; $reason = 'keyword'; break } "
        "      } "
        "      if ($selectedName) { break } "
        "    } "
        "  } "
        "  if ($selectedName) { "
        "    $payload.system_speech_selected_name = $selectedName; "
        "    $payload.system_speech_selected_culture = $selectedCulture; "
        "    $payload.system_speech_reason = $reason; "
        "  } "
        "  try { $s.Dispose() } catch {} "
        "} catch { $payload.system_speech_error = $_.Exception.Message } "
        "$payload | ConvertTo-Json -Compress"
    )

    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            timeout=15,
        )
        if result.returncode != 0:
            payload["error"] = (result.stderr or result.stdout or "diagnostics_failed").strip()[:400]
            return payload

        stdout_text = (result.stdout or "").strip()
        if not stdout_text:
            payload["error"] = "empty_diagnostics_output"
            return payload

        parsed = json.loads(stdout_text.splitlines()[-1])
        if isinstance(parsed, dict):
            payload.update(parsed)
    except Exception as exc:
        payload["error"] = str(exc)

    if payload.get("sapi_selected_name"):
        payload["effective_backend"] = "sapi"
        payload["effective_voice"] = str(payload.get("sapi_selected_name", ""))
        payload["effective_reason"] = str(payload.get("sapi_reason", "unknown"))
    elif payload.get("system_speech_selected_name"):
        payload["effective_backend"] = "system_speech"
        payload["effective_voice"] = str(payload.get("system_speech_selected_name", ""))
        payload["effective_reason"] = str(payload.get("system_speech_reason", "unknown"))

    return payload
