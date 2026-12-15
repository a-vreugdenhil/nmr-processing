"""Entry point, beta-support features (version, error log, crash dialog) and packaging files."""
import re
import sys
from importlib import metadata
from pathlib import Path

import pytest

QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
from PySide6 import QtCore, QtGui

from nmrproc import __version__
from nmrproc.gui import app as app_module
from nmrproc.gui import support
from nmrproc.gui.main_window import MainWindow

ROOT = Path(__file__).resolve().parent.parent
PATH = ROOT / "testdata" / "triphenylphosphine-1H" / "10"
needs_data = pytest.mark.skipif(not PATH.exists(), reason="testdata/ folder not present")


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def log_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(support, "log_dir", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def window(qapp, monkeypatch):
    monkeypatch.setattr(MainWindow, "_ask_unsaved", lambda self: "discard")
    win = MainWindow()
    yield win
    win.close()


# ---- version ---------------------------------------------------------------------------

def test_one_version_number_everywhere():
    installed = metadata.version("nmrproc")  # pyproject reads __init__.py
    assert installed == __version__, (
        f"The installed package says {installed} but the code says {__version__}: "
        'reinstall with  pip install -e ".[dev]"  after a version change.')
    assert re.fullmatch(r"\d+\.\d+\.\d+((a|b|rc)\d+)?", __version__)


def test_version_details_for_bug_reports(qapp):
    text = support.version_info()
    assert f"ExcaliNMR {__version__}" in text and "Python" in text and "Qt" in text


def test_window_title_and_about_show_the_version(window):
    assert window.windowTitle() == f"ExcaliNMR {__version__}"
    assert __version__ in window.about_text() and support.HOMEPAGE_URL in window.about_text()


def test_about_and_packaging_carry_the_gpl_notices(window):
    """GPL 3, section 5(d): the About box shows the copyright, the license and no warranty."""
    about = window.about_text()
    assert "Copyright" in about and "GNU General Public License" in about
    assert "NO WARRANTY" in about and "MIT" not in about
    root = Path(__file__).resolve().parent.parent
    assert "GNU GENERAL PUBLIC LICENSE" in (root / "LICENSE").read_text(encoding="utf-8")
    spec = (root / "packaging" / "nmrproc.spec").read_text(encoding="utf-8")
    assert '(str(ROOT / "LICENSE"), ".")' in spec


# ---- help menu ---------------------------------------------------------------------------

def test_report_a_problem_opens_the_issue_page_and_copies_details(window, monkeypatch):
    opened = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url))
    window.report_action.trigger()
    assert opened[0].toString() == support.ISSUES_URL
    assert QtWidgets.QApplication.clipboard().text() == support.version_info()


def test_show_log_folder(window, log_folder, monkeypatch):
    opened = []
    monkeypatch.setattr(QtGui.QDesktopServices, "openUrl", lambda url: opened.append(url))
    window.log_action.trigger()
    assert Path(opened[0].toLocalFile()) == log_folder


# ---- error log and crash dialog ---------------------------------------------------------

def test_errors_are_appended_to_the_log(log_folder):
    assert support.write_error("first") == log_folder / support.LOG_NAME
    support.write_error("second")
    assert (log_folder / support.LOG_NAME).read_text().splitlines() == ["first", "second"]


def test_a_large_log_is_started_afresh(log_folder):
    (log_folder / support.LOG_NAME).write_text("x" * (support.MAX_LOG_BYTES + 1))
    support.write_error("new")
    assert (log_folder / support.LOG_NAME).read_text() == "new\n"


def test_unexpected_errors_are_shown_and_logged(qapp, log_folder, monkeypatch):
    shown = []
    monkeypatch.setattr(QtWidgets.QMessageBox, "exec", lambda self: shown.append(self.text()))
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)  # restored after the test
    support.install_crash_handler()
    try:
        raise ValueError("boom")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert "Report a problem" in shown[0]
    log = (log_folder / support.LOG_NAME).read_text()
    assert "ValueError: boom" in log and __version__ in log


def test_output_goes_to_the_log_when_there_is_no_console(log_folder, monkeypatch):
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)
    support.redirect_output_to_log()
    print("hello from a windowed build")
    sys.stdout.flush()
    assert "hello from a windowed build" in (log_folder / support.LOG_NAME).read_text()
    sys.stdout.close()


# ---- self-test and opening files ---------------------------------------------------------

@needs_data
def test_self_test_passes_on_real_data(qapp, capsys):
    assert app_module.self_test(str(PATH)) == 0
    assert "self-test OK" in capsys.readouterr().out


def test_self_test_fails_fast_without_dialogs(qapp, tmp_path, capsys):
    original = QtWidgets.QMessageBox.critical
    assert app_module.self_test(str(tmp_path / "missing")) == 2
    assert "self-test FAILED" in capsys.readouterr().out
    assert QtWidgets.QMessageBox.critical is original  # dialogs put back afterwards


@needs_data
def test_files_opened_from_the_finder_are_loaded(window, qapp):
    opener = app_module.make_file_open_filter(window)
    event = QtGui.QFileOpenEvent(str(PATH))
    assert event.type() == QtCore.QEvent.Type.FileOpen
    assert opener.eventFilter(qapp, event)
    assert window.session.loaded
    other = QtCore.QEvent(QtCore.QEvent.Type.MouseMove)
    assert not opener.eventFilter(qapp, other)


def test_sessions_and_folders_are_told_apart(monkeypatch):
    calls = []
    fake = type("W", (), {"open_session": lambda self, p: calls.append(("session", p)),
                          "load_path": lambda self, p: calls.append(("data", p))})()
    app_module._open_path(fake, "lab1.NMRPROC")
    app_module._open_path(fake, "/data/exp/10")
    assert calls == [("session", "lab1.NMRPROC"), ("data", "/data/exp/10")]


# ---- packaging files ----------------------------------------------------------------------

def test_icons_and_installer_files_are_present():
    assert support.icon_path().exists()
    for name in ("nmrproc.png", "nmrproc.ico", "nmrproc.icns"):
        assert (ROOT / "packaging" / "icons" / name).exists()
    for name in ("nmrproc.spec", "windows/nmrproc.iss", "macos/make_dmg.sh",
                 "macos/entitlements.plist", "macos/first-launch.txt", "release-notes.md"):
        assert (ROOT / "packaging" / name).exists()


def test_installer_app_id_is_fixed():
    """Changing the Windows AppId would make upgrades install a second copy."""
    iss = (ROOT / "packaging" / "windows" / "nmrproc.iss").read_text()
    assert "AppId={{8B6E2C4F-6D1A-4F3B-9C2E-5A7D1E0F4B21}" in iss


# ---- name and branding ---------------------------------------------------------------------

def test_users_see_excalinmr_but_internal_names_stay():
    """The display name changed; the package, session files and Windows AppId did not."""
    from nmrproc import APP_NAME
    from nmrproc.gui.sessionfile import EXTENSION, FORMAT

    assert APP_NAME == "ExcaliNMR"
    assert EXTENSION == ".nmrproc" and FORMAT == "nmrproc-session"
    spec = (ROOT / "packaging" / "nmrproc.spec").read_text(encoding="utf-8")
    assert 'name="ExcaliNMR.app"' in spec and 'name="ExcaliNMR",' in spec
    assert 'bundle_identifier="io.github.a-vreugdenhil.nmrproc"' in spec  # same app for macOS
    iss = (ROOT / "packaging" / "windows" / "nmrproc.iss").read_text()
    assert "AppName=ExcaliNMR" in iss and "{app}\\ExcaliNMR.exe" in iss
    assert '{autoprograms}\\nmrproc.lnk' in iss  # the old beta's shortcut is removed
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text()
    assert "dist\\ExcaliNMR\\ExcaliNMR.exe" in workflow
    assert "dist/ExcaliNMR.app/Contents/MacOS/ExcaliNMR" in workflow
    assert "nmrproc-${" not in workflow  # installer file names use the new name


def test_about_box_names_excalinmr(window):
    assert window.about_text().startswith("<h3>ExcaliNMR ")
    assert window.about_action.text() == "&About ExcaliNMR"


def test_branding_masters_and_splash_images_are_present():
    for name in ("icon_win.svg", "icon_win_small.svg", "icon_mac.svg", "icon_mac_small.svg",
                 "splash.svg", "excalinmr-mark-white.svg", "excalinmr-mark-green.svg"):
        assert (ROOT / "packaging" / "branding" / name).exists()
    resources = ROOT / "src" / "nmrproc" / "gui" / "resources"
    assert (resources / "splash.png").exists() and app_module.splash_path().exists()


def test_splash_screen_shows_the_artwork_and_status(qapp):
    splash = app_module.make_splash("Loading\u2026\tv9.9")
    assert splash is not None
    assert splash.pixmap().deviceIndependentSize().toSize() == QtCore.QSize(640, 360)
    assert splash.message() == "Loading\u2026\tv9.9"
    splash.close()


def test_splash_is_skipped_when_the_image_is_missing(qapp, monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "splash_path", lambda: tmp_path / "missing.png")
    assert app_module.make_splash("Loading") is None
