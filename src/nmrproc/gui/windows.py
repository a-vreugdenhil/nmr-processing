"""Several windows at once: the registry of open 1D and 2D windows.

* File > New window (Ctrl+N) opens an empty 1D window; each window has its own spectrum,
  settings, integrals and session file, so spectra can be compared side by side.
* The Window menu (in every 1D and 2D window) lists the open windows, arranges the 1D windows
  stacked or side by side, and can link their zoom: 1D windows showing the same nucleus then
  follow each other's ppm range.
* File > Quit closes every window, asking about unsaved work in each; Cancel stops the quit.
* Files opened from outside (double-click in the macOS Finder, the command line) go to an
  empty 1D window, or a new one, so they never replace work already open.

The registry keeps alive the windows it opened (and every 2D window) until they are closed;
other windows (made directly, as in the tests) are only listed, through weak references.
"""
from __future__ import annotations

import weakref

from PySide6 import QtCore, QtGui, QtWidgets

CASCADE_PX = 32  # a new window opens this far right and down of the one it came from


class WindowRegistry(QtCore.QObject):
    def __init__(self):
        super().__init__()
        self._refs: list[weakref.ref] = []
        self._owned: list = []  # strong references: windows the registry keeps alive
        self.link_zoom = False
        self._linking = False  # True while a linked zoom is being passed on

    # ---- the list ---------------------------------------------------------------------------

    def register(self, window, own: bool = False) -> None:
        """List a window (once); with ``own``, also keep it alive until it is destroyed."""
        if not any(r() is window for r in self._refs):
            self._refs.append(weakref.ref(window))
        if own and not any(w is window for w in self._owned):
            self._owned.append(window)
            window.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            window.destroyed.connect(lambda _obj=None, w=window: self._release(w))

    def _release(self, window) -> None:
        self._owned = [w for w in self._owned if w is not window]
        self._refs = [r for r in self._refs if r() is not None and r() is not window]

    def forget(self, window) -> None:
        """Take a closed window off the list (it may still exist in memory for a while)."""
        self._refs = [r for r in self._refs if r() is not None and r() is not window]

    def is_open(self, window) -> bool:
        """True if the window is listed, not closed and not deleted (shown or not)."""
        if not any(r() is window for r in self._refs):
            return False
        try:
            window.isVisible()
        except RuntimeError:
            return False
        return True

    def windows(self) -> list:
        """Open windows (1D and 2D, minimized ones included) in the order they were opened.

        Only windows on screen count: a closed 1D window can live on in memory."""
        alive = []
        for ref in self._refs:
            window = ref()
            if window is None:
                continue
            try:
                shown = window.isVisible()  # raises once Qt has deleted the window
            except RuntimeError:
                continue
            if shown:
                alive.append(window)
        return alive

    def windows_1d(self) -> list:
        from nmrproc.gui.main_window import MainWindow

        return [w for w in self.windows() if isinstance(w, MainWindow)]

    # ---- opening ----------------------------------------------------------------------------

    def new_window(self, near=None):
        """A new, empty 1D window, shown a little offset from ``near``."""
        from nmrproc.gui.main_window import MainWindow

        window = MainWindow()
        self.register(window, own=True)
        if near is not None:
            window._last_dir = near._last_dir
            window._save_dir = near._save_dir
            window.resize(near.size())
            window.move(near.pos() + QtCore.QPoint(CASCADE_PX, CASCADE_PX))
        window.show()
        window.raise_()
        window.activateWindow()
        return window

    def window_for_new_data(self, preferred=None):
        """Where outside data should go: ``preferred`` or another 1D window if it holds nothing
        yet, otherwise a new window."""
        candidates = self.windows_1d()
        if preferred is not None:
            candidates = [preferred] + [w for w in candidates if w is not preferred]
        for window in candidates:
            if not window.session.loaded:
                return window
        return self.new_window(near=preferred or (candidates[0] if candidates else None))

    def open_path(self, path: str, preferred=None):
        """Open a data folder, JCAMP-DX file or session from outside the program."""
        from nmrproc.gui.main_window import MainWindow

        text = str(path)
        session = text.lower().endswith(".nmrproc")
        if session and MainWindow._is_2d_session(text) or MainWindow._is_2d(text):
            window = preferred or (self.windows_1d() or [None])[0] or self.new_window()
        else:
            window = self.window_for_new_data(preferred)
        if session:
            window.open_session(text)
        else:
            window.load_path(text)
        return window

    # ---- closing ----------------------------------------------------------------------------

    def quit_all(self) -> bool:
        """Close every window (each asks about its unsaved work); False if one said Cancel."""
        for window in reversed(self.windows()):
            if not window.close():
                return False
        return True

    # ---- arranging and linked zoom ----------------------------------------------------------

    def arrange(self, side_by_side: bool, around=None) -> None:
        """Tile the 1D windows over the screen: stacked (one above the other, for comparing
        spectra on the same ppm scale) or side by side."""
        windows = [w for w in self.windows_1d() if w.isVisible()]
        if not windows:
            return
        screen = (around.screen() if around is not None else None) or \
            QtGui.QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        n = len(windows)
        for i, window in enumerate(windows):
            if window.isMinimized() or window.isMaximized():
                window.showNormal()
            if side_by_side:
                width = area.width() // n
                rect = QtCore.QRect(area.left() + i * width, area.top(), width, area.height())
            else:
                height = area.height() // n
                rect = QtCore.QRect(area.left(), area.top() + i * height, area.width(), height)
            frame = window.frameGeometry().size() - window.geometry().size()
            window.move(rect.topLeft())
            window.resize(max(200, rect.width() - frame.width()),
                          max(150, rect.height() - frame.height()))

    def zoom_changed(self, source, xlim) -> None:
        """Pass a 1D window's new ppm range on to the other 1D windows of the same nucleus."""
        if not self.link_zoom or self._linking or not source.session.loaded:
            return
        nucleus = source.session.fid.nucleus
        self._linking = True
        try:
            for window in self.windows_1d():
                if (window is not source and window.session.loaded
                        and window.session.fid.nucleus == nucleus):
                    window.show_ppm_range(xlim)
        finally:
            self._linking = False


_REGISTRY: WindowRegistry | None = None


def registry() -> WindowRegistry:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = WindowRegistry()
    return _REGISTRY


def build_window_menu(window) -> QtWidgets.QMenu:
    """The Window menu for a 1D or 2D window; its list of windows is rebuilt each time it opens."""
    menu = window.menuBar().addMenu("&Window")

    def rebuild():
        menu.clear()
        reg = registry()
        new = menu.addAction("&New 1D window")  # Ctrl+N is on the 1D File menu
        new.triggered.connect(lambda _c=False: reg.new_window(near=window))
        menu.addSeparator()
        stacked = menu.addAction("Arrange 1D windows &stacked")
        stacked.triggered.connect(lambda _c=False: reg.arrange(False, around=window))
        side = menu.addAction("Arrange 1D windows side by &side")
        side.triggered.connect(lambda _c=False: reg.arrange(True, around=window))
        link = menu.addAction("&Link zoom of 1D windows (same nucleus)")
        link.setCheckable(True)
        link.setChecked(reg.link_zoom)
        link.toggled.connect(lambda on: setattr(reg, "link_zoom", on))
        menu.addSeparator()
        for other in reg.windows():
            item = menu.addAction(other.windowTitle() or "ExcaliNMR")
            item.setCheckable(True)
            item.setChecked(other is window)
            item.triggered.connect(lambda _c=False, w=other: _bring_forward(w))

    menu.aboutToShow.connect(rebuild)
    rebuild()
    return menu


def _bring_forward(window) -> None:
    if window.isMinimized():
        window.showNormal()
    window.show()
    window.raise_()
    window.activateWindow()
