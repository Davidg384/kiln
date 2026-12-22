import json
from pathlib import Path

from kiln.settings import AppSettings, load_settings, save_settings


def test_settings_round_trip(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    settings = AppSettings()
    settings.encode.video_codec = "vp9"
    settings.output.delete_source = True
    settings.encode_speeds = {"libsvtav1:8": 123e6}
    save_settings(settings, settings_path)
    assert load_settings(settings_path) == settings


def test_settings_ignore_unknown_and_mistyped_values(tmp_path: Path) -> None:
    settings_path = tmp_path / "settings.json"
    settings_path.write_text(
        json.dumps({"encode": {"compression": "high", "bogus": 1}, "extra": True})
    )
    loaded = load_settings(settings_path)
    assert loaded.encode.compression == AppSettings().encode.compression
    assert load_settings(tmp_path / "missing.json") == AppSettings()
