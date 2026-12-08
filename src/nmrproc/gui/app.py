"""Application entry point: ``python -m nmrproc`` or the ``nmrproc`` command.

Options (mainly for installed builds):
  nmrproc FOLDER_OR_SESSION        open a Bruker data folder or a ``.nmrproc`` session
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
    Dock icon): macOS delivers these as events rather than on the command line."""
    from PySide6 import QtCore

    class FileOpenFilter(QtCore.QObject):
        def eventFilter(self, obj, event):
            if event.type() == QtCore.QEvent.Type.FileOpen:
                _open_path(window, event.file())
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


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    os.environ.setdefault("QT_API", "pyside6")  # make matplotlib use PySide6
    from PySide6 import QtCore, QtGui, QtWidgets

    from nmrproc import __version__
    from nmrproc.gui import support

    QtCore.QCoreApplication.setApplicationName("nmrproc")  # also names the error-log folder
    QtCore.QCoreApplication.setApplicationVersion(__version__)
    if support.is_frozen() and (sys.stdout is None or sys.stderr is None):
        support.redirect_output_to_log()  # windowed builds have no console
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(argv)
    if support.icon_path().exists():
        app.setWindowIcon(QtGui.QIcon(str(support.icon_path())))

    if len(argv) > 2 and argv[1] == "--self-test":
        return self_test(argv[2])

    from nmrproc.gui.main_window import MainWindow

    support.install_crash_handler()
    window = MainWindow()
    window.show()

    opener = make_file_open_filter(window)
    app.installEventFilter(opener)
    if len(argv) > 1:  # optional: a data folder or a saved session given on the command line
        _open_path(window, argv[1])
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
