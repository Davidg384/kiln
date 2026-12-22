"""Reading MP4 boxes in tests."""

import struct
from pathlib import Path

from kiln.conversion.mp4_boxes import sidx_byte_range


def sidx_durations(track_path: Path) -> list[float]:
    """Durations of the subsegments that the track's sidx box lists, in seconds."""
    first_byte, last_byte = sidx_byte_range(track_path)
    with track_path.open("rb") as file:
        file.seek(first_byte)
        box = file.read(last_byte - first_byte + 1)
    version = box[8]
    timescale = struct.unpack(">I", box[16:20])[0]
    references_start = 32 if version == 0 else 40
    (reference_count,) = struct.unpack(">H", box[references_start - 2 : references_start])
    durations = []
    for number in range(reference_count):
        offset = references_start + number * 12
        _, duration, _ = struct.unpack(">III", box[offset : offset + 12])
        durations.append(duration / timescale)
    return durations
