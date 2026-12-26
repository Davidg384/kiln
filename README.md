<h1><img src="docs/logo.svg" alt="Kiln" width="300"></h1>

A desktop app for batch converting, compressing and splitting video files. It
uses FFmpeg for the encoding and PySide6 (Qt) for the interface.

![Kiln converting a folder of videos to AV1: the library on the left, the queue with size estimates and progress in the middle, and encoding settings on the right](docs/screenshots/main-window.png)

## Features

- **Add videos** one file at a time, or open a folder (with or without its
  sub-folders) and use **Add All**, **Add Checked** or double-click. To check
  several at once, drag over their names (or Shift- or Ctrl-click them) and
  click **Check selected** or **Uncheck selected**. You can also drop files and
  folders onto the window.
- **Queue** with reordering, removal, requeueing, per-file progress (with the
  encoding fps and speed) and an overall progress bar with the time left. You
  can add files while the queue is running. **Open Folder** shows the selected
  file's output in Explorer, or the folder it will be written to.
- **Sizes** for each file (source, estimated output, actual output) and totals
  for the whole queue.
- **Time estimates** for each file and for the whole queue before you start.
  See [About the estimates](#about-the-estimates).
- **Video codecs**: AV1 (SVT-AV1 and libaom), VP9, H.265/HEVC, H.264, Apple
  ProRes, MPEG-4 Part 2 (Xvid), or copying the stream unchanged.
- **Containers**: MP4, MKV, WebM, MOV, M4V and AVI, plus DASH streams for web
  players. Only codecs the container can hold are offered.
- **Bflix preset** that decides per file how to make it stream in a browser,
  with the least disk space and without silently losing a track. See
  [The Bflix preset](#the-bflix-preset).
- **Image subtitles as text**: DVD and Blu-ray subtitles are read with OCR
  for containers that only hold text subtitles (MP4, MOV, M4V, WebM and DASH).
  See [Image subtitles and OCR](#image-subtitles-and-ocr).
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
- **Source files are kept** unless you choose, under **After processing**, to
  move them to the Recycle Bin or delete them permanently after success. A source
  is only removed when every output was written. A DASH export whose manifest
  can't be finished counts as failed. A source whose subtitles were read with
  OCR is kept unless you also tick **Even when subtitles were read with OCR**.

Settings are saved to `%APPDATA%\Kiln\settings.json`.

## The Bflix preset

Tick **Bflix** at the top of the Format card and Kiln decides for each file.
The container, video codec and audio codec choices are turned off, and so are
the track and file name suffix options: every track Bflix can play is kept, and
outputs keep the source's name because Bflix takes episode titles from file
names. Compression, speed, GPU, resolution and frame rate still apply whenever
video is encoded.

| Source | What Kiln does |
| --- | --- |
| At most one audio track and no subtitles | A plain MP4, `<name>.mp4`, with its index first |
| Several audio tracks, or any text subtitles | A [DASH export](#playing-dash-output-in-a-web-page), a `<name>` folder |
| H.264 8-bit 4:2:0, or AV1 8 or 10-bit 4:2:0 video | Copied, unless the size check says AV1 saves enough |
| Any other video (HEVC, 10-bit H.264, MPEG-4, …) | Encoded to AV1, with a warning if it comes out larger |
| A resolution or frame-rate change | Encoded to AV1 |
| AAC audio | Copied |
| Other audio | Encoded to AAC, keeping up to 5.1 channels; more are downmixed to 5.1, which browsers can play |
| Image subtitles (DVD VobSub, Blu-ray PGS), with [OCR](#image-subtitles-and-ocr) set up for their language | Read as text into WebVTT, and the source is kept unless you choose otherwise |
| Other image subtitles beside subtitles Kiln can export | Left out with a warning, and the source is kept |
| Only image subtitles that can't be read | Skipped: nothing is written and the source is left alone |
| A plain MP4 that Bflix already plays, index first | Skipped as **Already fine** |

**Size check.** For video that Bflix can already play, Kiln encodes three
20-second samples at about 20%, 50% and 80% of the video with the real encoder
and settings, or the whole video when it is shorter than 3 minutes. It
compares their video bytes with the source's video bytes for the same time
ranges, counted from packet sizes (audio isn't counted). It encodes only when
the samples come out at least 20% smaller; you can change that number under
the Bflix checkbox. The check runs when the file's turn comes in the queue, so
large folders still load quickly. It shows as "Checking size", can be stopped,
and deletes its samples. The queue shows the outcome, such as "Copied video:
AV1 would save only 4%".

When a track is left out, the source is kept even if **After processing** is
set to remove sources. So is a source whose subtitles were read with OCR, unless
**Even when subtitles were read with OCR** is ticked. Choose an output folder:
next to the source, Bflix would list the
original and the export as two episodes. If the output would have the source's
own name, it gets a `_converted` suffix instead.

### Image subtitles and OCR

DVD (VobSub) and Blu-ray (PGS) subtitles are pictures of text, which browsers
can't show and only MKV can hold. With
[seconv](https://github.com/SubtitleEdit/subtitleedit), Subtitle Edit's
command-line converter, and [Tesseract](https://github.com/tesseract-ocr/tesseract)
installed, Kiln reads them as text whenever the output can't keep the pictures:
in the Bflix preset and in MP4, MOV, M4V, WebM and DASH exports. MKV keeps them
as they are.

1. FFmpeg copies the image tracks out of the source, each into a file of its
   own, so their cues keep the source's timeline.
2. seconv reads each one with Tesseract, in the track's language (English when
   the track has none), and writes WebVTT. It then fixes common OCR mistakes,
   such as `|` read for `I`, using Subtitle Edit's word lists for the language
   when they are installed. Only fixes to misread letters, words and spaces are
   made: line breaks, punctuation and timings stay as read.
3. The WebVTT files go into the output like any other subtitle track: as files
   beside a DASH manifest, or as text tracks in an MP4, MOV, M4V or WebM, with
   the track's language, title and default or forced flag.

This shows as "Reading subtitles (OCR)" and can be stopped. OCR can misread
text, so the source is kept unless you tick **Even when subtitles were read with
OCR** under **After processing**. A track it can't read fails the job, and a
track with no subtitle pictures in it is left out with a warning. A track whose language Tesseract has no data for is left out with a warning
that names the language. The log says at start-up whether OCR is set up and
which languages Tesseract has.

The [installer](#installing-and-starting) can set both up and add languages.
To set it up by hand on Windows:

- Tesseract: `winget install UB-Mannheim.TesseractOCR`. It comes with English
  only. For other languages, put their `.traineddata` files from
  [tessdata](https://github.com/tesseract-ocr/tessdata) in its `tessdata`
  folder (for example `jpn.traineddata`), then restart Kiln.
- seconv: download `SeConv-Windows-x64.zip` from the
  [Subtitle Edit releases](https://github.com/SubtitleEdit/subtitleedit/releases)
  and unzip it into `C:\Program Files\SeConv`. The Subtitle Edit installer
  doesn't include it.

The word lists go in `%LOCALAPPDATA%\Kiln\OcrWordLists` (Windows) or
`~/.local/share/kiln/OcrWordLists`: `<language>_OCRFixReplaceList.xml` and
`names.xml` from Subtitle Edit's
[Dictionaries](https://github.com/SubtitleEdit/subtitleedit/tree/main/Dictionaries)
folder, and `en_US.aff` and `en_US.dic` for English. Without them, few mistakes
are fixed.

Kiln looks for seconv on `PATH`, in `SeConv` or `Subtitle Edit` folders under
`Program Files`, `%LOCALAPPDATA%\Programs` and `C:\`, in
`~/.local/share/kiln/SeConv` on Linux and macOS, or in a folder chosen with
**Tools → Locate seconv (OCR)…**. It looks for Tesseract on `PATH`, beside
seconv and in `Tesseract-OCR` folders in the same places.

## Playing DASH output in a web page

Choose **DASH export (MP4)** as the container. Each video becomes a folder
named like the source (plus the file name suffix) that holds:

- `manifest.mpd`, which the player loads
- `track-0.mp4` with the video, and `track-1.mp4`, `track-2.mp4`, … with one
  audio track each. Each is a single fragmented MP4 file with an index (`sidx`)
  at the front.
- `subtitle-<track>.<language>.vtt` for each text subtitle track, where
  `<track>` is the stream number in the source and `<language>` its language
  tag or `und`. For ASS and SSA subtitles, the vector drawings they use for signs
  and effects, and comments in braces, are removed: FFmpeg writes them as text,
  but players of styled subtitles never show them. In every subtitle file, a line
  repeated in cues that follow on from or overlap each other becomes one cue:
  dash.js joins such cues itself as it loads them, and with many of them that
  breaks playback as soon as the subtitles are turned on.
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
export is replaced only after the new one is complete. FFmpeg replaces its
manifest again and again while it writes, and stops if another program has it
open at that moment. So the working folder is marked not to be indexed by
Windows Search (the finished files keep that mark), and when a virus scanner
or anything else still gets in the way, Kiln starts the export again, up to
two more times, with a warning. Files with the names
above, and those of Kiln's older WebM exports (`init-stream*.webm`,
`chunk-stream*.webm`), are replaced or removed, and anything else in the folder
is left alone.

On a network share (a `\\server\share` path or a mapped network drive on
Windows), FFmpeg writes the export in the local temporary folder instead, when
it has room for twice the source's size. While it writes, FFmpeg replaces its
manifest again and again, and that fails when something on the share, such as
a media server scanning the library, has the manifest open. Kiln then copies
the finished files into `.kiln-partial` on the share, with the manifest last
under the name `manifest.pending`, and moves them into place as above.

The manifest marks the source's default audio track as the main one and keeps
track titles as labels, so players can show names like "English 5.1". Forced
subtitles get the `forced-subtitle` role. Image
subtitles (such as Blu-ray PGS) can't be converted to WebVTT by FFmpeg and are
read as text with [OCR](#image-subtitles-and-ocr) when it is set up, and left out
with a warning otherwise.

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

The [installer](#installing-and-starting) offers to install whichever of these
are missing.

- Python 3.11+
- FFmpeg with ffprobe. On Windows: `winget install Gyan.FFmpeg`. The app looks
  on `PATH`, in winget's package folder, in `C:\ffmpeg\bin` and in
  `Program Files\ffmpeg\bin`. You can also point it at a folder with
  **Tools → Locate FFmpeg…**.
- Optional: an NVIDIA GPU with a current driver, for NVENC.
- Optional: seconv and Tesseract, for reading image subtitles with OCR. See
  [Image subtitles and OCR](#image-subtitles-and-ocr).

## Installing and starting

Run the installer once from the project folder:

- Windows: double-click `install.cmd`, or run it in a terminal.
- Linux and macOS: run `./install.sh` in a terminal.

It asks before installing anything, and installs with winget on Windows,
Homebrew on macOS, and apt, dnf or pacman on Linux (with `sudo` when not run as
root). It:

1. Finds Python 3.11 or newer, or offers to install it. If Python is still
   missing, it says Python is required and stops.
2. Creates a Python environment in `.venv` with Kiln and its dependencies, or
   leaves an existing one alone. On Debian and Ubuntu it offers to install
   `python3-venv` if Python lacks it.
3. Checks for FFmpeg, and for Tesseract and seconv, which read image subtitles
   with OCR, the same way Kiln looks for them, and offers to install those
   missing. seconv comes from Subtitle Edit's latest release and goes in
   `%LOCALAPPDATA%\Programs\SeConv` (Windows) or `~/.local/share/kiln/SeConv`,
   which need no administrator rights.
4. Lists Tesseract's languages and offers to add more, such as `jpn` for
   Japanese subtitles. They come from
   [tessdata_fast](https://github.com/tesseract-ocr/tessdata_fast); copying them
   into Tesseract's folder can need an administrator prompt or `sudo`.
5. Offers to download Subtitle Edit's word lists that fix common OCR mistakes,
   for each language Tesseract reads that has them.
6. Offers a desktop shortcut with Kiln's icon that runs the start script. On
   Linux the shortcut is a `kiln.desktop` file on the desktop; on macOS it is a
   small `Kiln.app`.

Run it again at any time to install something you skipped.

Start Kiln with `start-kiln.cmd` (Windows) or `./start-kiln.sh` (Linux and
macOS), or the shortcut. If the environment isn't set up yet, the start script
says so and offers to run the installer.

For development, install the extra tools into the same environment:

```powershell
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m kiln
```

## About the estimates

Constant-quality encoding doesn't produce a predictable bitrate, so estimates
are approximate. The model is bits-per-pixel for H.264, scaled by each codec's
relative efficiency, the output resolution and frame rate, and the compression
level. It is also capped at what the source stream would need in the target
codec. After a file is processed, the **Output** column shows its real size.

Time estimates (the **Est. time** column and the **Estimated time** total)
divide the output's pixels by how many pixels per second the encoder handles,
and treat copying as reading the source at disk speed. The Bflix size check
and OCR are counted too. Until Kiln has timed an encoder at a speed setting on
your computer, it uses a typical desktop figure, so the first estimate can be
off by a few times (the column's tooltip says so). After each encode of at
least a few seconds it records the real speed in its settings and uses that
from then on. While the queue runs, the time left combines the current file's
own progress with the remaining files' estimates, corrected by how long the
finished files actually took compared with their estimates.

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
FFmpeg isn't installed. `tests/jobs/test_ocr_integration.py` also needs seconv
and Tesseract with English, and is skipped without them.

`tests/gui/` opens the real window without a display, using Qt's `offscreen`
platform.

GitHub Actions runs the tests and the pre-commit checks on every pull request
and on every push to `main` (`.github/workflows/ci.yml`).

### Layout

`install.cmd`, `install.sh`, `start-kiln.cmd` and `start-kiln.sh` are in the project
folder; the installers run `packaging/install_tools.py` to install FFmpeg, Tesseract,
seconv, Tesseract languages and OCR word lists. `packaging/icons/` holds the shortcut icons (`.ico`, `.png`, `.icns`); after
changing `kiln.svg`, run `python packaging/make_icons.py` to render them again.

The package lives in `src/kiln/`, and `tests/` mirrors its sub-packages.
Everything outside `gui/` is Qt-free.

| Path | What it holds |
| --- | --- |
| `settings.py` | User settings and their JSON file |
| `formatting.py` | Human-readable sizes, durations, frame rates and size changes |
| `ffmpeg/executables.py` | Finding FFmpeg and listing its encoders |
| `ffmpeg/probe.py` | Running ffprobe and parsing its output |
| `ffmpeg/process.py` | FFmpeg process with progress parsing and cancellation |
| `ffmpeg/gpu.py` | Detecting an NVIDIA GPU and testing NVENC |
| `conversion/codecs.py` | Encoders, codecs, containers and what they accept |
| `conversion/plan.py` | Decides streams, encoders and filters for one file |
| `conversion/arguments.py` | Turns a conversion plan into FFmpeg arguments |
| `conversion/bflix.py` | The Bflix preset's per-file decisions |
| `conversion/dash.py` | DASH muxer arguments, subtitle files and the finished manifest |
| `conversion/webvtt.py` | Tidying WebVTT for browsers: drawings and braces from styled subtitles, repeated cues |
| `conversion/mp4_boxes.py` | Reading MP4 box headers: the `sidx` position and whether the index comes first |
| `conversion/track_extraction.py` | Names and FFmpeg arguments for MKV track extraction |
| `conversion/size_estimate.py` | Output-size estimates |
| `conversion/time_estimate.py` | Processing-time estimates and the encode speeds they learn from |
| `files/video_scanner.py` | Finding video files in a folder |
| `files/output_paths.py` | Where outputs are written |
| `files/output_replacement.py` | Swapping previous output files for new ones |
| `files/drives.py` | Telling network folders from local ones, and keeping folders out of Windows Search |
| `jobs/job.py` | Runs one queued file: extract, convert, delete the source |
| `jobs/bflix_job.py` | The Bflix steps before converting: decide, check the size, OCR, skip |
| `jobs/size_check.py` | Encoding size check samples and comparing them with the source |
| `jobs/subtitle_ocr.py` | The OCR step: copying image subtitle tracks out and reading each one |
| `ocr/tools.py` | Finding seconv, Tesseract, Tesseract's languages and the OCR word lists |
| `ocr/recognition.py` | Running seconv on one track and tidying its WebVTT |
| `jobs/queue_item.py` | State of one file in the queue |
| `gui/main_window.py` | Main window that wires everything together |
| `gui/queue/` | Queue table model, progress delegate and the controller that runs it |
| `gui/file_manager.py` | Showing an output in Explorer |
| `gui/app_icon.py`, `gui/assets/kiln.svg` | The app icon. `docs/logo.svg` is the logo with the name |
| `gui/widgets/` | Library, queue and settings panels, and the track dialog |
| `gui/background_tasks.py` | Probing, encoder and OCR tool detection, and jobs on worker threads |
