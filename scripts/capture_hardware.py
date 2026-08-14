"""Standalone hardware utilization snapshot.

Captures CPU, RAM, and (optionally) GPU information.  Reuses the
``capture_hardware_info()`` function from ``scripts/run_eval_batch.py``
so the schema stays in one place.

Usage::

    python scripts/capture_hardware.py          # human-readable
    python scripts/capture_hardware.py --json    # JSON output
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.run_eval_batch import HardwareInfo, capture_hardware_info
from dataclasses import asdict


def main() -> None:
    hw = capture_hardware_info()
    d = asdict(hw)

    if "--json" in sys.argv:
        print(json.dumps(d, indent=2))
    else:
        print("Hardware Snapshot")
        print("=" * 40)
        print(f"  CPU model:          {hw.cpu_model}")
        print(f"  CPU cores:          {hw.cpu_cores}")
        print(f"  RAM total (GB):     {hw.ram_total_gb}")
        print(f"  RAM used  (GB):     {hw.ram_used_gb}")
        print(f"  GPU model:          {hw.gpu_model or 'N/A'}")
        print(f"  GPU VRAM  (GB):     {hw.gpu_vram_gb or 'N/A'}")
        print(f"  GPU utilization %:  {hw.gpu_utilization_pct or 'N/A'}")
        print(f"  OS version:         {hw.os_version}")


if __name__ == "__main__":
    main()
