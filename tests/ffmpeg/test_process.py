from kiln.ffmpeg.process import ProgressParser


def test_progress_parser_emits_at_block_end() -> None:
    parser = ProgressParser()
    lines = ["frame=10", "fps=25.0", "out_time_us=2500000", "speed=1.5x", "progress=continue"]
    results = [parser.feed(line) for line in lines]
    assert results[:-1] == [None] * 4
    progress = results[-1]
    assert progress is not None
    assert (progress.seconds, progress.speed, progress.fps) == (2.5, 1.5, 25.0)


def test_progress_parser_tolerates_unavailable_values() -> None:
    parser = ProgressParser()
    for line in ("out_time_us=N/A", "speed=N/A"):
        parser.feed(line)
    progress = parser.feed("progress=continue")
    assert progress is not None and progress.seconds == 0 and progress.speed is None
