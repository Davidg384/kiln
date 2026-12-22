from pathlib import Path

from kiln.ffmpeg.probe import MediaInfo, StreamInfo


def make_media_info(
    *streams: StreamInfo,
    path: str = "C:/videos/movie.mkv",
    duration: float = 600.0,
    file_size: int = 750_000_000,
) -> MediaInfo:
    return MediaInfo(
        path=Path(path),
        file_size=file_size,
        duration=duration,
        bit_rate=int(file_size * 8 / duration),
        format_name="matroska,webm",
        streams=streams,
    )


def video_stream(index: int = 0, **overrides: object) -> StreamInfo:
    values: dict[str, object] = {
        "index": index,
        "kind": "video",
        "codec": "h264",
        "width": 1920,
        "height": 1080,
        "fps": 23.976,
        "pix_fmt": "yuv420p",
        "bit_rate": 8_000_000,
    }
    values.update(overrides)
    return StreamInfo(**values)  # type: ignore[arg-type]


def audio_stream(index: int = 1, **overrides: object) -> StreamInfo:
    values: dict[str, object] = {
        "index": index,
        "kind": "audio",
        "codec": "ac3",
        "channels": 6,
        "sample_rate": 48_000,
        "bit_rate": 640_000,
        "language": "eng",
    }
    values.update(overrides)
    return StreamInfo(**values)  # type: ignore[arg-type]


def subtitle_stream(index: int, codec: str = "subrip") -> StreamInfo:
    return StreamInfo(index=index, kind="subtitle", codec=codec, language="eng")
