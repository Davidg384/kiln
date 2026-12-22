import struct
import xml.etree.ElementTree as ElementTree
from pathlib import Path

import pytest

from kiln.conversion.arguments import build_conversion_args
from kiln.conversion.codecs import compatible_audio_codecs, compatible_video_codecs
from kiln.conversion.dash import (
    complete_manifest,
    generated_files,
    keyframe_interval,
    sidx_byte_range,
    subtitle_files,
)
from kiln.conversion.plan import ConversionPlan, plan_conversion
from kiln.ffmpeg.probe import MediaInfo, StreamInfo
from kiln.settings import EncodeSettings
from tests.media_factories import audio_stream, make_media_info, subtitle_stream, video_stream

MANIFEST_PATH = Path("C:/out/movie/manifest.mpd")
MPD = "{urn:mpeg:dash:schema:mpd:2011}"


def _ffmpeg_representation(representation_id: int, kind: str) -> str:
    return f"""
			<Representation id="{representation_id}" mimeType="{kind}/mp4" bandwidth="1">
				<BaseURL>track-{representation_id}.mp4</BaseURL>
				<SegmentList timescale="1000000" duration="4000000" startNumber="1">
					<Initialization range="0-99" />
					<SegmentURL mediaRange="100-199" />
				</SegmentList>
			</Representation>"""


FFMPEG_MANIFEST = f"""<?xml version="1.0" encoding="utf-8"?>
<MPD xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
	xmlns="urn:mpeg:dash:schema:mpd:2011"
	xmlns:xlink="http://www.w3.org/1999/xlink"
	xsi:schemaLocation="urn:mpeg:DASH:schema:MPD:2011 DASH-MPD.xsd"
	profiles="urn:mpeg:dash:profile:isoff-live:2011" type="static"
	mediaPresentationDuration="PT10.0S" minBufferTime="PT8.0S">
	<Period id="0" start="PT0.0S">
		<AdaptationSet id="0" contentType="video">{_ffmpeg_representation(0, "video")}
		</AdaptationSet>
		<AdaptationSet id="1" contentType="audio" lang="eng">{_ffmpeg_representation(1, "audio")}
		</AdaptationSet>
		<AdaptationSet id="2" contentType="audio" lang="jpn">{_ffmpeg_representation(2, "audio")}
		</AdaptationSet>
	</Period>
</MPD>
"""


def _box(kind: bytes, size: int) -> bytes:
    return struct.pack(">I4s", size, kind) + bytes(size - 8)


def _large_box(kind: bytes, size: int) -> bytes:
    return struct.pack(">I4sQ", 1, kind, size) + bytes(size - 16)


def _write_track_file(path: Path, moov_size: int = 700) -> None:
    """ftyp, moov, sidx, then one fragment, like FFmpeg's single-file DASH output."""
    path.write_bytes(
        _box(b"ftyp", 32)
        + _box(b"moov", moov_size)
        + _box(b"sidx", 52)
        + _box(b"moof", 100)
        + _box(b"mdat", 400)
    )


def _movie_with_titles() -> MediaInfo:
    return make_media_info(
        video_stream(0),
        audio_stream(1, title="English 5.1"),
        audio_stream(2, codec="aac", channels=2, language="jpn", is_default=True),
        StreamInfo(index=3, kind="subtitle", codec="subrip", language="eng", title="English"),
        subtitle_stream(4, "hdmv_pgs_subtitle"),
        StreamInfo(index=5, kind="subtitle", codec="ass", language="eng", is_forced=True),
    )


def _dash_plan(media_info: MediaInfo, **settings: object) -> ConversionPlan:
    values: dict[str, object] = {"container": "dash", "video_codec": "svt-av1", **settings}
    return plan_conversion(media_info, EncodeSettings(**values))  # type: ignore[arg-type]


def _value_after(args: list[str], flag: str, start: int = 0) -> str:
    return args[args.index(flag, start) + 1]


def test_dash_command_writes_one_mp4_per_track_then_subtitle_files() -> None:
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
    assert _value_after(dash_part, "-dash_segment_type") == "mp4"
    assert _value_after(dash_part, "-single_file") == "1"
    assert _value_after(dash_part, "-global_sidx") == "1"
    assert _value_after(dash_part, "-single_file_name") == "track-$RepresentationID$.mp4"
    assert (
        _value_after(dash_part, "-adaptation_sets")
        == "id=0,streams=0 id=1,streams=1 id=2,streams=2"
    )
    assert _value_after(dash_part, "-g") == str(keyframe_interval(23.976))
    assert _value_after(dash_part, "-c:a:0") == "aac"
    assert "-sn" in dash_part
    folder = MANIFEST_PATH.parent
    assert subtitle_part == [
        *("-map", "0:3", "-c:s", "webvtt", str(folder / "subtitle-3.eng.vtt")),
        *("-map", "0:5", "-c:s", "webvtt", str(folder / "subtitle-5.eng.vtt")),
        *("-map", "0:5", "-c:s", "copy", str(folder / "subtitle-5.eng.ass")),
    ]
    assert any("image-based" in warning for warning in plan.warnings)


def test_copied_video_keeps_its_own_keyframes() -> None:
    media_info = _movie_with_titles()
    args = build_conversion_args(
        "ffmpeg", media_info, _dash_plan(media_info, video_codec="copy"), MANIFEST_PATH
    )
    assert _value_after(args, "-c:v") == "copy"
    assert "-g" not in args


def test_styled_subtitles_also_keep_their_original() -> None:
    plan = _dash_plan(_movie_with_titles())
    assert [subtitle_file.name for subtitle_file in subtitle_files(plan)] == [
        "subtitle-3.eng.vtt",
        "subtitle-5.eng.vtt",
        "subtitle-5.eng.ass",
    ]


def test_dash_offers_only_av1_h264_and_aac() -> None:
    assert {codec.key for codec in compatible_video_codecs("dash")} == {
        "svt-av1",
        "av1",
        "h264",
        "copy",
    }
    audio_keys = {codec.key for codec in compatible_audio_codecs("dash")}
    assert "aac" in audio_keys and not {"opus", "vorbis", "flac"} & audio_keys
    assert _dash_plan(_movie_with_titles()).audio[0].codec.key == "aac"  # type: ignore[union-attr]


def test_keyframe_interval_matches_segment_length() -> None:
    assert keyframe_interval(24.0) == 96
    assert keyframe_interval(0.0) == 120


def test_sidx_byte_range_reads_box_headers(tmp_path: Path) -> None:
    track = tmp_path / "track-0.mp4"
    _write_track_file(track)
    assert sidx_byte_range(track) == (732, 783)


def test_sidx_byte_range_follows_64_bit_box_sizes(tmp_path: Path) -> None:
    track = tmp_path / "track-0.mp4"
    track.write_bytes(_box(b"ftyp", 24) + _large_box(b"moov", 300) + _box(b"sidx", 40))
    assert sidx_byte_range(track) == (324, 363)


@pytest.mark.parametrize(
    "contents",
    [
        _box(b"ftyp", 24) + _box(b"moov", 300) + _box(b"moof", 50),
        _box(b"ftyp", 24) + struct.pack(">I4s", 0, b"mdat") + bytes(100) + _box(b"sidx", 40),
        _box(b"ftyp", 24) + struct.pack(">I4s", 5000, b"moov") + bytes(100),
        _box(b"ftyp", 24) + struct.pack(">I4s", 4, b"moov") + bytes(100),
    ],
    ids=["no sidx", "box to end of file", "box past end of file", "box smaller than header"],
)
def test_sidx_byte_range_rejects_files_without_a_reachable_index(
    tmp_path: Path, contents: bytes
) -> None:
    track = tmp_path / "track-0.mp4"
    track.write_bytes(contents)
    with pytest.raises(ValueError):
        sidx_byte_range(track)


def _complete_sample_manifest(folder: Path) -> ElementTree.Element:
    manifest_path = folder / "ffmpeg-manifest.mpd"
    manifest_path.write_text(FFMPEG_MANIFEST, encoding="utf-8")
    for track_number, moov_size in enumerate((700, 600, 600)):
        _write_track_file(folder / f"track-{track_number}.mp4", moov_size)
    complete_manifest(manifest_path, _dash_plan(_movie_with_titles()))
    assert "ns0:" not in manifest_path.read_text(encoding="utf-8")
    return ElementTree.parse(manifest_path).getroot()


def test_complete_manifest_indexes_each_track_file(tmp_path: Path) -> None:
    root = _complete_sample_manifest(tmp_path)
    assert root.get("profiles") == "urn:mpeg:dash:profile:isoff-on-demand:2011"
    assert root.find(f".//{MPD}SegmentList") is None
    segment_bases = {
        representation.findtext(f"{MPD}BaseURL"): representation.find(f"{MPD}SegmentBase")
        for representation in root.iter(f"{MPD}Representation")
        if representation.find(f"{MPD}SegmentBase") is not None
    }
    assert {name: base.get("indexRange") for name, base in segment_bases.items()} == {
        "track-0.mp4": "732-783",
        "track-1.mp4": "632-683",
        "track-2.mp4": "632-683",
    }
    initialization = segment_bases["track-0.mp4"].find(f"{MPD}Initialization")
    assert initialization is not None and initialization.get("range") == "0-731"


def test_complete_manifest_names_tracks_and_lists_subtitles(tmp_path: Path) -> None:
    root = _complete_sample_manifest(tmp_path)
    adaptation_sets = list(root.iter(f"{MPD}AdaptationSet"))
    assert [adaptation_set.get("id") for adaptation_set in adaptation_sets] == [
        "0",
        "1",
        "2",
        "3",
        "4",
    ]
    _, english_audio, japanese_audio, subtitles, forced_subtitles = adaptation_sets
    assert english_audio.findtext(f"{MPD}Label") == "English 5.1"
    assert english_audio.find(f"{MPD}Role").get("value") == "alternate"  # type: ignore[union-attr]
    assert japanese_audio.find(f"{MPD}Label") is None
    assert japanese_audio.find(f"{MPD}Role").get("value") == "main"  # type: ignore[union-attr]

    assert subtitles.get("mimeType") == "text/vtt"
    assert subtitles.get("lang") == "eng"
    assert subtitles.findtext(f"{MPD}Label") == "English"
    assert subtitles.find(f"{MPD}Role").get("value") == "subtitle"  # type: ignore[union-attr]
    assert subtitles.findtext(f"{MPD}Representation/{MPD}BaseURL") == "subtitle-3.eng.vtt"
    forced_role = forced_subtitles.find(f"{MPD}Role")
    assert forced_role is not None and forced_role.get("value") == "forced-subtitle"
    assert forced_subtitles.findtext(f"{MPD}Representation/{MPD}BaseURL") == "subtitle-5.eng.vtt"


def test_complete_manifest_fails_when_a_track_file_has_no_index(tmp_path: Path) -> None:
    manifest_path = tmp_path / "ffmpeg-manifest.mpd"
    manifest_path.write_text(FFMPEG_MANIFEST, encoding="utf-8")
    for track_number in range(3):
        _write_track_file(tmp_path / f"track-{track_number}.mp4")
    (tmp_path / "track-2.mp4").write_bytes(_box(b"ftyp", 24) + _box(b"moov", 300))
    with pytest.raises(ValueError, match="no sidx"):
        complete_manifest(manifest_path, _dash_plan(_movie_with_titles()))


def test_generated_files_leaves_out_unrelated_names(tmp_path: Path) -> None:
    generated_names = {
        "manifest.mpd",
        "track-0.mp4",
        "track-12.mp4",
        "subtitle-3.eng.vtt",
        "subtitle-4.pt-BR.vtt",
        "subtitle-5.und.ass",
        "init-stream0.webm",
        "chunk-stream1-00012.webm",
        "chunk-stream0-100000.webm",
    }
    unrelated_names = {
        "poster.jpg",
        "trailer.webm",
        "trailer.mp4",
        "track-0.mp4.bak",
        "chunk-stream0-00001.webm.bak",
        "my chunk-stream0-00001.webm",
        "subtitle-french.vtt",
        "subtitle-3.eng.srt",
        "ffmpeg-manifest.mpd",
    }
    for name in generated_names | unrelated_names:
        (tmp_path / name).touch()
    nested_folder = tmp_path / "backup"
    nested_folder.mkdir()
    (nested_folder / "manifest.mpd").touch()
    assert {path.name for path in generated_files(tmp_path)} == generated_names
