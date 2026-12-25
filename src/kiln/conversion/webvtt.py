"""Tidying the WebVTT files of a DASH export so that browser players show them.

Styled (ASS/SSA) subtitles draw signs and effects with vector drawings, such as
``{\\p1}m 0 0 l 10 0 10 10``, and may hold comments in braces. Players never show
either, but FFmpeg writes the drawings and any braces it can't read as cue text.

Subtitles also repeat a line as cues that follow on from each other. dash.js joins
those into one cue as it loads them, which corrupts its list of cues and stops
playback once there are many, so they are joined in the file instead.
"""

import re
from dataclasses import dataclass
from pathlib import Path

_NUMBER = r"-?\d+(?:\.\d+)?"
_BRACE_BLOCK = re.compile(r"\{[^{}]*\}")
# A drawing starts a line or follows a tag. Some subtitles end one with a mistyped "\p0}".
_DRAWING = re.compile(
    rf"(?<![^>])\s*m(?:\s+{_NUMBER}){{2}}(?:\s+(?:[mnlbspc]|{_NUMBER}))*(?:\\p0\}})?\s*"
)
_TAG = re.compile(r"</?[^>]*>")
_CUE_TIMING = "-->"
_TIMING_LINE = re.compile(r"(?P<start>\S+)\s+-->\s+(?P<end>\S+)(?P<settings>.*)")
_MILLISECONDS_PER_HOUR = 3_600_000


def _read_blocks(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n").strip("\n").split("\n\n")


def _write_blocks(path: Path, blocks: list[str]) -> None:
    path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8", newline="\n")


def _timing_position(lines: list[str]) -> int | None:
    return next((position for position, line in enumerate(lines) if _CUE_TIMING in line), None)


def _cleaned_line(line: str) -> str | None:
    """``line`` without drawings or braces, or None when nothing visible is left."""
    line = _DRAWING.sub("", _BRACE_BLOCK.sub("", line))
    return line if _TAG.sub("", line).strip() else None


def _cleaned_block(block: str) -> str | None:
    """A cue without its drawings, or None when none of its text is left."""
    lines = block.split("\n")
    timing_position = _timing_position(lines)
    if timing_position is None:
        return block
    text = [cleaned for line in lines[timing_position + 1 :] if (cleaned := _cleaned_line(line))]
    if not text:
        return None
    return "\n".join([*lines[: timing_position + 1], *text])


def remove_styled_subtitle_leftovers(path: Path) -> bool:
    """Drop drawings and braces from a WebVTT file made from styled subtitles.

    Cues left with no text are removed. Returns whether the file changed.
    """
    blocks = _read_blocks(path)
    cleaned = [_cleaned_block(block) for block in blocks]
    if cleaned == blocks:
        return False
    _write_blocks(path, [block for block in cleaned if block is not None])
    return True


def _milliseconds(timestamp: str) -> int:
    *hours_and_minutes, seconds = timestamp.split(":")
    minutes = sum(int(part) * 60**power for power, part in enumerate(reversed(hours_and_minutes)))
    return round((minutes * 60 + float(seconds)) * 1000)


def _timestamp(milliseconds: int, with_hours: bool) -> str:
    hours, rest = divmod(milliseconds, _MILLISECONDS_PER_HOUR)
    minutes, rest = divmod(rest, 60_000)
    seconds, milliseconds = divmod(rest, 1000)
    time = f"{minutes:02}:{seconds:02}.{milliseconds:03}"
    return f"{hours:02}:{time}" if with_hours or hours else time


@dataclass
class _Cue:
    source: str
    head: list[str]  # The lines before the timing line, such as an identifier.
    start: str
    end: int
    settings: str
    text: str
    extended: bool = False

    @classmethod
    def parse(cls, block: str) -> "_Cue | None":
        lines = block.split("\n")
        timing_position = _timing_position(lines)
        if timing_position is None:
            return None
        timing = _TIMING_LINE.fullmatch(lines[timing_position].strip())
        if timing is None:
            return None
        return cls(
            block,
            lines[:timing_position],
            timing["start"],
            _milliseconds(timing["end"]),
            timing["settings"],
            "\n".join(lines[timing_position + 1 :]),
        )

    def block(self) -> str:
        if not self.extended:
            return self.source
        end = _timestamp(self.end, with_hours=self.start.count(":") == 2)
        return "\n".join([*self.head, f"{self.start} --> {end}{self.settings}", self.text])


def merge_repeated_cues(path: Path) -> bool:
    """Join cues that show the same text and follow on from or overlap each other.

    Expects cues in order of their start times, as FFmpeg and seconv write them. Returns
    whether the file changed.
    """
    blocks: list[str | _Cue] = []
    latest_by_content: dict[tuple[str, str], _Cue] = {}
    changed = False
    for block in _read_blocks(path):
        cue = _Cue.parse(block)
        if cue is None:
            blocks.append(block)
            continue
        content = (cue.settings, cue.text)
        latest = latest_by_content.get(content)
        start = _milliseconds(cue.start)
        if latest is not None and _milliseconds(latest.start) <= start <= latest.end:
            if cue.end > latest.end:
                latest.end, latest.extended = cue.end, True
            changed = True
            continue
        latest_by_content[content] = cue
        blocks.append(cue)
    if changed:
        _write_blocks(
            path, [block if isinstance(block, str) else block.block() for block in blocks]
        )
    return changed
