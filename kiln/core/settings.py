"""User settings and their JSON persistence."""

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from kiln import APP_NAME

RESOLUTIONS = {
    "source": "Same as source",
    "2160": "2160p (4K)",
    "1440": "1440p",
    "1080": "1080p",
    "720": "720p",
    "480": "480p",
}
FRAME_RATES = {"source": "Same as source", "60": "60 fps", "30": "30 fps", "24": "24 fps"}


@dataclass
class EncodeSettings:
    container: str = "mkv"
    video_codec: str = "svt-av1"
    audio_codec: str = "auto"
    audio_bitrate_kbps: int = 160
    compression: int = 40
    speed: int = 2
    resolution: str = "source"
    frame_rate: str = "source"
    use_gpu: bool = True
    preserve_10bit: bool = True
    keep_all_audio: bool = True
    keep_subtitles: bool = True


@dataclass
class OutputSettings:
    output_dir: str = ""
    preserve_structure: bool = True
    filename_suffix: str = "_converted"
    overwrite: bool = False
    delete_source: bool = False
    use_recycle_bin: bool = True
    extract_mkv_tracks: bool = False
    extract_subtitles: bool = False
    extract_only: bool = False


@dataclass
class AppSettings:
    encode: EncodeSettings = field(default_factory=EncodeSettings)
    output: OutputSettings = field(default_factory=OutputSettings)
    include_subfolders: bool = True
    ffmpeg_dir: str = ""
    last_directory: str = ""


def default_settings_path() -> Path:
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / APP_NAME / "settings.json"


def _from_dict(cls: type, data: Any) -> Any:
    """Build a dataclass from ``data``, ignoring unknown keys and keeping defaults for bad ones."""
    instance = cls()
    if not isinstance(data, dict):
        return instance
    for f in fields(cls):
        if f.name not in data:
            continue
        current = getattr(instance, f.name)
        value = data[f.name]
        if hasattr(current, "__dataclass_fields__"):
            setattr(instance, f.name, _from_dict(type(current), value))
        elif isinstance(value, type(current)):
            setattr(instance, f.name, value)
    return instance


def load_settings(path: Path | None = None) -> AppSettings:
    path = path or default_settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AppSettings()
    return _from_dict(AppSettings, data)


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    path = path or default_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(settings), indent=2), encoding="utf-8")
