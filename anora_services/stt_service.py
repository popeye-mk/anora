import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List

from anora_core.reporting import report_error


@dataclass(frozen=True, slots=True)
class VoiceResult:
    """Result of a single STT listen attempt."""

    text: str = ""
    status: str = "ok"  # ok | timeout | no_microphone | recognition_failed | error


class StatusThrottle:
    """Collapse repeated identical status events into one periodic log line.

    A broken mic emits the same STT status every listen cycle, flooding the
    audit log and burying real signals. This logs the first occurrence of a
    status immediately, then at most once per ``min_interval_seconds`` while it
    persists — reporting how many repeats were suppressed. A change of status
    is always emitted right away (flushing the suppressed count).
    """

    def __init__(self, min_interval_seconds: float = 30.0) -> None:
        self._min_interval = float(min_interval_seconds)
        self._last_status = None
        self._suppressed = 0
        self._last_emit = 0.0

    def should_emit(self, status: str):
        """Return (emit: bool, suppressed_repeats: int)."""
        now = time.time()
        if status != self._last_status:
            flushed = self._suppressed
            self._last_status = status
            self._suppressed = 0
            self._last_emit = now
            return True, flushed
        if now - self._last_emit >= self._min_interval:
            flushed = self._suppressed
            self._suppressed = 0
            self._last_emit = now
            return True, flushed
        self._suppressed += 1
        return False, 0


def listen_voice_once(
    cfg: Dict[str, Any],
    stt_language_candidates_cb: Callable[[], List[str]],
    resolve_language_name_cb: Callable[[str], str],
    audit_cb: Callable[[dict], None],
) -> VoiceResult:
    """Listen once using speech_recognition with provider fallback."""
    try:
        import speech_recognition as sr
    except Exception as _sr_exc:
        report_error("STT", "speech_recognition import failed — STT unavailable "
                     "(is SpeechRecognition/PyAudio installed?)", exc=_sr_exc)
        return VoiceResult(status="error")

    timeout_s = int(cfg.get("listen_timeout_seconds", 6))
    phrase_time_limit_s = int(cfg.get("listen_phrase_time_limit_seconds", 10))
    retries = int(cfg.get("listen_retries", 2))
    ambient_dur = float(cfg.get("ambient_noise_duration", 0.3))

    recognizer = sr.Recognizer()
    recognizer.dynamic_energy_threshold = True
    recognizer.pause_threshold = 0.6

    def recognize_with_fallback(audio_blob) -> str:
        providers = cfg.get("stt_provider_order", ["google", "sphinx"])
        for provider in providers:
            try:
                if provider == "google":
                    for language_code in stt_language_candidates_cb():
                        try:
                            text = recognizer.recognize_google(audio_blob, language=language_code)
                            if text:
                                audit_cb({"type": "stt_recognized", "provider": provider, "language": language_code})
                                return text
                        except sr.UnknownValueError:
                            continue
                elif provider == "sphinx":
                    if resolve_language_name_cb(str(cfg.get("speech_language", "english"))) != "english":
                        continue
                    text = recognizer.recognize_sphinx(audio_blob)
                    if text:
                        return text
            except sr.UnknownValueError:
                continue
            except Exception as exc:
                audit_cb({"type": "stt_provider_error", "provider": provider, "error": str(exc)})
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
                continue
        except OSError:
            audit_cb({"type": "stt_no_microphone"})
            return VoiceResult(status="no_microphone")
        except Exception as _stt_exc:
            report_error("STT", f"unexpected STT failure on attempt {attempt + 1}", exc=_stt_exc)
            return VoiceResult(status="error")
    return VoiceResult(status="recognition_failed")
