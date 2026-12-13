"""2D window: row and column slices for phasing, and the crosshair being on by default."""
from pathlib import Path

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from matplotlib.backend_bases import MouseEvent

from nmrproc.gui.window2d import MODE_NONE, MODE_SLICE, SLICE_COLOUR, Window2D

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
HSQC, COSY = DATA / "13", DATA / "11"
PEAK = (4.62, 88.3)  # a cross peak in the glycan edited HSQC (F2, F1)

pytestmark = pytest.mark.skipif(not HSQC.exists(), reason="testdata/ folder not present")


@pytest.fixture(autouse=True)
def never_block_on_the_unsaved_work_dialog(monkeypatch):
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def hsqc(qapp):
    win = Window2D(HSQC)
    win.show()
    win.canvas.draw()
    qapp.processEvents()
    yield win
    win.close()


def _flush(qapp, win):
    win._reprocess_timer.stop()
    win.refresh()
    qapp.processEvents()


def _slice_lines(win):
    """The orange slice curves drawn on the top and side axes."""
    return [line for ax in (win.ax_top, win.ax_side) for line in ax.lines
            if line in win._trace_lines and line.get_color() == SLICE_COLOUR
            and len(line.get_xdata()) > 2]


def test_crosshair_is_on_by_default_and_can_be_switched_off(qapp):
    assert Window2D.crosshair_default is True  # as when the program starts
    win = Window2D(HSQC)
    try:
        assert win.crosshair_check.isChecked()
        win.crosshair_check.setChecked(False)
        assert not win.crosshair_check.isChecked()
    finally:
        win.close()
        Window2D.crosshair_default = True  # leave the program default for other tests


def test_slices_show_the_row_and_column_through_the_peak(hsqc):
    f2, f1 = hsqc.show_slices_at(*PEAK)
    assert f2 == pytest.approx(PEAK[0], abs=0.03) and f1 == pytest.approx(PEAK[1], abs=0.5)
    assert hsqc.slices_shown and hsqc.hide_slices_button.isEnabled()
    spec = hsqc._spectrum
    row = int(np.argmin(np.abs(spec.ppm_f1 - f1)))
    column = int(np.argmin(np.abs(spec.ppm_f2 - f2)))
    top, side = _slice_lines(hsqc)
    assert np.array_equal(top.get_ydata(), spec.data[row, :])
    assert np.array_equal(side.get_xdata(), spec.data[:, column])
    # dashed markers on the contour plot show where the slices are taken
    markers = [line for line in hsqc.ax.lines if line in hsqc._trace_lines]
    assert len(markers) == 2 and all(m.get_linestyle() == "--" for m in markers)
    # symmetric about zero, so dispersive peaks are easy to see
    low, high = hsqc.ax_top.get_ylim()
    assert low == pytest.approx(-high)


def test_slices_follow_the_phase(hsqc, qapp):
    hsqc.show_slices_at(*PEAK)
    before = _slice_lines(hsqc)[0].get_ydata().copy()
    hsqc._on_phase("f2", "p0", hsqc.session.settings.f2.p0 + 90.0)  # what the slider calls
    _flush(qapp, hsqc)
    after = _slice_lines(hsqc)[0].get_ydata()
    assert hsqc.slices_shown
    assert not np.allclose(before, after)
    # 90 degrees turns the absorptive peak dispersive: its tallest point drops a lot
    assert np.abs(after).max() < 0.8 * np.abs(before).max()


def test_slice_mode_by_clicking_and_esc_keeps_the_slices(hsqc, qapp):
    hsqc.slice_button.click()
    assert hsqc._mode == MODE_SLICE and hsqc.mode_label.isVisibleTo(hsqc)
    x, y = hsqc.ax.transData.transform(PEAK)
    MouseEvent("button_press_event", hsqc.canvas, x, y, button=1)._process()
    assert hsqc.slices_shown
    first = hsqc._slice_at
    x, y = hsqc.ax.transData.transform((4.03, 72.9))  # another cross peak: slices move
    MouseEvent("button_press_event", hsqc.canvas, x, y, button=1)._process()
    assert hsqc._slice_at != first
    hsqc._set_mode(MODE_NONE)  # what Esc does
    assert hsqc.slices_shown and not hsqc.slice_button.isChecked()


def test_hide_slices_brings_back_the_axis_spectra(hsqc):
    normal = [line.get_ydata().copy() for line in hsqc.ax_top.lines
              if line in hsqc._trace_lines]
    hsqc.show_slices_at(*PEAK)
    hsqc.hide_slices()
    assert not hsqc.slices_shown and not hsqc.hide_slices_button.isEnabled()
    assert not _slice_lines(hsqc)
    again = [line.get_ydata() for line in hsqc.ax_top.lines if line in hsqc._trace_lines]
    assert len(again) == len(normal) and np.array_equal(again[0], normal[0])
    assert not [line for line in hsqc.ax.lines if line in hsqc._trace_lines]


def test_choosing_an_axis_spectrum_hides_the_slices(hsqc):
    hsqc.show_slices_at(*PEAK)
    hsqc._on_trace_choice("f2")
    assert not hsqc.slices_shown


def test_slices_stay_on_the_peak_when_referencing(hsqc, monkeypatch):
    f2, f1 = hsqc.show_slices_at(*PEAK)
    monkeypatch.setattr(hsqc, "ask_reference_values", lambda a, b: (a + 0.1, b - 1.0))
    assert hsqc.reference_at(*PEAK)
    assert hsqc._slice_at[0] == pytest.approx(f2 + 0.1, abs=0.02)
    assert hsqc._slice_at[1] == pytest.approx(f1 - 1.0, abs=0.3)
    hsqc._on_clear_reference()
    assert hsqc._slice_at[0] == pytest.approx(f2, abs=0.02)


def test_magnitude_mode_hides_the_slices(hsqc, qapp):
    hsqc.show_slices_at(*PEAK)
    hsqc.magnitude_check.setChecked(True)
    assert not hsqc.slices_shown and not hsqc.phase_box.isVisibleTo(hsqc)


def test_slice_controls_only_for_phase_sensitive_spectra(qapp):
    win = Window2D(COSY)  # magnitude COSY: nothing to phase
    try:
        assert not win.phase_box.isVisibleTo(win)
    finally:
        win.close()
