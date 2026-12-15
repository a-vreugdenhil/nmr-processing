"""The toolbar's Home button always shows the full spectrum (beta-tester report, Dec 2026).

matplotlib's Home went back to the first view the toolbar remembered; after opening a saved
session that was the session's zoom, not the whole spectrum.
"""
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)

from nmrproc.gui.main_window import MainWindow
from nmrproc.gui.toolbar import HOME_TOOLTIP, PlotToolbar

DATA = Path(__file__).resolve().parent.parent / "testdata"
TPP = DATA / "triphenylphosphine-1H" / "10"
P31 = DATA / "dppe-31P" / "10"

pytestmark = pytest.mark.skipif(not TPP.exists(), reason="testdata/ folder not present")


@pytest.fixture(autouse=True)
def never_block_on_the_unsaved_work_dialog(monkeypatch):
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def window(qapp):
    win = MainWindow()
    win.show()
    assert win.load_path(TPP)
    qapp.processEvents()
    yield win
    win.close()


def _full(win):
    return sorted((float(win._spectrum.ppm[0]), float(win._spectrum.ppm[-1])))


def _zoom(win, left, right):
    """What the zoom tool does: remember the current view, then change it."""
    win.toolbar.push_current()
    win.ax.set_xlim(left, right)


def test_home_shows_the_full_spectrum_after_opening_a_saved_session(window, qapp, tmp_path):
    window.ax.set_xlim(7.6, 7.2)  # zoomed in when the session is saved
    saved = tmp_path / "zoomed.nmrproc"
    assert window.save_session_as(saved)
    other = MainWindow()
    other.show()
    try:
        assert other.open_session(saved)
        qapp.processEvents()
        assert sorted(other.ax.get_xlim()) == pytest.approx([7.2, 7.6])  # opens as saved
        _zoom(other, 7.45, 7.35)  # the first zoom used to make the saved view "home"
        other.toolbar.home()
        assert sorted(other.ax.get_xlim()) == pytest.approx(_full(other))
    finally:
        other.close()


def test_home_after_opening_another_spectrum(window, qapp):
    _zoom(window, 7.6, 7.2)
    assert window.load_path(P31)
    qapp.processEvents()
    _zoom(window, 40.0, 20.0)
    window.toolbar.home()
    assert sorted(window.ax.get_xlim()) == pytest.approx(_full(window))


def test_back_returns_to_the_zoom_before_home(window):
    _zoom(window, 7.6, 7.2)
    window.toolbar.home()
    window.toolbar.back()
    assert sorted(window.ax.get_xlim()) == pytest.approx([7.2, 7.6])
    window.toolbar.forward()
    assert sorted(window.ax.get_xlim()) == pytest.approx(_full(window))


def test_home_also_fits_the_height_and_is_not_unsaved_work(window):
    window.ax.set_ylim(0, 1)  # squashed
    _zoom(window, 7.6, 7.2)
    window.toolbar.home()
    assert window.ax.get_ylim()[1] > 1  # height refitted like "Show full spectrum"
    assert not window._is_dirty()


def test_home_button_says_what_it_does(window):
    assert isinstance(window.toolbar, PlotToolbar)
    home = [a for a in window.toolbar.actions() if a.text() == "Home"]
    assert home and home[0].toolTip() == HOME_TOOLTIP
