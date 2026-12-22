"""Right-hand panel with every encoding and output option."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from kiln.core.codecs import (
    AUDIO_CODECS,
    CONTAINERS,
    ENCODERS,
    SPEED_LABELS,
    VIDEO_CODECS,
    EncoderProfile,
    VideoCodec,
    compatible_audio_codecs,
    compatible_video_codecs,
)
from kiln.core.gpu import GpuInfo
from kiln.core.settings import (
    FRAME_RATES,
    RESOLUTIONS,
    AppSettings,
    EncodeSettings,
    OutputSettings,
)

AUDIO_BITRATES = (64, 96, 128, 160, 192, 256, 320)
PRORES_PROFILES = ("Proxy", "LT", "Standard", "HQ")


def make_card(title: str) -> tuple[QFrame, QVBoxLayout]:
    card = QFrame()
    card.setObjectName("Card")
    layout = QVBoxLayout(card)
    layout.setContentsMargins(14, 12, 14, 14)
    layout.setSpacing(8)
    heading = QLabel(title.upper())
    heading.setObjectName("CardTitle")
    layout.addWidget(heading)
    return card, layout


def muted_label(text: str = "", object_name: str = "Muted") -> QLabel:
    label = QLabel(text)
    label.setObjectName(object_name)
    label.setWordWrap(True)
    return label


def select_data(combo: QComboBox, value: object) -> bool:
    index = combo.findData(value)
    if index < 0:
        return False
    combo.setCurrentIndex(index)
    return True


def _compression_description(value: int) -> str:
    if value == 0:
        return "Minimal compression: visually lossless, largest files"
    if value <= 25:
        return "High quality"
    if value <= 55:
        return "Balanced quality and size"
    if value <= 80:
        return "Small files, some detail loss"
    return "Smallest files, visible quality loss"


class SettingsPanel(QScrollArea):
    changed = Signal()

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(340)
        self._gpu = GpuInfo()
        self._encoders: frozenset[str] = frozenset()
        self._gpu_preference = settings.encode.use_gpu

        content = QWidget()
        self._layout = QVBoxLayout(content)
        self._layout.setContentsMargins(0, 0, 6, 0)
        self._layout.setSpacing(10)
        self._build_format_card()
        self._build_quality_card()
        self._build_video_card()
        self._build_hardware_card()
        self._build_streams_card()
        self._build_tracks_card()
        self._build_output_card()
        self._build_after_card()
        self._layout.addStretch()
        self.setWidget(content)

        self._load(settings)
        self._connect_signals()
        self._refresh_dependent_controls()

    # Construction

    def _add_card(self, title: str) -> QVBoxLayout:
        card, layout = make_card(title)
        self._layout.addWidget(card)
        return layout

    def _build_format_card(self) -> None:
        layout = self._add_card("Format")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.container = QComboBox()
        for container in CONTAINERS.values():
            self.container.addItem(f"{container.label}  ({container.extension})", container.key)
        self.video_codec = QComboBox()
        self.audio_codec = QComboBox()
        self.audio_bitrate = QComboBox()
        for kbps in AUDIO_BITRATES:
            self.audio_bitrate.addItem(f"{kbps} kbps", kbps)
        rows = (
            ("Container", self.container),
            ("Video codec", self.video_codec),
            ("Audio codec", self.audio_codec),
            ("Audio bitrate", self.audio_bitrate),
        )
        for row, (caption, widget) in enumerate(rows):
            grid.addWidget(QLabel(caption), row, 0)
            grid.addWidget(widget, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.codec_description = muted_label()
        layout.addWidget(self.codec_description)

    def _build_quality_card(self) -> None:
        layout = self._add_card("Quality")
        header = QHBoxLayout()
        header.addWidget(QLabel("Compression"))
        header.addStretch()
        self.compression_value = QLabel()
        self.compression_value.setStyleSheet("font-weight: 600;")
        header.addWidget(self.compression_value)
        layout.addLayout(header)
        self.compression = QSlider(Qt.Orientation.Horizontal)
        self.compression.setRange(0, 100)
        self.compression.setPageStep(10)
        layout.addWidget(self.compression)
        ends = QHBoxLayout()
        ends.addWidget(muted_label("Best quality"))
        ends.addStretch()
        ends.addWidget(muted_label("Smallest file"))
        layout.addLayout(ends)
        self.compression_detail = muted_label()
        layout.addWidget(self.compression_detail)

        speed_header = QHBoxLayout()
        speed_header.addWidget(QLabel("Encoding speed"))
        speed_header.addStretch()
        self.speed_value = QLabel()
        self.speed_value.setStyleSheet("font-weight: 600;")
        speed_header.addWidget(self.speed_value)
        layout.addSpacing(4)
        layout.addLayout(speed_header)
        self.speed = QSlider(Qt.Orientation.Horizontal)
        self.speed.setRange(0, len(SPEED_LABELS) - 1)
        self.speed.setPageStep(1)
        layout.addWidget(self.speed)
        speed_ends = QHBoxLayout()
        speed_ends.addWidget(muted_label("Faster"))
        speed_ends.addStretch()
        speed_ends.addWidget(muted_label("Smaller files"))
        layout.addLayout(speed_ends)
        self.speed_detail = muted_label()
        layout.addWidget(self.speed_detail)

    def _build_video_card(self) -> None:
        layout = self._add_card("Video")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.resolution = QComboBox()
        for key, label in RESOLUTIONS.items():
            self.resolution.addItem(label, key)
        self.frame_rate = QComboBox()
        for key, label in FRAME_RATES.items():
            self.frame_rate.addItem(label, key)
        grid.addWidget(QLabel("Resolution"), 0, 0)
        grid.addWidget(self.resolution, 0, 1)
        grid.addWidget(QLabel("Frame rate"), 1, 0)
        grid.addWidget(self.frame_rate, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addWidget(muted_label("Videos are only ever scaled down, never up."))
        self.preserve_10bit = QCheckBox("Keep 10-bit colour when the codec supports it")
        layout.addWidget(self.preserve_10bit)

    def _build_hardware_card(self) -> None:
        layout = self._add_card("Hardware acceleration")
        self.use_gpu = QCheckBox("Use NVIDIA GPU (NVENC)")
        layout.addWidget(self.use_gpu)
        self.gpu_status = muted_label("Detecting GPU…")
        layout.addWidget(self.gpu_status)
        self.gpu_note = muted_label(object_name="Warning")
        layout.addWidget(self.gpu_note)

    def _build_streams_card(self) -> None:
        layout = self._add_card("Streams")
        self.keep_all_audio = QCheckBox("Keep all audio tracks (otherwise the default one)")
        self.keep_subtitles = QCheckBox("Keep subtitles when the container allows")
        layout.addWidget(self.keep_all_audio)
        layout.addWidget(self.keep_subtitles)

    def _build_tracks_card(self) -> None:
        layout = self._add_card("MKV track extraction")
        self.extract_tracks = QCheckBox("Save each video and audio track as its own file")
        self.extract_subtitles = QCheckBox("Include subtitle tracks")
        self.extract_only = QCheckBox("Extract only (don't convert MKV files)")
        for widget in (self.extract_tracks, self.extract_subtitles, self.extract_only):
            layout.addWidget(widget)
        layout.addWidget(
            muted_label(
                "Tracks are copied without re-encoding into a “<name> tracks” folder. "
                "Use Tracks… in the queue to pick tracks for one file."
            )
        )

    def _build_output_card(self) -> None:
        layout = self._add_card("Output")
        self.output_next_to_source = QRadioButton("Next to the source file")
        self.output_custom = QRadioButton("In this folder:")
        group = QButtonGroup(self)
        group.addButton(self.output_next_to_source)
        group.addButton(self.output_custom)
        layout.addWidget(self.output_next_to_source)
        layout.addWidget(self.output_custom)
        folder_row = QHBoxLayout()
        self.output_dir = QLineEdit()
        self.output_dir.setPlaceholderText("Choose a folder…")
        self.browse_output = QPushButton("Browse…")
        folder_row.addWidget(self.output_dir, 1)
        folder_row.addWidget(self.browse_output)
        layout.addLayout(folder_row)
        self.preserve_structure = QCheckBox("Recreate sub-folders of opened folders")
        layout.addWidget(self.preserve_structure)
        suffix_row = QHBoxLayout()
        suffix_row.addWidget(QLabel("File name suffix"))
        self.filename_suffix = QLineEdit()
        self.filename_suffix.setPlaceholderText("none")
        suffix_row.addWidget(self.filename_suffix, 1)
        layout.addLayout(suffix_row)
        self.overwrite = QCheckBox("Overwrite existing output files")
        layout.addWidget(self.overwrite)

    def _build_after_card(self) -> None:
        layout = self._add_card("After processing")
        self.delete_source = QCheckBox("Delete the source video when it succeeds")
        self.use_recycle_bin = QCheckBox("Move to the Recycle Bin instead of deleting")
        layout.addWidget(self.delete_source)
        layout.addWidget(self.use_recycle_bin)

    # Loading and reading values

    def _load(self, settings: AppSettings) -> None:
        encode, output = settings.encode, settings.output
        if not select_data(self.container, encode.container):
            self.container.setCurrentIndex(0)
        self._populate_codecs(encode.video_codec, encode.audio_codec)
        select_data(self.audio_bitrate, encode.audio_bitrate_kbps)
        self.compression.setValue(encode.compression)
        self.speed.setValue(encode.speed)
        select_data(self.resolution, encode.resolution)
        select_data(self.frame_rate, encode.frame_rate)
        self.preserve_10bit.setChecked(encode.preserve_10bit)
        self.use_gpu.setChecked(False)
        self.use_gpu.setEnabled(False)
        self.keep_all_audio.setChecked(encode.keep_all_audio)
        self.keep_subtitles.setChecked(encode.keep_subtitles)

        self.extract_tracks.setChecked(output.extract_mkv_tracks)
        self.extract_subtitles.setChecked(output.extract_subtitles)
        self.extract_only.setChecked(output.extract_only)
        self.output_custom.setChecked(bool(output.output_dir))
        self.output_next_to_source.setChecked(not output.output_dir)
        self.output_dir.setText(output.output_dir)
        self.preserve_structure.setChecked(output.preserve_structure)
        self.filename_suffix.setText(output.filename_suffix)
        self.overwrite.setChecked(output.overwrite)
        self.delete_source.setChecked(output.delete_source)
        self.use_recycle_bin.setChecked(output.use_recycle_bin)

    def encode_settings(self) -> EncodeSettings:
        return EncodeSettings(
            container=self.container.currentData(),
            video_codec=self.video_codec.currentData(),
            audio_codec=self.audio_codec.currentData(),
            audio_bitrate_kbps=self.audio_bitrate.currentData(),
            compression=self.compression.value(),
            speed=self.speed.value(),
            resolution=self.resolution.currentData(),
            frame_rate=self.frame_rate.currentData(),
            use_gpu=self._gpu_preference,
            preserve_10bit=self.preserve_10bit.isChecked(),
            keep_all_audio=self.keep_all_audio.isChecked(),
            keep_subtitles=self.keep_subtitles.isChecked(),
        )

    def output_settings(self) -> OutputSettings:
        custom = self.output_custom.isChecked()
        return OutputSettings(
            output_dir=self.output_dir.text().strip() if custom else "",
            preserve_structure=self.preserve_structure.isChecked(),
            filename_suffix=self.filename_suffix.text(),
            overwrite=self.overwrite.isChecked(),
            delete_source=self.delete_source.isChecked(),
            use_recycle_bin=self.use_recycle_bin.isChecked(),
            extract_mkv_tracks=self.extract_tracks.isChecked(),
            extract_subtitles=self.extract_subtitles.isChecked(),
            extract_only=self.extract_only.isChecked(),
        )

    def gpu_encoders(self) -> frozenset[str]:
        return self._gpu.encoders if self._gpu_preference else frozenset()

    def set_environment(self, gpu: GpuInfo, encoders: frozenset[str]) -> None:
        self._gpu = gpu
        self._encoders = encoders
        self.use_gpu.setEnabled(gpu.available)
        self.use_gpu.setChecked(gpu.available and self._gpu_preference)
        self.gpu_status.setText(
            gpu.summary() if gpu.available else f"{gpu.summary()}. Encoding runs on the CPU."
        )
        self._populate_codecs(self.video_codec.currentData(), self.audio_codec.currentData())
        self._refresh_dependent_controls()
        self.changed.emit()

    def set_locked(self, locked: bool) -> None:
        self.widget().setEnabled(not locked)

    # Reactions

    def _connect_signals(self) -> None:
        self.container.currentIndexChanged.connect(self._on_container_changed)
        for combo in (
            self.video_codec,
            self.audio_codec,
            self.audio_bitrate,
            self.resolution,
            self.frame_rate,
        ):
            combo.currentIndexChanged.connect(self._on_changed)
        for slider in (self.compression, self.speed):
            slider.valueChanged.connect(self._on_changed)
        for checkbox in (
            self.preserve_10bit,
            self.keep_all_audio,
            self.keep_subtitles,
            self.extract_tracks,
            self.extract_subtitles,
            self.extract_only,
            self.preserve_structure,
            self.overwrite,
            self.delete_source,
            self.use_recycle_bin,
            self.output_custom,
        ):
            checkbox.toggled.connect(self._on_changed)
        self.use_gpu.clicked.connect(self._on_gpu_clicked)
        self.output_dir.editingFinished.connect(self._on_changed)
        self.filename_suffix.editingFinished.connect(self._on_changed)
        self.browse_output.clicked.connect(self._browse_output)

    def _on_changed(self) -> None:
        self._refresh_dependent_controls()
        self.changed.emit()

    def _on_container_changed(self) -> None:
        self._populate_codecs(self.video_codec.currentData(), self.audio_codec.currentData())
        self._on_changed()

    def _on_gpu_clicked(self, checked: bool) -> None:
        self._gpu_preference = checked
        self._on_changed()

    def _browse_output(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output folder", self.output_dir.text())
        if folder:
            self.output_dir.setText(folder)
            self.output_custom.setChecked(True)
            self._on_changed()

    def _codec_usable(self, codec: VideoCodec) -> bool:
        if codec.is_copy or not self._encoders:
            return True
        return codec.cpu_encoder in self._encoders or codec.gpu_encoder in self._gpu.encoders

    def _populate_codecs(self, video_key: str | None, audio_key: str | None) -> None:
        container = self.container.currentData()
        for combo in (self.video_codec, self.audio_codec):
            combo.blockSignals(True)
            combo.clear()

        model = self.video_codec.model()
        assert isinstance(model, QStandardItemModel)
        for row, codec in enumerate(compatible_video_codecs(container)):
            self.video_codec.addItem(codec.label, codec.key)
            if not self._codec_usable(codec):
                item = model.item(row)
                item.setEnabled(False)
                item.setToolTip("This encoder is not included in your FFmpeg build")
        if not (video_key and self._select_enabled(self.video_codec, video_key)):
            self._select_first_enabled(self.video_codec)

        for codec in compatible_audio_codecs(container):
            self.audio_codec.addItem(codec.label, codec.key)
        if not (audio_key and select_data(self.audio_codec, audio_key)):
            self.audio_codec.setCurrentIndex(0)

        for combo in (self.video_codec, self.audio_codec):
            combo.blockSignals(False)

    @staticmethod
    def _select_enabled(combo: QComboBox, key: str) -> bool:
        index = combo.findData(key)
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        if index < 0 or not model.item(index).isEnabled():
            return False
        combo.setCurrentIndex(index)
        return True

    @staticmethod
    def _select_first_enabled(combo: QComboBox) -> None:
        model = combo.model()
        assert isinstance(model, QStandardItemModel)
        for row in range(combo.count()):
            if model.item(row).isEnabled():
                combo.setCurrentIndex(row)
                return

    def _active_encoder(self, codec: VideoCodec) -> EncoderProfile | None:
        if codec.gpu_encoder and codec.gpu_encoder in self.gpu_encoders():
            return ENCODERS[codec.gpu_encoder]
        return ENCODERS[codec.cpu_encoder] if codec.cpu_encoder else None

    def _refresh_dependent_controls(self) -> None:
        codec = VIDEO_CODECS.get(self.video_codec.currentData() or "", VIDEO_CODECS["copy"])
        encoder = self._active_encoder(codec)
        self.codec_description.setText(codec.description)
        self._refresh_quality(codec, encoder)
        self._refresh_speed(codec, encoder)

        audio = AUDIO_CODECS.get(self.audio_codec.currentData() or "", AUDIO_CODECS["auto"])
        self.audio_bitrate.setEnabled(audio.key == "auto" or audio.uses_bitrate)
        for widget in (self.resolution, self.frame_rate, self.preserve_10bit):
            widget.setEnabled(not codec.is_copy)

        uses_gpu = self.use_gpu.isChecked()
        no_nvenc = uses_gpu and not codec.is_copy and not codec.gpu_encoder
        self.gpu_note.setText(
            f"{codec.label} has no NVENC encoder, so it encodes on the CPU." if no_nvenc else ""
        )
        self.gpu_note.setVisible(no_nvenc)

        extracting = self.extract_tracks.isChecked()
        self.extract_subtitles.setEnabled(extracting)
        self.extract_only.setEnabled(extracting)
        custom = self.output_custom.isChecked()
        self.output_dir.setEnabled(custom)
        self.browse_output.setEnabled(custom)
        self.preserve_structure.setEnabled(custom)
        self.use_recycle_bin.setEnabled(self.delete_source.isChecked())

    def _refresh_quality(self, codec: VideoCodec, encoder: EncoderProfile | None) -> None:
        value = self.compression.value()
        self.compression.setEnabled(encoder is not None)
        if encoder is None:
            self.compression_value.setText("—")
            self.compression_detail.setText("Not used when the video is copied.")
            return
        self.compression_value.setText(f"{value}%")
        quality = encoder.quality_value(value)
        if codec.key == "prores":
            setting = f"profile {PRORES_PROFILES[quality]}"
        else:
            setting = f"{encoder.quality_flag.lstrip('-')} {quality}"
        self.compression_detail.setText(
            f"{_compression_description(value)} · {encoder.name} {setting}"
        )

    def _refresh_speed(self, codec: VideoCodec, encoder: EncoderProfile | None) -> None:
        speed = encoder.speed_value(self.speed.value()) if encoder else None
        self.speed.setEnabled(speed is not None)
        if speed is None:
            self.speed_value.setText("—")
            reason = "copying" if codec.is_copy else codec.label
            self.speed_detail.setText(f"Not adjustable for {reason}.")
            return
        self.speed_value.setText(SPEED_LABELS[self.speed.value()])
        self.speed_detail.setText(f"{encoder.name} preset {speed}")
