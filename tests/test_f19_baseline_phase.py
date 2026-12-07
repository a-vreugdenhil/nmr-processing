"""Rolling baselines and broad backgrounds: smooth baseline, checked auto-phase, 19F real data."""
import json
from pathlib import Path

import numpy as np
import pytest

from nmrproc.baseline import (
    FLEXIBILITY_CHOICES,
    correct_baseline,
    find_baseline_points,
    smooth_baseline,
)
from nmrproc.data import Spectrum
from nmrproc.gui.session import Session
from nmrproc.gui.sessionfile import (
    SessionFileError,
    apply_session_data,
    read_session_file,
    save_session,
)
from nmrproc.io import load_fid_1d, read_proc_params
from nmrproc.phasing import auto_phase, auto_phase_checked, auto_phase_mixed, peak_groups
from nmrproc.processing import process_1d

DATA = Path(__file__).resolve().parent.parent / "testdata"
F19 = DATA / "PFOA-TFE-F-19-80ppm" / "10"
OTHERS = [DATA / "triphenylphosphine-1H" / "10", DATA / "dppe-31P" / "10",
          DATA / "glycan-1d-2d" / "10", DATA / "glycan-1d-2d" / "14"]
# Phase found from the peak groups by hand (all peaks positive): -18.9 / -453.2 degrees.
F19_PHASE = (-18.9, -453.2)
# PFOA, CF3(CF2)6COOH: CF3 at -80.5 ppm (3F), CF2 groups at -117 (2F), -121.3..-123 (4 CF2 = 8F)
# and -125.8 (2F) ppm. Integral windows and the expected ratios relative to the CF3.
F19_WINDOWS = [(-80.3, -80.75), (-116.8, -117.25), (-121.3, -123.0), (-125.5, -126.0)]
F19_RATIOS = [1.0, 2 / 3, 8 / 3, 2 / 3]

needs_f19 = pytest.mark.skipif(not F19.exists(), reason="19F test data not present")


def _synthetic(n=16384, seed=3):
    """Narrow peaks on a rolling baseline with a broad hump, plus noise.

    Gaussian lines are used because Lorentzian tails partly count as baseline for any method,
    which would blur what these tests measure: how well the background itself is removed.
    """
    x = np.linspace(0.0, 1.0, n)
    peaks = np.zeros(n)
    for centre, height in ((0.2, 1.0), (0.45, 0.6), (0.47, 0.6), (0.7, 0.3)):
        peaks += height * np.exp(-0.5 * ((x - centre) / 0.0012) ** 2)
    background = (0.05 * np.sin(2 * np.pi * 3 * x) + 0.08 * np.exp(-((x - 0.85) / 0.05) ** 2)
                  - 0.03 * x)
    noise = np.random.default_rng(seed).normal(0.0, 0.0005, n)
    spec = Spectrum(data=(peaks + background + noise).astype(complex),
                    ppm=np.linspace(200.0, -40.0, n), sw_hz=90000.0, sf_mhz=376.0)
    return spec, peaks


def _ppm_sum(spec, start, end):
    i0, i1 = sorted((int(np.argmin(np.abs(spec.ppm - start))),
                     int(np.argmin(np.abs(spec.ppm - end)))))
    return float(spec.real[i0:i1 + 1].sum())


# ---- smooth baseline ------------------------------------------------------------------------


def test_smooth_baseline_removes_a_rolling_background_and_keeps_peak_areas():
    spec, peaks = _synthetic()
    smooth = correct_baseline(spec, method="smooth")
    poly = correct_baseline(spec, method="polynomial", order=5)
    mask = find_baseline_points(spec.real)
    assert np.std(smooth.real[mask]) < 0.2 * np.std(poly.real[mask])
    for start, end in ((169.0, 151.0), (98.0, 83.0)):
        truth = _ppm_sum(Spectrum(peaks.astype(complex), spec.ppm, spec.sw_hz, spec.sf_mhz),
                         start, end)
        assert _ppm_sum(smooth, start, end) == pytest.approx(truth, rel=0.03)
    assert smooth.info["baseline_method"] == "smooth"
    assert poly.info["baseline_order"] == 5


def test_flexibility_choices_and_errors():
    assert FLEXIBILITY_CHOICES["stiff"] > FLEXIBILITY_CHOICES["normal"] > \
        FLEXIBILITY_CHOICES["flexible"]
    spec, _ = _synthetic()
    with pytest.raises(ValueError):
        correct_baseline(spec, method="spline")
    with pytest.raises(ValueError):
        smooth_baseline(spec.real, np.zeros(len(spec.real), dtype=bool))


def test_smooth_baseline_on_a_flat_baseline_changes_almost_nothing():
    spec, peaks = _synthetic()
    flat = Spectrum(data=(peaks + 0.0005 * np.random.default_rng(1).normal(size=len(peaks))
                          ).astype(complex), ppm=spec.ppm, sw_hz=spec.sw_hz, sf_mhz=spec.sf_mhz)
    out = correct_baseline(flat, method="smooth")
    assert np.max(np.abs(out.real - flat.real)) < 0.005


# ---- checked auto-phase ---------------------------------------------------------------------


@pytest.mark.parametrize("path", OTHERS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_checked_auto_phase_leaves_ordinary_spectra_alone(path):
    if not path.exists():
        pytest.skip("test data not present")
    fid = load_fid_1d(path)
    procs = read_proc_params(path)
    spec = process_1d(fid, lb_hz=float(procs["LB"]), si=int(procs["SI"]))
    mixed = fid.pulse_program.startswith("jmod")
    first = auto_phase_mixed(spec) if mixed else auto_phase(spec)
    assert auto_phase_checked(spec, mixed_sign=mixed) == pytest.approx(first)


@needs_f19
def test_checked_auto_phase_rescues_the_19f_spectrum():
    spec = process_1d(load_fid_1d(F19), lb_hz=0.3, si=65536)
    p0, p1 = auto_phase_checked(spec)
    assert len(peak_groups(spec.data)) >= 4
    # Within 10 degrees of the hand-found phase at every PFOA/TFE peak group.
    for ppm in (-76.4, -80.5, -117.0, -122.2, -125.8):
        x = int(np.argmin(np.abs(spec.ppm - ppm))) / len(spec.ppm)
        diff = (p0 + p1 * x) - (F19_PHASE[0] + F19_PHASE[1] * x)
        assert abs((diff + 180.0) % 360.0 - 180.0) < 10.0
    # The plain entropy method alone is badly off at some peaks (the reason for the check).
    q0, q1 = auto_phase(spec)
    worst = 0.0
    for ppm in (-76.4, -80.5, -117.0, -122.2, -125.8):
        x = int(np.argmin(np.abs(spec.ppm - ppm))) / len(spec.ppm)
        diff = (q0 + q1 * x) - (F19_PHASE[0] + F19_PHASE[1] * x)
        worst = max(worst, abs((diff + 180.0) % 360.0 - 180.0))
    assert worst > 30.0


# ---- the 19F data set in the program ---------------------------------------------------------


def _f19_ratios(session):
    spec = session.spectrum()
    areas = [_ppm_sum(spec, a, b) for a, b in F19_WINDOWS]
    return [a / areas[0] for a in areas]


@needs_f19
def test_19f_integrals_with_the_default_smooth_baseline():
    session = Session()
    session.load(F19)
    session.auto_phase()
    session.settings.baseline = True
    assert session.settings.baseline_method == "smooth"
    for found, expected in zip(_f19_ratios(session), F19_RATIOS, strict=True):
        assert found == pytest.approx(expected, rel=0.05)


@needs_f19
def test_19f_polynomial_baseline_is_what_went_wrong():
    session = Session()
    session.load(F19)
    session.settings.p0, session.settings.p1, session.settings.pivot = (*F19_PHASE, 0.0)
    session.settings.baseline = True
    session.settings.baseline_method = "polynomial"
    ratios = _f19_ratios(session)
    assert min(ratios) < 0.3  # negative or far too small integrals, as reported by testers
    session.settings.baseline_method = "smooth"
    for found, expected in zip(_f19_ratios(session), F19_RATIOS, strict=True):
        assert found == pytest.approx(expected, rel=0.05)


# ---- sessions -------------------------------------------------------------------------------


@needs_f19
def test_baseline_choice_is_saved_and_old_files_keep_the_polynomial(tmp_path):
    session = Session()
    session.load(F19)
    session.settings.baseline = True
    session.settings.baseline_flexibility = "flexible"
    path = tmp_path / "f19.nmrproc"
    save_session(session, path)
    data = read_session_file(path)
    assert data["settings"]["baseline_method"] == "smooth"
    other = Session()
    other.load(F19)
    apply_session_data(other, data)
    assert other.settings.baseline_flexibility == "flexible"
    # A file saved before the smooth curve existed has no baseline_method: polynomial.
    del data["settings"]["baseline_method"]
    del data["settings"]["baseline_flexibility"]
    apply_session_data(other, data)
    assert other.settings.baseline_method == "polynomial"


@needs_f19
@pytest.mark.parametrize("key, value", [("baseline_method", "spline"),
                                        ("baseline_flexibility", "wobbly"),
                                        ("baseline_method", 3)])
def test_bad_baseline_choices_are_refused(tmp_path, key, value):
    session = Session()
    session.load(F19)
    path = tmp_path / "s.nmrproc"
    save_session(session, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["settings"][key] = value
    with pytest.raises(SessionFileError):
        apply_session_data(session, data)


# ---- window --------------------------------------------------------------------------------


@needs_f19
def test_baseline_controls_in_the_window():
    QtWidgets = pytest.importorskip("PySide6.QtWidgets", exc_type=ImportError)
    from nmrproc.gui.main_window import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    window = MainWindow()
    window._ask_unsaved = lambda: "discard"
    window.show()
    assert window.load_path(F19)
    app.processEvents()
    assert window.baseline_method_combo.currentData() == "smooth"
    assert window.flexibility_combo.isVisibleTo(window)
    assert not window.order_spin.isVisibleTo(window)
    window.baseline_method_combo.setCurrentIndex(window.baseline_method_combo.findData(
        "polynomial"))
    assert window.session.settings.baseline_method == "polynomial"
    assert window.order_spin.isVisibleTo(window)
    assert not window.flexibility_combo.isVisibleTo(window)
    window.baseline_method_combo.setCurrentIndex(0)
    window.flexibility_combo.setCurrentIndex(window.flexibility_combo.findData("stiff"))
    assert window.session.settings.baseline_flexibility == "stiff"
    window.close()
