"""Tests for anora_services/stt_service.py — 2E.4 STT service."""

import sys
import types
import unittest
from unittest.mock import MagicMock, patch, PropertyMock

from anora_services.stt_service import VoiceResult, listen_voice_once


def _base_cfg(**overrides):
    cfg = {
        "listen_timeout_seconds": 6,
        "listen_phrase_time_limit_seconds": 10,
        "listen_retries": 2,
        "ambient_noise_duration": 0.3,
        "stt_provider_order": ["google", "sphinx"],
        "speech_language": "english",
    }
    cfg.update(overrides)
    return cfg


def _lang_candidates():
    return ["en-US"]


def _resolve_lang(code):
    return "english"


def _audit_noop(event):
    pass


# ── VoiceResult dataclass ───────────────────────────────────────────────


class TestVoiceResult(unittest.TestCase):

    def test_defaults(self):
        vr = VoiceResult()
        self.assertEqual(vr.text, "")
        self.assertEqual(vr.status, "ok")

    def test_custom_values(self):
        vr = VoiceResult(text="hello", status="ok")
        self.assertEqual(vr.text, "hello")

    def test_frozen(self):
        vr = VoiceResult()
        with self.assertRaises(AttributeError):
            vr.text = "changed"

    def test_status_codes(self):
        for status in ("ok", "timeout", "no_microphone", "recognition_failed", "error"):
            vr = VoiceResult(status=status)
            self.assertEqual(vr.status, status)


# ── Recognition success ─────────────────────────────────────────────────


class TestListenVoiceOnceSuccess(unittest.TestCase):

    def test_google_recognition_success(self):
        sr = types.ModuleType("speech_recognition")
        sr.WaitTimeoutError = type("WaitTimeoutError", (Exception,), {})
        sr.UnknownValueError = type("UnknownValueError", (Exception,), {})

        mock_recognizer = MagicMock()
        mock_recognizer.dynamic_energy_threshold = True
        mock_recognizer.pause_threshold = 0.6
        mock_recognizer.recognize_google.return_value = "hello world"
        mock_recognizer.listen.return_value = MagicMock()  # audio blob

        mock_mic_instance = MagicMock()
        mock_mic_instance.__enter__ = MagicMock(return_value=mock_mic_instance)
        mock_mic_instance.__exit__ = MagicMock(return_value=False)

        sr.Recognizer = MagicMock(return_value=mock_recognizer)
        sr.Microphone = MagicMock(return_value=mock_mic_instance)

        with patch.dict(sys.modules, {"speech_recognition": sr}):
            from anora_services.stt_service import listen_voice_once as lvo
            result = lvo(
                _base_cfg(stt_provider_order=["google"]),
                _lang_candidates,
                _resolve_lang,
                _audit_noop,
            )

        self.assertEqual(result.text, "hello world")
        self.assertEqual(result.status, "ok")


# ── Timeout ──────────────────────────────────────────────────────────────


class TestListenVoiceOnceTimeout(unittest.TestCase):

    def test_timeout_returns_timeout_status(self):
        sr = types.ModuleType("speech_recognition")
        sr.WaitTimeoutError = type("WaitTimeoutError", (Exception,), {})
        sr.UnknownValueError = type("UnknownValueError", (Exception,), {})

        mock_recognizer = MagicMock()
        mock_recognizer.dynamic_energy_threshold = True
        mock_recognizer.pause_threshold = 0.6

        mock_mic_instance = MagicMock()
        mock_mic_instance.__enter__ = MagicMock(return_value=mock_mic_instance)
        mock_mic_instance.__exit__ = MagicMock(return_value=False)

        mock_recognizer.listen.side_effect = sr.WaitTimeoutError("timeout")

        sr.Recognizer = MagicMock(return_value=mock_recognizer)
        sr.Microphone = MagicMock(return_value=mock_mic_instance)

        with patch.dict(sys.modules, {"speech_recognition": sr}):
            # Re-import to pick up mocked module
            from anora_services.stt_service import listen_voice_once as lvo
            result = lvo(
                _base_cfg(),
                _lang_candidates,
                _resolve_lang,
                _audit_noop,
            )

        self.assertEqual(result.status, "timeout")
        self.assertEqual(result.text, "")


# ── No microphone ───────────────────────────────────────────────────────


class TestListenVoiceOnceNoMic(unittest.TestCase):

    def test_os_error_returns_no_microphone(self):
        sr = types.ModuleType("speech_recognition")
        sr.WaitTimeoutError = type("WaitTimeoutError", (Exception,), {})
        sr.UnknownValueError = type("UnknownValueError", (Exception,), {})

        mock_recognizer = MagicMock()
        mock_recognizer.dynamic_energy_threshold = True
        mock_recognizer.pause_threshold = 0.6

        mock_mic = MagicMock()
        mock_mic.__enter__ = MagicMock(side_effect=OSError("no mic"))
        mock_mic.__exit__ = MagicMock(return_value=False)

        sr.Recognizer = MagicMock(return_value=mock_recognizer)
        sr.Microphone = MagicMock(return_value=mock_mic)

        events = []

        with patch.dict(sys.modules, {"speech_recognition": sr}):
            from anora_services.stt_service import listen_voice_once as lvo
            result = lvo(
                _base_cfg(),
                _lang_candidates,
                _resolve_lang,
                lambda e: events.append(e),
            )

        self.assertEqual(result.status, "no_microphone")
        self.assertTrue(any(e.get("type") == "stt_no_microphone" for e in events))


# ── Provider fallback ───────────────────────────────────────────────────


class TestProviderFallback(unittest.TestCase):

    def test_google_fails_falls_back_to_sphinx(self):
        sr = types.ModuleType("speech_recognition")
        sr.WaitTimeoutError = type("WaitTimeoutError", (Exception,), {})
        sr.UnknownValueError = type("UnknownValueError", (Exception,), {})

        mock_recognizer = MagicMock()
        mock_recognizer.dynamic_energy_threshold = True
        mock_recognizer.pause_threshold = 0.6
        mock_recognizer.recognize_google.side_effect = sr.UnknownValueError()
        mock_recognizer.recognize_sphinx.return_value = "sphinx result"
        mock_recognizer.listen.return_value = MagicMock()

        mock_mic = MagicMock()
        mock_mic.__enter__ = MagicMock(return_value=mock_mic)
        mock_mic.__exit__ = MagicMock(return_value=False)

        sr.Recognizer = MagicMock(return_value=mock_recognizer)
        sr.Microphone = MagicMock(return_value=mock_mic)

        with patch.dict(sys.modules, {"speech_recognition": sr}):
            from anora_services.stt_service import listen_voice_once as lvo
            result = lvo(
                _base_cfg(stt_provider_order=["google", "sphinx"]),
                _lang_candidates,
                _resolve_lang,
                _audit_noop,
            )

        self.assertEqual(result.text, "sphinx result")
        self.assertEqual(result.status, "ok")


# ── Recognition failed (all retries exhausted) ──────────────────────────


class TestRecognitionFailed(unittest.TestCase):

    def test_all_retries_exhausted_returns_recognition_failed(self):
        sr = types.ModuleType("speech_recognition")
        sr.WaitTimeoutError = type("WaitTimeoutError", (Exception,), {})
        sr.UnknownValueError = type("UnknownValueError", (Exception,), {})

        mock_recognizer = MagicMock()
        mock_recognizer.dynamic_energy_threshold = True
        mock_recognizer.pause_threshold = 0.6
        # All providers return empty
        mock_recognizer.recognize_google.side_effect = sr.UnknownValueError()
        mock_recognizer.recognize_sphinx.side_effect = sr.UnknownValueError()
        mock_recognizer.listen.return_value = MagicMock()

        mock_mic = MagicMock()
        mock_mic.__enter__ = MagicMock(return_value=mock_mic)
        mock_mic.__exit__ = MagicMock(return_value=False)

        sr.Recognizer = MagicMock(return_value=mock_recognizer)
        sr.Microphone = MagicMock(return_value=mock_mic)

        with patch.dict(sys.modules, {"speech_recognition": sr}):
            from anora_services.stt_service import listen_voice_once as lvo
            result = lvo(
                _base_cfg(listen_retries=2, stt_provider_order=["google", "sphinx"]),
                _lang_candidates,
                lambda code: "english",
                _audit_noop,
            )

        self.assertEqual(result.status, "recognition_failed")
        self.assertEqual(result.text, "")


# ── Import failure fallback ──────────────────────────────────────────────


class TestImportFailure(unittest.TestCase):

    def test_missing_speech_recognition_returns_error(self):
        # Temporarily hide speech_recognition to trigger the import guard
        saved = sys.modules.get("speech_recognition")
        sys.modules["speech_recognition"] = None  # type: ignore[assignment]
        try:
            # Need to reload the module so the try/except import runs fresh
            import importlib
            import anora_services.stt_service as stt_mod
            importlib.reload(stt_mod)
            result = stt_mod.listen_voice_once(
                _base_cfg(),
                _lang_candidates,
                _resolve_lang,
                _audit_noop,
            )
            self.assertEqual(result.status, "error")
        finally:
            if saved is not None:
                sys.modules["speech_recognition"] = saved
            else:
                sys.modules.pop("speech_recognition", None)
            # Reload again to restore normal state
            import importlib
            import anora_services.stt_service as stt_mod2
            importlib.reload(stt_mod2)


if __name__ == "__main__":
    unittest.main()
