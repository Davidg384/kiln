# Kiln

A desktop app for batch converting, compressing and splitting video files. It
uses FFmpeg for the encoding and PySide6 (Qt) for the interface.

## Features

- **Add videos** one file at a time, or open a folder (with or without its
  sub-folders) and use **Add All**, **Add Checked** or double-click. You can
  also drop files and folders onto the window.
- **Queue** with reordering, removal, requeueing, per-file progress and an
  overall progress bar with an ETA. You can add files while the queue is
  running.
- **Sizes** for each file (source, estimated output, actual output) and totals
  for the whole queue.
- **Video codecs**: AV1 (SVT-AV1 and libaom), VP9, H.265/HEVC, H.264, Apple
  ProRes, MPEG-4 Part 2 (Xvid), or copying the stream unchanged.
- **Containers**: MP4, MKV, WebM, MOV, M4V and AVI. Only codecs the container
  can hold are offered.
- **Compression slider** from "visually lossless" to "smallest file". It maps
  onto each encoder's CRF/CQ range, or onto the profile for ProRes. A separate
  speed slider picks the encoder preset.
- **NVIDIA GPU encoding (NVENC)** for H.264, HEVC and AV1. At startup the app
  test-encodes with each NVENC encoder and turns on the ones that work. You
  can switch GPU encoding off in the settings. VP9, ProRes and MPEG-4 always
  encode on the CPU.
- **MKV track extraction** saves each video, audio and (optionally) subtitle
  track as its own file without re-encoding. Use **Tracks…** to choose the
  tracks for a single file, or **Extract only** to skip conversion.
- **Audio**: Auto (the best codec for the container), copy, AAC, Opus, MP3,
  Vorbis, AC-3, FLAC, PCM or none. Bitrate scales up for surround tracks.
- **Optional resizing** (2160p–480p, never upscaled) and frame-rate capping.
  10-bit sources stay 10-bit when the codec supports it.
- **Subtitles** are kept when the container allows. They are converted to
  mov_text for MP4/MOV and to WebVTT for WebM.
- **Delete sources after success**, to the Recycle Bin by default. A source is
  only removed when every output was written.

Settings are saved to `%APPDATA%\Kiln\settings.json`.

## Requirements

- Python 3.11+
- FFmpeg with ffprobe. On Windows: `winget install Gyan.FFmpeg`. The app looks
  on `PATH`, in winget's package folder, in `C:\ffmpeg\bin` and in
  `Program Files\ffmpeg\bin`. You can also point it at a folder with
  **Tools → Locate FFmpeg…**.
- Optional: an NVIDIA GPU with a current driver, for NVENC.

## Running

```powershell
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m kiln
```

Installing also creates a `kiln` launcher in `.venv\Scripts`.

## About the size estimates

Constant-quality encoding doesn't produce a predictable bitrate, so estimates
are approximate. The model is bits-per-pixel for H.264, scaled by each codec's
relative efficiency, the output resolution and frame rate, and the compression
level. It is also capped at what the source stream would need in the target
codec. After a file is processed, the **Output** column shows its real size.

## Development

```powershell
.venv\Scripts\ruff format .
.venv\Scripts\ruff check .
.venv\Scripts\python -m pytest
```

`tests/test_job_integration.py` runs real FFmpeg jobs and is skipped when
FFmpeg isn't installed.

### Layout

| Path | What it holds |
| --- | --- |
| `kiln/core/` | Qt-free logic |
| `core/codecs.py` | Encoders, codecs, containers and what they accept |
| `core/media_info.py` | ffprobe parsing |
| `core/plan.py` | Decides streams, encoders and filters for one file |
| `core/commands.py` | Turns plans and track extractions into FFmpeg arguments |
| `core/estimator.py` | Output-size estimates |
| `core/job.py` | Runs one queued file: extract, convert, delete the source |
| `core/runner.py` | FFmpeg process with progress parsing and cancellation |
| `core/gpu.py`, `core/ffmpeg_tools.py` | Finding FFmpeg and testing NVENC |
| `kiln/gui/` | PySide6 widgets |
| `gui/queue_controller.py` | Runs the queue on a worker thread |
