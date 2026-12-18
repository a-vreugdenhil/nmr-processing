"""Several program windows: File > New window, the Window menu, Quit, linked zoom, Finder
opening. (Window *functions*, apodization, are tested in test_windows.py.)"""
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from PySide6 import QtCore, QtGui

from nmrproc.gui import app as app_module
from nmrproc.gui.main_window import MainWindow
from nmrproc.gui.windows import registry

DATA = Path(__file__).resolve().parent.parent / "testdata"
PROTON = DATA / "triphenylphosphine-1H" / "10"
PROTON_2 = DATA / "glycan-1d-2d" / "10"
PHOSPHORUS = DATA / "dppe-31P" / "10"
HSQC = DATA / "glycan-1d-2d" / "13"
pytestmark = pytest.mark.skipif(not HSQC.exists(), reason="testdata/ folder not present")


@pytest.fixture(scope="module")
def qapp():
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    app.setQuitOnLastWindowClosed(False)  # closing every window must not end the test run
    return app


@pytest.fixture(autouse=True)
def clean_registry(qapp, monkeypatch):
    """Each test starts with no windows and answers 'discard' to unsaved-work questions."""
    from nmrproc.gui.window2d import Window2D

    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")
    _close_all(qapp)
    registry().link_zoom = False
    yield
    registry().link_zoom = False
    _close_all(qapp)


def _close_all(qapp):
    for window in registry().windows():
        window.close()
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()


def _settle(qapp):
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()


def _first_window(path=None):
    window = MainWindow()
    registry().register(window, own=True)
    window.show()
    if path is not None:
        assert window.load_path(path)
    return window


def test_new_window_is_empty_independent_and_offset(qapp):
    first = _first_window(PROTON)
    first._last_dir = "/somewhere/data"
    second = registry().new_window(near=first)
    assert second is not first and not second.session.loaded
    assert second._last_dir == "/somewhere/data"  # the Open dialog starts in the same place
    assert registry().windows_1d() == [first, second]
    assert second.pos() == first.pos() + QtCore.QPoint(32, 32)
    assert second.load_path(PROTON_2)
    second.p0_slider.spin.setValue(40.0)
    assert first.session.fid.path != second.session.fid.path
    assert first.session.settings.p0 != pytest.approx(40.0)  # each window keeps its own work


def test_file_menu_new_and_close_window(qapp):
    first = _first_window()
    first.new_window_action.trigger()
    assert len(registry().windows_1d()) == 2
    newest = registry().windows_1d()[-1]
    newest.close_window_action.trigger()
    _settle(qapp)
    assert registry().windows_1d() == [first]


def test_finder_files_never_replace_open_work(qapp):
    first = _first_window(PROTON)
    opener = app_module.make_file_open_filter(first)
    assert opener.eventFilter(qapp, QtGui.QFileOpenEvent(str(PROTON_2)))
    windows = registry().windows_1d()
    assert len(windows) == 2 and windows[0] is first
    assert Path(first.session.fid.path) == PROTON  # untouched
    assert Path(windows[1].session.fid.path) == PROTON_2
    # An empty window is used rather than opening yet another one.
    empty = registry().new_window(near=first)
    registry().open_path(str(PHOSPHORUS), preferred=first)
    assert len(registry().windows_1d()) == 3 and empty.session.loaded


def test_2d_data_from_the_finder_opens_a_2d_window(qapp):
    first = _first_window(PROTON)
    registry().open_path(str(HSQC), preferred=first)
    assert len(registry().windows_1d()) == 1 and len(registry().windows()) == 2


def test_2d_window_outlives_the_1d_window_that_opened_it(qapp):
    first = _first_window(PROTON)
    assert first.load_path(HSQC)
    two_d = first._windows_2d[0]
    first.close()
    _settle(qapp)
    assert registry().windows() == [two_d]
    assert two_d.isVisible() and two_d.session.loaded


def test_quit_closes_every_window_but_cancel_stops_it(qapp, monkeypatch):
    first = _first_window(PROTON)
    second = registry().new_window(near=first)
    assert second.load_path(PROTON_2)
    second.p0_slider.spin.setValue(25.0)  # unsaved work in the newer window
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "cancel")
    assert registry().quit_all() is False
    _settle(qapp)
    assert len(registry().windows_1d()) == 2  # nothing closed: the newest is asked first
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    assert registry().quit_all() is True
    _settle(qapp)
    assert registry().windows() == []


def test_linked_zoom_follows_windows_of_the_same_nucleus(qapp):
    first = _first_window(PROTON)
    second = registry().new_window(near=first)
    assert second.load_path(PROTON_2)
    third = registry().new_window(near=first)
    assert third.load_path(PHOSPHORUS)
    before_second = second.ax.get_xlim()
    before_third = third.ax.get_xlim()
    first.ax.set_xlim(8.0, 7.0)
    assert second.ax.get_xlim() == pytest.approx(before_second)  # not linked yet
    registry().link_zoom = True
    first.ax.set_xlim(7.8, 7.2)
    assert second.ax.get_xlim() == pytest.approx((7.8, 7.2))
    assert third.ax.get_xlim() == pytest.approx(before_third)  # 31P: a different nucleus
    second.ax.set_xlim(7.6, 7.3)  # works both ways
    assert first.ax.get_xlim() == pytest.approx((7.6, 7.3))


def test_window_menu_lists_and_arranges_windows(qapp):
    first = _first_window(PROTON)
    second = registry().new_window(near=first)
    menu = next(a.menu() for a in first.menuBar().actions() if a.text() == "&Window")
    menu.aboutToShow.emit()
    titles = [a.text() for a in menu.actions() if a.isCheckable()]
    assert first.windowTitle() in titles and second.windowTitle() in titles
    link = next(a for a in menu.actions() if a.text().startswith("&Link zoom"))
    link.trigger()
    assert registry().link_zoom
    registry().arrange(side_by_side=False, around=first)
    qapp.processEvents()
    assert first.y() < second.y() and first.x() == second.x()
    registry().arrange(side_by_side=True, around=first)
    qapp.processEvents()
    assert first.x() < second.x()


def test_2d_window_has_the_window_menu_too(qapp):
    first = _first_window(PROTON)
    assert first.load_path(HSQC)
    two_d = first._windows_2d[0]
    assert "&Window" in [a.text() for a in two_d.menuBar().actions()]


def test_command_line_opens_several_files_in_their_own_windows(qapp, monkeypatch):
    shown = []
    monkeypatch.setattr(QtWidgets.QApplication, "exec", lambda *a: shown.append(1) or 0)
    monkeypatch.setattr(app_module, "show_splash", lambda app: None)
    from nmrproc.gui import support

    monkeypatch.setattr(support, "install_crash_handler", lambda: None)
    assert app_module.main(["excalinmr", str(PROTON), str(PROTON_2)]) == 0
    paths = sorted(str(w.session.fid.path) for w in registry().windows_1d())
    assert paths == sorted([str(PROTON), str(PROTON_2)]) and shown == [1]


def test_2d_flip_turns_the_spectrum_upside_down(qapp):
    import numpy as np

    first = _first_window()
    assert first.load_path(HSQC)
    two_d = first._windows_2d[0]
    before = two_d.session.spectrum().data.copy()
    p0 = two_d.session.settings.f2.p0
    two_d.flip_phase_button.click()
    assert np.allclose(two_d.session.spectrum().data, -before, atol=1e-6 * abs(before).max())
    assert two_d.phase_sliders[("f2", "p0")].value() == pytest.approx(
        two_d.session.settings.f2.p0, abs=0.05)  # the slider shows one decimal
    assert two_d.windowTitle().endswith("*")  # an unsaved change
    two_d.flip_phase_button.click()
    assert two_d.session.settings.f2.p0 == pytest.approx(p0)
