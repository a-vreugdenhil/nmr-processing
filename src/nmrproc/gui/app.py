"""ExcaliNMR entry point: ``python -m nmrproc`` or the ``nmrproc`` / ``excalinmr`` command.

Options (mainly for installed builds):
  nmrproc FOLDER_OR_SESSION        open a Bruker or Varian data folder, a JCAMP-DX file or a
                                   ``.nmrproc`` session
  nmrproc --self-test FOLDER       load and process a data set without showing the window, then
                                   exit with 0 if it worked (used by the release workflow)
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path


def _open_path(window, path: str) -> None:
    if path.lower().endswith(".nmrproc"):
        window.open_session(path)
    else:
        window.load_path(path)


def make_file_open_filter(window):
    """An event filter that opens files double-clicked in the macOS Finder (or dropped on the
    Dock icon): macOS delivers these as events rather than on the command line.

    The file goes to ``window`` if it is still empty, else to another empty 1D window or a new
    one, so opening a file never replaces work that is already open."""
    from PySide6 import QtCore

    from nmrproc.gui.windows import registry

    class FileOpenFilter(QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.Type.FileOpen:
                alive = window if registry().is_open(window) else None
                registry().open_path(event.file(), preferred=alive)
                return True
            return False

    return FileOpenFilter()


def self_test(data_path: str) -> int:
    """Load, process and export a data set; 0 if everything worked."""
    from PySide6 import QtWidgets

    box = QtWidgets.QMessageBox
    names = ("critical", "warning", "information", "question")
    saved = {name: box.__dict__[name] for name in names}
    messages = []

    def no_dialog(_parent, title, text, *args, **kwargs):  # nobody can click in a build job
        messages.append(f"{title}: {text}")
        return box.StandardButton.Cancel

    for name in names:
        setattr(box, name, staticmethod(no_dialog))
    try:
        return _run_self_test(data_path, messages)
    finally:
        for name, original in saved.items():
            setattr(box, name, original)


def _run_self_test(data_path, messages) -> int:
    import numpy as np

    from nmrproc.gui.main_window import MainWindow

    window = MainWindow()
    if not window.load_path(data_path) or messages:
        print("self-test FAILED:", *messages or ["the data could not be loaded"], sep="\n")
        return 2
    window.auto_phase_button.click()
    window.peaks_check.setChecked(True)
    spectrum = window._spectrum
    if spectrum is None or not np.all(np.isfinite(spectrum.real)):
        return 3
    with tempfile.TemporaryDirectory() as folder:
        out = Path(folder) / "spectrum.csv"
        if not window.export_spectrum(out) or out.stat().st_size == 0:
            return 4
        failed = _check_image_export(window, Path(folder))
        if failed or messages:
            print("self-test FAILED: image export", *failed, *messages, sep="\n")
            return 5
    print(f"self-test OK: {len(spectrum.ppm)} points, images: TIFF, PNG, PDF, SVG")
    return 0


def _check_image_export(window, folder: Path) -> list[str]:
    """Write every image format the program offers; the names of any that fail.

    Matplotlib loads its PDF/SVG writers only when saving, so a build that leaves one out
    still starts and shows spectra; this catches it before testers do (beta 1 lacked PDF).
    """
    from nmrproc.gui.image_export import FORMATS, ImageOptions

    failed = []
    for _text, fmt, _filter, _bitmap in FORMATS:
        out = folder / f"spectrum.{fmt}"
        ok = window.export_image(out, ImageOptions(fmt=fmt, dpi=150))
        if not ok or not out.exists() or out.stat().st_size == 0:
            failed.append(fmt.upper())
    return failed


def splash_path() -> Path:
    """The splash image (drawn at twice its 640 x 360 size for sharp high-DPI screens)."""
    return Path(__file__).resolve().parent / "resources" / "splash@2x.png"


def make_splash(status: str):
    """A splash screen showing the ExcaliNMR artwork with a status line along the bottom.

    The line is drawn here rather than in the image, so the version can never go stale.
    Returns None if the image is missing (the program then simply starts without it).
    """
    from PySide6 import QtCore, QtGui, QtWidgets

    pixmap = QtGui.QPixmap(str(splash_path()))
    if pixmap.isNull():
        return None
    pixmap.setDevicePixelRatio(2.0)  # 1280 x 720 pixels shown at 640 x 360

    class Splash(QtWidgets.QSplashScreen):
        def drawContents(self, painter):
            font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
            font.setPointSizeF(10)
            painter.setFont(font)
            painter.setPen(QtGui.QColor("#b9d3c8"))
            area = self.rect().adjusted(48, 0, -48, -30)
            left, _, right = self.message().partition("\t")
            bottom = QtCore.Qt.AlignmentFlag.AlignBottom
            painter.drawText(area, bottom | QtCore.Qt.AlignmentFlag.AlignLeft, left)
            painter.drawText(area, bottom | QtCore.Qt.AlignmentFlag.AlignRight, right)

    splash = Splash(pixmap)
    splash.showMessage(status)
    return splash


def show_splash(app):
    from nmrproc import __version__

    splash = make_splash(f"Loading\u2026\tv{__version__} \u00b7 GPL-3.0")
    if splash is not None:
        splash.show()
        app.processEvents()  # paint it now, before the slow imports
    return splash


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    os.environ.setdefault("QT_API", "pyside6")  # make matplotlib use PySide6
    from PySide6 import QtCore, QtGui, QtWidgets

    from nmrproc import __version__
    from nmrproc.gui import support

    # The internal name stays "nmrproc": it names the error-log folder (and settings), so
    # renaming it would hide an existing log. Windows and dialogs show nmrproc.APP_NAME.
    QtCore.QCoreApplication.setApplicationName("nmrproc")
    QtCore.QCoreApplication.setApplicationVersion(__version__)
    if support.is_frozen() and (sys.stdout is None or sys.stderr is None):
        support.redirect_output_to_log()  # windowed builds have no console
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(argv)
    if support.icon_path().exists():
        app.setWindowIcon(QtGui.QIcon(str(support.icon_path())))

    if len(argv) > 2 and argv[1] == "--self-test":
        return self_test(argv[2])

    # Show the splash before the slow imports (numpy, matplotlib, nmrglue and the window), so
    # a double-click is answered at once; it closes when the main window appears.
    splash = show_splash(app)

    from nmrproc.gui.main_window import MainWindow
    from nmrproc.gui.windows import registry

    support.install_crash_handler()
    window = MainWindow()
    registry().register(window, own=True)  # File > New window adds more
    window.show()
    if splash is not None:
        splash.finish(window)

    opener = make_file_open_filter(window)
    app.installEventFilter(opener)
    if len(argv) > 1:  # optional: data folders, JCAMP-DX files or sessions on the command line
        _open_path(window, argv[1])
        for extra in argv[2:]:  # each further one in a window of its own
            registry().open_path(extra, preferred=window)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
