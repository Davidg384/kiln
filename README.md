# Kiln

A desktop app for batch converting, compressing and splitting video files. It
uses FFmpeg for the encoding and PySide6 (Qt) for the interface.

![Kiln converting a folder of videos to AV1: the library on the left, the queue with size estimates and progress in the middle, and encoding settings on the right](docs/screenshots/main-window.png)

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
- **Containers**: MP4, MKV, WebM, MOV, M4V and AVI, plus DASH streams for web
  players. Only codecs the container can hold are offered.
- **DASH export** for web players such as dash.js and react-player. Video is
  AV1 or H.264 and audio is AAC, with one MP4 file per track. Each audio
  language becomes its own selectable track, and text subtitles become WebVTT
  files listed in the manifest. See [Playing DASH output in a web page](#playing-dash-output-in-a-web-page).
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

  ![Choosing which video, audio and subtitle tracks of an MKV file to extract](docs/screenshots/track-dialog.png)

- **Audio**: Auto (the best codec for the container), copy, AAC, Opus, MP3,
  Vorbis, AC-3, FLAC, PCM or none. Bitrate scales up for surround tracks.
- **Optional resizing** (2160p–480p, never upscaled) and frame-rate capping.
  10-bit sources stay 10-bit when the codec supports it.
- **Subtitles** are kept when the container allows. They are converted to
  mov_text for MP4/MOV and to WebVTT for WebM and DASH.
- **Delete sources after success**, to the Recycle Bin by default. A source is
  only removed when every output was written. A DASH export whose manifest
  can't be finished counts as failed.

Settings are saved to `%APPDATA%\Kiln\settings.json`.

## Playing DASH output in a web page

Choose **DASH export (MP4)** as the container. Each video becomes a folder
named like the source (plus the file name suffix) that holds:

- `manifest.mpd`, which the player loads
- `track-0.mp4` with the video, and `track-1.mp4`, `track-2.mp4`, … with one
  audio track each. Each is a single fragmented MP4 file with an index (`sidx`)
  at the front.
- `subtitle-<track>.<language>.vtt` for each text subtitle track, where
  `<track>` is the stream number in the source and `<language>` its language
  tag or `und`
- `subtitle-<track>.<language>.ass` as well, for ASS and SSA subtitles: the
  original styled subtitles, which the manifest doesn't list

The manifest points each track at its file's index (`SegmentBase`), not at a
list of segments. FFmpeg's own manifest says every segment is exactly 4 seconds
long, which is wrong for copied video, whose keyframes can be anywhere, and
makes dash.js stall when seeking. Copied video keeps its own keyframes;
encoded video gets one every 4 seconds.

Kiln writes the export in a `.kiln-partial` folder inside the output folder and
moves `manifest.mpd` into place last, so a folder with a manifest always holds
a complete export. If the manifest can't be finished, the job fails and the
source and any earlier export are kept. When overwriting is on, an existing
export is replaced only after the new one is complete. Files with the names
above, and those of Kiln's older WebM exports (`init-stream*.webm`,
`chunk-stream*.webm`), are replaced or removed, and anything else in the folder
is left alone.

The manifest marks the source's default audio track as the main one and keeps
track titles as labels, so players can show names like "English 5.1". Forced
subtitles get the `forced-subtitle` role. Image
subtitles (such as Blu-ray PGS) can't be converted to WebVTT and are left out
with a warning.

Upload the whole folder to a web server and point the player at the manifest.
Opening it from disk (`file://`) doesn't work. With
[dash.js](https://github.com/Dash-Industry-Forum/dash.js):

```js
const player = dashjs.MediaPlayer().create();
player.initialize(videoElement, "/videos/Film night_converted/manifest.mpd", false);

player.getTracksFor("audio");              // one entry per language: lang, labels, roles
player.setCurrentTrack(audioTrack);        // switch audio language
player.setTextTrack(0);                    // show the first subtitle track (-1 hides them)
```

The subtitles also show up in the browser's own subtitles menu, but switching
audio languages needs your own control that calls `setCurrentTrack`.

[react-player](https://github.com/cookpete/react-player) plays DASH through
dash.js:

```jsx
<ReactPlayer src="/videos/Film night_converted/manifest.mpd" controls />
```

Its docs don't describe how to reach the dash.js player to switch audio
tracks, so check that against the react-player version you use.

Tested with dash.js 5.3.0 in Chrome 159, with copied H.264 video whose
keyframes are 10.4 seconds apart and with encoded AV1: seeking, switching audio
and subtitles all work, and picture and sound stay in sync to the end. Browsers
built without proprietary codecs, such as open-source Chromium, can't decode
AAC. Safari's AV1 support depends on the device, so test there if it matters to
you.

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

To run Ruff and basic file checks (whitespace, line endings, TOML/YAML syntax,
merge markers, large files) on every commit, install the git hook once:

```powershell
.venv\Scripts\pre-commit install
.venv\Scripts\pre-commit run --all-files
```

The Ruff hook is pinned in `.pre-commit-config.yaml`. Keep it on the same
version as the Ruff in your virtual environment.

`tests/jobs/test_job_integration.py` runs real FFmpeg jobs and is skipped when
FFmpeg isn't installed.

`tests/gui/` opens the real window without a display, using Qt's `offscreen`
platform.

GitHub Actions runs the tests and the pre-commit checks on every pull request
and on every push to `main` (`.github/workflows/ci.yml`).

### Layout

The package lives in `src/kiln/`, and `tests/` mirrors its sub-packages.
Everything outside `gui/` is Qt-free.

| Path | What it holds |
| --- | --- |
| `settings.py` | User settings and their JSON file |
| `formatting.py` | Human-readable sizes, durations and size changes |
| `ffmpeg/executables.py` | Finding FFmpeg and listing its encoders |
| `ffmpeg/probe.py` | Running ffprobe and parsing its output |
| `ffmpeg/process.py` | FFmpeg process with progress parsing and cancellation |
| `ffmpeg/gpu.py` | Detecting an NVIDIA GPU and testing NVENC |
| `conversion/codecs.py` | Encoders, codecs, containers and what they accept |
| `conversion/plan.py` | Decides streams, encoders and filters for one file |
| `conversion/arguments.py` | Turns a conversion plan into FFmpeg arguments |
| `conversion/dash.py` | DASH muxer arguments, subtitle files, the `sidx` reader and the finished manifest |
| `conversion/track_extraction.py` | Names and FFmpeg arguments for MKV track extraction |
| `conversion/size_estimate.py` | Output-size estimates |
| `files/video_scanner.py` | Finding video files in a folder |
| `files/output_paths.py` | Where outputs are written |
| `files/output_replacement.py` | Swapping previous output files for new ones |
| `jobs/job.py` | Runs one queued file: extract, convert, delete the source |
| `jobs/queue_item.py` | State of one file in the queue |
| `gui/main_window.py` | Main window that wires everything together |
| `gui/queue/` | Queue table model, progress delegate and the controller that runs it |
| `gui/widgets/` | Library, queue and settings panels, and the track dialog |
| `gui/background_tasks.py` | Probing, encoder detection and jobs on worker threads |
