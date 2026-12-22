"""Detecting an NVIDIA GPU and which NVENC encoders actually work on it."""

import subprocess
from dataclasses import dataclass

from kiln.conversion.codecs import NVENC_ENCODERS
from kiln.ffmpeg.executables import run_hidden_command

_TEST_ENCODE_SOURCE = "color=c=black:s=320x240:r=30:d=0.2"


@dataclass(frozen=True)
class GpuInfo:
    name: str = ""
    driver_version: str = ""
    working_encoders: frozenset[str] = frozenset()

    @property
    def can_encode(self) -> bool:
        return bool(self.working_encoders)

    def summary(self) -> str:
        if not self.name:
            return "No NVIDIA GPU detected"
        if not self.working_encoders:
            return f"{self.name} (NVENC unavailable)"
        codec_names = ", ".join(
            encoder.removesuffix("_nvenc").upper() for encoder in sorted(self.working_encoders)
        )
        return f"{self.name} · NVENC {codec_names}"


def _query_gpu_name_and_driver() -> tuple[str, str]:
    try:
        result = run_hidden_command(
            ["nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader"], timeout=10
        )
    except (OSError, subprocess.SubprocessError):
        return "", ""
    if result.returncode != 0 or not result.stdout.strip():
        return "", ""
    name, _, driver_version = result.stdout.strip().splitlines()[0].partition(",")
    return name.strip(), driver_version.strip()


def _encoder_works(ffmpeg_path: str, encoder: str) -> bool:
    args = [
        ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        _TEST_ENCODE_SOURCE,
        "-c:v",
        encoder,
        "-f",
        "null",
        "-",
    ]
    try:
        return run_hidden_command(args, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def detect_nvidia_gpu(ffmpeg_path: str | None, compiled_encoders: frozenset[str]) -> GpuInfo:
    name, driver_version = _query_gpu_name_and_driver()
    if not name or not ffmpeg_path:
        return GpuInfo(name, driver_version)
    working_encoders = frozenset(
        encoder
        for encoder in NVENC_ENCODERS
        if encoder in compiled_encoders and _encoder_works(ffmpeg_path, encoder)
    )
    return GpuInfo(name, driver_version, working_encoders)
