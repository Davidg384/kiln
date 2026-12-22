"""State of one file in the processing queue."""

from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path

from kiln.ffmpeg.probe import MediaInfo
from kiln.jobs.job import SizeEstimate


class QueueItemStatus(Enum):
    PROBING = "Reading…"
    READY = "Queued"
    UNREADABLE = "Unreadable"
    PROCESSING = "Processing"
    DONE = "Done"
    SKIPPED = "Skipped"
    FAILED = "Failed"
    CANCELLED = "Cancelled"


FINISHED_STATUSES = frozenset(
    {
        QueueItemStatus.DONE,
        QueueItemStatus.SKIPPED,
        QueueItemStatus.FAILED,
        QueueItemStatus.CANCELLED,
    }
)


@dataclass
class QueueItem:
    item_id: int
    source_path: Path
    source_root: Path | None
    source_size: int
    media_info: MediaInfo | None = None
    status: QueueItemStatus = QueueItemStatus.PROBING
    progress: float = 0.0
    status_message: str = ""
    size_estimate: SizeEstimate | None = None
    output_paths: list[Path] = field(default_factory=list)
    output_size: int | None = None
    selected_tracks: frozenset[int] | None = None

    @property
    def is_finished(self) -> bool:
        return self.status in FINISHED_STATUSES

    @property
    def is_mkv(self) -> bool:
        return self.source_path.suffix.lower() == ".mkv"

    def requeue(self) -> None:
        self.status = QueueItemStatus.READY if self.media_info else QueueItemStatus.UNREADABLE
        self.progress = 0.0
        self.status_message = ""
        self.output_paths = []
        self.output_size = None
