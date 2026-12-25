from pathlib import Path

import pytest

from kiln.conversion.webvtt import merge_repeated_cues, remove_styled_subtitle_leftovers

HEADER = "WEBVTT\n\n"


def _cleaned(tmp_path: Path, cues: str) -> str:
    path = tmp_path / "subtitle-3.eng.vtt"
    path.write_text(HEADER + cues, encoding="utf-8")
    remove_styled_subtitle_leftovers(path)
    return path.read_text(encoding="utf-8").removeprefix(HEADER)


@pytest.mark.parametrize(
    "drawing",
    [
        "m 0 0 l 10 0 10 10 0 10",
        "<b>m 150.96 30 b 150.88 30 150.8 30 c</b>",
        "{=2}m 1108.22 223.3 b 1101.31 223.3 1096.02 214.13",
        "<b>m -100 -100 b -45 -155 45 -155{//clip(m 295.69 235.12 l 1697.14 261.71)}</b>",
        "<b>m 23.52 21.49 m 9.35 22.93 b 9.54 22.74 9.67 22.79\\p0}</b>",
        "{Kara Effector[fx] 3.4: Bezier Snake \\an5\\move(618.53,69)}m 0 0 l 3 -6 l 19 -17",
    ],
    ids=["plain", "in a tag", "after a comment", "with a clip", "mistyped end", "effect comment"],
)
def test_cues_that_only_draw_are_removed(tmp_path: Path, drawing: str) -> None:
    cues = f"00:01.000 --> 00:02.000\nHello\n\n00:01.000 --> 00:02.000\n{drawing}\n"

    assert _cleaned(tmp_path, cues) == "00:01.000 --> 00:02.000\nHello\n"


def test_text_after_a_drawing_is_kept(tmp_path: Path) -> None:
    cues = "20:08.231 --> 20:08.521\nm 0 0 m 100 100 <b>ba</b>\n"

    assert _cleaned(tmp_path, cues) == "20:08.231 --> 20:08.521\n<b>ba</b>\n"


def test_only_the_drawing_line_of_a_cue_is_removed(tmp_path: Path) -> None:
    cues = "1\n00:01.000 --> 00:02.000 line:90%\nm 0 0 l 5 5\n<i>Hello</i>\n"

    assert _cleaned(tmp_path, cues) == "1\n00:01.000 --> 00:02.000 line:90%\n<i>Hello</i>\n"


@pytest.mark.parametrize("text", ["378 000 kilómetros cuadrados.", "I'm 5 5 feet tall"])
def test_ordinary_text_is_untouched(tmp_path: Path, text: str) -> None:
    path = tmp_path / "subtitle-3.eng.vtt"
    contents = f"{HEADER}00:01.000 --> 00:02.000\n{text}\n\n"
    path.write_text(contents, encoding="utf-8")

    assert not remove_styled_subtitle_leftovers(path)
    assert path.read_text(encoding="utf-8") == contents


def _merged(tmp_path: Path, cues: str) -> str:
    path = tmp_path / "subtitle-3.eng.vtt"
    path.write_text(HEADER + cues, encoding="utf-8")
    merge_repeated_cues(path)
    return path.read_text(encoding="utf-8").removeprefix(HEADER)


def test_a_line_repeated_in_cues_that_follow_on_becomes_one_cue(tmp_path: Path) -> None:
    cues = (
        "00:13.161 --> 00:13.661\nOdin > Wow\n\n"
        "00:13.161 --> 00:13.661\nJungo > Amazing\n\n"
        "00:13.661 --> 00:14.291\nOdin > Wow\n\n"
        "00:14.000 --> 00:14.100\nOdin > Wow\n"
    )

    assert _merged(tmp_path, cues) == (
        "00:13.161 --> 00:14.291\nOdin > Wow\n\n00:13.161 --> 00:13.661\nJungo > Amazing\n"
    )


def test_hours_are_kept_when_a_cue_is_extended(tmp_path: Path) -> None:
    cues = "01:02:03.000 --> 01:02:04.000\nHi\n\n01:02:04.000 --> 01:02:05.500\nHi\n"

    assert _merged(tmp_path, cues) == "01:02:03.000 --> 01:02:05.500\nHi\n"


@pytest.mark.parametrize(
    "cues",
    [
        "00:01.000 --> 00:02.000\nHi\n\n00:02.001 --> 00:03.000\nHi\n",
        "00:01.000 --> 00:02.000\nHi\n\n00:02.000 --> 00:03.000 line:10%\nHi\n",
        "00:01.000 --> 00:02.000\nHi\n\n00:01.500 --> 00:03.000\nHello\n",
    ],
    ids=["gap between them", "different position", "different text"],
)
def test_other_cues_are_left_alone(tmp_path: Path, cues: str) -> None:
    path = tmp_path / "subtitle-3.eng.vtt"
    path.write_text(HEADER + cues, encoding="utf-8")

    assert not merge_repeated_cues(path)
    assert path.read_text(encoding="utf-8") == HEADER + cues
