"""Tests for E5c.6 Part B: Hardware utilization snapshot.

Covers:
- CPU/RAM info populated
- GPU info None when no nvidia-smi
- Output matches HardwareInfo schema
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import asdict, fields
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.run_eval_batch import HardwareInfo, capture_hardware_info


# ---------------------------------------------------------------------------
#  Test CPU/RAM info populated
# ---------------------------------------------------------------------------

class TestCpuRamPopulated:
    """capture_hardware_info() must return non-empty CPU and RAM fields."""

    def test_cpu_model_non_empty(self):
        hw = capture_hardware_info()
        assert hw.cpu_model, "cpu_model should be populated"

    def test_cpu_cores_positive(self):
        hw = capture_hardware_info()
        assert hw.cpu_cores > 0, "cpu_cores should be > 0"

    def test_ram_total_positive(self):
        hw = capture_hardware_info()
        assert hw.ram_total_gb > 0, "ram_total_gb should be > 0"

    def test_ram_used_positive(self):
        hw = capture_hardware_info()
        assert hw.ram_used_gb > 0, "ram_used_gb should be > 0"

    def test_ram_used_le_total(self):
        hw = capture_hardware_info()
        assert hw.ram_used_gb <= hw.ram_total_gb, (
            "ram_used_gb should not exceed ram_total_gb"
        )

    def test_os_version_non_empty(self):
        hw = capture_hardware_info()
        assert hw.os_version, "os_version should be populated"


# ---------------------------------------------------------------------------
#  Test GPU info None when no nvidia-smi
# ---------------------------------------------------------------------------

class TestGpuInfoWhenNoNvidiaSmi:
    """When nvidia-smi is absent, GPU fields must remain at defaults."""

    def test_gpu_fields_empty_when_nvidia_smi_missing(self):
        with patch(
            "subprocess.check_output",
            side_effect=FileNotFoundError("nvidia-smi not found"),
        ):
            hw = capture_hardware_info()
        assert hw.gpu_model == ""
        assert hw.gpu_vram_gb == 0.0
        assert hw.gpu_utilization_pct == 0.0

    def test_gpu_fields_empty_on_subprocess_error(self):
        with patch(
            "subprocess.check_output",
            side_effect=subprocess.CalledProcessError(1, "nvidia-smi"),
        ):
            hw = capture_hardware_info()
        assert hw.gpu_model == ""
        assert hw.gpu_vram_gb == 0.0
        assert hw.gpu_utilization_pct == 0.0

    def test_gpu_fields_empty_on_timeout(self):
        with patch(
            "subprocess.check_output",
            side_effect=subprocess.TimeoutExpired("nvidia-smi", 10),
        ):
            hw = capture_hardware_info()
        assert hw.gpu_model == ""
        assert hw.gpu_vram_gb == 0.0
        assert hw.gpu_utilization_pct == 0.0

    def test_gpu_populated_when_nvidia_smi_succeeds(self):
        fake_output = "NVIDIA GeForce RTX 3080, 10240, 42\n"
        with patch("subprocess.check_output", return_value=fake_output):
            hw = capture_hardware_info()
        assert hw.gpu_model == "NVIDIA GeForce RTX 3080"
        assert hw.gpu_vram_gb == round(10240 / 1024, 2)
        assert hw.gpu_utilization_pct == 42.0


# ---------------------------------------------------------------------------
#  Test output matches HardwareInfo schema
# ---------------------------------------------------------------------------

class TestHardwareInfoSchema:
    """Ensure the dataclass shape and serialisation are stable."""

    EXPECTED_FIELDS = {
        "cpu_model": str,
        "cpu_cores": int,
        "ram_total_gb": float,
        "ram_used_gb": float,
        "gpu_model": str,
        "gpu_vram_gb": float,
        "gpu_utilization_pct": float,
        "os_version": str,
    }

    def test_all_expected_fields_present(self):
        hw = capture_hardware_info()
        hw_dict = asdict(hw)
        for name in self.EXPECTED_FIELDS:
            assert name in hw_dict, f"Missing field: {name}"

    def test_no_extra_fields(self):
        hw = capture_hardware_info()
        hw_dict = asdict(hw)
        expected = set(self.EXPECTED_FIELDS)
        actual = set(hw_dict)
        assert actual == expected, f"Unexpected fields: {actual - expected}"

    def test_field_types(self):
        hw = capture_hardware_info()
        hw_dict = asdict(hw)
        for name, expected_type in self.EXPECTED_FIELDS.items():
            assert isinstance(hw_dict[name], expected_type), (
                f"{name}: expected {expected_type.__name__}, "
                f"got {type(hw_dict[name]).__name__}"
            )

    def test_json_serialisable(self):
        hw = capture_hardware_info()
        serialised = json.dumps(asdict(hw))
        roundtrip = json.loads(serialised)
        assert roundtrip["cpu_cores"] == hw.cpu_cores

    def test_default_hardware_info_has_zero_defaults(self):
        hw = HardwareInfo()
        assert hw.cpu_model == ""
        assert hw.cpu_cores == 0
        assert hw.ram_total_gb == 0.0
        assert hw.gpu_model == ""


# ---------------------------------------------------------------------------
#  Test standalone script import
# ---------------------------------------------------------------------------

class TestStandaloneScript:
    """scripts/capture_hardware.py should be importable and runnable."""

    def test_importable(self):
        import scripts.capture_hardware as mod
        assert hasattr(mod, "main")

    def test_main_runs_text(self, capsys):
        import scripts.capture_hardware as mod
        # Remove --json if present from sys.argv
        orig_argv = sys.argv[:]
        sys.argv = ["capture_hardware.py"]
        try:
            mod.main()
        finally:
            sys.argv = orig_argv
        captured = capsys.readouterr()
        assert "CPU model" in captured.out
        assert "RAM total" in captured.out

    def test_main_runs_json(self, capsys):
        import scripts.capture_hardware as mod
        orig_argv = sys.argv[:]
        sys.argv = ["capture_hardware.py", "--json"]
        try:
            mod.main()
        finally:
            sys.argv = orig_argv
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "cpu_model" in data
        assert "ram_total_gb" in data
