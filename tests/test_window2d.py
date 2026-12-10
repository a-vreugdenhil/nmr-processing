"""The 2D window and its session, run offscreen (Qt parts skipped if Qt cannot be loaded)."""
from pathlib import Path

import numpy as np
import pytest

from nmrproc.gui.session2d import Session2D, reduce_for_display, skyline

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
PROTON, COSY, HSQC, CARBON = DATA / "10", DATA / "11", DATA / "13", DATA / "14"

needs_data = pytest.mark.skipif(not COSY.exists(), reason="testdata/ folder not present")


# ---- session (no Qt) ----------------------------------------------------------------------------


def test_reduce_for_display_keeps_narrow_peaks_and_signs():
    data = np.zeros((1000, 3000))
    data[501, 1777] = 5.0
    data[10, 10] = -7.0
    ppm1, ppm2 = np.linspace(10, 0, 1000), np.linspace(200, 0, 3000)
    small, a1, a2 = reduce_for_display(data, ppm1, ppm2, 300)
    assert small.shape[0] <= 300 and small.shape[1] <= 300
    assert small.max() == 5.0 and small.min() == -7.0
    assert len(a1) == small.shape[0] and len(a2) == small.shape[1]
    same, _, _ = reduce_for_display(data[:100, :100], ppm1[:100], ppm2[:100], 300)
    assert same.shape == (100, 100)


def test_skyline_keeps_the_largest_magnitude_with_sign():
    data = np.array([[1.0, -5.0], [2.0, 3.0]])
    assert np.array_equal(skyline(data, axis=0), [2.0, -5.0])
    assert np.array_equal(skyline(data, axis=1), [-5.0, 3.0])


@needs_data
def test_session_loads_and_caches():
    s = Session2D()
    s.load(HSQC)
    assert s.phase_sensitive
    first = s.spectrum()
    assert s.spectrum().data is first.data  # cached: no reprocessing
    s.settings.f2.si = 1024
    assert s.spectrum().data.shape == (1024, 1024)


@needs_data
def test_session_referencing_moves_both_axes_and_clears():
    s = Session2D()
    s.load(HSQC)
    before = s.spectrum()
    f2, f1 = s.nearest_peak(4.62, 88.3)
    assert f2 == pytest.approx(4.62, abs=0.03) and f1 == pytest.approx(88.3, abs=0.5)
    s.reference_to(f2, f2 + 0.1, f1, f1 - 1.0)
    after = s.spectrum()
    assert np.allclose(after.ppm_f2, before.ppm_f2 + 0.1)
    assert np.allclose(after.ppm_f1, before.ppm_f1 - 1.0)
    assert np.array_equal(after.data, before.data)
    s.clear_reference()
    assert np.allclose(s.spectrum().ppm_f1, before.ppm_f1)


@needs_data
def test_session_finds_1d_partners_by_nucleus():
    s = Session2D()
    s.load(HSQC)
    partners = s.partner_1d_folders()
    assert [p.name for p in partners["1H"]] == ["10"]
    assert [p.name for p in partners["13C"]] == ["14"]
    ppm, values = s.trace_1d(CARBON, "f1")
    assert len(ppm) == len(values) and values.min() < 0  # JMOD: negative peaks kept


@needs_data
def test_session_projections_and_default_level():
    s = Session2D()
    s.load(COSY)
    ppm, values = s.projection("f2")
    assert len(ppm) == len(values) == s.spectrum().data.shape[1]
    assert 1.0 <= s.default_lowest_level() <= 20.0
    s.load(HSQC)
    _, side = s.projection("f1")
    assert side.min() < 0  # edited HSQC: the CH2 projection is negative


@needs_data
def test_session_phase_reset_and_auto():
    s = Session2D()
    s.load(HSQC)
    p0, p1 = s.settings.f2.p0, s.settings.f2.p1
    s.reset_phase()
    assert (s.settings.f2.p0, s.settings.f2.p1) == (0.0, 0.0)
    s.auto_phase()
    assert (s.settings.f2.p0, s.settings.f2.p1) == pytest.approx((p0, p1), abs=0.01)


# ---- window (Qt) ----------------------------------------------------------------------------------

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from matplotlib.backend_bases import MouseEvent
from PySide6 import QtCore

from nmrproc.gui.main_window import MainWindow
from nmrproc.gui.window2d import TRACE_NONE, TRACE_PROJECTION, Window2D


@pytest.fixture(autouse=True)
def never_block_on_the_unsaved_work_dialog(monkeypatch):
    """Tests close windows with unsaved changes; answer the prompt instead of waiting."""
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def hsqc(qapp):
    win = Window2D(HSQC)
    win.show()
    qapp.processEvents()
    yield win
    win.close()


@pytest.fixture
def cosy(qapp):
    win = Window2D(COSY)
    win.show()
    qapp.processEvents()
    yield win
    win.close()


def _flush(qapp, win):
    win._reprocess_timer.stop()
    win.refresh()
    qapp.processEvents()


@needs_data
def test_hsqc_window_shows_both_signs_and_axes_traces(hsqc):
    assert len(hsqc._contours) == 2  # positive and negative
    assert hsqc.phase_box.isVisibleTo(hsqc) and hsqc.negative_check.isVisibleTo(hsqc)
    assert not hsqc.sym_check.isVisibleTo(hsqc)  # heteronuclear
    assert hsqc.trace_combos["f2"].currentText().endswith("10")
    assert hsqc.trace_combos["f1"].currentText().endswith("14")
    assert hsqc.ax_top.lines and hsqc.ax_side.lines
    y0, y1 = hsqc.ax.get_ylim()
    assert y0 > y1  # F1 increases downwards, as in TopSpin
    x0, x1 = hsqc.ax.get_xlim()
    assert x0 > x1  # F2 decreases to the right


@needs_data
def test_cosy_window_is_magnitude_without_phase_controls(cosy):
    assert not cosy.phase_box.isVisibleTo(cosy)
    assert not cosy.negative_check.isVisibleTo(cosy)
    assert cosy.sym_check.isVisibleTo(cosy) and cosy.sym_check.isChecked()
    assert len(cosy._contours) == 1


@needs_data
def test_contour_levels_follow_the_controls(hsqc):
    levels = hsqc.contour_levels()
    assert len(levels) == 12
    hsqc.count_spin.setValue(5)
    assert len(hsqc.contour_levels()) == 5
    low = hsqc.level_spin.value()
    hsqc.lower_button.click()
    assert hsqc.level_spin.value() == pytest.approx(low / 1.4, rel=0.01)
    hsqc.higher_button.click()
    hsqc.higher_button.click()
    assert hsqc.level_spin.value() == pytest.approx(low * 1.4, rel=0.01)
    hsqc.negative_check.setChecked(False)
    assert len(hsqc._contours) == 1


@needs_data
def test_processing_controls_reprocess(hsqc, qapp):
    hsqc.size_combos["f2"].setCurrentIndex(hsqc.size_combos["f2"].findData(1024))
    assert hsqc._reprocess_timer.isActive()  # changes are collected, then processed once
    _flush(qapp, hsqc)
    assert hsqc._spectrum.data.shape == (1024, 1024)
    hsqc.window_combos["f1"].setCurrentIndex(hsqc.window_combos["f1"].findData("exponential"))
    assert hsqc.session.settings.f1.lb_hz > 0 and hsqc.lb_spins["f1"].isEnabled()
    assert not hsqc.ssb_spins["f1"].isEnabled()
    hsqc.lp_check.setChecked(False)
    _flush(qapp, hsqc)
    assert not hsqc.session.settings.linear_prediction


@needs_data
def test_phase_controls(hsqc, qapp):
    hsqc.reset_phase_button.click()
    assert hsqc.session.settings.f2.p0 == 0.0
    assert hsqc.phase_sliders[("f2", "p0")].value() == 0.0
    hsqc.phase_sliders[("f1", "p0")].spin.setValue(20.0)
    assert hsqc.session.settings.f1.p0 == 20.0
    assert "F1 PHC0 = 20.0" in hsqc.phase_label.text()
    hsqc.auto_phase_button.click()
    assert hsqc.session.settings.f2.p0 != 0.0
    assert hsqc.phase_sliders[("f2", "p0")].value() == pytest.approx(
        hsqc.session.settings.f2.p0, abs=0.05)


@needs_data
def test_trace_choices(hsqc):
    combo = hsqc.trace_combos["f2"]
    combo.setCurrentIndex(combo.findData(TRACE_NONE))
    hsqc._on_trace_choice("f2")
    assert not any(line in hsqc._trace_lines for line in hsqc.ax_top.lines)
    combo.setCurrentIndex(combo.findData(TRACE_PROJECTION))
    hsqc._on_trace_choice("f2")
    assert any(line in hsqc._trace_lines for line in hsqc.ax_top.lines)
    assert hsqc._add_trace_folder("f1", PROTON)  # any 1D folder can be chosen
    assert hsqc.trace_combos["f1"].currentData() == str(PROTON)


@needs_data
def test_zoom_redraws_contours_for_the_visible_region(hsqc, qapp):
    hsqc.ax.set_xlim(5.8, 3.7)
    hsqc.ax.set_ylim(100, 55)
    hsqc._redraw_view()
    assert hsqc.ax.get_xlim() == pytest.approx((5.8, 3.7))  # contouring keeps the view
    assert hsqc.ax_top.get_xlim() == pytest.approx((5.8, 3.7))
    assert hsqc._contours


@needs_data
def test_referencing_by_click(hsqc, qapp, monkeypatch):
    asked = []

    def answer(f2, f1):
        asked.append((f2, f1))
        return f2 + 0.05, f1 + 1.0

    monkeypatch.setattr(hsqc, "ask_reference_values", answer)
    hsqc.reference_button.click()
    assert hsqc.mode_label.isVisibleTo(hsqc)
    x, y = hsqc.ax.transData.transform((4.62, 88.3))
    hsqc._on_press(MouseEvent("button_press_event", hsqc.canvas, x, y, button=1))
    assert len(asked) == 1 and not hsqc.reference_button.isChecked()
    assert hsqc.session.reference_f2 == pytest.approx(0.05)
    assert hsqc.session.reference_f1 == pytest.approx(1.0)
    assert "Axes shifted" in hsqc.reference_label.text()
    hsqc.clear_reference_button.click()
    assert hsqc.session.reference_f1 == 0.0 and hsqc.reference_label.text() == "Not referenced."


@needs_data
def test_cancelled_reference_changes_nothing(hsqc, monkeypatch):
    monkeypatch.setattr(hsqc, "ask_reference_values", lambda f2, f1: None)
    assert hsqc.reference_at(4.62, 88.3) is False
    assert hsqc.session.reference_f2 == 0.0


@needs_data
def test_cursor_readout(hsqc):
    x, y = hsqc.ax.transData.transform((4.62, 88.3))
    hsqc._on_motion(MouseEvent("motion_notify_event", hsqc.canvas, x, y))
    message = hsqc.statusBar().currentMessage()
    assert "F2 (1H): 4.62" in message and "F1 (13C): 88.3" in message


@needs_data
def test_main_window_opens_2d_folders_in_a_new_window(qapp, monkeypatch):
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: pytest.fail("no question"))
    main = MainWindow()
    assert main.load_path(PROTON)
    main.p0_slider.spin.setValue(33.0)  # unsaved 1D work
    assert main.load_path(HSQC)  # opens a 2D window, leaves the 1D work alone
    assert len(main._windows_2d) == 1
    assert main.session.settings.p0 == pytest.approx(33.0)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getExistingDirectory", lambda *a, **k: str(COSY))
    main.open_dialog()
    assert len(main._windows_2d) == 2
    for window in list(main._windows_2d):
        window.close()
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert main._windows_2d == []
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    main.close()


@needs_data
def test_unreadable_2d_folder_is_reported(qapp, monkeypatch, tmp_path):
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "critical",
                        lambda *args, **kwargs: shown.append(args))
    broken = tmp_path / "1"
    broken.mkdir()
    (broken / "ser").write_bytes(b"")
    (broken / "acqu2s").write_text("nonsense")
    main = MainWindow()
    assert main.load_path(broken) is False
    assert len(shown) == 1 and main._windows_2d == []
    main.close()


# ---- cross peaks and sessions in the window -------------------------------------------------------


@needs_data
def test_pick_add_delete_and_export_peaks(hsqc, tmp_path):
    assert not hsqc.export_peaks_action.isEnabled()
    found = hsqc.pick_peaks_in_view()
    assert found >= 10 and hsqc.peak_table.rowCount() == found
    assert hsqc._peak_artists  # markers (and numbers) drawn
    assert hsqc.windowTitle().endswith("*")  # unsaved work
    hsqc.peak_table.selectRow(0)
    hsqc.delete_peak_button.click()
    assert hsqc.peak_table.rowCount() == found - 1
    hsqc.add_peak_button.click()
    assert hsqc.mode_label.isVisibleTo(hsqc) and "Peak mode" in hsqc.mode_label.text()
    x, y = hsqc.ax.transData.transform((4.62, 88.3))
    before = hsqc.peak_table.rowCount()
    hsqc._on_press(MouseEvent("button_press_event", hsqc.canvas, x, y, button=1))
    assert hsqc.peak_table.rowCount() in (before, before + 1)  # re-adding a peak never duplicates
    assert hsqc.add_peak_button.isChecked()  # stays on for more clicks
    hsqc._set_mode("none")
    out = tmp_path / "x.csv"
    assert hsqc.export_peaks(out)
    assert len(out.read_text(encoding="utf-8").splitlines()) == hsqc.peak_table.rowCount() + 1
    hsqc.labels_check.setChecked(False)
    assert not any(hasattr(a, "get_text") for a in hsqc._peak_artists)
    hsqc.clear_peaks_button.click()
    assert hsqc.peak_table.rowCount() == 0 and not hsqc.export_peaks_action.isEnabled()


@needs_data
def test_reference_and_peak_modes_are_exclusive(hsqc):
    hsqc.reference_button.click()
    hsqc.add_peak_button.click()
    assert hsqc.add_peak_button.isChecked() and not hsqc.reference_button.isChecked()
    hsqc._set_mode("none")
    assert not hsqc.mode_label.isVisibleTo(hsqc)


@needs_data
def test_cosy_diagonal_option(cosy):
    assert cosy.diagonal_check.isVisibleTo(cosy) and not cosy.diagonal_check.isChecked()
    without = cosy.pick_peaks_in_view()
    cosy.diagonal_check.setChecked(True)
    assert cosy.pick_peaks_in_view() > without


@needs_data
def test_save_and_reopen_a_2d_session(hsqc, qapp, tmp_path):
    hsqc.size_combos["f2"].setCurrentIndex(hsqc.size_combos["f2"].findData(1024))
    _flush(qapp, hsqc)
    hsqc.level_spin.setValue(4.0)
    hsqc.trace_combos["f1"].setCurrentIndex(hsqc.trace_combos["f1"].findData(TRACE_NONE))
    hsqc.ax.set_xlim(5.8, 3.7)
    hsqc.ax.set_ylim(100, 55)
    hsqc.pick_peaks_in_view()
    path = tmp_path / "copy" / "glycan-hsqc.nmrproc"
    path.parent.mkdir()
    assert hsqc.save_session_as(path)
    assert not hsqc.windowTitle().endswith("*") and "glycan-hsqc.nmrproc" in hsqc.windowTitle()

    main = MainWindow()
    assert main.open_session(path)  # a 2D session opens a 2D window
    reopened = main._windows_2d[-1]
    qapp.processEvents()
    assert reopened.session.snapshot() == hsqc.session.snapshot()
    assert reopened.level_spin.value() == pytest.approx(4.0)
    assert reopened.trace_combos["f1"].currentData() == TRACE_NONE
    assert reopened.ax.get_xlim() == pytest.approx((5.8, 3.7))
    assert reopened.peak_table.rowCount() == hsqc.peak_table.rowCount()
    assert not reopened.windowTitle().endswith("*")
    reopened.close()
    main.close()


@needs_data
def test_closing_with_unsaved_work_asks(hsqc, monkeypatch):
    from PySide6 import QtGui

    hsqc.pick_peaks_in_view()
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "cancel")
    event = QtGui.QCloseEvent()
    hsqc.closeEvent(event)
    assert not event.isAccepted()
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")
    event = QtGui.QCloseEvent()
    hsqc.closeEvent(event)
    assert event.isAccepted()


@needs_data
def test_contour_and_view_changes_are_not_unsaved_work(hsqc):
    hsqc.level_spin.setValue(7.0)
    hsqc.ax.set_xlim(5.0, 4.0)
    assert not hsqc._is_dirty()


@needs_data
def test_opening_a_2d_session_leaves_1d_work_alone(qapp, monkeypatch, tmp_path, hsqc):
    path = tmp_path / "h.nmrproc"
    assert hsqc.save_session_as(path)
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: pytest.fail("no question"))
    main = MainWindow()
    assert main.load_path(PROTON)
    main.p0_slider.spin.setValue(33.0)
    monkeypatch.setattr(QtWidgets.QFileDialog, "getOpenFileName",
                        lambda *a, **k: (str(path), ""))
    main.open_session_dialog()
    assert len(main._windows_2d) == 1
    assert main.session.settings.p0 == pytest.approx(33.0)
    for window in list(main._windows_2d):
        window.close()
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    main.close()


@needs_data
def test_magnitude_checkbox_hides_phase_controls(hsqc, qapp):
    assert hsqc.magnitude_check.isVisibleTo(hsqc) and not hsqc.magnitude_check.isChecked()
    hsqc.magnitude_check.setChecked(True)
    _flush(qapp, hsqc)
    assert hsqc._spectrum.magnitude and hsqc._spectrum.data.min() >= 0
    assert not hsqc.phase_box.isVisibleTo(hsqc)
    assert not hsqc.negative_check.isVisibleTo(hsqc)
    assert len(hsqc._contours) == 1
    hsqc.magnitude_check.setChecked(False)
    _flush(qapp, hsqc)
    assert hsqc.phase_box.isVisibleTo(hsqc) and not hsqc._spectrum.magnitude


@needs_data
def test_cosy_has_no_magnitude_checkbox(cosy):
    assert not cosy.magnitude_check.isVisibleTo(cosy)
