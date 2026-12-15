"""Support for installed (beta) builds: version text, links, the error log and the crash dialog."""
from __future__ import annotations

import platform
import sys
import traceback
from pathlib import Path

from nmrproc import APP_NAME, __version__

HOMEPAGE_URL = "https://github.com/a-vreugdenhil/nmr-processing"
ISSUES_URL = HOMEPAGE_URL + "/issues/new"
RELEASES_URL = HOMEPAGE_URL + "/releases"
LOG_NAME = "nmrproc.log"
MAX_LOG_BYTES = 1_000_000  # start a fresh log beyond this size


def icon_path() -> Path:
    return Path(__file__).resolve().parent / "resources" / "nmrproc.png"


def is_frozen() -> bool:
    """True when running from an installed build (PyInstaller) rather than from Python."""
    return bool(getattr(sys, "frozen", False))


def version_info() -> str:
    """Version details for bug reports."""
    try:
        import PySide6
        from PySide6 import QtCore
        qt = f"PySide6 {PySide6.__version__}, Qt {QtCore.qVersion()}"
    except Exception:  # noqa: BLE001 - the details are best-effort
        qt = "Qt not loaded"
    build = "installed build" if is_frozen() else "run from Python"
    return (f"{APP_NAME} {__version__} ({build})\n"
            f"Python {platform.python_version()}, {qt}\n"
            f"{platform.system()} {platform.release()} ({platform.machine()})")


def log_dir() -> Path:
    """A per-user folder for the error log (created on demand)."""
    from PySide6 import QtCore

    location = QtCore.QStandardPaths.writableLocation(
        QtCore.QStandardPaths.StandardLocation.AppLocalDataLocation)
    folder = Path(location) if location else Path.home() / ".nmrproc"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def log_path() -> Path:
    return log_dir() / LOG_NAME


def open_log():
    """Open the error log for appending, starting afresh when it has grown large."""
    path = log_path()
    if path.exists() and path.stat().st_size > MAX_LOG_BYTES:
        path.unlink()
    return open(path, "a", encoding="utf-8", buffering=1)


def redirect_output_to_log() -> None:
    """In a windowed build there is no console: send printed output and warnings to the log."""
    try:
        handle = open_log()
    except OSError:
        return
    sys.stdout = handle
    sys.stderr = handle


def write_error(text: str) -> Path | None:
    try:
        with open_log() as handle:
            handle.write(text if text.endswith("\n") else text + "\n")
        return log_path()
    except OSError:
        return None


def install_crash_handler() -> None:
    """Show unexpected errors in a dialog (and log them) instead of failing silently."""
    def handler(kind, value, tb):
        details = "".join(traceback.format_exception(kind, value, tb))
        where = write_error(f"--- Unexpected error ---\n{version_info()}\n{details}")
        try:
            from PySide6 import QtWidgets

            box = QtWidgets.QMessageBox()
            box.setIcon(QtWidgets.QMessageBox.Icon.Critical)
            box.setWindowTitle(f"{APP_NAME}: unexpected error")
            box.setText("Something went wrong. Your work may still be usable, but please save "
                        "it and report the problem (Help > Report a problem).")
            box.setInformativeText(f"The details were written to:\n{where}" if where else "")
            box.setDetailedText(f"{version_info()}\n\n{details}")
            box.exec()
        except Exception:  # noqa: BLE001 - never let the handler itself crash
            sys.__excepthook__(kind, value, tb)

    sys.excepthook = handler
