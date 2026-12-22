import struct
from pathlib import Path

import pytest

from kiln.conversion.mp4_boxes import index_comes_first, sidx_byte_range


def _box(kind: bytes, size: int) -> bytes:
    return struct.pack(">I4s", size, kind) + bytes(size - 8)


def _large_box(kind: bytes, size: int) -> bytes:
    return struct.pack(">I4sQ", 1, kind, size) + bytes(size - 16)


def _write_track_file(path: Path) -> None:
    path.write_bytes(
        _box(b"ftyp", 32) + _box(b"moov", 700) + _box(b"sidx", 52) + _box(b"moof", 100)
    )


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


@pytest.mark.parametrize(
    ("contents", "expected"),
    [
        (_box(b"ftyp", 24) + _box(b"moov", 300) + _box(b"mdat", 500), True),
        (_box(b"ftyp", 24) + _box(b"free", 8) + _box(b"mdat", 500) + _box(b"moov", 300), False),
        (_box(b"ftyp", 24) + _large_box(b"mdat", 600) + _box(b"moov", 300), False),
    ],
    ids=["index first", "index last", "index after a 64-bit mdat"],
)
def test_index_comes_first(tmp_path: Path, contents: bytes, expected: bool) -> None:
    path = tmp_path / "video.mp4"
    path.write_bytes(contents)
    assert index_comes_first(path) is expected
