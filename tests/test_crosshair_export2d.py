"""2D window: the crosshair (drop lines to the axis spectra) and File > Export image."""
from pathlib import Path

import numpy as np
import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from matplotlib.backend_bases import LocationEvent, MouseEvent
from PIL import Image

from nmrproc.gui.image_export import FORMATS, ImageOptions
from nmrproc.gui.sessionfile import read_session_file
from nmrproc.gui.window2d import DEFAULT_2D_IMAGE, Window2D

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
HSQC = DATA / "13"

pytestmark = pytest.mark.skipif(not HSQC.exists(), reason="testdata/ folder not present")


@pytest.fixture(autouse=True)
def never_block_on_the_unsaved_work_dialog(monkeypatch):
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")
    monkeypatch.setattr(Window2D, "crosshair_default", False)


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


def _move(win, ppm_f2, ppm_f1):
    """Send a mouse-move event at a position in the contour plot (in ppm)."""
    x, y = win.ax.transData.transform((ppm_f2, ppm_f1))
    MouseEvent("motion_notify_event", win.canvas, x, y)._process()


def _rgb(win):
    return np.asarray(win.canvas.buffer_rgba())[..., :3].copy()


def test_crosshair_is_off_by_default_and_follows_the_mouse(hsqc):
    assert not hsqc.crosshair_check.isChecked()
    _move(hsqc, 4.0, 80.0)
    assert not hsqc.crosshair_shown
    hsqc.crosshair_check.setChecked(True)
    _move(hsqc, 4.0, 80.0)
    assert hsqc.crosshair_shown
    vertical, vertical_top, horizontal, horizontal_side = hsqc._cross_lines
    assert vertical.get_xdata()[0] == pytest.approx(4.0)
    assert vertical_top.get_xdata()[0] == pytest.approx(4.0)  # on through the top spectrum
    assert horizontal.get_ydata()[0] == pytest.approx(80.0)
    assert horizontal_side.get_ydata()[0] == pytest.approx(80.0)  # and the side spectrum
    assert all(line.get_visible() for line in hsqc._cross_lines)


def test_crosshair_draws_without_redrawing_contours_and_hides(hsqc, qapp):
    hsqc.crosshair_check.setChecked(True)
    plain = _rgb(hsqc)
    contours = list(hsqc._contours)
    _move(hsqc, 4.0, 80.0)
    with_lines = _rgb(hsqc)
    assert hsqc._contours == contours  # no contour redraw for a mouse move
    grey = np.all(np.abs(with_lines.astype(int) - (128, 128, 128)) < 40, axis=-1)
    assert (grey & np.any(with_lines != plain, axis=-1)).sum() > 200  # lines drawn
    LocationEvent("figure_leave_event", hsqc.canvas, 0, 0)._process()
    assert not hsqc.crosshair_shown
    assert np.array_equal(_rgb(hsqc), plain)  # restored exactly


def test_crosshair_survives_redraws_and_switches_off(hsqc, qapp):
    hsqc.crosshair_check.setChecked(True)
    _move(hsqc, 4.0, 80.0)
    hsqc.level_spin.setValue(hsqc.level_spin.value() * 2)  # contours redrawn
    hsqc.canvas.draw()
    assert hsqc.crosshair_shown and len(hsqc.ax_top.lines) >= 2  # trace and crosshair line
    hsqc.crosshair_check.setChecked(False)
    assert not hsqc.crosshair_shown
    assert not any(line.get_visible() for line in hsqc._cross_lines)


def test_shortcut_key_and_choice_carries_to_new_windows(hsqc, qapp):
    hsqc.crosshair_check.toggle()  # what the X shortcut does
    assert hsqc.crosshair_check.isChecked()
    second = Window2D(HSQC)
    try:
        assert second.crosshair_check.isChecked()
    finally:
        second.close()


def test_crosshair_choice_is_saved_in_the_session(hsqc, tmp_path, qapp):
    hsqc.crosshair_check.setChecked(True)
    out = tmp_path / "hsqc.nmrproc"
    assert hsqc.save_session(out)
    assert read_session_file(out)["display"]["crosshair"] is True
    Window2D.crosshair_default = False
    reopened = Window2D(HSQC, session_data=read_session_file(out), session_path=out)
    try:
        assert reopened.crosshair_check.isChecked()
    finally:
        reopened.close()


@pytest.mark.parametrize("fmt", [f[1] for f in FORMATS])
def test_2d_image_every_format(hsqc, tmp_path, fmt):
    out = tmp_path / f"hsqc.{fmt}"
    assert hsqc.export_image(out, ImageOptions(fmt=fmt, dpi=150))
    assert out.stat().st_size > 1000


def test_2d_image_size_and_never_shows_the_crosshair(hsqc, tmp_path, qapp):
    options = ImageOptions(fmt="png", dpi=100, width_in=DEFAULT_2D_IMAGE.width_in,
                           height_in=DEFAULT_2D_IMAGE.height_in)
    on_screen = hsqc.figure.get_size_inches().copy()
    plain = tmp_path / "plain.png"
    assert hsqc.export_image(plain, options)
    hsqc.crosshair_check.setChecked(True)
    _move(hsqc, 4.0, 80.0)
    with_cross = tmp_path / "cross.png"
    assert hsqc.export_image(with_cross, options)
    with Image.open(plain) as a, Image.open(with_cross) as b:
        assert abs(a.size[0] - round(DEFAULT_2D_IMAGE.width_in * 100)) <= 2
        assert abs(a.size[1] - round(DEFAULT_2D_IMAGE.height_in * 100)) <= 2
        assert np.array_equal(np.asarray(a), np.asarray(b))
    # The window on screen is put back as it was.
    assert np.allclose(hsqc.figure.get_size_inches(), on_screen)


def test_2d_image_export_sets_its_menu_entry(hsqc):
    assert hsqc.export_image_action.shortcut().toString() == "Ctrl+E"
