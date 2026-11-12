"""Hardware probing and conservative Faster-Whisper execution planning."""

from __future__ import annotations

import os
import ctypes
import shutil
import subprocess
import sys
from pathlib import Path
from dataclasses import asdict, dataclass

_dll_handles = []


def configure_cuda_runtime() -> None:
    """Expose only venv-owned Windows NVIDIA wheels to this process."""
    if os.name != "nt" or _dll_handles:
        return
    root = Path(sys.prefix) / "Lib/site-packages/nvidia"
    directories = [root / "cublas/bin", root / "cudnn/bin", root / "cuda_runtime/bin"]
    for directory in directories:
        if directory.is_dir():
            _dll_handles.append(os.add_dll_directory(str(directory)))
            os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")


@dataclass(frozen=True)
class ComputePlan:
    device: str
    compute_type: str
    batch_size: int
    reason: str
    gpu_name: str | None = None
    vram_mib: int | None = None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def probe_compute() -> dict[str, object]:
    if os.getenv("WHISPER_DEVICE", "auto").lower() != "cpu":
        configure_cuda_runtime()
    gpu_name = None
    vram_mib = None
    binary = shutil.which("nvidia-smi")
    if binary:
        try:
            value = subprocess.run([binary, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=2, check=False).stdout.splitlines()
            if value:
                name, memory = value[0].split(",", 1)
                gpu_name, vram_mib = name.strip(), int(memory.strip())
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    cuda_devices = 0
    try:
        import ctranslate2
        cuda_devices = int(ctranslate2.get_cuda_device_count())
    except Exception:
        pass
    return {"gpu_name": gpu_name, "vram_mib": vram_mib, "cuda_devices": cuda_devices}


def select_compute_plan() -> ComputePlan:
    requested_device = os.getenv("WHISPER_DEVICE", "auto").strip().lower()
    requested_type = os.getenv("WHISPER_COMPUTE_TYPE", "auto").strip().lower()
    configured_batch = os.getenv("WHISPER_BATCH_SIZE", "auto").strip().lower()
    hardware = probe_compute()
    gpu_ok = hardware["cuda_devices"] > 0 and (hardware["vram_mib"] or 0) >= 3072
    cuda_runtime_ready = gpu_ok
    if gpu_ok and os.name == "nt" and requested_device != "cpu":
        try:
            ctypes.WinDLL("cublas64_12.dll")
            ctypes.WinDLL("cudnn64_9.dll")
        except OSError:
            cuda_runtime_ready = False
    if requested_device == "auto":
        device = "cuda" if cuda_runtime_ready else "cpu"
    else:
        device = requested_device
    if requested_type == "auto":
        compute_type = "int8_float16" if device == "cuda" else "int8"
    else:
        compute_type = requested_type
    if configured_batch == "auto":
        batch_size = 4 if device == "cuda" and (hardware["vram_mib"] or 0) < 6144 else (8 if device == "cuda" else 4)
    else:
        batch_size = max(1, int(configured_batch))
    if device == "cuda":
        reason = "CUDA runtime available; conservative low-VRAM batch"
    elif gpu_ok and not cuda_runtime_ready:
        reason = "CPU int8: CUDA driver found but cuBLAS/cuDNN DLLs are unavailable"
    else:
        reason = "CPU int8 fallback"
    return ComputePlan(device, compute_type, batch_size, reason, hardware["gpu_name"], hardware["vram_mib"])
