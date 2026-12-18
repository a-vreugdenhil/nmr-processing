"""Main window: open a Bruker 1D data set, process it interactively and view the spectrum."""
from __future__ import annotations

import math
from pathlib import Path

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg
from matplotlib.figure import Figure
from PySide6 import QtCore, QtGui, QtWidgets

from nmrproc import APP_NAME, __version__
from nmrproc.coupling import analyse_multiplet, hz_per_point, nearest_line
from nmrproc.export import couplings_to_csv, integrals_to_csv, peaks_to_csv, spectrum_to_csv
from nmrproc.gui import support
from nmrproc.gui.session import COMMON_REFERENCES, ZERO_FILL_CHOICES, Session
from nmrproc.gui.sessionfile import (
    EXTENSION,
    SessionFileError,
    apply_session_data,
    read_session_file,
    resolve_data_path,
    save_session,
    session_dimensions,
)
from nmrproc.gui.toolbar import PlotToolbar
from nmrproc.gui.widgets import SliderSpin
from nmrproc.gui.windows import build_window_menu, registry
from nmrproc.integration import integral_curve
from nmrproc.io import dimensions
from nmrproc.jcamp import EXTENSIONS as _JCAMP_EXTENSIONS

MAX_PEAK_LABELS = 80  # label at most this many peaks in view, tallest first
MIN_LABEL_SPACING_PX = 12  # skip a label that would overlap a taller peak's label

WINDOW_CHOICES = (  # (menu text, session name)
    ("None", "none"),
    ("Exponential (line broadening)", "exponential"),
    ("Gaussian (resolution enhancement)", "gaussian"),
    ("Sine bell", "sine"),
    ("Squared sine bell", "qsine"),
)
BASELINE_METHOD_CHOICES = (  # (menu text, session name)
    ("Smooth curve", "smooth"),
    ("Polynomial", "polynomial"),
)
FLEXIBILITY_CHOICES_TEXT = (
    ("Stiff", "stiff"),
    ("Normal", "normal"),
    ("Flexible", "flexible"),
)
WINDOW_HELP = {
    "none": "No weighting: maximum resolution but the most noise and truncation ripples.",
    "exponential": "Smooths noise at the cost of wider peaks. The usual choice, especially for "
                   "weak signals such as 13C.",
    "gaussian": "Narrows peaks to separate overlapping multiplets, at the cost of more noise. "
                "Use a negative line broadening (about -1 Hz) and a Gaussian maximum around 0.1.",
    "sine": "Smooth rise and fall that suppresses truncation ripples. Common for 2D data.",
    "qsine": "Squared sine bell: like the sine bell with stronger suppression of ripples.",
}

MODE_NONE, MODE_PIVOT, MODE_REFERENCE, MODE_INTEGRATE = "none", "pivot", "reference", "integrate"
MODE_COUPLING, MODE_MULTIPLET = "coupling", "multiplet"
MODE_HINTS = {
    MODE_PIVOT: "Pivot mode: click the spectrum where first-order phase should pivot.  (Esc to cancel)",
    MODE_REFERENCE: "Reference mode: click on a peak to use as the reference.  (Esc to cancel)",
    MODE_INTEGRATE: "Integrate mode: drag across a peak to add a range; drag a range's edge to "
                    "adjust it; click inside a range to select it.  (Esc to finish)",
    MODE_COUPLING: "J mode: click the first line of the splitting you want to measure.  "
                   "(Esc to finish)",
    MODE_MULTIPLET: "Multiplet mode: drag across one whole multiplet to measure its lines and "
                    "couplings.  (Esc to finish)",
}
DRAG_MODES = (MODE_INTEGRATE, MODE_MULTIPLET)
EDGE_TOLERANCE_PX = 7  # how close (in screen pixels) a press must be to a range edge to grab it
CLICK_TOLERANCE_PX = 4  # a press-release closer than this is a click, not a drag
PEAK_CLICK_PX = 10  # how far from a peak (in screen pixels) a reference click may land
PIVOT_SHOW_MS = 2000  # the pivot line stays visible this long after the phase last changed


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self):
        super().__init__()
        self.session = Session()
        self._spectrum = None
        self._peaks = []
        self._line = None
        self._pivot_line = None
        self._peak_artists = []
        self._integral_artists = []
        self._coupling_artists = []
        self._multiplet_artists = []
        self._multiplet = None  # last multiplet analysis: (start_ppm, end_ppm, reference shift)
        self._first_line = None  # ppm of the first line clicked in J mode
        self._phasing = False  # True while the phase is being adjusted (shows the pivot line)
        self._mode = MODE_NONE
        self._drag = None  # state of an integral being drawn or an edge being dragged
        self._rubber = None  # temporary shading shown while drawing a new range
        self._experiment_name = "spectrum"
        self._last_dir = str(Path.home())  # where the 'open data' dialog starts
        self._save_dir = str(Path.home())  # where save and export dialogs start
        self._session_path = None  # the session file in use, if any
        self._saved_snapshot = None  # what the session looked like when last loaded or saved
        self._windows_2d = []  # open 2D windows (kept here so they are not garbage collected)
        self._image_options = None  # last choices in Export image (format, dpi, size)
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self.resize(1250, 760)
        self.setAcceptDrops(True)
        self._pivot_timer = QtCore.QTimer(self, singleShot=True, interval=PIVOT_SHOW_MS)
        self._pivot_timer.timeout.connect(self._end_phasing)
        # Zoom and pan set the y range just after the x range, overriding the height fit done in
        # the x-range callback; fitting again once they are finished makes the fit stick.
        self._fit_timer = QtCore.QTimer(self, singleShot=True, interval=0)
        self._fit_timer.timeout.connect(self._deferred_fit)
        self._build_menu()
        self._build_ui()
        self.statusBar().showMessage(
            "Open a Bruker or Varian experiment folder, or a JCAMP-DX file (File menu), to begin.")
        registry().register(self)

    # ---- construction ------------------------------------------------------------------

    def _build_menu(self):
        file_menu = self.menuBar().addMenu("&File")

        def action(text, handler, shortcut=None):
            item = QtGui.QAction(text, self)
            if shortcut is not None:
                item.setShortcut(shortcut)
            item.triggered.connect(lambda _checked=False: handler())
            return item

        self.open_action = action("&Open experiment folder...", self.open_dialog,
                                  QtGui.QKeySequence.StandardKey.Open)
        self.open_file_action = action("Open JCAMP-DX &file (.dx, .jdx)...",
                                       self.open_file_dialog)
        self.open_session_action = action("Open &session...", self.open_session_dialog,
                                          QtGui.QKeySequence("Ctrl+Shift+O"))
        self.save_action = action("&Save session", self.save_session,
                                  QtGui.QKeySequence.StandardKey.Save)
        self.save_as_action = action("Save session &as...", self.save_session_as,
                                     QtGui.QKeySequence("Ctrl+Shift+S"))
        self.export_spectrum_action = action("Export processed &spectrum (CSV)...",
                                             self.export_spectrum)
        self.export_peaks_action = action("Export &peak list (CSV)...", self.export_peaks)
        self.export_integrals_action = action("Export &integrals (CSV)...",
                                              self.export_integrals)
        self.export_couplings_action = action("Export &J couplings (CSV)...",
                                              self.export_couplings)
        self.export_image_action = action("Export &image (TIFF, PNG, PDF, SVG)...",
                                          self.export_image, QtGui.QKeySequence("Ctrl+E"))
        self.new_window_action = action("&New window", lambda: registry().new_window(near=self),
                                        QtGui.QKeySequence.StandardKey.New)
        self.close_window_action = action("&Close window", self.close,
                                          QtGui.QKeySequence.StandardKey.Close)
        quit_action = action("&Quit", lambda: registry().quit_all(),
                             QtGui.QKeySequence.StandardKey.Quit)
        quit_action.setMenuRole(QtGui.QAction.MenuRole.QuitRole)
        for item in (self.save_action, self.save_as_action, self.export_spectrum_action,
                     self.export_peaks_action, self.export_integrals_action,
                     self.export_couplings_action, self.export_image_action):
            item.setEnabled(False)
        file_menu.addAction(self.new_window_action)
        file_menu.addAction(self.open_action)
        file_menu.addAction(self.open_file_action)
        file_menu.addAction(self.open_session_action)
        file_menu.addSeparator()
        file_menu.addAction(self.save_action)
        file_menu.addAction(self.save_as_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_spectrum_action)
        file_menu.addAction(self.export_peaks_action)
        file_menu.addAction(self.export_integrals_action)
        file_menu.addAction(self.export_couplings_action)
        file_menu.addAction(self.export_image_action)
        file_menu.addSeparator()
        file_menu.addAction(self.close_window_action)
        file_menu.addAction(quit_action)

        build_window_menu(self)
        help_menu = self.menuBar().addMenu("&Help")
        self.report_action = action("&Report a problem...", self.report_problem)
        self.log_action = action("Show error &log folder", self.show_log_folder)
        self.about_action = action(f"&About {APP_NAME}", self.show_about)
        self.about_action.setMenuRole(QtGui.QAction.MenuRole.AboutRole)  # app menu on macOS
        help_menu.addAction(self.report_action)
        help_menu.addAction(self.log_action)
        help_menu.addSeparator()
        help_menu.addAction(self.about_action)

    # ---- help --------------------------------------------------------------------------

    def report_problem(self):
        """Open a new GitHub issue, with the version details copied for pasting in."""
        QtWidgets.QApplication.clipboard().setText(support.version_info())
        QtGui.QDesktopServices.openUrl(QtCore.QUrl(support.ISSUES_URL))
        self.statusBar().showMessage(
            "Opened the problem-report page in your browser. Version details are on the "
            "clipboard: paste them into the report.", 15000)

    def show_log_folder(self):
        folder = support.log_dir()
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(folder)))
        self.statusBar().showMessage(f"Error log folder: {folder}", 15000)

    def about_text(self) -> str:
        details = support.version_info().replace("\n", "<br>")
        return (f"<h3>{APP_NAME} {__version__}</h3>"
                "<p>Simple 1D and 2D NMR processing of Bruker data for students: an open-source, "
                "cross-platform alternative to SpinWorks.</p>"
                f"<p><a href='{support.HOMEPAGE_URL}'>{support.HOMEPAGE_URL}</a></p>"
                "<p>Copyright &copy; 2026 A. Vreugdenhil.</p>"
                f"<p>{APP_NAME} is free software: you can redistribute it and/or modify it under "
                "the terms of the GNU General Public License, version 3 or (at your option) "
                "any later version. It comes with ABSOLUTELY NO WARRANTY. See the "
                "<a href='https://www.gnu.org/licenses/gpl-3.0.html'>GNU GPL</a> or the "
                "LICENSE file that came with the program.</p>"
                "<p>This is a beta: please report problems with "
                "Help &gt; Report a problem.</p>"
                f"<p style='color:#555'>{details}</p>")

    def show_about(self):
        QtWidgets.QMessageBox.about(self, f"About {APP_NAME}", self.about_text())

    def _build_ui(self):
        central = QtWidgets.QWidget()
        layout = QtWidgets.QHBoxLayout(central)
        layout.addWidget(self._build_controls())
        layout.addLayout(self._build_plot(), 1)
        self.setCentralWidget(central)

    def _build_plot(self):
        self.figure = Figure(layout="constrained")
        self.ax = self.figure.add_subplot()
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.toolbar = PlotToolbar(self.canvas, self, self.reset_view)
        self._style_axes()
        self.ax.callbacks.connect("xlim_changed", self._on_xlim_changed)
        self.canvas.mpl_connect("motion_notify_event", self._on_motion)
        self.canvas.mpl_connect("button_press_event", self._on_press)
        self.canvas.mpl_connect("button_release_event", self._on_release)
        self.canvas.mpl_connect("resize_event", self._on_resize)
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
        tabs = QtWidgets.QTabWidget()
        tabs.setFixedWidth(395)
        tabs.addTab(self._scrollable(self._build_process_tab()), "Process")
        tabs.addTab(self._scrollable(self._build_analyze_tab()), "Analyze")
        self.tabs = tabs
        self._sync_controls()
        self._set_controls_enabled(False)
        return tabs

    @staticmethod
    def _scrollable(page):
        """Wrap a tab's contents in a scroll area so small screens scroll instead of squashing."""
        area = QtWidgets.QScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(page)
        return area

    def _build_process_tab(self):
        page = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(page)

        data_box = QtWidgets.QGroupBox("Data")
        v = QtWidgets.QVBoxLayout(data_box)
        self.open_button = QtWidgets.QPushButton("Open experiment folder...")
        self.open_button.clicked.connect(self.open_dialog)
        self.info_label = QtWidgets.QLabel("No data loaded")
        self.info_label.setWordWrap(True)
        v.addWidget(self.open_button)
        v.addWidget(self.info_label)
        col.addWidget(data_box)

        proc_box = QtWidgets.QGroupBox("Processing")
        proc_layout = QtWidgets.QVBoxLayout(proc_box)
        window_form = QtWidgets.QFormLayout()
        self.proc_form = QtWidgets.QFormLayout()
        self.window_combo = QtWidgets.QComboBox()
        for text, name in WINDOW_CHOICES:
            self.window_combo.addItem(text, name)
        self.window_combo.currentIndexChanged.connect(self._on_window)
        self.window_help = QtWidgets.QLabel("")
        self.window_help.setWordWrap(True)
        self.window_help.setStyleSheet("color: #555;")
        self.lb_spin = QtWidgets.QDoubleSpinBox()
        self.lb_spin.setDecimals(2)
        self.lb_spin.setSingleStep(0.1)
        self.lb_spin.setSuffix(" Hz")
        self.lb_spin.valueChanged.connect(self._on_lb)
        self.gb_spin = QtWidgets.QDoubleSpinBox()
        self.gb_spin.setRange(0.01, 1.0)
        self.gb_spin.setDecimals(2)
        self.gb_spin.setSingleStep(0.01)
        self.gb_spin.setToolTip("Position of the Gaussian maximum, as a fraction of the "
                                "acquisition time (0.01 to 1).")
        self.gb_spin.valueChanged.connect(self._on_gb)
        self.ssb_spin = QtWidgets.QDoubleSpinBox()
        self.ssb_spin.setRange(0.0, 16.0)
        self.ssb_spin.setDecimals(1)
        self.ssb_spin.setSingleStep(0.5)
        self.ssb_spin.setToolTip("Sine-bell start (TopSpin's SSB): 2 gives a cosine-like decay, "
                                 "larger values start nearer zero, 0 gives a pure sine.")
        self.ssb_spin.valueChanged.connect(self._on_ssb)
        self.zf_combo = QtWidgets.QComboBox()
        for factor in ZERO_FILL_CHOICES:
            self.zf_combo.addItem(f"x{factor}", factor)
        self.zf_combo.currentIndexChanged.connect(self._on_zero_fill)
        window_form.addRow("Window function", self.window_combo)
        self.proc_form.addRow("Line broadening", self.lb_spin)
        self.proc_form.addRow("Gaussian maximum (GB)", self.gb_spin)
        self.proc_form.addRow("Sine-bell offset (SSB)", self.ssb_spin)
        self.proc_form.addRow("Zero filling", self.zf_combo)
        proc_layout.addLayout(window_form)
        proc_layout.addWidget(self.window_help)
        proc_layout.addLayout(self.proc_form)
        col.addWidget(proc_box)

        phase_box = QtWidgets.QGroupBox("Phase")
        v = QtWidgets.QVBoxLayout(phase_box)
        self.p0_slider = SliderSpin("Zero order (at pivot)", -180.0, 180.0)
        self.p1_slider = SliderSpin("First order", -360.0, 360.0)
        self.p0_slider.valueChanged.connect(self._on_p0)
        self.p1_slider.valueChanged.connect(self._on_p1)
        for slider in (self.p0_slider, self.p1_slider):
            slider.slider.sliderPressed.connect(self._phase_touched)
            slider.slider.sliderReleased.connect(self._phase_touched)
        row = QtWidgets.QHBoxLayout()
        self.auto_phase_button = QtWidgets.QPushButton("Auto phase")
        self.flip_phase_button = QtWidgets.QPushButton("Flip 180°")
        self.flip_phase_button.setToolTip("Turn the spectrum upside down (zero order + 180°).")
        self.reset_phase_button = QtWidgets.QPushButton("Reset")
        self.auto_phase_button.clicked.connect(self._on_auto_phase)
        self.flip_phase_button.clicked.connect(self._on_flip_phase)
        self.reset_phase_button.clicked.connect(self._on_reset_phase)
        row.addWidget(self.auto_phase_button)
        row.addWidget(self.flip_phase_button)
        row.addWidget(self.reset_phase_button)
        self.mixed_sign_check = QtWidgets.QCheckBox("Mixed-sign peaks (JMOD, APT, DEPT)")
        self.mixed_sign_check.setToolTip(
            "Auto phase allows peaks to point down as well as up. Ticked automatically for\n"
            "JMOD, APT, DEPT and INEPT experiments. The strongest peaks are made mostly positive;\n"
            "use Flip 180° for the opposite convention.")
        self.mixed_sign_check.toggled.connect(self._on_mixed_sign)
        self.pivot_check = QtWidgets.QCheckBox("Click spectrum to set pivot")
        self.pivot_check.toggled.connect(lambda on: self._set_mode(MODE_PIVOT if on else MODE_NONE))
        self.phase_label = QtWidgets.QLabel("")
        self.phase_label.setWordWrap(True)
        v.addWidget(self.p0_slider)
        v.addWidget(self.p1_slider)
        v.addLayout(row)
        v.addWidget(self.mixed_sign_check)
        v.addWidget(self.pivot_check)
        v.addWidget(self.phase_label)
        col.addWidget(phase_box)

        base_box = QtWidgets.QGroupBox("Baseline")
        form = QtWidgets.QFormLayout(base_box)
        self.baseline_check = QtWidgets.QCheckBox("Correct baseline")
        self.baseline_check.toggled.connect(self._on_baseline)
        self.baseline_method_combo = QtWidgets.QComboBox()
        for text, name in BASELINE_METHOD_CHOICES:
            self.baseline_method_combo.addItem(text, name)
        self.baseline_method_combo.setToolTip(
            "Smooth curve: follows rolling baselines and broad background humps (e.g. 19F).\n"
            "Polynomial: one polynomial across the whole spectrum.")
        self.baseline_method_combo.currentIndexChanged.connect(self._on_baseline_method)
        self.flexibility_combo = QtWidgets.QComboBox()
        for text, name in FLEXIBILITY_CHOICES_TEXT:
            self.flexibility_combo.addItem(text, name)
        self.flexibility_combo.setToolTip(
            "How closely the smooth curve follows the baseline. Use Flexible for sharp bends\n"
            "in the baseline, Stiff if it starts to follow broad peaks.")
        self.flexibility_combo.currentIndexChanged.connect(self._on_baseline_flexibility)
        self.order_spin = QtWidgets.QSpinBox()
        self.order_spin.setRange(1, 12)
        self.order_spin.valueChanged.connect(self._on_baseline_order)
        self.flexibility_label = QtWidgets.QLabel("Flexibility")
        self.order_label = QtWidgets.QLabel("Polynomial order")
        form.addRow(self.baseline_check)
        form.addRow("Method", self.baseline_method_combo)
        form.addRow(self.flexibility_label, self.flexibility_combo)
        form.addRow(self.order_label, self.order_spin)
        col.addWidget(base_box)

        view_box = QtWidgets.QGroupBox("View")
        v = QtWidgets.QVBoxLayout(view_box)
        self.autofit_check = QtWidgets.QCheckBox("Fit height to visible region")
        self.autofit_check.setChecked(True)
        self.autofit_check.toggled.connect(self._on_autofit)
        self.reset_view_button = QtWidgets.QPushButton("Show full spectrum")
        self.reset_view_button.clicked.connect(self.reset_view)
        v.addWidget(self.autofit_check)
        v.addWidget(self.reset_view_button)
        col.addWidget(view_box)

        col.addStretch(1)
        return page

    def _build_analyze_tab(self):
        page = QtWidgets.QWidget()
        col = QtWidgets.QVBoxLayout(page)

        ref_box = QtWidgets.QGroupBox("Chemical-shift reference")
        v = QtWidgets.QVBoxLayout(ref_box)
        row = QtWidgets.QHBoxLayout()
        self.reference_button = QtWidgets.QPushButton("Set reference: click a peak")
        self.reference_button.setCheckable(True)
        self.reference_button.toggled.connect(
            lambda on: self._set_mode(MODE_REFERENCE if on else MODE_NONE))
        self.clear_reference_button = QtWidgets.QPushButton("Clear")
        self.clear_reference_button.clicked.connect(self._on_clear_reference)
        row.addWidget(self.reference_button, 1)
        row.addWidget(self.clear_reference_button)
        self.reference_label = QtWidgets.QLabel("")
        self.reference_label.setWordWrap(True)
        v.addLayout(row)
        v.addWidget(self.reference_label)
        col.addWidget(ref_box)

        peak_box = QtWidgets.QGroupBox("Peaks")
        form = QtWidgets.QFormLayout(peak_box)
        self.peaks_check = QtWidgets.QCheckBox("Show peak labels")
        self.peaks_check.toggled.connect(self._on_show_peaks)
        self.snr_spin = QtWidgets.QDoubleSpinBox()
        self.snr_spin.setRange(1.0, 1000.0)
        self.snr_spin.setDecimals(1)
        self.snr_spin.valueChanged.connect(self._on_snr)
        form.addRow(self.peaks_check)
        form.addRow("Signal-to-noise threshold", self.snr_spin)
        col.addWidget(peak_box)

        int_box = QtWidgets.QGroupBox("Integrals")
        v = QtWidgets.QVBoxLayout(int_box)
        self.integrate_button = QtWidgets.QPushButton("Draw integrals: drag across a peak")
        self.integrate_button.setCheckable(True)
        self.integrate_button.toggled.connect(
            lambda on: self._set_mode(MODE_INTEGRATE if on else MODE_NONE))
        row = QtWidgets.QHBoxLayout()
        self.suggest_button = QtWidgets.QPushButton("Suggest ranges")
        self.suggest_button.clicked.connect(self._on_suggest_ranges)
        self.clear_ranges_button = QtWidgets.QPushButton("Clear all")
        self.clear_ranges_button.clicked.connect(self._on_clear_ranges)
        row.addWidget(self.suggest_button)
        row.addWidget(self.clear_ranges_button)
        int_form = QtWidgets.QFormLayout()
        self.integrals_check = QtWidgets.QCheckBox("Show integrals")
        self.integrals_check.toggled.connect(self._on_show_integrals)
        self.integral_snr_spin = QtWidgets.QDoubleSpinBox()
        self.integral_snr_spin.setRange(1.0, 1000.0)
        self.integral_snr_spin.setDecimals(1)
        self.integral_snr_spin.setToolTip(
            "How far above the noise a signal must rise for 'Suggest ranges' to integrate it. "
            "Raise it to skip small impurity and noise peaks.")
        self.integral_snr_spin.valueChanged.connect(self._on_integral_snr)
        int_form.addRow(self.integrals_check)
        int_form.addRow("Suggest: signal-to-noise threshold", self.integral_snr_spin)
        self.integral_table = QtWidgets.QTableWidget(0, 3)
        self.integral_table.setHorizontalHeaderLabels(["From (ppm)", "To (ppm)", "Value"])
        self.integral_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.integral_table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.integral_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.integral_table.horizontalHeader().setStretchLastSection(True)
        self.integral_table.verticalHeader().setVisible(False)
        self.integral_table.setMinimumHeight(170)
        self.integral_table.itemSelectionChanged.connect(self._on_integral_selection)
        row2 = QtWidgets.QHBoxLayout()
        self.ref_value_spin = QtWidgets.QDoubleSpinBox()
        self.ref_value_spin.setRange(0.01, 10000.0)
        self.ref_value_spin.setDecimals(2)
        self.ref_value_spin.setValue(1.0)
        self.ref_value_spin.setToolTip("The value the reference integral is set to, e.g. 3.00 "
                                       "for a CH3 group.")
        self.set_ref_integral_button = QtWidgets.QPushButton("Set selected to this value")
        self.set_ref_integral_button.clicked.connect(self._on_set_reference_integral)
        row2.addWidget(self.ref_value_spin)
        row2.addWidget(self.set_ref_integral_button, 1)
        self.delete_range_button = QtWidgets.QPushButton("Delete selected")
        self.delete_range_button.clicked.connect(self._on_delete_range)
        v.addLayout(int_form)
        v.addWidget(self.integrate_button)
        v.addLayout(row)
        v.addWidget(self.integral_table)
        v.addLayout(row2)
        v.addWidget(self.delete_range_button)
        col.addWidget(int_box)
        col.addWidget(self._build_coupling_box())

        col.addStretch(1)
        return page

    def _build_coupling_box(self):
        box = QtWidgets.QGroupBox("J coupling")
        v = QtWidgets.QVBoxLayout(box)
        self.couplings_check = QtWidgets.QCheckBox("Show J values on spectrum")
        self.couplings_check.toggled.connect(self._on_show_couplings)
        self.coupling_button = QtWidgets.QPushButton("Measure J: click two lines")
        self.coupling_button.setCheckable(True)
        self.coupling_button.setToolTip("Click one line of a multiplet, then another: the "
                                        "spacing between them is recorded in Hz.")
        self.coupling_button.toggled.connect(
            lambda on: self._set_mode(MODE_COUPLING if on else MODE_NONE))
        self.multiplet_button = QtWidgets.QPushButton("Analyse multiplet: drag across it")
        self.multiplet_button.setCheckable(True)
        self.multiplet_button.setToolTip("Drag across one multiplet: its lines are found, the "
                                         "spacings measured and simple patterns (d, t, q, dd, "
                                         "...) recognised.")
        self.multiplet_button.toggled.connect(
            lambda on: self._set_mode(MODE_MULTIPLET if on else MODE_NONE))
        self.coupling_table = QtWidgets.QTableWidget(0, 3)
        self.coupling_table.setHorizontalHeaderLabels(["Line 1 (ppm)", "Line 2 (ppm)", "J (Hz)"])
        self.coupling_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.coupling_table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.coupling_table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.coupling_table.horizontalHeader().setStretchLastSection(True)
        self.coupling_table.verticalHeader().setVisible(False)
        self.coupling_table.setMinimumHeight(120)
        self.coupling_table.itemSelectionChanged.connect(self._on_coupling_selection)
        row = QtWidgets.QHBoxLayout()
        self.delete_coupling_button = QtWidgets.QPushButton("Delete selected")
        self.delete_coupling_button.clicked.connect(self._on_delete_coupling)
        self.clear_couplings_button = QtWidgets.QPushButton("Clear all")
        self.clear_couplings_button.clicked.connect(self._on_clear_couplings)
        row.addWidget(self.delete_coupling_button)
        row.addWidget(self.clear_couplings_button)
        self.multiplet_label = QtWidgets.QLabel("")
        self.multiplet_label.setWordWrap(True)
        self.multiplet_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        self.resolution_label = QtWidgets.QLabel("")
        self.resolution_label.setWordWrap(True)
        self.resolution_label.setStyleSheet("color: #555;")
        v.addWidget(self.couplings_check)
        v.addWidget(self.coupling_button)
        v.addWidget(self.coupling_table)
        v.addLayout(row)
        v.addWidget(self.multiplet_button)
        v.addWidget(self.multiplet_label)
        v.addWidget(self.resolution_label)
        return box

    def _style_axes(self):
        self.ax.set_yticks([])
        for side in ("left", "right", "top"):
            self.ax.spines[side].set_visible(False)
        self.ax.set_xlabel("Chemical shift (ppm)")

    # ---- loading -----------------------------------------------------------------------

    def open_dialog(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Choose an experiment folder (Bruker: contains 'acqus'; Varian: a .fid folder)",
            self._last_dir
        )
        if not path:
            return
        if self._is_2d(path):
            self.open_2d(path)  # opens its own window: the 1D work is untouched
        elif self._confirm_discard():
            self.load_path(path)

    def open_file_dialog(self):
        """Open a JCAMP-DX file: an FID or a processed spectrum (e.g. from a benchtop NMR)."""
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open a JCAMP-DX file", self._last_dir,
            "JCAMP-DX files (*.dx *.jdx *.jcamp *.DX *.JDX);;All files (*)")
        if path and self._confirm_discard():
            self.load_path(path)

    @staticmethod
    def _is_2d(path) -> bool:
        try:
            return dimensions(path) == 2
        except (OSError, ValueError):
            return False

    def open_2d(self, path) -> bool:
        """Open a 2D experiment folder in a new 2D window; False (after telling the user) if
        that fails."""
        from nmrproc.gui.window2d import Window2D

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            window = Window2D(path)
        except Exception as exc:  # noqa: BLE001 - any read problem is shown to the user
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.critical(
                self, "Could not open 2D data",
                f"{path}\n\n{exc}\n\nThis 2D data set could not be processed. COSY "
                "(magnitude), HSQC (echo-antiecho), NOESY and ROESY (States, States-TPPI) are "
                "supported, from Bruker and Varian spectrometers.")
            return False
        QtWidgets.QApplication.restoreOverrideCursor()
        self._windows_2d.append(window)
        window.destroyed.connect(lambda _obj=None, w=window: self._forget_2d(w))
        registry().register(window, own=True)  # stays open if this 1D window is closed
        self._last_dir = str(Path(path).parent)
        window.show()
        window.raise_()
        return True

    def _forget_2d(self, window):
        if window in self._windows_2d:
            self._windows_2d.remove(window)

    def load_path(self, path) -> bool:
        """Load an experiment folder; returns False (after telling the user) if that fails.

        2D folders open in a separate 2D window instead.
        """
        if self._is_2d(path):
            return self.open_2d(path)
        try:
            fid = self.session.load(path)
        except Exception as exc:  # noqa: BLE001 - any read problem is shown to the user
            QtWidgets.QMessageBox.critical(
                self,
                "Could not open data",
                f"{path}\n\n{exc}\n\nPlease choose a Bruker experiment folder (the numbered "
                "one that directly contains 'acqus' and 'fid' or 'ser'), a Varian experiment "
                "folder (ending in .fid, containing 'procpar' and 'fid'), or a JCAMP-DX file "
                "(.dx, .jdx).",
            )
            return False
        self._last_dir = str(Path(path).parent)
        self._experiment_name = (Path(path).stem if Path(path).is_file() else
                                 Path(path).parent.name or Path(path).name)
        title = fid.title.splitlines()[0] if fid.title else ""
        self.info_label.setText(
            f"{title}\n{fid.nucleus}, {fid.bf_mhz:.2f} MHz, "
            f"{fid.sw_hz / fid.bf_mhz:.1f} ppm wide, {len(fid.data)} complex points".strip()
        )
        self.ax.set_xlabel(f"Chemical shift, {fid.nucleus} (ppm)" if fid.nucleus else
                           "Chemical shift (ppm)")
        self._set_mode(MODE_NONE)
        self._set_controls_enabled(True)
        self._sync_controls()
        self._session_path = None
        self._saved_snapshot = self.session.snapshot()  # a freshly opened data set is not "work"
        self.refresh(reset_view=True)
        self.statusBar().showMessage(f"Loaded {path}")
        return True

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if not urls:
            return
        dropped = urls[0].toLocalFile()
        if self._is_2d(dropped):
            self.open_2d(dropped)
            return
        if dropped.lower().endswith(EXTENSION) and self._is_2d_session(dropped):
            self.open_session(dropped)
            return
        if not self._confirm_discard():
            return
        if dropped.lower().endswith(EXTENSION):
            self.open_session(dropped)
        else:
            self.load_path(dropped)

    # ---- drawing -----------------------------------------------------------------------

    def refresh(self, reset_view: bool = False):
        """Recompute the spectrum from the current settings and redraw."""
        if not self.session.loaded:
            return
        spec = self.session.spectrum()
        self._spectrum = spec
        self._peaks = self.session.peaks(spec)
        if self._line is None:
            (self._line,) = self.ax.plot(spec.ppm, spec.real, color="black", linewidth=0.8)
        else:
            self._line.set_data(spec.ppm, spec.real)
        if reset_view:
            self.ax.set_xlim(spec.ppm[0], spec.ppm[-1])  # descending: high ppm on the left
        if reset_view or self.autofit_check.isChecked():
            self._fit_height()
        self._update_pivot_marker()
        self._draw_peaks()
        self._refresh_integrals()
        self._refresh_couplings()
        self._draw_multiplet()
        self._update_phase_label()
        self._update_reference_label()
        self._update_title()
        self.canvas.draw_idle()

    def reset_view(self):
        if self._spectrum is not None:
            self.ax.set_xlim(self._spectrum.ppm[0], self._spectrum.ppm[-1])
            self._fit_height()
            self._redraw_height_dependent()
            self.canvas.draw_idle()

    def _redraw_height_dependent(self):
        """Redraw the overlays whose size or position follows the plot's height."""
        self._draw_integrals()
        self._draw_couplings()

    def _fit_height(self):
        spec = self._spectrum
        if spec is None:
            return
        lo, hi = sorted(self.ax.get_xlim())
        visible = (spec.ppm >= lo) & (spec.ppm <= hi)
        if not visible.any():
            return
        segment = spec.real[visible]
        top, bottom = float(segment.max()), float(segment.min())
        span = (top - bottom) or 1.0
        # Headroom for labels: above the spectrum, and below it too when peaks can point down.
        below = 0.25 if self.session.settings.mixed_sign and bottom < 0 else 0.05
        self.ax.set_ylim(bottom - below * span, top + 0.25 * span)

    def _draw_peaks(self):
        for artist in self._peak_artists:
            artist.remove()
        self._peak_artists = []
        lo, hi = sorted(self.ax.get_xlim())
        in_view = [p for p in self._peaks if lo <= p.ppm <= hi]
        in_view.sort(key=lambda p: -abs(p.height))
        placed = []  # screen x positions of labels already drawn, so labels never overlap
        for p in in_view:
            x_px = self.ax.transData.transform((p.ppm, 0.0))[0]
            if any(abs(x_px - other) < MIN_LABEL_SPACING_PX for other in placed):
                continue
            placed.append(x_px)
            down = p.height < 0  # negative peaks (JMOD, DEPT) are labelled underneath
            self._peak_artists.append(
                self.ax.annotate(
                    f"{p.ppm:.3f}", xy=(p.ppm, p.height), xytext=(0, -4 if down else 4),
                    textcoords="offset points", rotation=90, ha="center",
                    va="top" if down else "bottom", fontsize=7,
                )
            )
            if len(placed) >= MAX_PEAK_LABELS:
                break

    def _draw_integrals(self):
        """Shade each integration range, draw its running integral and label its value."""
        for artist in self._integral_artists:
            artist.remove()
        self._integral_artists = []
        spec = self._spectrum
        if spec is None or not self.session.regions:
            return
        show_curves = self.session.settings.show_integrals
        show_ranges = self._mode == MODE_INTEGRATE  # the shaded boxes are for drawing ranges
        if not (show_curves or show_ranges):
            return
        integrals = self.session.integrals(spec)
        biggest = max(abs(i.area) for i in integrals)
        if biggest == 0:
            return
        bottom, top = self.ax.get_ylim()
        height = top - bottom
        scale = 0.30 * height / biggest  # the largest integral rises 30 % of the plot height
        base = bottom + 0.06 * height
        selected = self._selected_row()
        for index, (region, integral) in enumerate(zip(self.session.regions, integrals)):
            ppm, cumulative = integral_curve(spec, region.start_ppm, region.end_ppm)
            if len(ppm) == 0:
                continue
            chosen = index == selected
            if show_ranges:
                self._integral_artists.append(self.ax.axvspan(
                    region.start_ppm, region.end_ppm, color="tab:blue",
                    alpha=0.22 if chosen else 0.07, linewidth=0))
            if show_curves:
                (curve,) = self.ax.plot(ppm, base + scale * cumulative, color="tab:red",
                                        linewidth=1.6 if chosen else 1.0)
                label = self.ax.annotate(
                    f"{integral.value:.2f}",
                    xy=(float(ppm.mean()), base + scale * cumulative[-1]),
                    xytext=(0, 4), textcoords="offset points", ha="center", va="bottom",
                    color="tab:red", fontsize=9,
                )
                self._integral_artists += [curve, label]

    def _update_pivot_marker(self):
        spec = self._spectrum
        x = float(spec.ppm[round(self.session.settings.pivot * (len(spec.ppm) - 1))])
        if self._pivot_line is None:
            self._pivot_line = self.ax.axvline(x, color="tab:red", linestyle=":", linewidth=1)
        else:
            self._pivot_line.set_xdata([x, x])
        self._pivot_line.set_visible(self._mode == MODE_PIVOT or self._phasing)

    def _phase_touched(self):
        """The phase is being adjusted: show the pivot line until it has been left alone."""
        self._phasing = True
        self._pivot_timer.start()  # restarts the countdown
        if self._pivot_line is not None and not self._pivot_line.get_visible():
            self._pivot_line.set_visible(True)
            self.canvas.draw_idle()

    def _end_phasing(self):
        if any(s.slider.isSliderDown() for s in (self.p0_slider, self.p1_slider)):
            self._pivot_timer.start()  # still holding a slider
            return
        self._phasing = False
        if self._spectrum is not None:
            self._update_pivot_marker()
            self.canvas.draw_idle()

    def _update_phase_label(self):
        p0, p1 = self.session.topspin_phase()
        self.phase_label.setText(f"TopSpin-style values: PHC0 = {p0:.1f}°, PHC1 = {p1:.1f}°")

    def _update_reference_label(self):
        shift = self.session.settings.reference_shift
        if shift and abs(shift - self.session.topspin_reference) < 1e-9:
            self.reference_label.setText(f"Referenced as in TopSpin (axis shifted by "
                                         f"{shift:+.4f} ppm). Clear to remove it.")
        elif shift:
            self.reference_label.setText(f"Axis shifted by {shift:+.4f} ppm.")
        else:
            self.reference_label.setText("Not referenced: 0 ppm is the spectrometer's base "
                                         "frequency.")

    # ---- integration table -------------------------------------------------------------

    def _selected_row(self):
        rows = self.integral_table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _update_integral_table(self):
        spec = self._spectrum
        integrals = self.session.integrals(spec) if spec is not None else []
        keep = self._selected_row()
        regions = self.session.regions
        has_reference = any(r.reference for r in regions)
        table = self.integral_table
        table.blockSignals(True)
        table.setRowCount(len(integrals))
        for row, (integral, region) in enumerate(zip(integrals, regions)):
            is_reference = region.reference or (row == 0 and not has_reference)
            cells = (f"{integral.start_ppm:.3f}", f"{integral.end_ppm:.3f}",
                     f"{integral.value:.2f}" + ("  (ref)" if is_reference else ""))
            for column, text in enumerate(cells):
                table.setItem(row, column, QtWidgets.QTableWidgetItem(text))
        if keep is not None and keep < len(integrals):
            table.selectRow(keep)
        table.blockSignals(False)

    def _refresh_integrals(self):
        self._update_integral_table()
        self._draw_integrals()

    def _on_integral_selection(self):
        self._draw_integrals()
        self.canvas.draw_idle()

    def _on_suggest_ranges(self):
        if self._spectrum is not None:
            self.session.auto_regions(self._spectrum)
            self._refresh_integrals()
            self.canvas.draw_idle()

    def _on_clear_ranges(self):
        self.session.clear_regions()
        self._refresh_integrals()
        self.canvas.draw_idle()

    def _on_delete_range(self):
        row = self._selected_row()
        if row is not None:
            self.session.remove_region(row)
            self._refresh_integrals()
            self.canvas.draw_idle()

    def _on_set_reference_integral(self):
        row = self._selected_row()
        if row is None:
            self.statusBar().showMessage("Select a row in the integral table first.")
            return
        self.session.set_reference_region(row, self.ref_value_spin.value())
        self._refresh_integrals()
        self.canvas.draw_idle()

    # ---- J couplings and multiplets ----------------------------------------------------

    def _selected_coupling(self):
        rows = self.coupling_table.selectionModel().selectedRows()
        return rows[0].row() if rows else None

    def _update_coupling_table(self):
        keep = self._selected_coupling()
        couplings = self.session.couplings if self.session.loaded else []
        table = self.coupling_table
        table.blockSignals(True)
        table.setRowCount(len(couplings))
        for row, coupling in enumerate(couplings):
            cells = (f"{coupling.ppm_a:.4f}", f"{coupling.ppm_b:.4f}",
                     f"{self.session.coupling_hz(coupling):.2f}")
            for column, text in enumerate(cells):
                table.setItem(row, column, QtWidgets.QTableWidgetItem(text))
        if keep is not None and keep < len(couplings):
            table.selectRow(keep)
        table.blockSignals(False)
        if self._spectrum is not None:
            self.resolution_label.setText(
                f"Digital resolution: {hz_per_point(self._spectrum):.3f} Hz per point. Line "
                "positions are interpolated between points; more zero filling gives finer "
                "points.")

    def _height_at(self, ppm):
        spec = self._spectrum
        return float(abs(spec.real[abs(spec.ppm - ppm).argmin()]))

    def _draw_couplings(self):
        """A double arrow between the two lines of each measured splitting, labelled in Hz."""
        for artist in self._coupling_artists:
            artist.remove()
        self._coupling_artists = []
        if self._spectrum is None:
            return
        if self._first_line is not None:  # first line of a measurement in progress
            (marker,) = self.ax.plot([self._first_line], [self._height_at(self._first_line)],
                                     marker="v", color="tab:green", markersize=8,
                                     linestyle="none")
            self._coupling_artists.append(marker)
        if not self.session.settings.show_couplings:
            return
        selected = self._selected_coupling()
        for index, coupling in enumerate(self.session.couplings):
            # Half-way up the smaller line: inside the multiplet, clear of the peak labels.
            y = 0.5 * min(self._height_at(coupling.ppm_a), self._height_at(coupling.ppm_b))
            width = 1.8 if index == selected else 1.0
            arrow = self.ax.annotate(
                "", xy=(coupling.ppm_a, y), xytext=(coupling.ppm_b, y),
                arrowprops={"arrowstyle": "<->", "color": "tab:green", "linewidth": width,
                            "shrinkA": 0, "shrinkB": 0})
            label = self.ax.annotate(
                f"{self.session.coupling_hz(coupling):.1f} Hz",
                xy=(0.5 * (coupling.ppm_a + coupling.ppm_b), y), xytext=(0, 3),
                textcoords="offset points", ha="center", va="bottom", color="tab:green",
                fontsize=8, fontweight="bold" if index == selected else "normal",
                bbox={"boxstyle": "round,pad=0.15", "facecolor": "white", "edgecolor": "none",
                      "alpha": 0.85})
            self._coupling_artists += [arrow, label]

    def _refresh_couplings(self):
        self._update_coupling_table()
        self._draw_couplings()

    def _on_coupling_selection(self):
        self._draw_couplings()
        self.canvas.draw_idle()

    def _on_delete_coupling(self):
        row = self._selected_coupling()
        if row is not None:
            self.session.remove_coupling(row)
            self._refresh_couplings()
            self._update_title()
            self.canvas.draw_idle()

    def _on_clear_couplings(self):
        self.session.clear_couplings()
        self._refresh_couplings()
        self._update_title()
        self.canvas.draw_idle()

    def _on_show_couplings(self, checked):
        self.session.settings.show_couplings = checked
        self._draw_couplings()
        self.canvas.draw_idle()

    def _click_window_ppm(self):
        """How far (in ppm) from a line a click may land and still pick it."""
        x_low, x_high = sorted(self.ax.get_xlim())
        ppm_per_px = (x_high - x_low) / (self.ax.bbox.width or 1.0)
        spacing = abs(float(self._spectrum.ppm[1] - self._spectrum.ppm[0]))
        return max(PEAK_CLICK_PX * self.canvas.devicePixelRatioF() * ppm_per_px, 3 * spacing)

    def _coupling_click(self, ppm):
        line = nearest_line(self._spectrum, ppm, self._click_window_ppm())
        if line is None:
            self._show_banner("No line found at that spot. Click right on top of a line, or zoom "
                              "in first (then switch the zoom tool off again).  (Esc to finish)")
            return
        if self._first_line is None:
            self._first_line = line.ppm
            self._show_banner(f"Line 1 at {line.ppm:.4f} ppm. Now click the second line.  "
                              "(Esc to finish)")
        else:
            first, self._first_line = self._first_line, None
            coupling = self.session.add_coupling(first, line.ppm)
            if coupling is None:
                self._first_line = first
                self._show_banner("That is the same line. Click a different line.  "
                                  "(Esc to finish)")
                return
            hz = self.session.coupling_hz(coupling)
            self._refresh_couplings()
            self.coupling_table.selectRow(self.session.couplings.index(coupling))
            self._update_title()
            self._show_banner(f"J = {hz:.2f} Hz between {coupling.ppm_a:.4f} and "
                              f"{coupling.ppm_b:.4f} ppm. Click another pair of lines, or press "
                              "Esc to finish.")
        self._draw_couplings()
        self.canvas.draw_idle()

    def _analyse_multiplet(self, ppm_a, ppm_b):
        self._multiplet = (ppm_a, ppm_b, self.session.settings.reference_shift)
        self._draw_multiplet()
        self._show_banner(MODE_HINTS[MODE_MULTIPLET])

    def _draw_multiplet(self):
        """Mark the lines of the last analysed multiplet (re-measured after processing changes)."""
        for artist in self._multiplet_artists:
            artist.remove()
        self._multiplet_artists = []
        if self._multiplet is None or self._spectrum is None:
            return
        ppm_a, ppm_b, shift = self._multiplet
        moved = self.session.settings.reference_shift - shift  # the axis was re-referenced since
        result = analyse_multiplet(self._spectrum, ppm_a + moved, ppm_b + moved)
        self.multiplet_label.setText(result.describe())
        if result.lines:
            (marks,) = self.ax.plot([p.ppm for p in result.lines],
                                    [p.height for p in result.lines], marker="v",
                                    color="tab:purple", markersize=6, linestyle="none")
            self._multiplet_artists.append(marks)

    def export_couplings(self, path=None) -> bool:
        if self._spectrum is None:
            return False
        if not self.session.couplings:
            self.statusBar().showMessage("There are no J couplings to export yet.")
            return False
        return self._export(
            lambda p: couplings_to_csv(p, self.session.couplings, self.session.fid.bf_mhz),
            path, "Export J couplings", "couplings", "the J couplings")

    # ---- saving, exporting and sessions ------------------------------------------------

    def _is_dirty(self) -> bool:
        """True if the processing, reference or integrals differ from the last save or load."""
        return (self.session.loaded and self._saved_snapshot is not None
                and self.session.snapshot() != self._saved_snapshot)

    def _update_title(self):
        if not self.session.loaded:
            self.setWindowTitle(f"{APP_NAME} {__version__}")
            return
        label = self._session_path.name if self._session_path else self._experiment_name
        self.setWindowTitle(f"{APP_NAME} {__version__} - {label}"
                            + (" *" if self._is_dirty() else ""))

    def _ask_unsaved(self) -> str:
        """Ask what to do about unsaved work: returns 'save', 'discard' or 'cancel'."""
        box = QtWidgets.QMessageBox
        answer = box.question(
            self, "Unsaved work",
            "Your processing settings and integrals have not been saved.\n\n"
            "Save them to a session file first?",
            box.StandardButton.Save | box.StandardButton.Discard | box.StandardButton.Cancel,
            box.StandardButton.Save)
        return {box.StandardButton.Save: "save",
                box.StandardButton.Discard: "discard"}.get(answer, "cancel")

    def _confirm_discard(self) -> bool:
        """True if it is fine to replace or close the current work (asking if it is unsaved)."""
        if not self._is_dirty():
            return True
        choice = self._ask_unsaved()
        if choice == "save":
            return self.save_session()
        return choice == "discard"

    def closeEvent(self, event):
        if self._confirm_discard():
            event.accept()
            registry().forget(self)
        else:
            event.ignore()

    def _ask_save_path(self, title, default_name, file_filter):
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, title, str(Path(self._save_dir) / default_name), file_filter)
        if path:
            self._save_dir = str(Path(path).parent)
        return path

    def save_session(self, path=None) -> bool:
        """Save to the session file in use (or ask for one). Returns True if it was saved."""
        if not self.session.loaded:
            return False
        path = path or self._session_path
        if path is None:
            return self.save_session_as()
        return self._write_session(Path(path))

    def save_session_as(self, path=None) -> bool:
        if not self.session.loaded:
            return False
        path = path or self._ask_save_path("Save session", f"{self._experiment_name}{EXTENSION}",
                                           f"{APP_NAME} sessions (*{EXTENSION})")
        if not path:
            return False
        path = Path(path)
        if path.suffix.lower() != EXTENSION:
            path = path.with_name(path.name + EXTENSION)
        return self._write_session(path)

    def _write_session(self, path: Path) -> bool:
        left, right = self.ax.get_xlim()
        try:
            save_session(self.session, path, view={"xlim": [float(left), float(right)]})
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not save session", f"{path}\n\n{exc}")
            return False
        self._session_path = path
        self._saved_snapshot = self.session.snapshot()
        self._save_dir = str(path.parent)
        self._update_title()
        self.statusBar().showMessage(f"Saved session to {path}")
        return True

    def open_session_dialog(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open session", self._save_dir, f"{APP_NAME} sessions (*{EXTENSION})")
        if not path:
            return
        if self._is_2d_session(path):
            self.open_session(path)  # opens a 2D window: the 1D work is untouched
        elif self._confirm_discard():
            self.open_session(path)

    @staticmethod
    def _is_2d_session(path) -> bool:
        try:
            return session_dimensions(read_session_file(path)) == 2
        except SessionFileError:
            return False

    def open_session_2d(self, path, data) -> bool:
        """Open a 2D session file in a new 2D window."""
        data_path = resolve_data_path(data, path) or self._ask_locate_data(data.get("data_path"))
        if data_path is None:
            return False
        from nmrproc.gui.window2d import Window2D

        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.CursorShape.WaitCursor)
        try:
            window = Window2D(data_path, session_data=data, session_path=path)
        except Exception as exc:  # noqa: BLE001 - any problem is shown to the user
            QtWidgets.QApplication.restoreOverrideCursor()
            QtWidgets.QMessageBox.critical(self, "Could not open session", f"{path}\n\n{exc}")
            return False
        QtWidgets.QApplication.restoreOverrideCursor()
        self._windows_2d.append(window)
        window.destroyed.connect(lambda _obj=None, w=window: self._forget_2d(w))
        registry().register(window, own=True)
        self._save_dir = str(Path(path).parent)
        window.show()
        window.raise_()
        return True

    def _ask_locate_data(self, missing) -> str | None:
        """The session's data folder (or JCAMP-DX file) was not found: let the user point to it."""
        if str(missing or "").lower().endswith(_JCAMP_EXTENSIONS):
            QtWidgets.QMessageBox.information(
                self, "Data file not found",
                f"The data file this session used could not be found:\n{missing}\n\n"
                "Please choose the JCAMP-DX file.")
            path, _ = QtWidgets.QFileDialog.getOpenFileName(
                self, "Locate the JCAMP-DX file", self._last_dir,
                "JCAMP-DX files (*.dx *.jdx *.jcamp *.DX *.JDX);;All files (*)")
            return path or None
        QtWidgets.QMessageBox.information(
            self, "Data folder not found",
            f"The data folder this session used could not be found:\n{missing}\n\n"
            "Please choose the experiment folder (Bruker: the one containing 'acqus' and 'fid' "
            "or 'ser'; Varian: the .fid folder).")
        path = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Locate the experiment folder", self._last_dir)
        return path or None

    def open_session(self, path) -> bool:
        """Reopen a saved session: load its data and restore its settings and integrals.

        The file is checked against a scratch copy first, so a bad file never disturbs the work
        that is currently open.
        """
        path = Path(path)
        try:
            data = read_session_file(path)
        except SessionFileError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not open session", f"{path}\n\n{exc}")
            return False
        if session_dimensions(data) == 2:
            return self.open_session_2d(path, data)
        data_path = resolve_data_path(data, path) or self._ask_locate_data(data.get("data_path"))
        if data_path is None:
            return False
        try:
            probe = Session()
            probe.load(data_path)
            apply_session_data(probe, data)
        except SessionFileError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not open session", f"{path}\n\n{exc}")
            return False
        except Exception as exc:  # noqa: BLE001 - any read problem is shown to the user
            QtWidgets.QMessageBox.critical(
                self, "Could not open data",
                f"{data_path}\n\n{exc}\n\nThe session's data folder could not be read.")
            return False
        if not self.load_path(data_path):
            return False
        apply_session_data(self.session, data)
        self._sync_controls()
        self.refresh(reset_view=True)
        self._restore_view(data.get("view"))
        self._session_path = path
        self._saved_snapshot = self.session.snapshot()
        self._save_dir = str(path.parent)
        self._update_title()
        self.statusBar().showMessage(f"Opened session {path}")
        return True

    def _restore_view(self, view):
        limits = view.get("xlim") if isinstance(view, dict) else None
        if (isinstance(limits, list) and len(limits) == 2
                and all(isinstance(v, int | float) and math.isfinite(v) for v in limits)
                and limits[0] != limits[1]):
            self.ax.set_xlim(limits[0], limits[1])

    def _export(self, writer, path, title, suffix, message) -> bool:
        if self._spectrum is None:
            return False
        path = path or self._ask_save_path(title, f"{self._experiment_name}_{suffix}.csv",
                                           "CSV files (*.csv)")
        if not path:
            return False
        try:
            writer(path)
        except OSError as exc:
            QtWidgets.QMessageBox.critical(self, "Could not save file", f"{path}\n\n{exc}")
            return False
        self.statusBar().showMessage(f"Saved {message} to {path}")
        return True

    def export_image(self, path=None, options=None) -> bool:
        """Save the plot as TIFF, PNG, PDF or SVG at a chosen size and resolution.

        With ``path`` and ``options`` given nothing is asked (used by tests and --self-test).
        """
        from nmrproc.gui.image_export import ExportImageDialog, save_figure_image

        if self._spectrum is None:
            return False
        if options is None:
            dialog = ExportImageDialog(self, self._image_options)
            if dialog.exec() != QtWidgets.QDialog.DialogCode.Accepted:
                return False
            options = dialog.options()
        if path is None:
            path = self._ask_save_path("Export image", f"{self._experiment_name}.{options.fmt}",
                                       ExportImageDialog.file_filter(options.fmt))
            if not path:
                return False
        try:
            written = save_figure_image(self.figure, path, options)
        except (OSError, ValueError, ImportError) as exc:
            QtWidgets.QMessageBox.critical(self, "Could not save image", f"{path}\n\n{exc}")
            return False
        self._image_options = options
        self.statusBar().showMessage(f"Saved the image to {written}")
        return True

    def export_spectrum(self, path=None) -> bool:
        """Write the processed spectrum (ppm and intensity) as CSV."""
        return self._export(lambda p: spectrum_to_csv(p, self._spectrum), path,
                            "Export processed spectrum", "spectrum", "the processed spectrum")

    def export_peaks(self, path=None) -> bool:
        if self._spectrum is None:
            return False
        return self._export(lambda p: peaks_to_csv(p, self.session.all_peaks(self._spectrum)),
                            path, "Export peak list", "peaks", "the peak list")

    def export_integrals(self, path=None) -> bool:
        if self._spectrum is None:
            return False
        if not self.session.regions:
            self.statusBar().showMessage("There are no integrals to export yet.")
            return False
        return self._export(
            lambda p: integrals_to_csv(p, self.session.integrals(self._spectrum)),
            path, "Export integrals", "integrals", "the integrals")

    # ---- interaction modes and plot events ---------------------------------------------

    def _set_mode(self, mode, message=None):
        """Only one click/drag mode (pivot, reference, integrate) is active at a time."""
        previous, self._mode, self._first_line = self._mode, mode, None
        self._cancel_drag()
        buttons = ((self.pivot_check, MODE_PIVOT), (self.reference_button, MODE_REFERENCE),
                   (self.integrate_button, MODE_INTEGRATE),
                   (self.coupling_button, MODE_COUPLING),
                   (self.multiplet_button, MODE_MULTIPLET))
        for widget, widget_mode in buttons:
            widget.blockSignals(True)
            widget.setChecked(mode == widget_mode)
            widget.blockSignals(False)
        if mode != MODE_NONE:
            self._release_toolbar()  # a zoom/pan tool left switched on would swallow the clicks
        self._show_banner(message or MODE_HINTS.get(mode, ""))
        self.canvas.setCursor(QtCore.Qt.CursorShape.CrossCursor if mode != MODE_NONE
                              else QtCore.Qt.CursorShape.ArrowCursor)
        if mode == MODE_INTEGRATE and not self.integrals_check.isChecked():
            self.integrals_check.setChecked(True)  # drawing ranges you cannot see is confusing
        if self._spectrum is not None and self.session.loaded:
            self._update_pivot_marker()  # visible in pivot mode
            if MODE_INTEGRATE in (mode, previous):
                self._draw_integrals()  # range boxes appear only while drawing integrals
            self._draw_couplings()  # drop the half-finished J measurement marker
            self.canvas.draw_idle()

    def _cancel_drag(self):
        self._drag = None
        if self._rubber is not None:
            self._rubber.remove()
            self._rubber = None

    def _show_banner(self, text):
        """A message above the plot that stays until the next action (unlike the status bar)."""
        self.mode_label.setText(text)
        self.mode_label.setVisible(bool(text))

    def _toolbar_mode(self) -> str:
        mode = getattr(self.toolbar, "mode", "")
        return str(getattr(mode, "value", mode))

    def _toolbar_busy(self) -> bool:
        return bool(self._toolbar_mode())  # the zoom or pan tool is switched on

    def _release_toolbar(self):
        """Switch off the toolbar's zoom/pan tool, if it is on."""
        mode = self._toolbar_mode()
        if "zoom" in mode:
            self.toolbar.zoom()
        elif "pan" in mode:
            self.toolbar.pan()

    def _on_xlim_changed(self, _ax):
        if self._spectrum is None:
            return
        if self.autofit_check.isChecked():
            self._fit_height()
            self._fit_timer.start()
        self._draw_peaks()
        self._redraw_height_dependent()
        self.canvas.draw_idle()
        registry().zoom_changed(self, self.ax.get_xlim())  # Window > Link zoom

    def show_ppm_range(self, xlim):
        """Show this ppm range (from another window, when zoom is linked)."""
        if self._spectrum is None:
            return
        self.ax.set_xlim(*xlim)  # calls _on_xlim_changed, which fits the height

    def _deferred_fit(self):
        if self._spectrum is not None and self.autofit_check.isChecked():
            self._fit_height()
            self._redraw_height_dependent()
            self.canvas.draw_idle()

    def _on_resize(self, _event):
        if self._spectrum is not None:
            self._draw_peaks()

    def _on_press(self, event):
        if event.inaxes is not self.ax or event.button != 1 or self._spectrum is None:
            return
        if self._toolbar_busy():
            if self._mode != MODE_NONE:  # the user picked zoom/pan while a mode was on
                self._set_mode(MODE_NONE, "The zoom/pan tool is on, so the click mode was "
                                          "switched off.")
            return
        if self._mode in DRAG_MODES:
            self._start_integral_drag(event)
        elif self._mode != MODE_NONE:
            self._on_click(event)

    def _on_motion(self, event):
        if event.inaxes is not self.ax or event.xdata is None or self._spectrum is None:
            return
        hz = event.xdata * self._spectrum.sf_mhz
        self.statusBar().showMessage(f"{event.xdata:.4f} ppm   ({hz:.1f} Hz)")
        if self._mode in DRAG_MODES and self._drag is not None:
            self._continue_integral_drag(event)
        elif self._mode == MODE_INTEGRATE:
            grabbed = self._edge_at(event.x) is not None
            self.canvas.setCursor(QtCore.Qt.CursorShape.SizeHorCursor if grabbed
                                  else QtCore.Qt.CursorShape.CrossCursor)

    def _on_release(self, event):
        if self._drag is not None:
            self._finish_integral_drag(event)

    def _on_click(self, event):
        """A click in pivot, reference or J mode (the drag modes are handled separately)."""
        if event.inaxes is not self.ax or event.button != 1 or self._toolbar_busy():
            return
        if self._spectrum is None:
            return
        if self._mode == MODE_PIVOT:
            index = abs(self._spectrum.ppm - event.xdata).argmin()
            self.session.set_pivot(index / (len(self._spectrum.ppm) - 1))
            self._sync_controls()
            self.refresh()
        elif self._mode == MODE_REFERENCE:
            self._reference_at(event.xdata)
        elif self._mode == MODE_COUPLING:
            self._coupling_click(event.xdata)

    # ---- drawing and adjusting integration ranges with the mouse -----------------------

    def _edge_at(self, x_px):
        """(range index, 'start' or 'end') if screen position ``x_px`` is on a range edge."""
        tolerance = EDGE_TOLERANCE_PX * self.canvas.devicePixelRatioF()
        best = None
        for index, region in enumerate(self.session.regions):
            for edge, ppm in (("start", region.start_ppm), ("end", region.end_ppm)):
                distance = abs(self.ax.transData.transform((ppm, 0.0))[0] - x_px)
                if distance <= tolerance and (best is None or distance < best[0]):
                    best = (distance, index, edge)
        return None if best is None else (best[1], best[2])

    def _start_integral_drag(self, event):
        if self._mode == MODE_MULTIPLET:
            self._drag = {"kind": "multiplet", "anchor": event.xdata, "ppm": event.xdata,
                          "x_px": event.x}
            return
        grabbed = self._edge_at(event.x)
        if grabbed is not None:
            self._drag = {"kind": "edge", "index": grabbed[0], "edge": grabbed[1],
                          "x_px": event.x, "ppm": event.xdata}
            self.integral_table.selectRow(grabbed[0])
        else:
            self._drag = {"kind": "new", "anchor": event.xdata, "ppm": event.xdata,
                          "x_px": event.x}

    def _continue_integral_drag(self, event):
        drag = self._drag
        drag["ppm"] = event.xdata
        if drag["kind"] in ("new", "multiplet"):
            if self._rubber is not None:
                self._rubber.remove()
            self._rubber = self.ax.axvspan(drag["anchor"], event.xdata, color="tab:orange",
                                           alpha=0.25, linewidth=0)
        else:
            drag["index"] = self.session.move_region_edge(
                self._spectrum, drag["index"], drag["edge"], event.xdata)
            self._refresh_integrals()
            self.integral_table.selectRow(drag["index"])
        self.canvas.draw_idle()

    def _finish_integral_drag(self, event):
        drag, self._drag = self._drag, None
        if self._rubber is not None:
            self._rubber.remove()
            self._rubber = None
        ppm = event.xdata if event.xdata is not None else drag["ppm"]
        moved = abs((event.x if event.x is not None else drag["x_px"]) - drag["x_px"])
        if drag["kind"] == "multiplet":
            if moved < CLICK_TOLERANCE_PX * self.canvas.devicePixelRatioF():
                self._show_banner("Drag across the whole multiplet (a click is not enough).  "
                                  "(Esc to finish)")
            else:
                self._analyse_multiplet(drag["anchor"], ppm)
        elif drag["kind"] == "new":
            if moved < CLICK_TOLERANCE_PX * self.canvas.devicePixelRatioF():
                self._select_range_at(drag["anchor"])  # a click, not a drag
            else:
                region = self.session.add_region(self._spectrum, drag["anchor"], ppm)
                if region is None:
                    self._show_banner("That range is too narrow to integrate.")
                else:
                    self._show_banner(MODE_HINTS[MODE_INTEGRATE])
                    self._refresh_integrals()
                    self.integral_table.selectRow(self.session.regions.index(region))
        self.canvas.draw_idle()

    def _select_range_at(self, ppm):
        index = self.session.region_at(ppm)
        if index is None:
            self.integral_table.clearSelection()
        else:
            self.integral_table.selectRow(index)

    # ---- referencing -------------------------------------------------------------------

    def _reference_at(self, ppm):
        peak = self.session.nearest_peak(self._spectrum, ppm, self._click_window_ppm())
        if peak is None:
            self._show_banner("No peak found at that spot. Click right on top of a peak, or "
                              "zoom in first (then switch the zoom tool off again).")
            return
        target = self._ask_reference(peak.ppm)
        self._set_mode(MODE_NONE)
        if target is None:
            return
        self.session.reference_to(peak.ppm, target)
        self._show_banner("")
        self.refresh()
        self.statusBar().showMessage(f"The peak at {peak.ppm:.4f} ppm is now at {target:.4f} ppm.")

    def _ask_reference(self, observed_ppm):
        """Ask which shift the clicked peak should have; returns ppm, or None if cancelled."""
        nucleus = self.session.fid.nucleus
        options = [(label, ppm) for label, nuc, ppm in COMMON_REFERENCES if nuc == nucleus]
        options.sort(key=lambda item: abs(item[1] - observed_ppm))
        items = [f"{ppm:g}  {label}" for label, ppm in options] or [f"{observed_ppm:.4f}"]
        text, accepted = QtWidgets.QInputDialog.getItem(
            self, "Set chemical-shift reference",
            f"The peak you clicked is at {observed_ppm:.4f} ppm.\nChoose a standard or type the "
            "shift (ppm) it should have:", items, 0, True)
        if not accepted:
            return None
        try:
            return float(text.split()[0])
        except (ValueError, IndexError):
            QtWidgets.QMessageBox.warning(self, "Not a number",
                                          "Please enter the reference shift as a number in ppm.")
            return None

    def _on_clear_reference(self):
        self.session.clear_reference()
        self.refresh()

    # ---- control handlers --------------------------------------------------------------

    def _on_window(self, index):
        self.session.set_window(self.window_combo.itemData(index))
        self._sync_controls()
        self.refresh()

    def _on_lb(self, value):
        self.session.settings.lb_hz = value
        self.refresh()

    def _on_gb(self, value):
        self.session.settings.gb = value
        self.refresh()

    def _on_ssb(self, value):
        self.session.settings.ssb = value
        self.refresh()

    def _on_zero_fill(self, index):
        self.session.settings.zero_fill = self.zf_combo.itemData(index)
        self.refresh()

    def _on_p0(self, value):
        self.session.settings.p0 = value
        self._phase_touched()
        self.refresh()

    def _on_p1(self, value):
        self.session.settings.p1 = value
        self._phase_touched()
        self.refresh()

    def _on_auto_phase(self):
        self._phase_touched()
        self.session.auto_phase()
        self._sync_controls()
        self.refresh()

    def _on_flip_phase(self):
        self._phase_touched()
        self.session.flip_phase()
        self._sync_controls()
        self.refresh()

    def _on_mixed_sign(self, checked):
        self.session.settings.mixed_sign = checked
        self.refresh()  # negative peaks are labelled only in mixed-sign mode

    def _on_reset_phase(self):
        self._phase_touched()
        self.session.reset_phase()
        self._sync_controls()
        self.refresh()

    def _on_baseline(self, checked):
        self.session.settings.baseline = checked
        self.refresh()

    def _on_baseline_method(self, _index):
        self.session.settings.baseline_method = self.baseline_method_combo.currentData()
        self._show_baseline_options()
        if self.session.settings.baseline:
            self.refresh()

    def _on_baseline_flexibility(self, _index):
        self.session.settings.baseline_flexibility = self.flexibility_combo.currentData()
        if self.session.settings.baseline:
            self.refresh()

    def _show_baseline_options(self):
        smooth = self.session.settings.baseline_method == "smooth"
        for widget in (self.flexibility_label, self.flexibility_combo):
            widget.setVisible(smooth)
        for widget in (self.order_label, self.order_spin):
            widget.setVisible(not smooth)

    def _on_baseline_order(self, value):
        self.session.settings.baseline_order = value
        if self.session.settings.baseline:
            self.refresh()

    def _on_show_peaks(self, checked):
        self.session.settings.show_peaks = checked
        self.refresh()

    def _on_snr(self, value):
        self.session.settings.peak_snr = value
        if self.session.settings.show_peaks:
            self.refresh()

    def _on_show_integrals(self, checked):
        self.session.settings.show_integrals = checked
        self._draw_integrals()
        self._update_title()
        self.canvas.draw_idle()

    def _on_integral_snr(self, value):
        self.session.settings.integral_snr = value
        self._update_title()

    def _on_autofit(self, checked):
        if checked and self._spectrum is not None:
            self._fit_height()
            self._redraw_height_dependent()
            self.canvas.draw_idle()

    # ---- helpers -----------------------------------------------------------------------

    def _set_controls_enabled(self, enabled: bool):
        for widget in (self.window_combo, self.lb_spin, self.gb_spin, self.ssb_spin,
                       self.zf_combo, self.p0_slider, self.p1_slider, self.auto_phase_button,
                       self.flip_phase_button, self.mixed_sign_check,
                       self.reset_phase_button, self.pivot_check, self.baseline_check,
                       self.order_spin, self.baseline_method_combo, self.flexibility_combo,
                       self.autofit_check, self.reset_view_button,
                       self.reference_button, self.clear_reference_button, self.peaks_check,
                       self.snr_spin, self.integrate_button, self.suggest_button,
                       self.clear_ranges_button, self.integral_table, self.ref_value_spin,
                       self.set_ref_integral_button, self.delete_range_button,
                       self.integrals_check, self.integral_snr_spin, self.couplings_check,
                       self.coupling_button, self.multiplet_button, self.coupling_table,
                       self.delete_coupling_button, self.clear_couplings_button):
            widget.setEnabled(enabled)
        for item in (self.save_action, self.save_as_action, self.export_spectrum_action,
                     self.export_peaks_action, self.export_integrals_action,
                     self.export_couplings_action, self.export_image_action):
            item.setEnabled(enabled)

    def _sync_controls(self):
        """Show the session's settings in the controls without triggering their handlers."""
        s = self.session.settings
        widgets = (self.window_combo, self.lb_spin, self.gb_spin, self.ssb_spin, self.zf_combo,
                   self.order_spin, self.snr_spin, self.baseline_check, self.peaks_check,
                   self.integrals_check, self.integral_snr_spin, self.couplings_check,
                   self.mixed_sign_check, self.baseline_method_combo, self.flexibility_combo)
        for w in widgets:
            w.blockSignals(True)
        self.window_combo.setCurrentIndex(self.window_combo.findData(s.window))
        # Gaussian needs a negative line broadening; the other windows a positive one.
        if s.window == "gaussian":
            self.lb_spin.setRange(-50.0, 0.0)
        else:
            self.lb_spin.setRange(0.0, 50.0)
        self.lb_spin.setValue(s.lb_hz)
        self.gb_spin.setValue(s.gb)
        self.ssb_spin.setValue(s.ssb)
        self.zf_combo.setCurrentIndex(ZERO_FILL_CHOICES.index(s.zero_fill))
        self.order_spin.setValue(s.baseline_order)
        self.baseline_method_combo.setCurrentIndex(
            self.baseline_method_combo.findData(s.baseline_method))
        self.flexibility_combo.setCurrentIndex(self.flexibility_combo.findData(s.baseline_flexibility))
        self._show_baseline_options()
        self.snr_spin.setValue(s.peak_snr)
        self.baseline_check.setChecked(s.baseline)
        self.peaks_check.setChecked(s.show_peaks)
        self.integrals_check.setChecked(s.show_integrals)
        self.integral_snr_spin.setValue(s.integral_snr)
        self.couplings_check.setChecked(s.show_couplings)
        self.mixed_sign_check.setChecked(s.mixed_sign)
        for w in widgets:
            w.blockSignals(False)
        for widget, shown in ((self.lb_spin, s.window in ("exponential", "gaussian")),
                              (self.gb_spin, s.window == "gaussian"),
                              (self.ssb_spin, s.window in ("sine", "qsine"))):
            self.proc_form.setRowVisible(widget, shown)
        self.window_help.setText(WINDOW_HELP[s.window])
        self.p0_slider.set_value(s.p0)
        self.p1_slider.set_value(s.p1)
        if self._spectrum is not None:
            self._update_phase_label()
