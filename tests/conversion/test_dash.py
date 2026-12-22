import xml.etree.ElementTree as ElementTree
from pathlib import Path

from kiln.conversion.arguments import build_conversion_args
from kiln.conversion.codecs import compatible_audio_codecs, compatible_video_codecs
from kiln.conversion.dash import complete_manifest, generated_files, keyframe_interval
from kiln.conversion.plan import ConversionPlan, plan_conversion
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

MANIFEST_PATH = Path("C:/out/movie/manifest.mpd")
MPD = "{urn:mpeg:dash:schema:mpd:2011}"

FFMPEG_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<MPD xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
	xmlns="urn:mpeg:dash:schema:mpd:2011"
	xmlns:xlink="http://www.w3.org/1999/xlink"
	xsi:schemaLocation="urn:mpeg:DASH:schema:MPD:2011 DASH-MPD.xsd"
	profiles="urn:mpeg:dash:profile:isoff-live:2011" type="static"
	mediaPresentationDuration="PT10.0S" minBufferTime="PT8.0S">
	<Period id="0" start="PT0.0S">
		<AdaptationSet id="0" contentType="video">
			<Representation id="0" mimeType="video/webm" codecs="av01.0.01M.08" bandwidth="1"/>
		</AdaptationSet>
		<AdaptationSet id="1" contentType="audio" lang="eng">
			<Representation id="1" mimeType="audio/webm" codecs="opus" bandwidth="1"/>
		</AdaptationSet>
		<AdaptationSet id="2" contentType="audio" lang="jpn">
			<Representation id="2" mimeType="audio/webm" codecs="opus" bandwidth="1"/>
		</AdaptationSet>
	</Period>
</MPD>
"""


def _movie_with_titles() -> MediaInfo:
    return make_media_info(
        video_stream(0),
        audio_stream(1, title="English 5.1"),
        audio_stream(2, codec="aac", channels=2, language="jpn", is_default=True),
        StreamInfo(index=3, kind="subtitle", codec="subrip", language="eng", title="English"),
        subtitle_stream(4, "hdmv_pgs_subtitle"),
    )


def _dash_plan(media_info: MediaInfo, **settings: object) -> ConversionPlan:
    encode_settings = EncodeSettings(container="dash", video_codec="svt-av1", **settings)  # type: ignore[arg-type]
    return plan_conversion(media_info, encode_settings)


def _value_after(args: list[str], flag: str, start: int = 0) -> str:
    return args[args.index(flag, start) + 1]


def test_dash_command_writes_manifest_then_webvtt_files() -> None:
    media_info = _movie_with_titles()
    plan = _dash_plan(media_info)
    args = build_conversion_args("ffmpeg", media_info, plan, MANIFEST_PATH)

    manifest_position = args.index(MANIFEST_PATH.as_posix())
    dash_part, subtitle_part = args[:manifest_position], args[manifest_position + 1 :]
    assert [dash_part[i + 1] for i, arg in enumerate(dash_part) if arg == "-map"] == [
        "0:0",
        "0:1",
        "0:2",
    ]
    assert _value_after(dash_part, "-f") == "dash"
    assert _value_after(dash_part, "-dash_segment_type") == "webm"
    assert (
        _value_after(dash_part, "-adaptation_sets")
        == "id=0,streams=0 id=1,streams=1 id=2,streams=2"
    )
    assert _value_after(dash_part, "-g") == str(keyframe_interval(23.976))
    assert _value_after(dash_part, "-c:a:0") == "libopus"
    assert "-sn" in dash_part
    assert subtitle_part == [
        "-map",
        "0:3",
        "-c:s",
        "webvtt",
        str(MANIFEST_PATH.parent / "subtitle-3.eng.vtt"),
    ]
    assert any("image-based" in warning for warning in plan.warnings)


def test_dash_offers_only_webm_codecs() -> None:
    assert {codec.key for codec in compatible_video_codecs("dash")} == {
        "svt-av1",
        "av1",
        "vp9",
        "copy",
    }
    audio_keys = {codec.key for codec in compatible_audio_codecs("dash")}
    assert {"opus", "vorbis"} <= audio_keys and "aac" not in audio_keys


def test_keyframe_interval_matches_segment_length() -> None:
    assert keyframe_interval(24.0) == 96
    assert keyframe_interval(0.0) == 120


def test_complete_manifest_names_tracks_and_lists_subtitles(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.mpd"
    manifest_path.write_text(FFMPEG_MANIFEST, encoding="utf-8")
    complete_manifest(manifest_path, _dash_plan(_movie_with_titles()))

    root = ElementTree.parse(manifest_path).getroot()
    assert root.tag == f"{MPD}MPD"
    adaptation_sets = {
        adaptation_set.get("id"): adaptation_set
        for adaptation_set in root.iter(f"{MPD}AdaptationSet")
    }
    english_audio, japanese_audio, subtitles = (
        adaptation_sets["1"],
        adaptation_sets["2"],
        adaptation_sets["3"],
    )
    assert english_audio.findtext(f"{MPD}Label") == "English 5.1"
    assert english_audio.find(f"{MPD}Role").get("value") == "alternate"  # type: ignore[union-attr]
    assert japanese_audio.find(f"{MPD}Label") is None
    assert japanese_audio.find(f"{MPD}Role").get("value") == "main"  # type: ignore[union-attr]

    assert subtitles.get("mimeType") == "text/vtt"
    assert subtitles.get("lang") == "eng"
    assert subtitles.findtext(f"{MPD}Label") == "English"
    assert subtitles.find(f"{MPD}Role").get("value") == "subtitle"  # type: ignore[union-attr]
    assert subtitles.findtext(f"{MPD}Representation/{MPD}BaseURL") == "subtitle-3.eng.vtt"
    assert "ns0:" not in manifest_path.read_text(encoding="utf-8")


def test_generated_files_leaves_out_unrelated_names(tmp_path: Path) -> None:
    generated_names = {
        "manifest.mpd",
        "init-stream0.webm",
        "chunk-stream1-00012.webm",
        "chunk-stream0-100000.webm",
        "subtitle-3.eng.vtt",
        "subtitle-4.pt-BR.vtt",
    }
    unrelated_names = {
        "poster.jpg",
        "trailer.webm",
        "chunk-stream0-00001.webm.bak",
        "my chunk-stream0-00001.webm",
        "subtitle-french.vtt",
    }
    for name in generated_names | unrelated_names:
        (tmp_path / name).touch()
    nested_folder = tmp_path / "backup"
    nested_folder.mkdir()
    (nested_folder / "manifest.mpd").touch()
    assert {path.name for path in generated_files(tmp_path)} == generated_names
