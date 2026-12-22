from pathlib import Path

from kiln.conversion.track_extraction import (
    build_extraction_args,
    default_extraction_streams,
    plan_track_outputs,
)
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream


def test_track_outputs_named_by_index_kind_and_language(movie: MediaInfo) -> None:
    streams = default_extraction_streams(movie, include_subtitles=True)
    outputs = plan_track_outputs(movie, streams, Path("C:/out/movie tracks"))
    assert [output.path.name for output in outputs] == [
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
    cover_art = StreamInfo(index=3, kind="video", codec="mjpeg", is_attached_pic=True)
    media_info = make_media_info(video_stream(0), audio_stream(1), subtitle_stream(2), cover_art)
    streams = default_extraction_streams(media_info, include_subtitles=False)
    assert [stream.index for stream in streams] == [0, 1]


def test_unusual_codecs_get_matroska_tracks() -> None:
    media_info = make_media_info(
        video_stream(0, codec="mpeg2video"), audio_stream(1, codec="pcm_s24le")
    )
    outputs = plan_track_outputs(media_info, list(media_info.streams), Path("out"))
    assert [output.path.suffix for output in outputs] == [".mkv", ".wav"]
