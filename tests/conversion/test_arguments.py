from pathlib import Path

from kiln.conversion.arguments import build_conversion_args
from kiln.conversion.plan import plan_conversion
from kiln.ffmpeg.probe import MediaInfo
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info

OUTPUT_PATH = Path("C:/out/movie.mp4")


def _conversion_args(
    media_info: MediaInfo, settings: EncodeSettings, gpu_encoders: frozenset[str] = frozenset()
) -> list[str]:
    plan = plan_conversion(media_info, settings, gpu_encoders)
    return build_conversion_args("ffmpeg", media_info, plan, OUTPUT_PATH)


def _value_after(args: list[str], flag: str) -> str:
    return args[args.index(flag) + 1]


def test_gpu_conversion_command(movie: MediaInfo) -> None:
    args = _conversion_args(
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
    assert args[-1] == str(OUTPUT_PATH)


def test_maps_streams_in_plan_order(movie: MediaInfo) -> None:
    args = _conversion_args(movie, EncodeSettings(container="mp4", video_codec="h264"))
    mapped = [args[position + 1] for position, arg in enumerate(args) if arg == "-map"]
    assert mapped == ["0:0", "0:1", "0:2", "0:3"]
    assert _value_after(args, "-c:a:0") == "aac"
    assert _value_after(args, "-b:a:0") == "480000"
    assert _value_after(args, "-c:s:0") == "mov_text"


def test_cpu_av1_command_has_no_hwaccel(movie: MediaInfo) -> None:
    args = _conversion_args(
        movie, EncodeSettings(container="mkv", video_codec="svt-av1", resolution="720")
    )
    assert "-hwaccel" not in args
    assert _value_after(args, "-c:v") == "libsvtav1"
    assert _value_after(args, "-vf") == "scale=-2:720"
    assert _value_after(args, "-filter:a:0").startswith("aformat=channel_layouts=")


def test_m4v_forces_mp4_muxer(movie: MediaInfo) -> None:
    args = _conversion_args(movie, EncodeSettings(container="m4v", video_codec="h264"))
    assert _value_after(args, "-f") == "mp4"


def test_avi_xvid_tag_and_no_subtitles(movie: MediaInfo) -> None:
    args = _conversion_args(movie, EncodeSettings(container="avi", video_codec="mpeg4"))
    assert _value_after(args, "-tag:v") == "XVID"
    assert "-sn" in args


def test_stream_copy(movie: MediaInfo) -> None:
    args = _conversion_args(
        movie, EncodeSettings(container="mkv", video_codec="copy", audio_codec="copy")
    )
    assert _value_after(args, "-c:v") == "copy"
    assert _value_after(args, "-c:a:0") == "copy"
    assert "-pix_fmt" not in args


def test_audio_only_file() -> None:
    media_info = make_media_info(audio_stream(0, codec="flac", channels=2))
    args = _conversion_args(media_info, EncodeSettings(container="mkv", video_codec="h264"))
    assert "-vn" in args
