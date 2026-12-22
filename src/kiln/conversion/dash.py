"""DASH output: muxer arguments, WebVTT subtitle files and manifest track details.

FFmpeg's DASH muxer only carries audio and video, so subtitles are written as
WebVTT files beside the manifest and listed in it afterwards, along with track
names and which audio track plays by default.
"""

import re
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from kiln.conversion.plan import AudioPlan, ConversionPlan, SubtitlePlan

MANIFEST_FILE_NAME = "manifest.mpd"
SEGMENT_SECONDS = 4
WORKING_FOLDER_NAME = ".kiln-partial"

_GENERATED_FILE_NAME = re.compile(
    r"manifest\.mpd"
    r"|init-stream\d+\.webm"
    r"|chunk-stream\d+-\d{5,}\.webm"
    r"|subtitle-\d+\.[\w-]+\.vtt"
)
_DEFAULT_FPS = 30.0
_UNDETERMINED_LANGUAGE = "und"
_SUBTITLE_BANDWIDTH = "256"
_MPD_NAMESPACE = "urn:mpeg:dash:schema:mpd:2011"
_ROLE_SCHEME = "urn:mpeg:dash:role:2011"
_MANIFEST_NAMESPACES = {
    "": _MPD_NAMESPACE,
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
    "xlink": "http://www.w3.org/1999/xlink",
}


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
        "-dash_segment_type",
        "webm",
        "-seg_duration",
        str(SEGMENT_SECONDS),
        "-adaptation_sets",
        adaptation_sets,
    ]


def subtitle_file_name(subtitle: SubtitlePlan) -> str:
    language = subtitle.stream.language or _UNDETERMINED_LANGUAGE
    return f"subtitle-{subtitle.stream.index}.{language}.vtt"


def subtitle_output_paths(plan: ConversionPlan, manifest_path: Path) -> list[Path]:
    return [manifest_path.parent / subtitle_file_name(subtitle) for subtitle in plan.subtitles]


def generated_files(output_folder: Path) -> list[Path]:
    """Files directly in ``output_folder`` that are named like Kiln's DASH output."""
    return [
        path
        for path in output_folder.iterdir()
        if _GENERATED_FILE_NAME.fullmatch(path.name) and path.is_file()
    ]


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
    adaptation_set.extend(_track_description_elements(subtitle.stream.title, "subtitle"))
    representation = ElementTree.SubElement(
        adaptation_set,
        _qualified("Representation"),
        {"id": f"subtitle-{subtitle.stream.index}", "bandwidth": _SUBTITLE_BANDWIDTH},
    )
    base_url = ElementTree.SubElement(representation, _qualified("BaseURL"))
    base_url.text = subtitle_file_name(subtitle)
    return adaptation_set


def complete_manifest(manifest_path: Path, plan: ConversionPlan) -> None:
    """Name the audio tracks, mark the default one and list the WebVTT subtitle files."""
    for prefix, namespace in _MANIFEST_NAMESPACES.items():
        ElementTree.register_namespace(prefix, namespace)
    tree = ElementTree.parse(manifest_path)
    period = tree.getroot().find(_qualified("Period"))
    if period is None:
        raise ValueError(f"{manifest_path.name} has no Period element")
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
