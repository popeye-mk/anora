"""Tests for anora_services/tts_service.py — 2E.3 TTS service."""

import os
import threading
import unittest
from unittest.mock import MagicMock, patch, call

import anora_services.tts_service as tts


def _base_cfg(**overrides):
    cfg = {
        "speech_language": "english",
        "piper_enabled": False,
        "piper_prefer_for_dutch": True,
        "piper_prefer_for_french": True,
        "piper_executable_path": "",
        "piper_model_fr_be_path": "",
        "piper_model_nl_be_path": "",
        "piper_speaker_id": "",
        "piper_speed": None,
        "piper_length_scale": None,
        "piper_timeout_seconds": 18,
        "windows_tts_timeout_seconds": None,
        "windows_tts_timeout_min_seconds": 12,
        "windows_tts_timeout_max_seconds": 120,
        "windows_tts_chars_per_second": 13.0,
    }
    cfg.update(overrides)
    return cfg


def _audit_noop(event):
    pass


# ── Timeout calculation ──────────────────────────────────────────────────


class TestComputeWindowsTtsTimeout(unittest.TestCase):
    """Test _compute_windows_tts_timeout_seconds."""

    def test_fixed_override(self):
        cfg = _base_cfg(windows_tts_timeout_seconds=25)
        self.assertEqual(tts._compute_windows_tts_timeout_seconds("hello", cfg), 25)

    def test_fixed_override_zero_ignored(self):
        cfg = _base_cfg(windows_tts_timeout_seconds=0)
        # 0 is not > 0, so falls through to dynamic calculation
        result = tts._compute_windows_tts_timeout_seconds("hello", cfg)
        self.assertGreaterEqual(result, 12)  # min_seconds

    def test_dynamic_short_text(self):
        cfg = _base_cfg()
        result = tts._compute_windows_tts_timeout_seconds("hi", cfg)
        self.assertEqual(result, 12)  # short text hits min

    def test_dynamic_long_text(self):
        cfg = _base_cfg()
        text = "a" * 1300  # 1300/13 = 100 + 10 = 110
        result = tts._compute_windows_tts_timeout_seconds(text, cfg)
        self.assertEqual(result, 110)

    def test_dynamic_very_long_text_capped(self):
        cfg = _base_cfg()
        text = "a" * 5000  # 5000/13 ≈ 384 + 10 = 394 → capped at 120
        result = tts._compute_windows_tts_timeout_seconds(text, cfg)
        self.assertEqual(result, 120)

    def test_chars_per_second_zero_fallback(self):
        cfg = _base_cfg(windows_tts_chars_per_second=0)
        result = tts._compute_windows_tts_timeout_seconds("hello world", cfg)
        self.assertGreaterEqual(result, 12)


# ── Piper config resolution ─────────────────────────────────────────────


class TestResolvePiperConfig(unittest.TestCase):
    """Test _resolve_piper_config voice config resolution."""

    def test_english_not_supported(self):
        cfg = _base_cfg()
        cmd, err = tts._resolve_piper_config(cfg, "english")
        self.assertEqual(cmd, [])
        self.assertEqual(err, "language_not_supported_by_piper")

    def test_not_configured(self):
        cfg = _base_cfg()
        cmd, err = tts._resolve_piper_config(cfg, "french")
        self.assertEqual(cmd, [])
        self.assertEqual(err, "not_configured")

    @patch("os.path.isfile", return_value=True)
    def test_french_resolved(self, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
            piper_speed_fr=0.9,
        )
        cmd, err = tts._resolve_piper_config(cfg, "french")
        self.assertEqual(err, "")
        self.assertTrue(cmd[0].endswith("piper.exe"))
        self.assertIn("--model", cmd)

    @patch("os.path.isfile", return_value=True)
    def test_dutch_resolved(self, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_nl_be_path="/fake/model_nl.onnx",
        )
        cmd, err = tts._resolve_piper_config(cfg, "dutch")
        self.assertEqual(err, "")
        self.assertIn("--model", cmd)

    @patch("os.path.isfile", side_effect=lambda p: p.endswith(".exe"))
    def test_missing_model_file(self, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/missing.onnx",
        )
        cmd, err = tts._resolve_piper_config(cfg, "french")
        self.assertEqual(cmd, [])
        self.assertIn("missing_model", err)

    @patch("os.path.isfile", return_value=True)
    def test_speaker_id_appended(self, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
            piper_speaker_id="3",
        )
        cmd, err = tts._resolve_piper_config(cfg, "french")
        self.assertEqual(err, "")
        idx = cmd.index("--speaker")
        self.assertEqual(cmd[idx + 1], "3")


# ── _speak_with_piper (mock subprocess) ──────────────────────────────────


class TestSpeakWithPiper(unittest.TestCase):
    """Test _speak_with_piper interrupt and timeout paths."""

    @patch("os.path.isfile", return_value=True)
    @patch("os.path.exists", return_value=True)
    @patch("os.path.getsize", return_value=1024)
    @patch("os.remove")
    @patch("tempfile.mkstemp", return_value=(5, "/tmp/tts.wav"))
    @patch("os.close")
    def test_interrupt_terminates_process(self, mock_close, mock_mkstemp,
                                          mock_remove, mock_getsize,
                                          mock_exists, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
            piper_timeout_seconds=30,
        )
        interrupt = threading.Event()
        interrupt.set()  # already interrupted

        mock_proc = MagicMock()
        mock_proc.stdin = MagicMock()
        mock_proc.poll.return_value = None

        with patch("subprocess.Popen", return_value=mock_proc):
            ok, err = tts._speak_with_piper("hello", cfg, "french", _audit_noop, interrupt)

        self.assertFalse(ok)
        self.assertEqual(err, "interrupted")
        mock_proc.terminate.assert_called_once()

    @patch("os.path.isfile", return_value=True)
    @patch("os.remove")
    @patch("tempfile.mkstemp", return_value=(5, "/tmp/tts.wav"))
    @patch("os.close")
    def test_timeout_kills_process(self, mock_close, mock_mkstemp,
                                    mock_remove, mock_isfile):
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
            piper_timeout_seconds=0,  # immediate timeout
        )

        mock_proc = MagicMock()
        mock_proc.stdin = MagicMock()
        mock_proc.poll.return_value = None  # never finishes

        with patch("subprocess.Popen", return_value=mock_proc):
            ok, err = tts._speak_with_piper("hello", cfg, "french", _audit_noop, None)

        self.assertFalse(ok)
        self.assertEqual(err, "timeout")
        mock_proc.kill.assert_called_once()


# ── synthesize_piper_wav_bytes ───────────────────────────────────────────


class TestSynthesizePiperWavBytes(unittest.TestCase):

    def test_empty_text_returns_error(self):
        cfg = _base_cfg()
        data, err = tts.synthesize_piper_wav_bytes("", cfg, "french")
        self.assertIsNone(data)
        self.assertEqual(err, "empty_text")

    @patch("os.path.isfile", return_value=True)
    @patch("os.path.exists", return_value=True)
    @patch("os.path.getsize", return_value=100)
    @patch("os.remove")
    @patch("tempfile.mkstemp", return_value=(5, "/tmp/web.wav"))
    @patch("os.close")
    @patch("builtins.open", unittest.mock.mock_open(read_data=b"\x00wav"))
    @patch("subprocess.run")
    def test_success_returns_bytes(self, mock_run, mock_close, mock_mkstemp,
                                    mock_remove, mock_getsize, mock_exists,
                                    mock_isfile):
        mock_run.return_value = MagicMock(returncode=0, stderr="", stdout="")
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
        )
        data, err = tts.synthesize_piper_wav_bytes("bonjour", cfg, "french")
        self.assertIsNotNone(data)
        self.assertEqual(err, "")

    @patch("os.path.isfile", return_value=True)
    @patch("os.remove")
    @patch("tempfile.mkstemp", return_value=(5, "/tmp/web.wav"))
    @patch("os.close")
    @patch("subprocess.run")
    def test_timeout_returns_error(self, mock_run, mock_close, mock_mkstemp,
                                    mock_remove, mock_isfile):
        import subprocess
        mock_run.side_effect = subprocess.TimeoutExpired(cmd="piper", timeout=18)
        cfg = _base_cfg(
            piper_executable_path="/fake/piper.exe",
            piper_model_fr_be_path="/fake/model_fr.onnx",
        )
        data, err = tts.synthesize_piper_wav_bytes("bonjour", cfg, "french")
        self.assertIsNone(data)
        self.assertEqual(err, "timeout")


# ── _run_powershell_interruptible ────────────────────────────────────────


class TestRunPowershellInterruptible(unittest.TestCase):

    @patch("subprocess.Popen")
    def test_interrupt_terminates(self, mock_popen_cls):
        mock_proc = MagicMock()
        mock_proc.stdin = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen_cls.return_value = mock_proc

        interrupt = threading.Event()
        interrupt.set()

        ok, err = tts._run_powershell_interruptible("echo hi", 30, interrupt)
        self.assertFalse(ok)
        self.assertEqual(err, "interrupted")

    @patch("subprocess.Popen")
    def test_timeout_kills(self, mock_popen_cls):
        mock_proc = MagicMock()
        mock_proc.stdin = MagicMock()
        mock_proc.poll.return_value = None
        mock_popen_cls.return_value = mock_proc

        ok, err = tts._run_powershell_interruptible("echo hi", 0, None)
        self.assertFalse(ok)
        self.assertEqual(err, "timeout")

    @patch("subprocess.Popen")
    def test_success(self, mock_popen_cls):
        mock_proc = MagicMock()
        mock_proc.stdin = MagicMock()
        mock_proc.poll.return_value = 0
        mock_proc.returncode = 0
        mock_proc.communicate.return_value = ("", "")
        mock_popen_cls.return_value = mock_proc

        ok, err = tts._run_powershell_interruptible("echo hi", 30, None)
        self.assertTrue(ok)
        self.assertEqual(err, "")


# ── speak_with_powershell (high-level) ───────────────────────────────────


class TestSpeakWithPowershell(unittest.TestCase):

    def test_empty_text_returns_false(self):
        cfg = _base_cfg()
        result = tts.speak_with_powershell(
            "", cfg,
            get_language_profile_cb=lambda: {},
            powershell_array_cb=lambda x: "@()",
            audit_cb=_audit_noop,
        )
        self.assertFalse(result)

    @unittest.skipUnless(os.name == "nt", "exercises the Windows SAPI/PowerShell TTS path")
    @patch.object(tts, "_run_powershell_interruptible", return_value=(True, ""))
    def test_success_audits_and_returns_true(self, mock_run):
        cfg = _base_cfg()
        events = []
        result = tts.speak_with_powershell(
            "hello world", cfg,
            get_language_profile_cb=lambda: {"voice_keywords": [], "sapi_lcid_hints": [], "tts_cultures": []},
            powershell_array_cb=lambda x: "@()",
            audit_cb=lambda e: events.append(e),
        )
        self.assertTrue(result)
        ok_events = [e for e in events if e.get("type") == "tts_speak_ok"]
        self.assertEqual(len(ok_events), 1)

    @unittest.skipUnless(os.name == "nt", "exercises the Windows SAPI/PowerShell TTS path")
    @patch.object(tts, "_run_powershell_interruptible", return_value=(False, "interrupted"))
    def test_interrupt_returns_false(self, mock_run):
        cfg = _base_cfg()
        events = []
        result = tts.speak_with_powershell(
            "hello", cfg,
            get_language_profile_cb=lambda: {"voice_keywords": [], "sapi_lcid_hints": [], "tts_cultures": []},
            powershell_array_cb=lambda x: "@()",
            audit_cb=lambda e: events.append(e),
        )
        self.assertFalse(result)
        self.assertTrue(any(e.get("type") == "tts_interrupted" for e in events))


if __name__ == "__main__":
    unittest.main()
