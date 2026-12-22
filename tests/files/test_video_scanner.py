from pathlib import Path

from kiln.files.video_scanner import find_video_files


def test_find_video_files(tmp_path: Path) -> None:
    (tmp_path / "sub").mkdir()
    for name in ("b.MKV", "a.mp4", "notes.txt", "sub/c.webm"):
        (tmp_path / name).touch()
    top_level = find_video_files(tmp_path, recursive=False)
    assert [path.name for path in top_level] == ["a.mp4", "b.MKV"]
    everything = find_video_files(tmp_path, recursive=True)
    assert [path.name for path in everything] == ["a.mp4", "b.MKV", "c.webm"]


def test_find_video_files_skips_dash_output_folders(tmp_path: Path) -> None:
    dash_folder = tmp_path / "movie_converted"
    dash_folder.mkdir()
    for name in ("manifest.mpd", "init-stream0.webm", "chunk-stream0-00001.webm"):
        (dash_folder / name).touch()
    (tmp_path / "movie.mkv").touch()
    found = find_video_files(tmp_path, recursive=True)
    assert [path.name for path in found] == ["movie.mkv"]
