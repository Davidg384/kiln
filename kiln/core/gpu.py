"""Detecting an NVIDIA GPU and which NVENC encoders actually work on it."""

import subprocess
from dataclasses import dataclass

from kiln.core.codecs import NVENC_ENCODERS
from kiln.core.ffmpeg_tools import run_quiet


@dataclass(frozen=True)
class GpuInfo:
    name: str = ""
    driver: str = ""
    encoders: frozenset[str] = frozenset()

    @property
    def available(self) -> bool:
        return bool(self.encoders)

    def summary(self) -> str:
        if not self.name:
            return "No NVIDIA GPU detected"
        if not self.encoders:
            return f"{self.name} (NVENC unavailable)"
        codecs = ", ".join(e.removesuffix("_nvenc").upper() for e in sorted(self.encoders))
        return f"{self.name} · NVENC {codecs}"


def _query_nvidia_smi() -> tuple[str, str]:
    try:
        result = run_quiet(
            ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"], timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return "", ""
    if result.returncode != 0 or not result.stdout.strip():
        return "", ""
    name, _, driver = result.stdout.strip().splitlines()[0].partition(",")
    return name.strip(), driver.strip()


def _encoder_works(ffmpeg: str, encoder: str) -> bool:
    args = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=320x240:r=30:d=0.2",
        "-c:v",
        encoder,
        "-f",
        "null",
        "-",
    ]
    try:
        return run_quiet(args, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_nvidia_gpu(ffmpeg: str | None, compiled_encoders: frozenset[str]) -> GpuInfo:
    name, driver = _query_nvidia_smi()
    if not name or not ffmpeg:
        return GpuInfo(name, driver)
    working = frozenset(
        encoder
        for encoder in NVENC_ENCODERS
        if encoder in compiled_encoders and _encoder_works(ffmpeg, encoder)
    )
    return GpuInfo(name, driver, working)
