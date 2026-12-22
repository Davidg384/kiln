"""DASH export: muxer arguments, subtitle files and the finished manifest.

FFmpeg writes one fragmented MP4 file per track and a manifest that lists every
segment as if it were exactly four seconds long. ``complete_manifest`` swaps
those lists for ``SegmentBase`` entries that point at each file's ``sidx`` index,
which holds the real segment durations. FFmpeg's DASH muxer only carries audio
and video, so subtitles are written as WebVTT files beside the manifest and
listed in it afterwards, along with track names and which audio track plays by
default.
"""

import re
import struct
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path

from kiln.conversion.plan import AudioPlan, ConversionPlan, SubtitlePlan

MANIFEST_FILE_NAME = "manifest.mpd"
FFMPEG_MANIFEST_FILE_NAME = "ffmpeg-manifest.mpd"
SEGMENT_SECONDS = 4
WORKING_FOLDER_NAME = ".kiln-partial"
TRACK_FILE_NAME_TEMPLATE = "track-$RepresentationID$.mp4"

_GENERATED_FILE_NAME = re.compile(
    r"manifest\.mpd"
    r"|track-\d+\.mp4"
    r"|subtitle-\d+\.[\w-]+\.(?:vtt|ass)"
    r"|init-stream\d+\.webm"
    r"|chunk-stream\d+-\d{5,}\.webm"
)
_STYLED_SUBTITLE_CODECS = frozenset({"ass", "ssa"})
_DEFAULT_FPS = 30.0
_UNDETERMINED_LANGUAGE = "und"
_SUBTITLE_BANDWIDTH = "256"
_MPD_NAMESPACE = "urn:mpeg:dash:schema:mpd:2011"
_ROLE_SCHEME = "urn:mpeg:dash:role:2011"
_LIVE_PROFILE = "urn:mpeg:dash:profile:isoff-live:2011"
_ON_DEMAND_PROFILE = "urn:mpeg:dash:profile:isoff-on-demand:2011"
_MANIFEST_NAMESPACES = {
    "": _MPD_NAMESPACE,
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    "xlink": "http://www.w3.org/1999/xlink",
}
_BOX_HEADER = struct.Struct(">I4s")
_LARGE_BOX_SIZE = struct.Struct(">Q")
_BOX_SIZE_IS_64_BIT = 1
_BOX_RUNS_TO_END_OF_FILE = 0


@dataclass(frozen=True)
class SubtitleFile:
    """One subtitle file written beside the manifest, and how FFmpeg makes it."""

    stream_index: int
    codec: str
    name: str


def keyframe_interval(fps: float) -> int:
    """Frames between keyframes so that every segment can start on one."""
    return max(1, round((fps or _DEFAULT_FPS) * SEGMENT_SECONDS))


def dash_muxer_args(plan: ConversionPlan) -> list[str]:
    output_stream_count = (1 if plan.video else 0) + len(plan.audio)
    adaptation_sets = " ".join(
        f"id={stream_number},streams={stream_number}"
        for stream_number in range(output_stream_count)
    )
    return [
        *("-dash_segment_type", "mp4"),
        *("-single_file", "1", "-global_sidx", "1"),
        *("-single_file_name", TRACK_FILE_NAME_TEMPLATE),
        *("-seg_duration", str(SEGMENT_SECONDS)),
        *("-adaptation_sets", adaptation_sets),
    ]


def _subtitle_base_name(subtitle: SubtitlePlan) -> str:
    language = subtitle.stream.language or _UNDETERMINED_LANGUAGE
    return f"subtitle-{subtitle.stream.index}.{language}"


def subtitle_file_name(subtitle: SubtitlePlan) -> str:
    return f"{_subtitle_base_name(subtitle)}.vtt"


def subtitle_files(plan: ConversionPlan) -> list[SubtitleFile]:
    """A WebVTT file per subtitle track, plus the original of each styled (ASS/SSA) track."""
    files = []
    for subtitle in plan.subtitles:
        index = subtitle.stream.index
        files.append(SubtitleFile(index, "webvtt", subtitle_file_name(subtitle)))
        if subtitle.stream.codec in _STYLED_SUBTITLE_CODECS:
            files.append(SubtitleFile(index, "copy", f"{_subtitle_base_name(subtitle)}.ass"))
    return files


def generated_files(output_folder: Path) -> list[Path]:
    """Files directly in ``output_folder`` that are named like Kiln's DASH output."""
    return [
        path
        for path in output_folder.iterdir()
        if _GENERATED_FILE_NAME.fullmatch(path.name) and path.is_file()
    ]


def sidx_byte_range(path: Path) -> tuple[int, int]:
    """First and last byte of the top-level ``sidx`` box, found by reading box headers only."""
    file_size = path.stat().st_size
    with path.open("rb") as file:
        offset = 0
        while offset + _BOX_HEADER.size <= file_size:
            file.seek(offset)
            size, kind = _BOX_HEADER.unpack(file.read(_BOX_HEADER.size))
            header_size = _BOX_HEADER.size
            if size == _BOX_SIZE_IS_64_BIT:
                large_size = file.read(_LARGE_BOX_SIZE.size)
                if len(large_size) < _LARGE_BOX_SIZE.size:
                    break
                (size,) = _LARGE_BOX_SIZE.unpack(large_size)
                header_size += _LARGE_BOX_SIZE.size
            elif size == _BOX_RUNS_TO_END_OF_FILE:
                size = file_size - offset
            if size < header_size or offset + size > file_size:
                raise ValueError(f"{path.name} has a damaged box at byte {offset}")
            if kind == b"sidx":
                return offset, offset + size - 1
            offset += size
    raise ValueError(f"{path.name} has no sidx box")


def _qualified(tag: str) -> str:
    return f"{{{_MPD_NAMESPACE}}}{tag}"


def _default_audio(audio_plans: list[AudioPlan]) -> AudioPlan | None:
    if not audio_plans:
        return None
    return next((audio for audio in audio_plans if audio.stream.is_default), audio_plans[0])


def _track_description_elements(title: str, role: str) -> list[ElementTree.Element]:
    elements = []
    if title:
        label = ElementTree.Element(_qualified("Label"))
        label.text = title
        elements.append(label)
    elements.append(
        ElementTree.Element(_qualified("Role"), {"schemeIdUri": _ROLE_SCHEME, "value": role})
    )
    return elements


def _describe_audio_adaptation_set(
    adaptation_set: ElementTree.Element, audio: AudioPlan, is_default: bool
) -> None:
    role = "main" if is_default else "alternate"
    for position, element in enumerate(_track_description_elements(audio.stream.title, role)):
        adaptation_set.insert(position, element)


def _subtitle_adaptation_set(set_id: int, subtitle: SubtitlePlan) -> ElementTree.Element:
    adaptation_set = ElementTree.Element(
        _qualified("AdaptationSet"),
        {
            "id": str(set_id),
            "contentType": "text",
            "mimeType": "text/vtt",
            "lang": subtitle.stream.language or _UNDETERMINED_LANGUAGE,
        },
    )
    role = "forced-subtitle" if subtitle.stream.is_forced else "subtitle"
    adaptation_set.extend(_track_description_elements(subtitle.stream.title, role))
    representation = ElementTree.SubElement(
        adaptation_set,
        _qualified("Representation"),
        {"id": f"subtitle-{subtitle.stream.index}", "bandwidth": _SUBTITLE_BANDWIDTH},
    )
    base_url = ElementTree.SubElement(representation, _qualified("BaseURL"))
    base_url.text = subtitle_file_name(subtitle)
    return adaptation_set


def _segment_base(track_path: Path) -> ElementTree.Element:
    index_first_byte, index_last_byte = sidx_byte_range(track_path)
    segment_base = ElementTree.Element(
        _qualified("SegmentBase"), {"indexRange": f"{index_first_byte}-{index_last_byte}"}
    )
    ElementTree.SubElement(
        segment_base, _qualified("Initialization"), {"range": f"0-{index_first_byte - 1}"}
    )
    return segment_base


def _index_track_files(period: ElementTree.Element, folder: Path) -> None:
    """Replace each representation's segment list with the index range of its track file."""
    for representation in period.iter(_qualified("Representation")):
        segment_list = representation.find(_qualified("SegmentList"))
        track_file_name = representation.findtext(_qualified("BaseURL"))
        if segment_list is None or not track_file_name:
            raise ValueError(f"Representation {representation.get('id')} has no single track file")
        position = list(representation).index(segment_list)
        representation.remove(segment_list)
        representation.insert(position, _segment_base(folder / track_file_name))


def _use_on_demand_profile(root: ElementTree.Element) -> None:
    profiles = root.get("profiles", "")
    root.set("profiles", profiles.replace(_LIVE_PROFILE, _ON_DEMAND_PROFILE))


def complete_manifest(manifest_path: Path, plan: ConversionPlan) -> None:
    """Index the track files, name the audio tracks and list the WebVTT subtitle files.

    The track files must be next to ``manifest_path``. Raises OSError or ValueError when a
    track file has no usable index, and SyntaxError when the manifest can't be parsed.
    """
    for prefix, namespace in _MANIFEST_NAMESPACES.items():
        ElementTree.register_namespace(prefix, namespace)
    tree = ElementTree.parse(manifest_path)
    root = tree.getroot()
    period = root.find(_qualified("Period"))
    if period is None:
        raise ValueError(f"{manifest_path.name} has no Period element")
    _use_on_demand_profile(root)
    _index_track_files(period, manifest_path.parent)
    adaptation_sets = {
        adaptation_set.get("id"): adaptation_set
        for adaptation_set in period.findall(_qualified("AdaptationSet"))
    }

    first_audio_stream_number = 1 if plan.video else 0
    default_audio = _default_audio(plan.audio)
    for audio_number, audio in enumerate(plan.audio):
        adaptation_set = adaptation_sets.get(str(first_audio_stream_number + audio_number))
        if adaptation_set is not None:
            _describe_audio_adaptation_set(adaptation_set, audio, audio is default_audio)

    next_set_id = first_audio_stream_number + len(plan.audio)
    for subtitle_number, subtitle in enumerate(plan.subtitles):
        period.append(_subtitle_adaptation_set(next_set_id + subtitle_number, subtitle))

    ElementTree.indent(tree, space="\t")
    tree.write(manifest_path, encoding="utf-8", xml_declaration=True)
