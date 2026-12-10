"""Starting from TopSpin's processing (window, line broadening, referencing), per-nucleus
defaults, 19F/29Si reference standards and INEPT as a mixed-sign experiment."""
import re
import shutil
from pathlib import Path

import pytest

from nmrproc.gui.session import COMMON_REFERENCES, DEFAULT_LB_OTHER_HZ, Session
from nmrproc.gui.sessionfile import apply_session_data, read_session_file, save_session
from nmrproc.phasing import is_mixed_sign_experiment

DATA = Path(__file__).resolve().parent.parent / "testdata"
GLYCAN_1H = DATA / "glycan-1d-2d" / "10"
GLYCAN_13C = DATA / "glycan-1d-2d" / "14"
SILANOL_1H = DATA / "dimethylphenylsilanol" / "10"
SILANOL_29SI = DATA / "dimethylphenylsilanol" / "11"
PHOSPHORUS = DATA / "dppe-31P" / "10"

needs_data = pytest.mark.skipif(not SILANOL_1H.exists(), reason="test data not present")


def _peak_near(session, ppm, window=0.1):
    spec = session.spectrum()
    found = [p for p in session.all_peaks(spec) if abs(p.ppm - ppm) < window]
    return max(found, key=lambda p: abs(p.height)) if found else None


def _copy(src, tmp_path, keep_procs=True):
    """A copy of an experiment folder, optionally without TopSpin's processing (pdata)."""
    dest = tmp_path / "1" / src.name
    shutil.copytree(src, dest)
    if not keep_procs:
        shutil.rmtree(dest / "pdata")
    return dest


def _set_procs(folder, **values):
    procs = folder / "pdata" / "1" / "procs"
    text = procs.read_text(encoding="latin-1")
    for key, value in values.items():
        text = re.sub(rf"^##\$({key})= .*$", rf"##$\1= {value}", text, flags=re.MULTILINE)
    procs.write_text(text, encoding="latin-1")


# ---- referencing ---------------------------------------------------------------------------


@needs_data
def test_topspin_referencing_is_used_on_load():
    session = Session()
    session.load(SILANOL_1H)  # referenced in TopSpin to the C6D6 residual (7.16 ppm)
    assert session.settings.reference_shift == pytest.approx(-0.2106, abs=1e-3)
    assert session.topspin_reference == session.settings.reference_shift
    session.auto_phase()
    assert _peak_near(session, 7.16, window=0.02) is not None


@needs_data
def test_clearing_returns_to_the_unreferenced_axis():
    session = Session()
    session.load(GLYCAN_1H)
    assert session.settings.reference_shift == pytest.approx(-0.0784, abs=1e-3)
    session.clear_reference()
    assert session.settings.reference_shift == 0.0
    assert session.topspin_reference == pytest.approx(-0.0784, abs=1e-3)


@needs_data
def test_unreferenced_data_stay_unreferenced():
    for path in (GLYCAN_13C, PHOSPHORUS, SILANOL_29SI):
        session = Session()
        session.load(path)
        assert session.settings.reference_shift == 0.0
        assert session.topspin_reference == 0.0


@needs_data
def test_a_session_file_keeps_its_own_reference(tmp_path):
    session = Session()
    session.load(SILANOL_1H)
    session.clear_reference()  # e.g. a file saved by beta 1, which ignored TopSpin's reference
    path = tmp_path / "s.nmrproc"
    save_session(session, path)
    other = Session()
    other.load(SILANOL_1H)
    apply_session_data(other, read_session_file(path))
    assert other.settings.reference_shift == 0.0  # reopens exactly as saved


# ---- processing defaults -------------------------------------------------------------------


@needs_data
@pytest.mark.parametrize("path, lb", [(GLYCAN_1H, 0.3), (GLYCAN_13C, 1.0), (PHOSPHORUS, 1.0),
                                      (SILANOL_29SI, 1.0)])
def test_line_broadening_comes_from_topspin(path, lb):
    session = Session()
    session.load(path)
    assert session.settings.window == "exponential"
    assert session.settings.lb_hz == pytest.approx(lb)


@needs_data
@pytest.mark.parametrize("path, lb", [(GLYCAN_1H, 0.3), (GLYCAN_13C, DEFAULT_LB_OTHER_HZ),
                                      (SILANOL_29SI, DEFAULT_LB_OTHER_HZ)])
def test_per_nucleus_defaults_without_topspin_processing(path, lb, tmp_path):
    folder = _copy(path, tmp_path, keep_procs=False)
    session = Session()
    session.load(folder)
    assert session.settings.lb_hz == pytest.approx(lb)
    assert session.settings.reference_shift == 0.0
    session.auto_phase()
    assert session.spectrum() is not None


@needs_data
def test_other_topspin_windows(tmp_path):
    folder = _copy(GLYCAN_13C, tmp_path)
    _set_procs(folder, WDW=2, LB=-2.0, GB=0.3)
    session = Session()
    session.load(folder)
    assert (session.settings.window, session.settings.lb_hz, session.settings.gb) == \
        ("gaussian", -2.0, 0.3)
    _set_procs(folder, WDW=4, SSB=2)
    session.load(folder)
    assert (session.settings.window, session.settings.ssb) == ("qsine", 2.0)
    _set_procs(folder, WDW=2, LB=1.0, GB=0.0)  # not a usable Gaussian: exponential instead
    session.load(folder)
    assert session.settings.window == "exponential"


# ---- reference standards and INEPT ---------------------------------------------------------


def test_reference_standards_for_19f_and_29si():
    fluorine = {label: ppm for label, nucleus, ppm in COMMON_REFERENCES if nucleus == "19F"}
    silicon = {label: ppm for label, nucleus, ppm in COMMON_REFERENCES if nucleus == "29Si"}
    assert fluorine["CFCl3"] == 0.0 and fluorine["C6F6"] == -164.9
    assert fluorine["Trifluoroacetic acid (TFA)"] == -76.55
    assert fluorine["Trifluorotoluene (PhCF3)"] == -63.72
    assert silicon == {"TMS": 0.0}


@pytest.mark.parametrize("name", ["ineptrd", "INEPT", "ineptnd", "inept+"])
def test_inept_is_mixed_sign(name):
    assert is_mixed_sign_experiment(name)


@needs_data
def test_29si_inept_opens_as_mixed_sign():
    session = Session()
    session.load(SILANOL_29SI)
    assert session.settings.mixed_sign
    session.auto_phase()
    peak = _peak_near(session, -1.24, window=0.3)  # the single 29Si signal (unreferenced)
    assert peak is not None and peak.height > 0


# ---- window --------------------------------------------------------------------------------


@needs_data
def test_window_says_where_the_reference_came_from():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    from nmrproc.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindow()
    window._ask_unsaved = lambda: "discard"
    assert window.load_path(SILANOL_1H)
    app.processEvents()
    assert "as in TopSpin" in window.reference_label.text()
    window.clear_reference_button.click()
    assert window.reference_label.text().startswith("Not referenced")
    assert window.load_path(GLYCAN_13C)
    assert window.reference_label.text().startswith("Not referenced")
    window.close()
