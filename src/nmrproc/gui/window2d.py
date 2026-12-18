"""The 2D window: contour plot of a processed 2D data set, with 1D traces along the axes.

Opened from the main (1D) window when a 2D experiment folder is chosen, so the 1D window stays
free of 2D controls. Layout follows TopSpin: F2 across the top, F1 down the right-hand side
with chemical shift increasing downwards, F2 trace above the plot and F1 trace to its left.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6 import QtCore, QtGui, QtWidgets

from nmrproc import APP_NAME, __version__
from nmrproc.export import cross_peaks_to_csv
from nmrproc.gui.image_export import CM_PER_INCH, ExportImageDialog, ImageOptions, save_figure_image
from nmrproc.gui.session2d import (
    LEVEL_FACTOR,
    SIZE_CHOICES,
    Session2D,
    reduce_for_display,
    wrap_angle,
)
from nmrproc.gui.sessionfile import EXTENSION
from nmrproc.gui.sessionfile2d import apply_session_2d, resolve_trace, save_session_2d
from nmrproc.gui.toolbar import PlotToolbar
from nmrproc.gui.widgets import SliderSpin

WINDOW_CHOICES = (  # (menu text, engine name)
    ("None", "none"),
    ("Exponential", "exponential"),
    ("Gaussian", "gaussian"),
    ("Sine bell", "sine"),
    ("Squared sine bell", "qsine"),
)
ENCODING_NAMES = {"qf": "magnitude (QF)", "echo-antiecho": "echo-antiecho",
                  "states": "States", "states-tppi": "States-TPPI"}
POSITIVE_COLOUR = "#1f4e9c"
NEGATIVE_COLOUR = "#c0392b"
TRACE_COLOUR = "#333333"
MAX_CONTOUR_POINTS = 700  # contour at most this many points per axis (about screen resolution)
REPROCESS_DELAY_MS = 150  # wait this long after the last change before reprocessing
TRACE_PROJECTION, TRACE_NONE, TRACE_CHOOSE = "projection", "none", "choose"
MODE_NONE, MODE_REFERENCE, MODE_ADD_PEAK = "none", "reference", "add-peak"
MODE_SLICE = "slice"
MODE_HINTS = {
    MODE_SLICE: "Slice mode: click a cross peak to show the row (top) and column (left) through "
                "it, then adjust the phase while watching them; click other peaks to check "
                "them too.  (Esc to stop clicking; Hide slices to go back to the axis spectra)",
    MODE_REFERENCE: "Reference mode: click on a cross peak (or diagonal peak) to use as the "
                    "reference.  (Esc to cancel)",
    MODE_ADD_PEAK: "Peak mode: click near a cross peak to add it to the list; click as many as "
                   "you like.  (Esc to finish)",
}
PEAK_COLOUR = "#111111"
SELECTED_COLOUR = "#e67e00"
SLICE_COLOUR = "#e67e00"
MAX_PEAK_LABELS = 200
CROSSHAIR_COLOUR = "#808080"
CROSSHAIR_KEY = "X"
# A 2D plot is closer to square than a 1D spectrum: 17 cm wide (a journal column) by 15 cm.
DEFAULT_2D_IMAGE = ImageOptions(width_in=17.0 / CM_PER_INCH, height_in=15.0 / CM_PER_INCH)


class Window2D(QtWidgets.QMainWindow):
    """A window showing one 2D data set. Raises if the folder cannot be loaded."""

    # Whether the crosshair starts switched on: the last choice made in any 2D window while the
    # program is running (on when it starts: 2D users asked for that). A saved session's own
    # choice wins over this.
    crosshair_default = True

    def __init__(self, path, parent=None, session_data=None, session_path=None):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.session = Session2D()
        fid = self.session.load(path)
        display = {}
        if session_data is not None:  # raises SessionFileError before any window is built
            display = apply_session_2d(self.session, session_data)
        self._spectrum = None
        self._contours = []
        self._peak_artists = []
        self._trace_lines = []
        self._mode = MODE_NONE
        self._image_options = None  # last choices in Export image (format, dpi, size)
        self._cross_position = None  # (F2 ppm, F1 ppm) of the crosshair, None when not shown
        self._cross_background = None  # the plot without the crosshair, for fast redrawing
        self._slice_at = None  # (F2 ppm, F1 ppm) of the peak the slices go through, or None
        self._last_dir = str(Path(path).parent.parent)
        self._save_dir = str(Path(session_path).parent) if session_path else self._last_dir
        self._session_path = Path(session_path) if session_path else None
        self._name = f"{Path(path).parent.name}/{Path(path).name}"
        self._reprocess_timer = QtCore.QTimer(self, singleShot=True, interval=REPROCESS_DELAY_MS)
        self._reprocess_timer.timeout.connect(self.refresh)
        self._view_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._view_timer.timeout.connect(self._redraw_view)
        self.resize(1250, 820)
        self._build_menu()
        self._build_ui()
        self.info_label.setText(self._info_text(fid))
        self._populate_trace_choices()
        self._sync_controls()
        self.refresh(reset_view=True)
        self.level_spin.blockSignals(True)
        self.level_spin.setValue(self.session.default_lowest_level())
        self.level_spin.blockSignals(False)
        self._apply_display(display, session_path)
        self._update_reference_label()
        self._update_peak_table()
        self._redraw_view()
        self._saved_snapshot = self.session.snapshot()
        self._update_title()
        self.statusBar().showMessage("Move the mouse over the spectrum to read off shifts.")

    def _update_title(self):
        title = f"{APP_NAME} {__version__} - 2D: {self._name}"
        if self._session_path is not None:
            title += f" ({self._session_path.name})"
        self.setWindowTitle(title + (" *" if self._is_dirty() else ""))

    def _apply_display(self, display: dict, session_path) -> None:
        """Restore a saved session's contour levels, axis spectra and view."""
        if "lowest_level" in display:
            self.level_spin.blockSignals(True)
            self.level_spin.setValue(display["lowest_level"])
            self.level_spin.blockSignals(False)
        if "levels" in display:
            self.count_spin.blockSignals(True)
            self.count_spin.setValue(display["levels"])
            self.count_spin.blockSignals(False)
        for key, check in (("positive", self.positive_check), ("negative", self.negative_check)):
            if key in display:
                check.blockSignals(True)
                check.setChecked(display[key])
                check.blockSignals(False)
        if "crosshair" in display:
            self.crosshair_check.setChecked(display["crosshair"])
        for dim, entry in display.get("traces", {}).items():
            choice = resolve_trace(entry, session_path) if session_path else None
            combo = self.trace_combos[dim]
            index = combo.findData(choice) if choice else -1
            if index >= 0:
                combo.setCurrentIndex(index)
            elif choice and not self._add_trace_folder(dim, choice):
                combo.setCurrentIndex(0)
        view = display.get("view")
        if view:
            self.ax.set_xlim(*view["xlim"], emit=False)
            self.ax.set_ylim(*view["ylim"], emit=False)

    # ---- construction ----------------------------------------------------------------------

    @staticmethod
    def _info_text(fid) -> str:
        title = fid.title.splitlines()[0] if fid.title else ""
        rows, points = fid.data.shape
        return (f"{title}\n{fid.pulse_program}: {fid.f2.nucleus} (F2) x {fid.f1.nucleus} (F1), "
                f"{ENCODING_NAMES.get(fid.encoding, fid.encoding)}\n"
                f"{rows} FIDs of {points} complex points").strip()

    def _build_menu(self):
        file_menu = self.menuBar().addMenu("&File")
        self.save_action = QtGui.QAction("&Save session", self)
        self.save_action.setShortcut(QtGui.QKeySequence.StandardKey.Save)
        self.save_action.triggered.connect(lambda _c=False: self.save_session())
        self.save_as_action = QtGui.QAction("Save session &as...", self)
        self.save_as_action.setShortcut(QtGui.QKeySequence("Ctrl+Shift+S"))
        self.save_as_action.triggered.connect(lambda _c=False: self.save_session_as())
        self.export_peaks_action = QtGui.QAction("Export &cross peaks (CSV)...", self)
        self.export_peaks_action.triggered.connect(lambda _c=False: self.export_peaks())
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_peaks_action)
        self.export_image_action = QtGui.QAction("Export &image (TIFF, PNG, PDF, SVG)...", self)
        self.export_image_action.setShortcut(QtGui.QKeySequence("Ctrl+E"))
        self.export_image_action.triggered.connect(lambda _c=False: self.export_image())
        close = QtGui.QAction("&Close window", self)
        close.setShortcut(QtGui.QKeySequence.StandardKey.Close)
        close.triggered.connect(lambda _c=False: self.close())
        file_menu.addAction(self.export_image_action)
        file_menu.addSeparator()
        file_menu.addAction(close)
        from nmrproc.gui.windows import build_window_menu

        build_window_menu(self)

    def _build_ui(self):
        central = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(central)
        layout.addWidget(self._build_controls())
        layout.addLayout(self._build_plot(), 1)
        self.setCentralWidget(central)

    def _build_plot(self):
        self.figure = Figure(layout="constrained")
        grid = self.figure.add_gridspec(2, 2, width_ratios=(1, 6), height_ratios=(1, 6))
        self.ax = self.figure.add_subplot(grid[1, 1])
        self.ax_top = self.figure.add_subplot(grid[0, 1], sharex=self.ax)
        self.ax_side = self.figure.add_subplot(grid[1, 0], sharey=self.ax)
        self.canvas = FigureCanvasQTAgg(self.figure)
        # Home shows the whole 2D spectrum, like "Show full spectrum" (not a session's zoom).
        self.toolbar = PlotToolbar(self.canvas, self, lambda: self.refresh(reset_view=True))
        for trace_ax in (self.ax_top, self.ax_side):
            trace_ax.set_axis_off()
        self.ax.yaxis.tick_right()
        self.ax.yaxis.set_label_position("right")
        fid = self.session.fid
        self.ax.set_xlabel(f"F2, {fid.f2.nucleus} (ppm)")
        self.ax.set_ylabel(f"F1, {fid.f1.nucleus} (ppm)")
        self.ax.callbacks.connect("xlim_changed", self._on_view_changed)
        self.ax.callbacks.connect("ylim_changed", self._on_view_changed)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("draw_event", self._on_draw)
        self.canvas.mpl_connect("figure_leave_event", lambda _event: self._hide_crosshair())
        # Crosshair: through the contour plot, and on through the spectra along the axes.
        # 'animated' lines are left out of ordinary redraws and drawn on top by _show_crosshair.
        style = {"color": CROSSHAIR_COLOUR, "linewidth": 0.7, "animated": True,
                 "visible": False}
        self._cross_lines = (self.ax.axvline(0.0, **style), self.ax_top.axvline(0.0, **style),
                             self.ax.axhline(0.0, **style), self.ax_side.axhline(0.0, **style))
        self.mode_label = QtWidgets.QLabel("")
        self.mode_label.setWordWrap(True)
        self.mode_label.setStyleSheet("background: #fff3c4; border: 1px solid #e0c36a; "
                                      "padding: 4px; font-weight: bold;")
        self.mode_label.hide()
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self,
                        activated=lambda: self._set_mode(MODE_NONE))
        box = QtWidgets.QVBoxLayout()
        box.addWidget(self.toolbar)
        box.addWidget(self.mode_label)
        box.addWidget(self.canvas, 1)
        return box

    def _build_controls(self):
        page = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(page)
        fid = self.session.fid

        data_box = QtWidgets.QGroupBox("Data")
        v = QtWidgets.QVBoxLayout(data_box)
        self.info_label = QtWidgets.QLabel("")
        self.info_label.setWordWrap(True)
        v.addWidget(self.info_label)
        col.addWidget(data_box)

        proc_box = QtWidgets.QGroupBox("Processing")
        grid = QtWidgets.QGridLayout(proc_box)
        grid.addWidget(QtWidgets.QLabel(f"<b>F2 ({fid.f2.nucleus})</b>"), 0, 1)
        grid.addWidget(QtWidgets.QLabel(f"<b>F1 ({fid.f1.nucleus})</b>"), 0, 2)
        self.window_combos, self.lb_spins, self.ssb_spins, self.size_combos = {}, {}, {}, {}
        for column, dim in ((1, "f2"), (2, "f1")):
            combo = QtWidgets.QComboBox()
            for text, name in WINDOW_CHOICES:
                combo.addItem(text, name)
            combo.currentIndexChanged.connect(lambda _i, d=dim: self._on_window(d))
            lb = QtWidgets.QDoubleSpinBox()
            lb.setRange(-50.0, 50.0)
            lb.setDecimals(1)
            lb.setSuffix(" Hz")
            lb.valueChanged.connect(lambda value, d=dim: self._on_dim_value(d, "lb_hz", value))
            ssb = QtWidgets.QDoubleSpinBox()
            ssb.setRange(0.0, 16.0)
            ssb.setDecimals(1)
            ssb.setSingleStep(0.5)
            ssb.valueChanged.connect(lambda value, d=dim: self._on_dim_value(d, "ssb", value))
            size = QtWidgets.QComboBox()
            for n in SIZE_CHOICES:
                size.addItem(str(n), n)
            size.currentIndexChanged.connect(lambda _i, d=dim: self._on_size(d))
            for row, widget in enumerate((combo, lb, ssb, size), start=1):
                grid.addWidget(widget, row, column)
            self.window_combos[dim], self.lb_spins[dim] = combo, lb
            self.ssb_spins[dim], self.size_combos[dim] = ssb, size
        tips = ("Window function (apodization) for each dimension.",
                "Line broadening for the exponential and Gaussian windows.",
                "Sine-bell start (TopSpin's SSB): 2 = cosine-like, 0 = pure sine.",
                "Number of points after zero filling.")
        for row, (text, tip) in enumerate(zip(("Window", "LB", "SSB", "Size"), tips,
                                              strict=True), start=1):
            label = QtWidgets.QLabel(text)
            label.setToolTip(tip)
            grid.addWidget(label, row, 0)
        grid.setColumnStretch(1, 1)
        grid.setColumnStretch(2, 1)
        self.lp_check = QtWidgets.QCheckBox("Linear prediction in F1")
        self.lp_check.setToolTip("Extends the F1 data to twice the number of increments before\n"
                                 "the Fourier transform: sharper cross peaks in F1.")
        self.lp_check.toggled.connect(self._on_lp)
        self.sym_check = QtWidgets.QCheckBox("Symmetrize")
        self.sym_check.setToolTip("Keep only features that appear on both sides of the diagonal\n"
                                  "(removes t1 noise). For homonuclear spectra such as COSY.")
        self.sym_check.toggled.connect(self._on_symmetrize)
        self.sym_check.setVisible(fid.homonuclear)
        self.magnitude_check = QtWidgets.QCheckBox("Magnitude in F2 (HMBC style)")
        self.magnitude_check.setToolTip(
            "Show the spectrum as a magnitude (all peaks positive, no phasing needed).\n"
            "Usual for HMBC; switched on automatically for HMBC experiments.")
        self.magnitude_check.toggled.connect(self._on_magnitude)
        self.magnitude_check.setVisible(self.session.can_show_magnitude)
        grid.addWidget(self.lp_check, 5, 0, 1, 3)
        grid.addWidget(self.sym_check, 6, 0, 1, 3)
        grid.addWidget(self.magnitude_check, 7, 0, 1, 3)
        col.addWidget(proc_box)

        self.phase_box = QtWidgets.QGroupBox("Phase")
        v = QtWidgets.QVBoxLayout(self.phase_box)
        self.phase_sliders = {
            ("f2", "p0"): SliderSpin("F2 zero order", -180.0, 180.0),
            ("f2", "p1"): SliderSpin("F2 first order", -360.0, 360.0),
            ("f1", "p0"): SliderSpin("F1 zero order", -180.0, 180.0),
            ("f1", "p1"): SliderSpin("F1 first order", -360.0, 360.0),
        }
        for (dim, name), slider in self.phase_sliders.items():
            slider.valueChanged.connect(lambda value, d=dim, n=name: self._on_phase(d, n, value))
            v.addWidget(slider)
        row = QtWidgets.QHBoxLayout()
        self.auto_phase_button = QtWidgets.QPushButton("Auto phase")
        self.auto_phase_button.setToolTip("F2 phase automatically; for NOESY/ROESY-type (same "
                                          "nucleus in both dimensions) also the F1 phase.")
        self.auto_phase_button.clicked.connect(self._on_auto_phase)
        self.flip_phase_button = QtWidgets.QPushButton("Flip 180°")
        self.flip_phase_button.setToolTip(
            "Turn the spectrum upside down (180 degrees on the F2 zero order).\n"
            "Edited HSQC: CH and CH3 should be positive, CH2 negative. When most cross\n"
            "peaks are CH2, the automatic phase can open it the wrong way up.")
        self.flip_phase_button.clicked.connect(self._on_flip_phase)
        self.reset_phase_button = QtWidgets.QPushButton("Reset")
        self.reset_phase_button.clicked.connect(self._on_reset_phase)
        row.addWidget(self.auto_phase_button)
        row.addWidget(self.flip_phase_button)
        row.addWidget(self.reset_phase_button)
        v.addLayout(row)
        row = QtWidgets.QHBoxLayout()
        self.slice_button = QtWidgets.QPushButton("Slices: click a peak")
        self.slice_button.setCheckable(True)
        self.slice_button.setToolTip(
            "Click a cross peak: the spectra along the axes are replaced by the row (F2, top)\n"
            "and column (F1, left) through it, so the phase can be judged on 1D slices.\n"
            "They follow the phase sliders as you move them.")
        self.slice_button.toggled.connect(
            lambda on: self._set_mode(MODE_SLICE if on else MODE_NONE))
        self.hide_slices_button = QtWidgets.QPushButton("Hide slices")
        self.hide_slices_button.setToolTip("Show the spectra along the axes again.")
        self.hide_slices_button.clicked.connect(self.hide_slices)
        self.hide_slices_button.setEnabled(False)
        row.addWidget(self.slice_button)
        row.addWidget(self.hide_slices_button)
        v.addLayout(row)
        self.phase_label = QtWidgets.QLabel("")
        self.phase_label.setWordWrap(True)
        v.addWidget(self.phase_label)
        self.phase_box.setVisible(self.session.phase_sensitive)
        col.addWidget(self.phase_box)

        contour_box = QtWidgets.QGroupBox("Contours")
        form = QtWidgets.QFormLayout(contour_box)
        self.level_spin = QtWidgets.QDoubleSpinBox()
        self.level_spin.setRange(0.01, 100.0)
        self.level_spin.setDecimals(2)
        self.level_spin.setSuffix(" %")
        self.level_spin.setToolTip("Lowest contour, as a percentage of the tallest peak.")
        self.level_spin.setValue(5.0)
        self.level_spin.valueChanged.connect(self._on_levels)
        buttons = QtWidgets.QHBoxLayout()
        self.lower_button = QtWidgets.QPushButton("Lower (show more)")
        self.lower_button.clicked.connect(lambda: self._scale_level(1 / LEVEL_FACTOR))
        self.higher_button = QtWidgets.QPushButton("Higher (show less)")
        self.higher_button.clicked.connect(lambda: self._scale_level(LEVEL_FACTOR))
        buttons.addWidget(self.lower_button)
        buttons.addWidget(self.higher_button)
        self.count_spin = QtWidgets.QSpinBox()
        self.count_spin.setRange(1, 30)
        self.count_spin.setValue(12)
        self.count_spin.valueChanged.connect(self._on_levels)
        self.positive_check = QtWidgets.QCheckBox("Positive (blue)")
        self.negative_check = QtWidgets.QCheckBox("Negative (red)")
        for check in (self.positive_check, self.negative_check):
            check.setChecked(True)
            check.toggled.connect(self._on_levels)
        self.negative_check.setVisible(self.session.phase_sensitive)
        signs = QtWidgets.QHBoxLayout()
        signs.addWidget(self.positive_check)
        signs.addWidget(self.negative_check)
        form.addRow("Lowest level", self.level_spin)
        form.addRow(buttons)
        form.addRow("Number of levels", self.count_spin)
        form.addRow(signs)
        col.addWidget(contour_box)

        trace_box = QtWidgets.QGroupBox("Spectra along the axes")
        form = QtWidgets.QFormLayout(trace_box)
        self.trace_combos = {"f2": QtWidgets.QComboBox(), "f1": QtWidgets.QComboBox()}
        for dim, combo in self.trace_combos.items():
            combo.activated.connect(lambda _i, d=dim: self._on_trace_choice(d))
        form.addRow(f"Top ({fid.f2.nucleus})", self.trace_combos["f2"])
        form.addRow(f"Left ({fid.f1.nucleus})", self.trace_combos["f1"])
        col.addWidget(trace_box)

        peak_box = QtWidgets.QGroupBox("Cross peaks")
        v = QtWidgets.QVBoxLayout(peak_box)
        row = QtWidgets.QHBoxLayout()
        self.pick_button = QtWidgets.QPushButton("Pick peaks in view")
        self.pick_button.setToolTip("Find every peak in the visible region that is above the "
                                    "lowest contour level\n(replaces peaks already picked there).")
        self.pick_button.clicked.connect(self.pick_peaks_in_view)
        self.add_peak_button = QtWidgets.QPushButton("Add peak: click")
        self.add_peak_button.setCheckable(True)
        self.add_peak_button.toggled.connect(
            lambda on: self._set_mode(MODE_ADD_PEAK if on else MODE_NONE))
        row.addWidget(self.pick_button)
        row.addWidget(self.add_peak_button)
        v.addLayout(row)
        self.diagonal_check = QtWidgets.QCheckBox("Include diagonal peaks")
        self.diagonal_check.setToolTip("When off, automatic picking skips peaks on the diagonal.")
        self.diagonal_check.toggled.connect(self._on_diagonal)
        self.diagonal_check.setVisible(fid.homonuclear)
        self.labels_check = QtWidgets.QCheckBox("Show peak numbers")
        self.labels_check.setChecked(True)
        self.labels_check.toggled.connect(lambda _on: self._redraw_peaks_only())
        v.addWidget(self.diagonal_check)
        v.addWidget(self.labels_check)
        self.peak_table = QtWidgets.QTableWidget(0, 4)
        self.peak_table.setHorizontalHeaderLabels(
            ["#", f"F2 {fid.f2.nucleus}", f"F1 {fid.f1.nucleus}", "Intensity"])
        self.peak_table.verticalHeader().setVisible(False)
        self.peak_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.peak_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.peak_table.horizontalHeader().setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.Stretch)
        self.peak_table.setMinimumHeight(170)
        self.peak_table.itemSelectionChanged.connect(self._redraw_peaks_only)
        v.addWidget(self.peak_table)
        row = QtWidgets.QHBoxLayout()
        self.delete_peak_button = QtWidgets.QPushButton("Delete selected")
        self.delete_peak_button.clicked.connect(self._on_delete_peaks)
        self.clear_peaks_button = QtWidgets.QPushButton("Clear all")
        self.clear_peaks_button.clicked.connect(self._on_clear_peaks)
        row.addWidget(self.delete_peak_button)
        row.addWidget(self.clear_peaks_button)
        v.addLayout(row)
        col.addWidget(peak_box)

        ref_box = QtWidgets.QGroupBox("Reference and view")
        v = QtWidgets.QVBoxLayout(ref_box)
        self.reference_button = QtWidgets.QPushButton("Set reference: click a peak")
        self.reference_button.setCheckable(True)
        self.reference_button.toggled.connect(
            lambda on: self._set_mode(MODE_REFERENCE if on else MODE_NONE))
        self.clear_reference_button = QtWidgets.QPushButton("Clear reference")
        self.clear_reference_button.clicked.connect(self._on_clear_reference)
        self.reference_label = QtWidgets.QLabel("Not referenced.")
        self.reference_label.setWordWrap(True)
        self.full_view_button = QtWidgets.QPushButton("Show full spectrum")
        self.full_view_button.clicked.connect(lambda: self.refresh(reset_view=True))
        self.crosshair_check = QtWidgets.QCheckBox(f"Crosshair ({CROSSHAIR_KEY})")
        self.crosshair_check.setToolTip(
            "Lines from the mouse pointer across to the spectra along the top and side,\n"
            "to see at a glance which peaks a cross peak correlates.\n"
            f"Press {CROSSHAIR_KEY} to switch it on or off. It is never included in exported "
            "images.")
        self.crosshair_check.setChecked(Window2D.crosshair_default)
        self.crosshair_check.toggled.connect(self._on_crosshair)
        QtGui.QShortcut(QtGui.QKeySequence(CROSSHAIR_KEY), self,
                        activated=self.crosshair_check.toggle)
        v.addWidget(self.reference_button)
        v.addWidget(self.clear_reference_button)
        v.addWidget(self.reference_label)
        v.addWidget(self.full_view_button)
        v.addWidget(self.crosshair_check)
        col.addWidget(ref_box)
        col.addStretch(1)

        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        area.setFixedWidth(430)
        return area

    def _populate_trace_choices(self):
        fid = self.session.fid
        partners = self.session.partner_1d_folders()
        for dim, nucleus in (("f2", fid.f2.nucleus), ("f1", fid.f1.nucleus)):
            combo = self.trace_combos[dim]
            combo.clear()
            combo.addItem("Projection", TRACE_PROJECTION)
            for folder in partners.get(nucleus, []):
                combo.addItem(f"1D spectrum: experiment {folder.name}", str(folder))
            combo.addItem("None", TRACE_NONE)
            combo.addItem("Choose 1D folder...", TRACE_CHOOSE)
            # Prefer a real 1D spectrum of the right nucleus when the sample folder has one.
            combo.setCurrentIndex(1 if partners.get(nucleus) else 0)

    # ---- controls -> settings ----------------------------------------------------------------

    def _sync_controls(self):
        s = self.session.settings
        widgets = [self.lp_check, self.sym_check, self.diagonal_check, self.magnitude_check,
                   *self.window_combos.values(),
                   *self.lb_spins.values(), *self.ssb_spins.values(), *self.size_combos.values()]
        for w in widgets:
            w.blockSignals(True)
        for dim in ("f2", "f1"):
            d = getattr(s, dim)
            self.window_combos[dim].setCurrentIndex(self.window_combos[dim].findData(d.window))
            self.lb_spins[dim].setValue(d.lb_hz)
            self.ssb_spins[dim].setValue(d.ssb)
            index = self.size_combos[dim].findData(d.si)
            if index < 0:
                self.size_combos[dim].addItem(str(d.si), d.si)
                index = self.size_combos[dim].count() - 1
            self.size_combos[dim].setCurrentIndex(index)
            self.lb_spins[dim].setEnabled(d.window in ("exponential", "gaussian"))
            self.ssb_spins[dim].setEnabled(d.window in ("sine", "qsine"))
        self.lp_check.setChecked(s.linear_prediction)
        self.sym_check.setChecked(s.symmetrize)
        self.magnitude_check.setChecked(s.magnitude_f2)
        self._show_phase_controls()
        self.diagonal_check.setChecked(not self.session.skip_diagonal)
        for w in widgets:
            w.blockSignals(False)
        for (dim, name), slider in self.phase_sliders.items():
            slider.set_value(wrap_angle(getattr(getattr(s, dim), name)) if name == "p0"
                             else getattr(getattr(s, dim), name))
        self._update_phase_label()

    def _update_phase_label(self):
        s = self.session.settings
        self.phase_label.setText(
            f"TopSpin-style values: F2 PHC0 = {s.f2.p0:.1f}°, PHC1 = {s.f2.p1:.1f}°; "
            f"F1 PHC0 = {s.f1.p0:.1f}°, PHC1 = {s.f1.p1:.1f}°")

    def _schedule(self):
        self._reprocess_timer.start()
        self._update_title()

    def _on_window(self, dim):
        d = getattr(self.session.settings, dim)
        d.window = self.window_combos[dim].currentData()
        if d.window == "gaussian" and d.lb_hz >= 0:
            d.lb_hz = -1.0
        elif d.window == "exponential" and d.lb_hz <= 0:
            d.lb_hz = 1.0
        self._sync_controls()
        self._schedule()

    def _on_dim_value(self, dim, name, value):
        setattr(getattr(self.session.settings, dim), name, value)
        self._schedule()

    def _on_size(self, dim):
        getattr(self.session.settings, dim).si = int(self.size_combos[dim].currentData())
        self._schedule()

    def _on_lp(self, checked):
        self.session.settings.linear_prediction = checked
        self._schedule()

    def _on_magnitude(self, checked):
        self.session.settings.magnitude_f2 = checked
        self._show_phase_controls()
        self._schedule()

    def _show_phase_controls(self):
        """Phase controls and negative contours only make sense for phased spectra."""
        phased = self.session.phase_sensitive
        self.phase_box.setVisible(phased)
        self.negative_check.setVisible(phased)
        if not phased and getattr(self, "_slice_at", None) is not None:
            self.hide_slices()

    def _on_symmetrize(self, checked):
        self.session.settings.symmetrize = checked
        self._schedule()

    def _on_phase(self, dim, name, value):
        setattr(getattr(self.session.settings, dim), name, value)
        self._update_phase_label()
        self._schedule()

    def _on_auto_phase(self):
        with self._busy():
            self.session.auto_phase()
        self._sync_controls()
        self.refresh()
        self._update_title()

    def _on_flip_phase(self):
        self.session.flip_phase()
        self._sync_controls()
        self.refresh()
        self._update_title()

    def _on_reset_phase(self):
        self.session.reset_phase()
        self._sync_controls()
        self.refresh()
        self._update_title()

    def _on_levels(self, *_args):
        self._draw_contours()
        self.canvas.draw_idle()

    def _scale_level(self, factor):
        self.level_spin.setValue(min(100.0, max(0.01, self.level_spin.value() * factor)))

    def _on_trace_choice(self, dim):
        combo = self.trace_combos[dim]
        if combo.currentData() == TRACE_CHOOSE:
            folder = QtWidgets.QFileDialog.getExistingDirectory(
                self, "Choose a 1D experiment folder for this axis", self._last_dir)
            if not folder or not self._add_trace_folder(dim, folder):
                combo.setCurrentIndex(0)
        if self._slice_at is not None:  # choosing an axis spectrum means: show it again
            self.hide_slices()
            return
        self._draw_traces()
        self.canvas.draw_idle()

    def _add_trace_folder(self, dim, folder) -> bool:
        """Add a chosen 1D folder to an axis's list and select it; False if it cannot be read."""
        try:
            self.session.trace_1d(folder, dim)
        except Exception as exc:  # noqa: BLE001 - shown to the user
            QtWidgets.QMessageBox.warning(self, "Could not open 1D data", f"{folder}\n\n{exc}")
            return False
        combo = self.trace_combos[dim]
        combo.insertItem(combo.count() - 2, f"1D spectrum: {Path(folder).name}", str(folder))
        combo.setCurrentIndex(combo.count() - 3)
        return True

    # ---- referencing -------------------------------------------------------------------------

    def _set_mode(self, mode):
        """Only one click mode (reference or add peak) is active at a time; Esc ends it."""
        self._mode = mode
        for button, button_mode in ((self.reference_button, MODE_REFERENCE),
                                    (self.add_peak_button, MODE_ADD_PEAK),
                                    (self.slice_button, MODE_SLICE)):
            button.blockSignals(True)
            button.setChecked(mode == button_mode)
            button.blockSignals(False)
        self.mode_label.setText(MODE_HINTS.get(mode, ""))
        self.mode_label.setVisible(mode != MODE_NONE)
        if mode != MODE_NONE and self.toolbar.mode:  # release zoom/pan so clicks reach us
            if "zoom" in str(self.toolbar.mode):
                self.toolbar.zoom()
            elif "pan" in str(self.toolbar.mode):
                self.toolbar.pan()

    @property
    def _reference_mode(self) -> bool:
        return self._mode == MODE_REFERENCE

    def ask_reference_values(self, ppm_f2, ppm_f1):
        """Ask for the true shifts of the clicked peak; returns (f2, f1) or None if cancelled."""
        fid = self.session.fid
        dialog = QtWidgets.QDialog(self)
        dialog.setWindowTitle("Set reference")
        form = QtWidgets.QFormLayout(dialog)
        spins = []
        for nucleus, dim, value in ((fid.f2.nucleus, "F2", ppm_f2), (fid.f1.nucleus, "F1",
                                                                       ppm_f1)):
            spin = QtWidgets.QDoubleSpinBox()
            spin.setRange(-1000.0, 1000.0)
            spin.setDecimals(3 if nucleus == "1H" else 2)
            spin.setSuffix(" ppm")
            spin.setValue(value)
            form.addRow(f"{dim} ({nucleus}) shift of this peak", spin)
            spins.append(spin)
        buttons = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Ok
                                             | QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        return spins[0].value(), spins[1].value()

    def reference_at(self, ppm_f2, ppm_f1) -> bool:
        """Reference using the peak nearest a click; True if the axes were changed."""
        peak_f2, peak_f1 = self.session.nearest_peak(ppm_f2, ppm_f1)
        values = self.ask_reference_values(peak_f2, peak_f1)
        self._set_mode(MODE_NONE)
        if values is None:
            return False
        self._move_slices(values[0] - peak_f2, values[1] - peak_f1)
        self.session.reference_to(peak_f2, values[0], peak_f1, values[1])
        self._update_reference_label()
        self.refresh(keep_view_shifted=True)
        self._update_peak_table()
        self._update_title()
        return True

    def _on_clear_reference(self):
        old_f2, old_f1 = self.session.reference_f2, self.session.reference_f1
        self.session.clear_reference()
        self._update_reference_label()
        self._shift_view(-old_f2, -old_f1)
        self._move_slices(-old_f2, -old_f1)
        self.refresh()
        self._update_peak_table()
        self._update_title()

    def _update_reference_label(self):
        s = self.session
        if s.referenced_as_in_topspin:
            self.reference_label.setText(f"Referenced as in TopSpin (axes shifted by "
                                         f"{s.reference_f2:+.4f} ppm F2, {s.reference_f1:+.3f} "
                                         "ppm F1). Clear to remove it.")
        elif s.reference_f2 or s.reference_f1:
            self.reference_label.setText(f"Axes shifted by {s.reference_f2:+.4f} ppm (F2) and "
                                         f"{s.reference_f1:+.3f} ppm (F1).")
        else:
            self.reference_label.setText("Not referenced.")

    def _shift_view(self, d_f2, d_f1):
        x0, x1 = self.ax.get_xlim()
        y0, y1 = self.ax.get_ylim()
        self.ax.set_xlim(x0 + d_f2, x1 + d_f2)
        self.ax.set_ylim(y0 + d_f1, y1 + d_f1)

    # ---- mouse --------------------------------------------------------------------------------

    def _on_motion(self, event):
        if event.inaxes is not self.ax or self._spectrum is None:
            self._hide_crosshair()
            return
        if self.crosshair_check.isChecked():
            self._show_crosshair(event.xdata, event.ydata)
        spec = self._spectrum
        i = int(np.argmin(np.abs(spec.ppm_f1 - event.ydata)))
        j = int(np.argmin(np.abs(spec.ppm_f2 - event.xdata)))
        top = float(np.abs(spec.data).max()) or 1.0
        self.statusBar().showMessage(
            f"F2 ({spec.f2.nucleus}): {event.xdata:.3f} ppm    F1 ({spec.f1.nucleus}): "
            f"{event.ydata:.3f} ppm    intensity: {100 * spec.data[i, j] / top:+.1f}% of tallest")

    def _on_press(self, event):
        if event.inaxes is not self.ax or event.button != 1 or self.toolbar.mode:
            return
        if self._mode == MODE_REFERENCE:
            self.reference_at(event.xdata, event.ydata)
        elif self._mode == MODE_ADD_PEAK:
            self.add_peak_at(event.xdata, event.ydata)
        elif self._mode == MODE_SLICE:
            self.show_slices_at(event.xdata, event.ydata)

    # ---- slices for phasing -------------------------------------------------------------------

    @property
    def slices_shown(self) -> bool:
        return self._slice_at is not None

    def show_slices_at(self, ppm_f2, ppm_f1):
        """Show the row and column through the peak nearest a click, in place of the axis
        spectra. Returns the (F2, F1) position used."""
        self._slice_at = self.session.nearest_peak(ppm_f2, ppm_f1)
        self.hide_slices_button.setEnabled(True)
        self._draw_traces()
        self.canvas.draw_idle()
        f2, f1 = self._slice_at
        self.statusBar().showMessage(f"Slices through F2 {f2:.3f}, F1 {f1:.2f} ppm.", 8000)
        return self._slice_at

    def hide_slices(self):
        self._slice_at = None
        self.hide_slices_button.setEnabled(False)
        if self._mode == MODE_SLICE:
            self._set_mode(MODE_NONE)
        self._draw_traces()
        self.canvas.draw_idle()

    def _move_slices(self, d_f2, d_f1):
        """Keep the slices on the same peak when the axes are re-referenced."""
        if self._slice_at is not None:
            self._slice_at = (self._slice_at[0] + d_f2, self._slice_at[1] + d_f1)

    def slice_data(self, dim):
        """(ppm, values) of the row (``"f2"``) or column (``"f1"``) through the slice peak."""
        spec = self._spectrum
        f2, f1 = self._slice_at
        if dim == "f2":
            row = int(np.argmin(np.abs(spec.ppm_f1 - f1)))
            return spec.ppm_f2, spec.data[row, :]
        column = int(np.argmin(np.abs(spec.ppm_f2 - f2)))
        return spec.ppm_f1, spec.data[:, column]

    # ---- crosshair ----------------------------------------------------------------------------

    def _on_crosshair(self, checked):
        Window2D.crosshair_default = checked
        if not checked:
            self._hide_crosshair()

    @property
    def crosshair_shown(self) -> bool:
        return self._cross_position is not None

    def _on_draw(self, _event):
        """After every full redraw: keep the new picture, then put the crosshair back on top."""
        if self.canvas.is_saving():
            return  # writing an image file, not drawing on screen
        self._cross_background = self.canvas.copy_from_bbox(self.figure.bbox)
        if self._cross_position is not None:
            self._draw_crosshair_lines()

    def _draw_crosshair_lines(self):
        x, y = self._cross_position
        vertical, vertical_top, horizontal, horizontal_side = self._cross_lines
        for line in (vertical, vertical_top):
            line.set_xdata([x, x])
        for line in (horizontal, horizontal_side):
            line.set_ydata([y, y])
        for line in self._cross_lines:
            line.set_visible(True)
            self.figure.draw_artist(line)

    def _show_crosshair(self, ppm_f2, ppm_f1):
        """Move the crosshair, redrawing only the lines (the contours are not redrawn)."""
        self._cross_position = (float(ppm_f2), float(ppm_f1))
        if self._cross_background is None:
            return  # not drawn yet; the first full redraw shows it
        self.canvas.restore_region(self._cross_background)
        self._draw_crosshair_lines()
        self.canvas.blit(self.figure.bbox)

    def _hide_crosshair(self):
        if self._cross_position is None:
            return
        self._cross_position = None
        for line in self._cross_lines:
            line.set_visible(False)
        if self._cross_background is not None:
            self.canvas.restore_region(self._cross_background)
            self.canvas.blit(self.figure.bbox)

    # ---- drawing ------------------------------------------------------------------------------

    def refresh(self, reset_view: bool = False, keep_view_shifted: bool = False):
        """Reprocess if needed and redraw everything."""
        old = self._spectrum
        with self._busy():
            self._spectrum = self.session.spectrum()
        spec = self._spectrum
        if reset_view or old is None:
            self.ax.set_xlim(spec.ppm_f2[0], spec.ppm_f2[-1])
            self.ax.set_ylim(spec.ppm_f1[0], spec.ppm_f1[-1])  # F1 increases downwards
        elif keep_view_shifted:
            self._shift_view(spec.ppm_f2[0] - old.ppm_f2[0], spec.ppm_f1[0] - old.ppm_f1[0])
        self._redraw_view()

    def _on_view_changed(self, _ax):
        self._view_timer.start()  # zoom changes x then y: redraw once, after both

    def _redraw_view(self):
        self._draw_contours()
        self._draw_traces()
        self._draw_peaks()
        self.canvas.draw_idle()

    def _visible(self):
        spec = self._spectrum
        (x0, x1), (y0, y1) = sorted(self.ax.get_xlim()), sorted(self.ax.get_ylim())
        cols = np.flatnonzero((spec.ppm_f2 >= x0) & (spec.ppm_f2 <= x1))
        rows = np.flatnonzero((spec.ppm_f1 >= y0) & (spec.ppm_f1 <= y1))
        if cols.size < 2 or rows.size < 2:
            return None
        sl1 = slice(max(rows[0] - 1, 0), rows[-1] + 2)
        sl2 = slice(max(cols[0] - 1, 0), cols[-1] + 2)
        return sl1, sl2

    def contour_levels(self):
        """Positive contour levels (absolute values) from the lowest level and their number."""
        top = float(np.abs(self._spectrum.data).max()) or 1.0
        lowest = top * self.level_spin.value() / 100.0
        return lowest * LEVEL_FACTOR ** np.arange(self.count_spin.value())

    def _draw_contours(self):
        for artist in self._contours:
            artist.remove()
        self._contours = []
        if self._spectrum is None:
            return
        visible = self._visible()
        if visible is None:
            return
        spec = self._spectrum
        sl1, sl2 = visible
        data, ppm1, ppm2 = reduce_for_display(spec.data[sl1, sl2], spec.ppm_f1[sl1],
                                              spec.ppm_f2[sl2], MAX_CONTOUR_POINTS)
        levels = self.contour_levels()
        xlim, ylim = self.ax.get_xlim(), self.ax.get_ylim()
        if self.positive_check.isChecked() and data.max() > levels[0]:
            self._contours.append(self.ax.contour(ppm2, ppm1, data, levels=levels,
                                                  colors=POSITIVE_COLOUR, linewidths=0.6))
        if (self.negative_check.isChecked() and not spec.magnitude
                and data.min() < -levels[0]):
            self._contours.append(self.ax.contour(ppm2, ppm1, data, levels=-levels[::-1],
                                                  colors=NEGATIVE_COLOUR, linewidths=0.6))
        self.ax.set_xlim(xlim, emit=False)  # contouring must not move the view
        self.ax.set_ylim(ylim, emit=False)
        self.ax_top.set_xlim(xlim, emit=False)
        self.ax_side.set_ylim(ylim, emit=False)

    def trace_data(self, dim):
        """(ppm, values) currently drawn along an axis, or None."""
        choice = self.trace_combos[dim].currentData()
        if choice in (TRACE_NONE, TRACE_CHOOSE, None):
            return None
        if choice == TRACE_PROJECTION:
            return self.session.projection(dim)
        try:
            return self.session.trace_1d(choice, dim)
        except Exception:  # noqa: BLE001 - fall back to the projection
            return self.session.projection(dim)

    def _draw_traces(self):
        if self._spectrum is None:
            return
        xlim, ylim = self.ax.get_xlim(), self.ax.get_ylim()
        for line in self._trace_lines:  # the crosshair lines on these axes stay
            line.remove()
        self._trace_lines = []
        slices = self._slice_at is not None
        if slices:  # mark where the slices are taken
            f2, f1 = self._slice_at
            style = {"color": SLICE_COLOUR, "linewidth": 0.8, "linestyle": "--"}
            self._trace_lines += [self.ax.axvline(f2, **style), self.ax.axhline(f1, **style)]
            self.ax.set_xlim(xlim, emit=False)  # the marker lines must not move the view
            self.ax.set_ylim(ylim, emit=False)
        for dim, trace_ax in (("f2", self.ax_top), ("f1", self.ax_side)):
            data = self.slice_data(dim) if slices else self.trace_data(dim)
            if data is None:
                continue
            ppm, values = data
            low, high = sorted(xlim if dim == "f2" else ylim)
            shown = (ppm >= low) & (ppm <= high)
            segment = values[shown] if shown.any() else values
            if slices:  # symmetric about zero, so a dispersive (badly phased) peak is obvious
                top = float(np.abs(segment).max()) or 1.0
                bottom = -top
                self._trace_lines.append(trace_ax.axhline(0.0, color="#bbbbbb", linewidth=0.5)
                                         if dim == "f2" else
                                         trace_ax.axvline(0.0, color="#bbbbbb", linewidth=0.5))
            else:
                top = float(segment.max())
                bottom = min(float(segment.min()), 0.0)
            span = (top - bottom) or 1.0
            limits = (bottom - 0.05 * span, top + 0.05 * span)
            colour = SLICE_COLOUR if slices else TRACE_COLOUR
            if dim == "f2":
                self._trace_lines += trace_ax.plot(ppm, values, color=colour, linewidth=0.7)
                trace_ax.set_ylim(*limits)
                trace_ax.set_xlim(xlim, emit=False)
            else:  # drawn sideways, peaks pointing left (towards the outside)
                self._trace_lines += trace_ax.plot(values, ppm, color=colour, linewidth=0.7)
                trace_ax.set_xlim(limits[1], limits[0])
                trace_ax.set_ylim(ylim, emit=False)

    # ---- cross peaks ---------------------------------------------------------------------------

    def _view_region(self):
        (x0, x1), (y0, y1) = sorted(self.ax.get_xlim()), sorted(self.ax.get_ylim())
        return x0, x1, y0, y1

    def pick_peaks_in_view(self) -> int:
        """Pick all peaks above the lowest contour in the visible region; returns how many."""
        threshold = float(self.contour_levels()[0])
        negative = (self.session.phase_sensitive and self.negative_check.isChecked())
        with self._busy():
            found = self.session.pick_peaks(threshold, negative=negative,
                                            region=self._view_region())
        self._update_peak_table()
        self._redraw_peaks_only()
        self._update_title()
        self.statusBar().showMessage(f"Picked {found} peaks in view "
                                     f"({len(self.session.peaks)} in the list).", 8000)
        return found

    def add_peak_at(self, ppm_f2, ppm_f1):
        peak = self.session.add_peak_near(ppm_f2, ppm_f1)
        self._update_peak_table()
        self._redraw_peaks_only()
        self._update_title()
        self.statusBar().showMessage(f"Added peak at F2 {peak.ppm_f2:.3f}, "
                                     f"F1 {peak.ppm_f1:.3f} ppm.", 8000)
        return peak

    def _on_diagonal(self, checked):
        self.session.skip_diagonal = not checked
        self._update_title()

    def _selected_peak_rows(self) -> list[int]:
        return sorted({index.row() for index in self.peak_table.selectedIndexes()})

    def _on_delete_peaks(self):
        self.session.remove_peaks(self._selected_peak_rows())
        self._update_peak_table()
        self._redraw_peaks_only()
        self._update_title()

    def _on_clear_peaks(self):
        self.session.clear_peaks()
        self._update_peak_table()
        self._redraw_peaks_only()
        self._update_title()

    def _update_peak_table(self):
        peaks = self.session.displayed_peaks()
        top = float(np.abs(self._spectrum.data).max()) if self._spectrum is not None else 0.0
        decimals = {name: (3 if nucleus == "1H" else 2) for name, nucleus in
                    (("f2", self.session.fid.f2.nucleus), ("f1", self.session.fid.f1.nucleus))}
        table = self.peak_table
        table.blockSignals(True)
        table.setRowCount(len(peaks))
        for row, p in enumerate(peaks):
            percent = f"{100.0 * p.height / top:+.1f}%" if top else ""
            for col, text in enumerate((str(row + 1), f"{p.ppm_f2:.{decimals['f2']}f}",
                                        f"{p.ppm_f1:.{decimals['f1']}f}", percent)):
                item = QtWidgets.QTableWidgetItem(text)
                item.setTextAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
                table.setItem(row, col, item)
        table.blockSignals(False)
        has = bool(peaks)
        self.delete_peak_button.setEnabled(has)
        self.clear_peaks_button.setEnabled(has)
        self.export_peaks_action.setEnabled(has)

    def _draw_peaks(self):
        for artist in self._peak_artists:
            artist.remove()
        self._peak_artists = []
        peaks = self.session.displayed_peaks()
        if not peaks:
            return
        selected = set(self._selected_peak_rows())
        x0, x1, y0, y1 = self._view_region()
        xlim, ylim = self.ax.get_xlim(), self.ax.get_ylim()
        labels = 0
        for n, p in enumerate(peaks):
            if not (x0 <= p.ppm_f2 <= x1 and y0 <= p.ppm_f1 <= y1):
                continue
            colour = SELECTED_COLOUR if n in selected else PEAK_COLOUR
            (marker,) = self.ax.plot(p.ppm_f2, p.ppm_f1, marker="+", color=colour,
                                     markersize=11 if n in selected else 8, mew=1.2)
            self._peak_artists.append(marker)
            if self.labels_check.isChecked() and labels < MAX_PEAK_LABELS:
                self._peak_artists.append(self.ax.annotate(
                    str(n + 1), (p.ppm_f2, p.ppm_f1), xytext=(4, 3),
                    textcoords="offset points", fontsize=7, color=colour))
                labels += 1
        self.ax.set_xlim(xlim, emit=False)
        self.ax.set_ylim(ylim, emit=False)

    def _redraw_peaks_only(self):
        self._draw_peaks()
        self.canvas.draw_idle()

    def export_peaks(self, path=None) -> bool:
        """Write the cross-peak list as CSV; True if written."""
        peaks = self.session.displayed_peaks()
        if not peaks:
            return False
        if path is None:
            path = self._ask_save_path("Export cross peaks",
                                       f"{self._default_stem()}-crosspeaks.csv",
                                       "CSV files (*.csv)")
            if not path:
                return False
        fid = self.session.fid
        top = float(np.abs(self._spectrum.data).max()) if self._spectrum is not None else None
        try:
            cross_peaks_to_csv(path, peaks, fid.f2.nucleus, fid.f1.nucleus, tallest=top)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not export", f"{path}\n\n{exc}")
            return False
        self.statusBar().showMessage(f"Exported {len(peaks)} cross peaks to {path}", 8000)
        return True

    def export_image(self, path=None, options=None) -> bool:
        """Save the plot (contours and axis spectra, as zoomed) as TIFF, PNG, PDF or SVG.

        The crosshair is never included. With ``path`` and ``options`` given nothing is asked
        (used by tests).
        """
        if self._spectrum is None:
            return False
        if options is None:
            dialog = ExportImageDialog(self, self._image_options or DEFAULT_2D_IMAGE)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return False
            options = dialog.options()
        if path is None:
            path = self._ask_save_path("Export image", f"{self._default_stem()}.{options.fmt}",
                                       ExportImageDialog.file_filter(options.fmt))
            if not path:
                return False
        self._hide_crosshair()
        try:
            written = save_figure_image(self.figure, path, options)
        except (OSError, ValueError, ImportError) as exc:
            QtWidgets.QMessageBox.critical(self, "Could not save image", f"{path}\n\n{exc}")
            return False
        self._image_options = options
        self.statusBar().showMessage(f"Saved the image to {written}", 8000)
        return True

    # ---- sessions ------------------------------------------------------------------------------

    def _default_stem(self) -> str:
        return self._name.replace("/", "-")

    def _ask_save_path(self, title, default_name, file_filter):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, title, str(Path(self._save_dir) / default_name), file_filter)
        if path:
            self._save_dir = str(Path(path).parent)
        return path

    def display_state(self) -> dict:
        """Contour, axis-spectrum and view choices for the session file."""
        traces = {}
        for dim, combo in self.trace_combos.items():
            choice = combo.currentData()
            traces[dim] = TRACE_PROJECTION if choice in (None, TRACE_CHOOSE) else choice
        return {
            "lowest_level": float(self.level_spin.value()),
            "levels": int(self.count_spin.value()),
            "positive": self.positive_check.isChecked(),
            "negative": self.negative_check.isChecked(),
            "view": {"xlim": [float(v) for v in self.ax.get_xlim()],
                     "ylim": [float(v) for v in self.ax.get_ylim()]},
            "traces": traces,
            "crosshair": self.crosshair_check.isChecked(),
        }

    def _is_dirty(self) -> bool:
        return getattr(self, "_saved_snapshot", None) is not None and \
            self.session.snapshot() != self._saved_snapshot

    def save_session(self, path=None) -> bool:
        """Save to the session file in use (or ask for one). Returns True if saved."""
        path = path or self._session_path
        if path is None:
            return self.save_session_as()
        return self._write_session(Path(path))

    def save_session_as(self, path=None) -> bool:
        path = path or self._ask_save_path("Save 2D session", f"{self._default_stem()}{EXTENSION}",
                                           f"{APP_NAME} sessions (*{EXTENSION})")
        if not path:
            return False
        path = Path(path)
        if path.suffix.lower() != EXTENSION:
            path = path.with_name(path.name + EXTENSION)
        return self._write_session(path)

    def _write_session(self, path: Path) -> bool:
        try:
            save_session_2d(self.session, path, display=self.display_state())
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not save session", f"{path}\n\n{exc}")
            return False
        self._session_path = path
        self._saved_snapshot = self.session.snapshot()
        self._save_dir = str(path.parent)
        self._update_title()
        self.statusBar().showMessage(f"Session saved to {path}", 8000)
        return True

    def _ask_unsaved(self) -> str:
        """Ask what to do about unsaved work: 'save', 'discard' or 'cancel'."""
        box = QtWidgets.QMessageBox
        answer = box.question(
            self, "Unsaved work",
            "The processing, reference or cross peaks of this 2D spectrum have not been saved."
            "\n\nSave them to a session file first?",
            box.StandardButton.Save | box.StandardButton.Discard | box.StandardButton.Cancel,
            box.StandardButton.Save)
        return {box.StandardButton.Save: "save",
                box.StandardButton.Discard: "discard"}.get(answer, "cancel")

    def closeEvent(self, event):
        if self._is_dirty():
            choice = self._ask_unsaved()
            if choice == "cancel" or (choice == "save" and not self.save_session()):
                event.ignore()
                return
        event.accept()

    # ---- helpers ------------------------------------------------------------------------------

    def _busy(self):
        window = self

        class Busy:
            def __enter__(self):
                QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
                window.statusBar().showMessage("Processing...")
                return self

            def __exit__(self, *exc):
                QtWidgets.QApplication.restoreOverrideCursor()
                window.statusBar().clearMessage()
                return False

        return Busy()
