"""The 2D window starts from TopSpin's referencing, and the 1D spectra along its axes line up
with the contours whatever either was referenced to."""
import json
from pathlib import Path

import numpy as np
import pytest

from nmrproc.gui.session2d import Session2D
from nmrproc.gui.sessionfile import read_session_file
from nmrproc.gui.sessionfile2d import apply_session_2d, save_session_2d

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
COSY, HSQC, PROTON = DATA / "11", DATA / "13", DATA / "10"
needs_data = pytest.mark.skipif(not COSY.exists(), reason="test data not present")


def _strongest(ppm, values, low, high):
    sel = (ppm > low) & (ppm < high)
    return float(ppm[sel][np.argmax(values[sel])])


@needs_data
def test_topspin_referencing_of_both_dimensions_is_used():
    cosy = Session2D()
    cosy.load(COSY)  # referenced in TopSpin: SR 31.4 Hz in F2 and F1
    assert cosy.reference_f2 == pytest.approx(-0.0784, abs=1e-3)
    assert cosy.reference_f1 == pytest.approx(-0.0784, abs=1e-3)
    assert cosy.referenced_as_in_topspin
    hsqc = Session2D()
    hsqc.load(HSQC)  # never referenced in TopSpin
    assert (hsqc.reference_f2, hsqc.reference_f1) == (0.0, 0.0)
    assert hsqc.referenced_as_in_topspin is False


@needs_data
def test_clear_returns_to_unreferenced():
    s = Session2D()
    s.load(COSY)
    s.clear_reference()
    assert (s.reference_f2, s.reference_f1) == (0.0, 0.0)
    assert not s.referenced_as_in_topspin


@needs_data
@pytest.mark.parametrize("path", [COSY, HSQC])
def test_1d_trace_lines_up_with_the_2d_spectrum(path):
    """The glycan 1H was referenced in TopSpin; the trace must still follow the 2D axis."""
    s = Session2D()
    s.load(path)
    ppm2, projection = s.projection("f2")
    ppm1, trace = s.trace_1d(PROTON, "f2")
    offset = _strongest(ppm1, trace, 5.2, 5.6) - _strongest(ppm2, projection, 5.2, 5.6)
    assert abs(offset) < 0.02  # within about the 2D digital resolution (2-3 Hz per point)
    s.reference_to(5.43, 5.53, 88.0, 88.0)  # moving the 2D axis moves the trace with it
    ppm1b, _ = s.trace_1d(PROTON, "f2")
    assert np.allclose(ppm1b - ppm1, 0.1)


@needs_data
def test_a_2d_session_keeps_its_own_reference(tmp_path):
    s = Session2D()
    s.load(COSY)
    s.clear_reference()  # as a session saved before TopSpin referencing was used
    path = tmp_path / "c.nmrproc"
    save_session_2d(s, path)
    other = Session2D()
    other.load(COSY)
    apply_session_2d(other, read_session_file(path))
    assert (other.reference_f2, other.reference_f1) == (0.0, 0.0)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["reference_f2"] == 0.0


@needs_data
def test_window_says_where_the_reference_came_from(monkeypatch):
    QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    from nmrproc.gui.window2d import Window2D

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(Window2D, "_ask_unsaved", lambda self: "discard")
    window = Window2D(COSY)
    app.processEvents()
    assert "as in TopSpin" in window.reference_label.text()
    window.clear_reference_button.click()
    assert window.reference_label.text() == "Not referenced."
    window.close()
