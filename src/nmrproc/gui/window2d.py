"""The 2D window: contour plot of a processed 2D data set, with 1D traces along the axes.

Opened from the main (1D) window when a 2D experiment folder is chosen, so the 1D window stays
free of 2D controls. Layout follows TopSpin: F2 across the top, F1 down the right-hand side
with chemical shift increasing downwards, F2 trace above the plot and F1 trace to its left.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.figure import Figure
from PySide6 import QtCore, QtGui, QtWidgets

from nmrproc import __version__
from nmrproc.gui.session2d import (
    LEVEL_FACTOR,
    SIZE_CHOICES,
    Session2D,
    reduce_for_display,
    wrap_angle,
)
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
REFERENCE_HINT = ("Reference mode: click on a cross peak (or diagonal peak) to use as the "
                  "reference.  (Esc to cancel)")


class Window2D(QtWidgets.QMainWindow):
    """A window showing one 2D data set. Raises if the folder cannot be loaded."""

    def __init__(self, path, parent=None):
        super().__init__(parent)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        self.session = Session2D()
        fid = self.session.load(path)
        self._spectrum = None
        self._contours = []
        self._reference_mode = False
        self._last_dir = str(Path(path).parent.parent)
        self._reprocess_timer = QtCore.QTimer(self, singleShot=True, interval=REPROCESS_DELAY_MS)
        self._reprocess_timer.timeout.connect(self.refresh)
        self._view_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._view_timer.timeout.connect(self._redraw_view)
        name = f"{Path(path).parent.name}/{Path(path).name}"
        self.setWindowTitle(f"nmrproc {__version__} - 2D: {name}")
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
        self._draw_contours()
        self.canvas.draw_idle()
        self.statusBar().showMessage("Move the mouse over the spectrum to read off shifts.")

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
        save_image = QtGui.QAction("Save &image...", self)
        save_image.triggered.connect(lambda _c=False: self.toolbar.save_figure())
        close = QtGui.QAction("&Close window", self)
        close.setShortcut(QtGui.QKeySequence.StandardKey.Close)
        close.triggered.connect(lambda _c=False: self.close())
        file_menu.addAction(save_image)
        file_menu.addSeparator()
        file_menu.addAction(close)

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
        self.toolbar = NavigationToolbar2QT(self.canvas, self)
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
        self.mode_label = QtWidgets.QLabel(REFERENCE_HINT)
        self.mode_label.setWordWrap(True)
        self.mode_label.setStyleSheet("background: #fff3c4; border: 1px solid #e0c36a; "
                                      "padding: 4px; font-weight: bold;")
        self.mode_label.hide()
        QtGui.QShortcut(QtGui.QKeySequence(QtCore.Qt.Key.Key_Escape), self,
                        activated=lambda: self._set_reference_mode(False))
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
        grid.addWidget(self.lp_check, 5, 0, 1, 3)
        grid.addWidget(self.sym_check, 6, 0, 1, 3)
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
        self.auto_phase_button = QtWidgets.QPushButton("Auto phase F2")
        self.auto_phase_button.clicked.connect(self._on_auto_phase)
        self.reset_phase_button = QtWidgets.QPushButton("Reset")
        self.reset_phase_button.clicked.connect(self._on_reset_phase)
        row.addWidget(self.auto_phase_button)
        row.addWidget(self.reset_phase_button)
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

        ref_box = QtWidgets.QGroupBox("Reference and view")
        v = QtWidgets.QVBoxLayout(ref_box)
        self.reference_button = QtWidgets.QPushButton("Set reference: click a peak")
        self.reference_button.setCheckable(True)
        self.reference_button.toggled.connect(self._set_reference_mode)
        self.clear_reference_button = QtWidgets.QPushButton("Clear reference")
        self.clear_reference_button.clicked.connect(self._on_clear_reference)
        self.reference_label = QtWidgets.QLabel("Not referenced.")
        self.reference_label.setWordWrap(True)
        self.full_view_button = QtWidgets.QPushButton("Show full spectrum")
        self.full_view_button.clicked.connect(lambda: self.refresh(reset_view=True))
        v.addWidget(self.reference_button)
        v.addWidget(self.clear_reference_button)
        v.addWidget(self.reference_label)
        v.addWidget(self.full_view_button)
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
        widgets = [self.lp_check, self.sym_check, *self.window_combos.values(),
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

    def _on_reset_phase(self):
        self.session.reset_phase()
        self._sync_controls()
        self.refresh()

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

    def _set_reference_mode(self, on):
        self._reference_mode = bool(on)
        self.reference_button.blockSignals(True)
        self.reference_button.setChecked(self._reference_mode)
        self.reference_button.blockSignals(False)
        self.mode_label.setVisible(self._reference_mode)
        if self._reference_mode and self.toolbar.mode:  # release zoom/pan so clicks reach us
            if "zoom" in str(self.toolbar.mode):
                self.toolbar.zoom()
            elif "pan" in str(self.toolbar.mode):
                self.toolbar.pan()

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
        self._set_reference_mode(False)
        if values is None:
            return False
        self.session.reference_to(peak_f2, values[0], peak_f1, values[1])
        self._update_reference_label()
        self.refresh(keep_view_shifted=True)
        return True

    def _on_clear_reference(self):
        old_f2, old_f1 = self.session.reference_f2, self.session.reference_f1
        self.session.clear_reference()
        self._update_reference_label()
        self._shift_view(-old_f2, -old_f1)
        self.refresh()

    def _update_reference_label(self):
        s = self.session
        if s.reference_f2 or s.reference_f1:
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
            return
        spec = self._spectrum
        i = int(np.argmin(np.abs(spec.ppm_f1 - event.ydata)))
        j = int(np.argmin(np.abs(spec.ppm_f2 - event.xdata)))
        top = float(np.abs(spec.data).max()) or 1.0
        self.statusBar().showMessage(
            f"F2 ({spec.f2.nucleus}): {event.xdata:.3f} ppm    F1 ({spec.f1.nucleus}): "
            f"{event.ydata:.3f} ppm    intensity: {100 * spec.data[i, j] / top:+.1f}% of tallest")

    def _on_press(self, event):
        if (self._reference_mode and event.inaxes is self.ax and event.button == 1
                and not self.toolbar.mode):
            self.reference_at(event.xdata, event.ydata)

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
        for dim, trace_ax in (("f2", self.ax_top), ("f1", self.ax_side)):
            for line in list(trace_ax.lines):
                line.remove()
            data = self.trace_data(dim)
            if data is None:
                continue
            ppm, values = data
            low, high = sorted(xlim if dim == "f2" else ylim)
            shown = (ppm >= low) & (ppm <= high)
            segment = values[shown] if shown.any() else values
            top = float(segment.max())
            bottom = min(float(segment.min()), 0.0)
            span = (top - bottom) or 1.0
            limits = (bottom - 0.05 * span, top + 0.05 * span)
            if dim == "f2":
                trace_ax.plot(ppm, values, color=TRACE_COLOUR, linewidth=0.7)
                trace_ax.set_ylim(*limits)
                trace_ax.set_xlim(xlim, emit=False)
            else:  # drawn sideways, peaks pointing left (towards the outside)
                trace_ax.plot(values, ppm, color=TRACE_COLOUR, linewidth=0.7)
                trace_ax.set_xlim(limits[1], limits[0])
                trace_ax.set_ylim(ylim, emit=False)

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
