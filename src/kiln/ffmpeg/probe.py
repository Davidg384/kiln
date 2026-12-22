"""Probing media files with FFprobe and the parsed result."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from kiln.ffmpeg.executables import run_hidden_command

_ASSUMED_AUDIO_BIT_RATE = 128_000
_PACKET_SCAN_TIMEOUT_SECONDS = 600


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
    is_forced: bool = False
    rotation: int = 0

    @property
    def display_size(self) -> tuple[int, int]:
        if abs(self.rotation) % 180 == 90:
            return self.height, self.width
        return self.width, self.height

    @property
    def is_10bit(self) -> bool:
        return any(bit_depth in self.pix_fmt for bit_depth in ("10", "12"))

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
    file_size: int
    duration: float
    bit_rate: int | None
    format_name: str
    streams: tuple[StreamInfo, ...] = field(default_factory=tuple)
    start_time: float = 0.0

    @property
    def video_stream(self) -> StreamInfo | None:
        return next(
            (
                stream
                for stream in self.streams
                if stream.kind == "video" and not stream.is_attached_pic
            ),
            None,
        )

    @property
    def audio_streams(self) -> list[StreamInfo]:
        return [stream for stream in self.streams if stream.kind == "audio"]

    @property
    def subtitle_streams(self) -> list[StreamInfo]:
        return [stream for stream in self.streams if stream.kind == "subtitle"]

    @property
    def is_mkv(self) -> bool:
        return self.path.suffix.lower() == ".mkv"

    def video_bit_rate(self) -> int | None:
        """Bitrate of the main video stream, derived from the total when not reported."""
        video = self.video_stream
        if video is None:
            return None
        if video.bit_rate:
            return video.bit_rate
        total_bit_rate = self.bit_rate or (
            int(self.file_size * 8 / self.duration) if self.duration else None
        )
        if not total_bit_rate:
            return None
        audio_bit_rate = sum(
            stream.bit_rate or _ASSUMED_AUDIO_BIT_RATE for stream in self.audio_streams
        )
        return max(total_bit_rate - audio_bit_rate, total_bit_rate // 10)


def _to_int(value: Any) -> int | None:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _parse_frame_rate(rate: str | None) -> float:
    if not rate or "/" not in rate:
        return float(_to_int(rate) or 0)
    numerator, denominator = rate.split("/", 1)
    try:
        return float(numerator) / float(denominator) if float(denominator) else 0.0
    except ValueError:
        return 0.0


def _parse_stream_bit_rate(raw_stream: dict[str, Any]) -> int | None:
    if bit_rate := _to_int(raw_stream.get("bit_rate")):
        return bit_rate
    for tag_name, tag_value in (raw_stream.get("tags") or {}).items():
        if tag_name.upper().startswith("BPS"):
            return _to_int(tag_value)
    return None


def _parse_rotation(raw_stream: dict[str, Any], tags: dict[str, str]) -> int:
    for side_data in raw_stream.get("side_data_list") or []:
        if (rotation := _to_int(side_data.get("rotation"))) is not None:
            return rotation
    return _to_int(tags.get("rotate")) or 0


def _parse_stream(raw_stream: dict[str, Any]) -> StreamInfo:
    tags = {name.lower(): value for name, value in (raw_stream.get("tags") or {}).items()}
    disposition = raw_stream.get("disposition") or {}
    language = tags.get("language", "")
    return StreamInfo(
        index=int(raw_stream["index"]),
        kind=raw_stream.get("codec_type", "unknown"),
        codec=raw_stream.get("codec_name", "unknown"),
        language="" if language == "und" else language,
        title=tags.get("title", ""),
        bit_rate=_parse_stream_bit_rate(raw_stream),
        width=_to_int(raw_stream.get("width")) or 0,
        height=_to_int(raw_stream.get("height")) or 0,
        fps=_parse_frame_rate(raw_stream.get("avg_frame_rate"))
        or _parse_frame_rate(raw_stream.get("r_frame_rate")),
        pix_fmt=raw_stream.get("pix_fmt", ""),
        channels=_to_int(raw_stream.get("channels")) or 0,
        sample_rate=_to_int(raw_stream.get("sample_rate")) or 0,
        is_attached_pic=bool(disposition.get("attached_pic")),
        is_default=bool(disposition.get("default")),
        is_forced=bool(disposition.get("forced")),
        rotation=_parse_rotation(raw_stream, tags),
    )


def parse_probe_output(path: Path, file_size: int, probe_data: dict[str, Any]) -> MediaInfo:
    format_section = probe_data.get("format") or {}
    streams = tuple(
        _parse_stream(raw_stream)
        for raw_stream in probe_data.get("streams") or []
        if "index" in raw_stream
    )
    return MediaInfo(
        path=path,
        file_size=file_size,
        duration=float(format_section.get("duration") or 0),
        bit_rate=_to_int(format_section.get("bit_rate")),
        format_name=format_section.get("format_name", ""),
        streams=streams,
        start_time=float(format_section.get("start_time") or 0),
    )


def probe_media_file(ffprobe_path: str, path: Path) -> MediaInfo:
    args = [
        ffprobe_path,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    try:
        result = run_hidden_command(args, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(f"Could not run ffprobe: {exc}") from exc
    if result.returncode != 0:
        raise ProbeError(result.stderr.strip() or "ffprobe failed")
    try:
        probe_data = json.loads(result.stdout)
    except ValueError as exc:
        raise ProbeError("ffprobe returned unreadable output") from exc
    media_info = parse_probe_output(path, path.stat().st_size, probe_data)
    if media_info.video_stream is None and not media_info.audio_streams:
        raise ProbeError("No video or audio streams found")
    return media_info


def _packet_time(packet: dict[str, Any]) -> float | None:
    for key in ("pts_time", "dts_time"):
        try:
            return float(packet[key])
        except (KeyError, TypeError, ValueError):
            continue
    return None


def video_packet_bytes(
    ffprobe_path: str, path: Path, stream_index: int, window: tuple[float, float] | None = None
) -> int:
    """Total size of a video stream's packets, or of those timed within ``(start, end)``.

    The window is in the file's own timestamps, so it includes the format's start time.
    """
    args = [ffprobe_path, "-v", "error", "-select_streams", str(stream_index)]
    if window is not None:
        start, end = window
        args += ["-read_intervals", f"{start:.3f}%{end:.3f}"]
    args += ["-show_entries", "packet=pts_time,dts_time,size", "-of", "json", str(path)]
    try:
        result = run_hidden_command(args, timeout=_PACKET_SCAN_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProbeError(f"Could not run ffprobe: {exc}") from exc
    if result.returncode != 0:
        raise ProbeError(result.stderr.strip() or "ffprobe failed")
    try:
        packets = json.loads(result.stdout).get("packets") or []
    except ValueError as exc:
        raise ProbeError("ffprobe returned unreadable output") from exc
    total = 0
    for packet in packets:
        time = _packet_time(packet)
        if window is None or (time is not None and window[0] <= time < window[1]):
            total += _to_int(packet.get("size")) or 0
    return total
