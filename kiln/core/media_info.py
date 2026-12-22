"""Probing media files with FFprobe and the parsed result."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kiln.core.ffmpeg_tools import run_quiet


class ProbeError(Exception):
    pass


@dataclass(frozen=True)
class StreamInfo:
    index: int
    kind: str
    codec: str
    language: str = ""
    title: str = ""
    bit_rate: int | None = None
    width: int = 0
    height: int = 0
    fps: float = 0.0
    pix_fmt: str = ""
    channels: int = 0
    sample_rate: int = 0
    is_attached_pic: bool = False
    is_default: bool = False
    rotation: int = 0

    @property
    def display_size(self) -> tuple[int, int]:
        if abs(self.rotation) % 180 == 90:
            return self.height, self.width
        return self.width, self.height

    @property
    def is_10bit(self) -> bool:
        return any(depth in self.pix_fmt for depth in ("10", "12"))

    def describe(self) -> str:
        parts = [self.kind.capitalize(), self.codec]
        if self.kind == "video" and self.width:
            width, height = self.display_size
            parts.append(f"{width}×{height}")
            if self.fps:
                parts.append(f"{self.fps:.3g} fps")
        if self.kind == "audio" and self.channels:
            parts.append(f"{self.channels} ch")
        if self.language:
            parts.append(self.language)
        if self.title:
            parts.append(f"“{self.title}”")
        return " · ".join(parts)


@dataclass(frozen=True)
class MediaInfo:
    path: Path
    size: int
    duration: float
    bit_rate: int | None
    format_name: str
    streams: tuple[StreamInfo, ...] = field(default_factory=tuple)

    @property
    def video(self) -> StreamInfo | None:
        return next((s for s in self.streams if s.kind == "video" and not s.is_attached_pic), None)

    @property
    def audio_streams(self) -> list[StreamInfo]:
        return [s for s in self.streams if s.kind == "audio"]

    @property
    def subtitle_streams(self) -> list[StreamInfo]:
        return [s for s in self.streams if s.kind == "subtitle"]

    @property
    def is_mkv(self) -> bool:
        return self.path.suffix.lower() == ".mkv"

    def video_bit_rate(self) -> int | None:
        """Bitrate of the main video stream, derived from the total when not reported."""
        video = self.video
        if video is None:
            return None
        if video.bit_rate:
            return video.bit_rate
        total = self.bit_rate or (int(self.size * 8 / self.duration) if self.duration else None)
        if not total:
            return None
        audio = sum(s.bit_rate or 128_000 for s in self.audio_streams)
        return max(total - audio, total // 10)


def _int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _fps(rate: str | None) -> float:
    if not rate or "/" not in rate:
        return float(_int(rate) or 0)
    num, den = rate.split("/", 1)
    try:
        return float(num) / float(den) if float(den) else 0.0
    except ValueError:
        return 0.0


def _stream_bit_rate(raw: dict[str, Any]) -> int | None:
    if rate := _int(raw.get("bit_rate")):
        return rate
    tags = raw.get("tags") or {}
    for key, value in tags.items():
        if key.upper().startswith("BPS"):
            return _int(value)
    return None


def _rotation(raw: dict[str, Any], tags: dict[str, str]) -> int:
    for side_data in raw.get("side_data_list") or []:
        if (rotation := _int(side_data.get("rotation"))) is not None:
            return rotation
    return _int(tags.get("rotate")) or 0


def _parse_stream(raw: dict[str, Any]) -> StreamInfo:
    tags = {k.lower(): v for k, v in (raw.get("tags") or {}).items()}
    disposition = raw.get("disposition") or {}
    language = tags.get("language", "")
    return StreamInfo(
        index=int(raw["index"]),
        kind=raw.get("codec_type", "unknown"),
        codec=raw.get("codec_name", "unknown"),
        language="" if language == "und" else language,
        title=tags.get("title", ""),
        bit_rate=_stream_bit_rate(raw),
        width=_int(raw.get("width")) or 0,
        height=_int(raw.get("height")) or 0,
        fps=_fps(raw.get("avg_frame_rate")) or _fps(raw.get("r_frame_rate")),
        pix_fmt=raw.get("pix_fmt", ""),
        channels=_int(raw.get("channels")) or 0,
        sample_rate=_int(raw.get("sample_rate")) or 0,
        is_attached_pic=bool(disposition.get("attached_pic")),
        is_default=bool(disposition.get("default")),
        rotation=_rotation(raw, tags),
    )


def parse_probe_output(path: Path, size: int, data: dict[str, Any]) -> MediaInfo:
    fmt = data.get("format") or {}
    streams = tuple(_parse_stream(s) for s in data.get("streams") or [] if "index" in s)
    duration = float(fmt.get("duration") or 0)
    return MediaInfo(
        path=path,
        size=size,
        duration=duration,
        bit_rate=_int(fmt.get("bit_rate")),
        format_name=fmt.get("format_name", ""),
        streams=streams,
    )


def probe(ffprobe: str, path: Path) -> MediaInfo:
    args = [
        ffprobe,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        result = run_quiet(args, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(f"Could not run ffprobe: {exc}") from exc
    if result.returncode != 0:
        raise ProbeError(result.stderr.strip() or "ffprobe failed")
    try:
        data = json.loads(result.stdout)
    except ValueError as exc:
        raise ProbeError("ffprobe returned unreadable output") from exc
    info = parse_probe_output(path, path.stat().st_size, data)
    if info.video is None and not info.audio_streams:
        raise ProbeError("No video or audio streams found")
    return info
