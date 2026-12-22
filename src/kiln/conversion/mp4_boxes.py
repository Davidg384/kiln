"""Reading the top-level box layout of MP4 files from box headers only."""

import struct
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

_BOX_HEADER = struct.Struct(">I4s")
_LARGE_BOX_SIZE = struct.Struct(">Q")
_BOX_SIZE_IS_64_BIT = 1
_BOX_RUNS_TO_END_OF_FILE = 0


@dataclass(frozen=True)
class Box:
    kind: bytes
    offset: int
    size: int

    @property
    def last_byte(self) -> int:
        return self.offset + self.size - 1


def top_level_boxes(path: Path) -> Iterator[Box]:
    """The file's top-level boxes in order. Raises ValueError at a damaged box header."""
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
                    raise ValueError(f"{path.name} has a damaged box at byte {offset}")
                (size,) = _LARGE_BOX_SIZE.unpack(large_size)
                header_size += _LARGE_BOX_SIZE.size
            elif size == _BOX_RUNS_TO_END_OF_FILE:
                size = file_size - offset
            if size < header_size or offset + size > file_size:
                raise ValueError(f"{path.name} has a damaged box at byte {offset}")
            yield Box(kind, offset, size)
            offset += size


def sidx_byte_range(path: Path) -> tuple[int, int]:
    """First and last byte of the top-level ``sidx`` box."""
    for box in top_level_boxes(path):
        if box.kind == b"sidx":
            return box.offset, box.last_byte
    raise ValueError(f"{path.name} has no sidx box")


def index_comes_first(path: Path) -> bool:
    """Whether the ``moov`` index comes before the media data, so playback can start at once."""
    for box in top_level_boxes(path):
        if box.kind == b"moov":
            return True
        if box.kind == b"mdat":
            return False
    return False
