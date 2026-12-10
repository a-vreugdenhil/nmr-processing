"""Exporting the plotted spectrum as an image file (TIFF, PNG, PDF or SVG).

``save_figure_image`` does the work (no dialog, so it is testable and used by ``--self-test``);
``ExportImageDialog`` asks for format, resolution and size.

The image is the plot only (the axes and spectrum, as currently zoomed), on a white
background, at a chosen physical size. Bitmap formats (TIFF, PNG) are written at the chosen
resolution; TIFF uses lossless LZW compression. PDF and SVG are vector formats, so resolution
does not apply to them.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6 import QtWidgets

CM_PER_INCH = 2.54
# (menu text, file extension, file-dialog filter, bitmap?)
FORMATS = (
    ("TIFF (bitmap, lossless)", "tiff", "TIFF images (*.tif *.tiff)", True),
    ("PNG (bitmap, lossless)", "png", "PNG images (*.png)", True),
    ("PDF (vector)", "pdf", "PDF files (*.pdf)", False),
    ("SVG (vector)", "svg", "SVG images (*.svg)", False),
)
RESOLUTIONS = (150, 300, 600)


@dataclass
class ImageOptions:
    """What to write: format (a FORMATS extension), resolution and physical size in inches."""

    fmt: str = "tiff"
    dpi: int = 300
    width_in: float = 17.0 / CM_PER_INCH  # 17 cm: the width of a typical journal page column
    height_in: float = 10.0 / CM_PER_INCH


def _bitmap(fmt: str) -> bool:
    return any(ext == fmt and bitmap for _text, ext, _filter, bitmap in FORMATS)


def save_figure_image(figure, path, options: ImageOptions) -> Path:
    """Write ``figure`` to ``path`` at the size and resolution in ``options``.

    The figure on screen is resized only while writing and then put back exactly as it was.
    Returns the path written (with the format's extension added if it had none).
    """
    if options.fmt not in {ext for _text, ext, _filter, _bitmap in FORMATS}:
        raise ValueError(f"Unknown image format {options.fmt!r}")
    if options.width_in <= 0 or options.height_in <= 0 or options.dpi <= 0:
        raise ValueError("Image size and resolution must be positive")
    path = Path(path)
    if path.suffix.lower().lstrip(".") not in (options.fmt, "tif" if options.fmt == "tiff"
                                               else options.fmt):
        path = path.with_name(path.name + "." + options.fmt)
    old_size = figure.get_size_inches().copy()
    try:
        figure.set_size_inches(options.width_in, options.height_in, forward=False)
        extra = {"pil_kwargs": {"compression": "tiff_lzw"}} if options.fmt == "tiff" else {}
        figure.savefig(path, format=options.fmt, dpi=options.dpi if _bitmap(options.fmt)
                       else 72, facecolor="white", edgecolor="white", transparent=False,
                       **extra)
    finally:
        figure.set_size_inches(*old_size, forward=False)
        if figure.canvas is not None:
            figure.canvas.draw_idle()
    return path


class ExportImageDialog(QtWidgets.QDialog):
    """Asks for format, resolution and size; ``options()`` returns the choice."""

    def __init__(self, parent=None, options: ImageOptions | None = None):
        super().__init__(parent)
        self.setWindowTitle("Export image")
        options = options or ImageOptions()
        form = QtWidgets.QFormLayout(self)

        self.format_combo = QtWidgets.QComboBox()
        for text, ext, _filter, _bitmap in FORMATS:
            self.format_combo.addItem(text, ext)
        self.format_combo.setCurrentIndex(max(0, self.format_combo.findData(options.fmt)))
        self.format_combo.currentIndexChanged.connect(self._update_enabled)
        form.addRow("Format", self.format_combo)

        self.resolution_combo = QtWidgets.QComboBox()
        for dpi in RESOLUTIONS:
            self.resolution_combo.addItem(f"{dpi} dpi", dpi)
        self.resolution_combo.addItem("Custom", 0)
        self.custom_dpi = QtWidgets.QSpinBox()
        self.custom_dpi.setRange(50, 2400)
        self.custom_dpi.setSuffix(" dpi")
        self.custom_dpi.setValue(options.dpi)
        index = self.resolution_combo.findData(options.dpi)
        self.resolution_combo.setCurrentIndex(index if index >= 0
                                              else self.resolution_combo.count() - 1)
        self.resolution_combo.currentIndexChanged.connect(self._update_enabled)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.resolution_combo)
        row.addWidget(self.custom_dpi)
        form.addRow("Resolution", row)

        self.unit_combo = QtWidgets.QComboBox()
        self.unit_combo.addItem("cm", CM_PER_INCH)
        self.unit_combo.addItem("inches", 1.0)
        self.unit_combo.currentIndexChanged.connect(self._on_unit)
        self.width_spin = QtWidgets.QDoubleSpinBox()
        self.height_spin = QtWidgets.QDoubleSpinBox()
        for spin in (self.width_spin, self.height_spin):
            spin.setDecimals(2)
            spin.setRange(1.0, 100.0)
        self.width_spin.setValue(options.width_in * CM_PER_INCH)
        self.height_spin.setValue(options.height_in * CM_PER_INCH)
        size = QtWidgets.QHBoxLayout()
        size.addWidget(self.width_spin)
        size.addWidget(QtWidgets.QLabel("x"))
        size.addWidget(self.height_spin)
        size.addWidget(self.unit_combo)
        form.addRow("Size (width x height)", size)

        self.pixels_label = QtWidgets.QLabel("")
        form.addRow("", self.pixels_label)
        for spin in (self.width_spin, self.height_spin, self.custom_dpi):
            spin.valueChanged.connect(self._update_pixels)
        note = QtWidgets.QLabel("The plot as currently zoomed, on a white background.")
        note.setWordWrap(True)
        form.addRow(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Save
            | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self._unit = CM_PER_INCH
        self._update_enabled()

    def _dpi(self) -> int:
        chosen = self.resolution_combo.currentData()
        return int(chosen) if chosen else int(self.custom_dpi.value())

    def _update_enabled(self, *_args):
        bitmap = _bitmap(self.format_combo.currentData())
        self.resolution_combo.setEnabled(bitmap)
        self.custom_dpi.setVisible(self.resolution_combo.currentData() == 0)
        self.custom_dpi.setEnabled(bitmap)
        self._update_pixels()

    def _on_unit(self, *_args):
        new = float(self.unit_combo.currentData())
        for spin in (self.width_spin, self.height_spin):
            spin.setValue(spin.value() / self._unit * new)
        self._unit = new
        self._update_pixels()

    def _update_pixels(self, *_args):
        if not _bitmap(self.format_combo.currentData()):
            self.pixels_label.setText("Vector format: sharp at any size.")
            return
        o = self.options()
        self.pixels_label.setText(f"{round(o.width_in * o.dpi)} x {round(o.height_in * o.dpi)} "
                                  "pixels")

    def options(self) -> ImageOptions:
        return ImageOptions(fmt=self.format_combo.currentData(), dpi=self._dpi(),
                            width_in=self.width_spin.value() / self._unit,
                            height_in=self.height_spin.value() / self._unit)

    @staticmethod
    def file_filter(fmt: str) -> str:
        return next(f for _text, ext, f, _bitmap in FORMATS if ext == fmt)
