from pathlib import Path

from kiln.core.commands import (
    build_conversion_args,
    build_extraction_args,
    default_extract_streams,
    plan_track_outputs,
)
from kiln.core.media_info import MediaInfo, StreamInfo
from kiln.core.plan import plan_conversion
from kiln.core.settings import EncodeSettings
from tests.conftest import audio_stream, make_info, subtitle_stream, video_stream

OUTPUT = Path("C:/out/movie.mp4")


def _args(
    info: MediaInfo, settings: EncodeSettings, gpu: frozenset[str] = frozenset()
) -> list[str]:
    return build_conversion_args("ffmpeg", info, plan_conversion(info, settings, gpu), OUTPUT)


def _value_after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_gpu_conversion_command(movie: MediaInfo) -> None:
    args = _args(
        movie,
        EncodeSettings(container="mp4", video_codec="hevc", compression=0, speed=4),
        frozenset({"hevc_nvenc"}),
    )
    assert args[0] == "ffmpeg"
    assert _value_after(args, "-hwaccel") == "cuda"
    assert args.index("-hwaccel") < args.index("-i")
    assert _value_after(args, "-c:v") == "hevc_nvenc"
    assert _value_after(args, "-cq") == "20"
    assert _value_after(args, "-preset") == "p7"
    assert _value_after(args, "-tag:v") == "hvc1"
    assert _value_after(args, "-movflags") == "+faststart"
    assert args[-1] == str(OUTPUT)


def test_maps_streams_in_plan_order(movie: MediaInfo) -> None:
    args = _args(movie, EncodeSettings(container="mp4", video_codec="h264"))
    maps = [args[i + 1] for i, arg in enumerate(args) if arg == "-map"]
    assert maps == ["0:0", "0:1", "0:2", "0:3"]
    assert _value_after(args, "-c:a:0") == "aac"
    assert _value_after(args, "-b:a:0") == "480000"
    assert _value_after(args, "-c:s:0") == "mov_text"


def test_cpu_av1_command_has_no_hwaccel(movie: MediaInfo) -> None:
    args = _args(movie, EncodeSettings(container="mkv", video_codec="svt-av1", resolution="720"))
    assert "-hwaccel" not in args
    assert _value_after(args, "-c:v") == "libsvtav1"
    assert _value_after(args, "-vf") == "scale=-2:720"
    assert _value_after(args, "-filter:a:0").startswith("aformat=channel_layouts=")


def test_m4v_forces_mp4_muxer(movie: MediaInfo) -> None:
    args = _args(movie, EncodeSettings(container="m4v", video_codec="h264"))
    assert _value_after(args, "-f") == "mp4"


def test_avi_xvid_tag_and_no_subtitles(movie: MediaInfo) -> None:
    args = _args(movie, EncodeSettings(container="avi", video_codec="mpeg4"))
    assert _value_after(args, "-tag:v") == "XVID"
    assert "-sn" in args


def test_stream_copy(movie: MediaInfo) -> None:
    args = _args(movie, EncodeSettings(container="mkv", video_codec="copy", audio_codec="copy"))
    assert _value_after(args, "-c:v") == "copy"
    assert _value_after(args, "-c:a:0") == "copy"
    assert "-pix_fmt" not in args


def test_audio_only_file() -> None:
    info = make_info(audio_stream(0, codec="flac", channels=2))
    args = _args(info, EncodeSettings(container="mkv", video_codec="h264"))
    assert "-vn" in args


def test_track_outputs_named_by_index_kind_and_language(movie: MediaInfo) -> None:
    streams = default_extract_streams(movie, include_subtitles=True)
    outputs = plan_track_outputs(movie, streams, Path("C:/out/movie tracks"))
    names = [o.path.name for o in outputs]
    assert names == [
        "movie.00.video.mp4",
        "movie.01.audio.eng.ac3",
        "movie.02.audio.jpn.m4a",
        "movie.03.subtitle.eng.srt",
        "movie.04.subtitle.eng.sup",
    ]
    args = build_extraction_args("ffmpeg", movie, outputs)
    assert args.count("-map") == 5
    assert args[-1].endswith("movie.04.subtitle.eng.sup")


def test_default_extraction_skips_subtitles_and_cover_art() -> None:
    cover = StreamInfo(index=3, kind="video", codec="mjpeg", is_attached_pic=True)
    info = make_info(video_stream(0), audio_stream(1), subtitle_stream(2), cover)
    assert [s.index for s in default_extract_streams(info, include_subtitles=False)] == [0, 1]


def test_unusual_codecs_get_matroska_tracks() -> None:
    info = make_info(video_stream(0, codec="mpeg2video"), audio_stream(1, codec="pcm_s24le"))
    outputs = plan_track_outputs(info, list(info.streams), Path("out"))
    assert [o.path.suffix for o in outputs] == [".mkv", ".wav"]
