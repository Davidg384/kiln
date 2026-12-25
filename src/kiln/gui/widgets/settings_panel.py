"""Right-hand panel with every encoding and output option."""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QStandardItemModel
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from kiln.conversion.codecs import (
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
from kiln.ffmpeg.gpu import GpuInfo
from kiln.gui.widgets.common import create_card, create_muted_label, select_combo_data
from kiln.settings import (
    FRAME_RATES,
    RESOLUTIONS,
    AppSettings,
    EncodeSettings,
    OutputSettings,
)

AUDIO_BITRATES_KBPS = (64, 96, 128, 160, 192, 256, 320)
PRORES_PROFILE_NAMES = ("Proxy", "LT", "Standard", "HQ")
BFLIX_DESCRIPTION = (
    "Kiln decides per file: a plain MP4, or a DASH export when there are several audio "
    "tracks or subtitles. Video that browsers play is copied unless AV1 saves enough; other "
    "video is encoded to AV1. Audio becomes AAC. Image subtitles are read with OCR when "
    "seconv and Tesseract are installed."
)
KEEP_SOURCE = "keep"
RECYCLE_SOURCE = "recycle"
DELETE_SOURCE = "delete"
SOURCE_ACTIONS = {
    KEEP_SOURCE: "Keep it",
    RECYCLE_SOURCE: "Move it to the Recycle Bin",
    DELETE_SOURCE: "Delete it permanently",
}
BFLIX_NO_OUTPUT_FOLDER_WARNING = (
    "Choose an output folder: next to the source, Bflix lists the original and the export as "
    "two episodes."
)
_BFLIX_VIDEO_CODEC = VIDEO_CODECS["svt-av1"]


def _compression_description(compression: int) -> str:
    if compression == 0:
        return "Minimal compression: visually lossless, largest files"
    if compression <= 25:
        return "High quality"
    if compression <= 55:
        return "Balanced quality and size"
    if compression <= 80:
        return "Small files, some detail loss"
    return "Smallest files, visible quality loss"


def _combo_item_model(combo: QComboBox) -> QStandardItemModel:
    item_model = combo.model()
    assert isinstance(item_model, QStandardItemModel)
    return item_model


def _select_enabled_combo_data(combo: QComboBox, value: str) -> bool:
    index = combo.findData(value)
    if index < 0 or not _combo_item_model(combo).item(index).isEnabled():
        return False
    combo.setCurrentIndex(index)
    return True


def _select_first_enabled_combo_entry(combo: QComboBox) -> None:
    item_model = _combo_item_model(combo)
    for row in range(combo.count()):
        if item_model.item(row).isEnabled():
            combo.setCurrentIndex(row)
            return


def _bold_value_label() -> QLabel:
    label = QLabel()
    label.setStyleSheet("font-weight: 600;")
    return label


def _slider_end_labels(left_text: str, right_text: str) -> QHBoxLayout:
    row = QHBoxLayout()
    row.addWidget(create_muted_label(left_text))
    row.addStretch()
    row.addWidget(create_muted_label(right_text))
    return row


class SettingsPanel(QScrollArea):
    changed = Signal()

    def __init__(self, settings: AppSettings) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(340)
        self._gpu_info = GpuInfo()
        self._compiled_encoders: frozenset[str] = frozenset()
        self._gpu_enabled_by_user = settings.encode.use_gpu

        content = QWidget()
        self._cards_layout = QVBoxLayout(content)
        self._cards_layout.setContentsMargins(0, 0, 6, 0)
        self._cards_layout.setSpacing(10)
        self._build_format_card()
        self._build_quality_card()
        self._build_video_card()
        self._build_hardware_card()
        self._build_streams_card()
        self._build_track_extraction_card()
        self._build_output_card()
        self._build_after_processing_card()
        self._cards_layout.addStretch()
        self.setWidget(content)

        self._load_settings(settings)
        self._connect_signals()
        self._refresh_dependent_controls()

    def _add_card(self, title: str) -> QVBoxLayout:
        card, layout = create_card(title)
        self._cards_layout.addWidget(card)
        return layout

    def _build_format_card(self) -> None:
        layout = self._add_card("Format")
        self.bflix = QCheckBox("Bflix: make each file stream in a browser")
        layout.addWidget(self.bflix)
        saving_row = QHBoxLayout()
        saving_row.addWidget(QLabel("Encode playable video to AV1 if it saves"))
        self.bflix_min_saving = QSpinBox()
        self.bflix_min_saving.setRange(1, 90)
        self.bflix_min_saving.setSuffix(" %")
        saving_row.addWidget(self.bflix_min_saving)
        saving_row.addStretch()
        self.bflix_saving_row = QWidget()
        self.bflix_saving_row.setLayout(saving_row)
        saving_row.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.bflix_saving_row)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(8)
        self.container_combo = QComboBox()
        for container in CONTAINERS.values():
            self.container_combo.addItem(
                f"{container.label}  ({container.extension})", container.key
            )
        self.video_codec_combo = QComboBox()
        self.audio_codec_combo = QComboBox()
        self.audio_bitrate_combo = QComboBox()
        for kbps in AUDIO_BITRATES_KBPS:
            self.audio_bitrate_combo.addItem(f"{kbps} kbps", kbps)
        labelled_combos = (
            ("Container", self.container_combo),
            ("Video codec", self.video_codec_combo),
            ("Audio codec", self.audio_codec_combo),
            ("Audio bitrate", self.audio_bitrate_combo),
        )
        for row, (caption, combo) in enumerate(labelled_combos):
            grid.addWidget(QLabel(caption), row, 0)
            grid.addWidget(combo, row, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        self.codec_description_label = create_muted_label()
        layout.addWidget(self.codec_description_label)

    def _build_quality_card(self) -> None:
        layout = self._add_card("Quality")
        compression_header = QHBoxLayout()
        compression_header.addWidget(QLabel("Compression"))
        compression_header.addStretch()
        self.compression_value_label = _bold_value_label()
        compression_header.addWidget(self.compression_value_label)
        layout.addLayout(compression_header)
        self.compression_slider = QSlider(Qt.Orientation.Horizontal)
        self.compression_slider.setRange(0, 100)
        self.compression_slider.setPageStep(10)
        layout.addWidget(self.compression_slider)
        layout.addLayout(_slider_end_labels("Best quality", "Smallest file"))
        self.compression_detail_label = create_muted_label()
        layout.addWidget(self.compression_detail_label)

        speed_header = QHBoxLayout()
        speed_header.addWidget(QLabel("Encoding speed"))
        speed_header.addStretch()
        self.speed_value_label = _bold_value_label()
        speed_header.addWidget(self.speed_value_label)
        layout.addSpacing(4)
        layout.addLayout(speed_header)
        self.speed_slider = QSlider(Qt.Orientation.Horizontal)
        self.speed_slider.setRange(0, len(SPEED_LABELS) - 1)
        self.speed_slider.setPageStep(1)
        layout.addWidget(self.speed_slider)
        layout.addLayout(_slider_end_labels("Faster", "Smaller files"))
        self.speed_detail_label = create_muted_label()
        layout.addWidget(self.speed_detail_label)

    def _build_video_card(self) -> None:
        layout = self._add_card("Video")
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        self.resolution_combo = QComboBox()
        for key, label in RESOLUTIONS.items():
            self.resolution_combo.addItem(label, key)
        self.frame_rate_combo = QComboBox()
        for key, label in FRAME_RATES.items():
            self.frame_rate_combo.addItem(label, key)
        grid.addWidget(QLabel("Resolution"), 0, 0)
        grid.addWidget(self.resolution_combo, 0, 1)
        grid.addWidget(QLabel("Frame rate"), 1, 0)
        grid.addWidget(self.frame_rate_combo, 1, 1)
        grid.setColumnStretch(1, 1)
        layout.addLayout(grid)
        layout.addWidget(create_muted_label("Videos are only ever scaled down, never up."))
        self.preserve_10bit = QCheckBox("Keep 10-bit colour when the codec supports it")
        layout.addWidget(self.preserve_10bit)

    def _build_hardware_card(self) -> None:
        layout = self._add_card("Hardware acceleration")
        self.use_gpu = QCheckBox("Use NVIDIA GPU (NVENC)")
        layout.addWidget(self.use_gpu)
        self.gpu_status_label = create_muted_label("Detecting GPU…")
        layout.addWidget(self.gpu_status_label)
        self.gpu_note_label = create_muted_label(object_name="Warning")
        layout.addWidget(self.gpu_note_label)

    def _build_streams_card(self) -> None:
        layout = self._add_card("Streams")
        self.keep_all_audio = QCheckBox("Keep all audio tracks (otherwise the default one)")
        self.keep_subtitles = QCheckBox("Keep subtitles when the container allows")
        layout.addWidget(self.keep_all_audio)
        layout.addWidget(self.keep_subtitles)

    def _build_track_extraction_card(self) -> None:
        layout = self._add_card("MKV track extraction")
        self.extract_tracks = QCheckBox("Save each video and audio track as its own file")
        self.extract_subtitles = QCheckBox("Include subtitle tracks")
        self.extract_only = QCheckBox("Extract only (don't convert MKV files)")
        for checkbox in (self.extract_tracks, self.extract_subtitles, self.extract_only):
            layout.addWidget(checkbox)
        layout.addWidget(
            create_muted_label(
                "Tracks are copied without re-encoding into a “<name> tracks” folder. "
                "Use Tracks… in the queue to pick tracks for one file."
            )
        )

    def _build_output_card(self) -> None:
        layout = self._add_card("Output")
        self.output_next_to_source = QRadioButton("Next to the source file")
        self.output_to_custom_folder = QRadioButton("In this folder:")
        location_group = QButtonGroup(self)
        location_group.addButton(self.output_next_to_source)
        location_group.addButton(self.output_to_custom_folder)
        layout.addWidget(self.output_next_to_source)
        layout.addWidget(self.output_to_custom_folder)
        folder_row = QHBoxLayout()
        self.output_folder_edit = QLineEdit()
        self.output_folder_edit.setPlaceholderText("Choose a folder…")
        self.browse_output_button = QPushButton("Browse…")
        folder_row.addWidget(self.output_folder_edit, 1)
        folder_row.addWidget(self.browse_output_button)
        layout.addLayout(folder_row)
        self.preserve_structure = QCheckBox("Recreate sub-folders of opened folders")
        layout.addWidget(self.preserve_structure)
        suffix_row = QHBoxLayout()
        suffix_row.addWidget(QLabel("File name suffix"))
        self.filename_suffix_edit = QLineEdit()
        self.filename_suffix_edit.setPlaceholderText("none")
        suffix_row.addWidget(self.filename_suffix_edit, 1)
        layout.addLayout(suffix_row)
        self.overwrite = QCheckBox("Overwrite existing output files")
        layout.addWidget(self.overwrite)
        self.bflix_output_warning = create_muted_label(
            BFLIX_NO_OUTPUT_FOLDER_WARNING, object_name="Warning"
        )
        layout.addWidget(self.bflix_output_warning)

    def _build_after_processing_card(self) -> None:
        layout = self._add_card("After processing")
        row = QHBoxLayout()
        row.addWidget(QLabel("When a file succeeds, its source"))
        self.source_action_combo = QComboBox()
        for key, label in SOURCE_ACTIONS.items():
            self.source_action_combo.addItem(label, key)
        row.addWidget(self.source_action_combo, 1)
        layout.addLayout(row)
        self.delete_source_after_ocr = QCheckBox(
            "Even when subtitles were read with OCR, which can misread text"
        )
        layout.addWidget(self.delete_source_after_ocr)

    def _load_settings(self, settings: AppSettings) -> None:
        encode, output = settings.encode, settings.output
        self.bflix.setChecked(encode.bflix)
        self.bflix_min_saving.setValue(encode.bflix_min_saving_percent)
        if not select_combo_data(self.container_combo, encode.container):
            self.container_combo.setCurrentIndex(0)
        self._populate_codec_combos(encode.video_codec, encode.audio_codec)
        select_combo_data(self.audio_bitrate_combo, encode.audio_bitrate_kbps)
        self.compression_slider.setValue(encode.compression)
        self.speed_slider.setValue(encode.speed)
        select_combo_data(self.resolution_combo, encode.resolution)
        select_combo_data(self.frame_rate_combo, encode.frame_rate)
        self.preserve_10bit.setChecked(encode.preserve_10bit)
        self.use_gpu.setChecked(False)
        self.use_gpu.setEnabled(False)
        self.keep_all_audio.setChecked(encode.keep_all_audio)
        self.keep_subtitles.setChecked(encode.keep_subtitles)

        self.extract_tracks.setChecked(output.extract_mkv_tracks)
        self.extract_subtitles.setChecked(output.extract_subtitles)
        self.extract_only.setChecked(output.extract_only)
        self.output_to_custom_folder.setChecked(bool(output.output_dir))
        self.output_next_to_source.setChecked(not output.output_dir)
        self.output_folder_edit.setText(output.output_dir)
        self.preserve_structure.setChecked(output.preserve_structure)
        self.filename_suffix_edit.setText(output.filename_suffix)
        self.overwrite.setChecked(output.overwrite)
        source_action = KEEP_SOURCE
        if output.delete_source:
            source_action = RECYCLE_SOURCE if output.use_recycle_bin else DELETE_SOURCE
        self.source_action_combo.setCurrentIndex(self.source_action_combo.findData(source_action))
        self.delete_source_after_ocr.setChecked(output.delete_source_after_ocr)

    def encode_settings(self) -> EncodeSettings:
        return EncodeSettings(
            container=self.container_combo.currentData(),
            video_codec=self.video_codec_combo.currentData(),
            audio_codec=self.audio_codec_combo.currentData(),
            audio_bitrate_kbps=self.audio_bitrate_combo.currentData(),
            compression=self.compression_slider.value(),
            speed=self.speed_slider.value(),
            resolution=self.resolution_combo.currentData(),
            frame_rate=self.frame_rate_combo.currentData(),
            use_gpu=self._gpu_enabled_by_user,
            preserve_10bit=self.preserve_10bit.isChecked(),
            keep_all_audio=self.keep_all_audio.isChecked(),
            keep_subtitles=self.keep_subtitles.isChecked(),
            bflix=self.bflix.isChecked(),
            bflix_min_saving_percent=self.bflix_min_saving.value(),
        )

    def output_settings(self) -> OutputSettings:
        uses_custom_folder = self.output_to_custom_folder.isChecked()
        return OutputSettings(
            output_dir=self.output_folder_edit.text().strip() if uses_custom_folder else "",
            preserve_structure=self.preserve_structure.isChecked(),
            filename_suffix=self.filename_suffix_edit.text(),
            overwrite=self.overwrite.isChecked(),
            delete_source=self.source_action_combo.currentData() != KEEP_SOURCE,
            use_recycle_bin=self.source_action_combo.currentData() != DELETE_SOURCE,
            delete_source_after_ocr=self.delete_source_after_ocr.isChecked(),
            extract_mkv_tracks=self.extract_tracks.isChecked(),
            extract_subtitles=self.extract_subtitles.isChecked(),
            extract_only=self.extract_only.isChecked(),
        )

    def uses_custom_output_folder(self) -> bool:
        return self.output_to_custom_folder.isChecked()

    def enabled_gpu_encoders(self) -> frozenset[str]:
        return self._gpu_info.working_encoders if self._gpu_enabled_by_user else frozenset()

    def set_detected_encoders(self, gpu_info: GpuInfo, compiled_encoders: frozenset[str]) -> None:
        self._gpu_info = gpu_info
        self._compiled_encoders = compiled_encoders
        self.use_gpu.setEnabled(gpu_info.can_encode)
        self.use_gpu.setChecked(gpu_info.can_encode and self._gpu_enabled_by_user)
        self.gpu_status_label.setText(
            gpu_info.summary()
            if gpu_info.can_encode
            else f"{gpu_info.summary()}. Encoding runs on the CPU."
        )
        self._populate_codec_combos(
            self.video_codec_combo.currentData(), self.audio_codec_combo.currentData()
        )
        self._refresh_dependent_controls()
        self.changed.emit()

    def set_locked(self, locked: bool) -> None:
        self.widget().setEnabled(not locked)

    def _connect_signals(self) -> None:
        self.container_combo.currentIndexChanged.connect(self._on_container_changed)
        for combo in (
            self.video_codec_combo,
            self.audio_codec_combo,
            self.audio_bitrate_combo,
            self.resolution_combo,
            self.frame_rate_combo,
            self.source_action_combo,
        ):
            combo.currentIndexChanged.connect(self._on_setting_changed)
        for slider in (self.compression_slider, self.speed_slider):
            slider.valueChanged.connect(self._on_setting_changed)
        self.bflix_min_saving.valueChanged.connect(self._on_setting_changed)
        for toggle in (
            self.bflix,
            self.preserve_10bit,
            self.keep_all_audio,
            self.keep_subtitles,
            self.extract_tracks,
            self.extract_subtitles,
            self.extract_only,
            self.preserve_structure,
            self.overwrite,
            self.output_to_custom_folder,
            self.delete_source_after_ocr,
        ):
            toggle.toggled.connect(self._on_setting_changed)
        self.use_gpu.clicked.connect(self._on_use_gpu_clicked)
        self.output_folder_edit.editingFinished.connect(self._on_setting_changed)
        self.filename_suffix_edit.editingFinished.connect(self._on_setting_changed)
        self.browse_output_button.clicked.connect(self._browse_for_output_folder)

    def _on_setting_changed(self) -> None:
        self._refresh_dependent_controls()
        self.changed.emit()

    def _on_container_changed(self) -> None:
        self._populate_codec_combos(
            self.video_codec_combo.currentData(), self.audio_codec_combo.currentData()
        )
        self._on_setting_changed()

    def _on_use_gpu_clicked(self, checked: bool) -> None:
        self._gpu_enabled_by_user = checked
        self._on_setting_changed()

    def _browse_for_output_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "Output folder", self.output_folder_edit.text()
        )
        if folder:
            self.output_folder_edit.setText(folder)
            self.output_to_custom_folder.setChecked(True)
            self._on_setting_changed()

    def _is_codec_encodable(self, codec: VideoCodec) -> bool:
        if codec.is_copy or not self._compiled_encoders:
            return True
        return (
            codec.cpu_encoder in self._compiled_encoders
            or codec.gpu_encoder in self._gpu_info.working_encoders
        )

    def _populate_codec_combos(
        self, video_codec_key: str | None, audio_codec_key: str | None
    ) -> None:
        container_key = self.container_combo.currentData()
        for combo in (self.video_codec_combo, self.audio_codec_combo):
            combo.blockSignals(True)
            combo.clear()

        video_item_model = _combo_item_model(self.video_codec_combo)
        for row, codec in enumerate(compatible_video_codecs(container_key)):
            self.video_codec_combo.addItem(codec.label, codec.key)
            if not self._is_codec_encodable(codec):
                combo_entry = video_item_model.item(row)
                combo_entry.setEnabled(False)
                combo_entry.setToolTip("This encoder is not included in your FFmpeg build")
        if not (
            video_codec_key and _select_enabled_combo_data(self.video_codec_combo, video_codec_key)
        ):
            _select_first_enabled_combo_entry(self.video_codec_combo)

        for codec in compatible_audio_codecs(container_key):
            self.audio_codec_combo.addItem(codec.label, codec.key)
        if not (audio_codec_key and select_combo_data(self.audio_codec_combo, audio_codec_key)):
            self.audio_codec_combo.setCurrentIndex(0)

        for combo in (self.video_codec_combo, self.audio_codec_combo):
            combo.blockSignals(False)

    def _active_encoder(self, codec: VideoCodec) -> EncoderProfile | None:
        if codec.gpu_encoder and codec.gpu_encoder in self.enabled_gpu_encoders():
            return ENCODERS[codec.gpu_encoder]
        return ENCODERS[codec.cpu_encoder] if codec.cpu_encoder else None

    def _selected_video_codec(self) -> VideoCodec:
        if self.bflix.isChecked():
            return _BFLIX_VIDEO_CODEC
        return VIDEO_CODECS.get(self.video_codec_combo.currentData() or "", VIDEO_CODECS["copy"])

    def _refresh_bflix_controls(self) -> None:
        bflix = self.bflix.isChecked()
        self.bflix_saving_row.setVisible(bflix)
        for widget in (
            self.container_combo,
            self.video_codec_combo,
            self.audio_codec_combo,
            self.keep_all_audio,
            self.keep_subtitles,
            self.filename_suffix_edit,
        ):
            widget.setEnabled(not bflix)
        self.bflix_output_warning.setVisible(bflix and not self.output_to_custom_folder.isChecked())

    def _refresh_dependent_controls(self) -> None:
        codec = self._selected_video_codec()
        encoder = self._active_encoder(codec)
        bflix = self.bflix.isChecked()
        self.codec_description_label.setText(BFLIX_DESCRIPTION if bflix else codec.description)
        self._refresh_compression_controls(codec, encoder)
        self._refresh_speed_controls(codec, encoder)

        audio_codec = AUDIO_CODECS.get(
            self.audio_codec_combo.currentData() or "", AUDIO_CODECS["auto"]
        )
        self.audio_bitrate_combo.setEnabled(
            bflix or audio_codec.key == "auto" or audio_codec.uses_bitrate
        )
        for widget in (self.resolution_combo, self.frame_rate_combo, self.preserve_10bit):
            widget.setEnabled(not codec.is_copy)
        self._refresh_bflix_controls()

        encodes_on_cpu_despite_gpu = (
            self.use_gpu.isChecked() and not codec.is_copy and not codec.gpu_encoder
        )
        self.gpu_note_label.setText(
            f"{codec.label} has no NVENC encoder, so it encodes on the CPU."
            if encodes_on_cpu_despite_gpu
            else ""
        )
        self.gpu_note_label.setVisible(encodes_on_cpu_despite_gpu)

        extracting_tracks = self.extract_tracks.isChecked()
        self.extract_subtitles.setEnabled(extracting_tracks)
        self.extract_only.setEnabled(extracting_tracks)
        uses_custom_folder = self.output_to_custom_folder.isChecked()
        self.output_folder_edit.setEnabled(uses_custom_folder)
        self.browse_output_button.setEnabled(uses_custom_folder)
        self.preserve_structure.setEnabled(uses_custom_folder)
        self.delete_source_after_ocr.setEnabled(
            self.source_action_combo.currentData() != KEEP_SOURCE
        )

    def _refresh_compression_controls(
        self, codec: VideoCodec, encoder: EncoderProfile | None
    ) -> None:
        compression = self.compression_slider.value()
        self.compression_slider.setEnabled(encoder is not None)
        if encoder is None:
            self.compression_value_label.setText("—")
            self.compression_detail_label.setText("Not used when the video is copied.")
            return
        self.compression_value_label.setText(f"{compression}%")
        quality = encoder.quality_value(compression)
        if codec.key == "prores":
            encoder_setting = f"profile {PRORES_PROFILE_NAMES[quality]}"
        else:
            encoder_setting = f"{encoder.quality_flag.lstrip('-')} {quality}"
        self.compression_detail_label.setText(
            f"{_compression_description(compression)} · {encoder.name} {encoder_setting}"
        )

    def _refresh_speed_controls(self, codec: VideoCodec, encoder: EncoderProfile | None) -> None:
        speed_preset = encoder.speed_value(self.speed_slider.value()) if encoder else None
        self.speed_slider.setEnabled(speed_preset is not None)
        if encoder is None or speed_preset is None:
            self.speed_value_label.setText("—")
            reason = "copying" if codec.is_copy else codec.label
            self.speed_detail_label.setText(f"Not adjustable for {reason}.")
            return
        self.speed_value_label.setText(SPEED_LABELS[self.speed_slider.value()])
        self.speed_detail_label.setText(f"{encoder.name} preset {speed_preset}")
