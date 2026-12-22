"""State of one file in the processing queue."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from kiln.core.job import Estimate
from kiln.core.media_info import MediaInfo


class ItemStatus(Enum):
    PROBING = "Reading…"
    READY = "Queued"
    UNREADABLE = "Unreadable"
    PROCESSING = "Processing"
    DONE = "Done"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


FINISHED_STATUSES = frozenset({ItemStatus.DONE, ItemStatus.FAILED, ItemStatus.CANCELLED})


@dataclass
class QueueItem:
    id: int
    source: Path
    source_root: Path | None
    size: int
    info: MediaInfo | None = None
    status: ItemStatus = ItemStatus.PROBING
    progress: float = 0.0
    message: str = ""
    estimate: Estimate | None = None
    outputs: list[Path] = field(default_factory=list)
    output_size: int | None = None
    selected_tracks: frozenset[int] | None = None

    @property
    def is_finished(self) -> bool:
        return self.status in FINISHED_STATUSES

    @property
    def is_mkv(self) -> bool:
        return self.source.suffix.lower() == ".mkv"

    def requeue(self) -> None:
        self.status = ItemStatus.READY if self.info else ItemStatus.UNREADABLE
        self.progress = 0.0
        self.message = ""
        self.outputs = []
        self.output_size = None
