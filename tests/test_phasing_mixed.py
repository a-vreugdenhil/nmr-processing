"""Automatic phasing of spectra with positive and negative peaks (JMOD/APT, DEPT-135)."""
from pathlib import Path

import numpy as np
import pytest

from nmrproc.data import Spectrum
from nmrproc.gui.session import Session
from nmrproc.io import load_fid_1d, load_processed_1d, read_proc_params
from nmrproc.peaks import pick_peaks
from nmrproc.phasing import auto_phase, auto_phase_mixed, is_mixed_sign_experiment
from nmrproc.processing import phase_correct, process_1d

DATA = Path(__file__).resolve().parent.parent / "testdata"
JMOD = DATA / "glycan-1d-2d" / "14"
PROTON = DATA / "triphenylphosphine-1H" / "10"

needs_data = pytest.mark.skipif(not JMOD.exists(), reason="testdata/ folder not present")


def _corr(a, b):
    return float(np.corrcoef(a, b)[0, 1])


def _topspin_jmod(lb_hz=None, si=None):
    """Our unphased JMOD spectrum, and the same spectrum phased with TopSpin's PHC0/PHC1."""
    procs = read_proc_params(JMOD)
    raw = process_1d(load_fid_1d(JMOD), lb_hz=procs["LB"] if lb_hz is None else lb_hz,
                     si=int(procs["SI"]) if si is None else si)
    ts = phase_correct(raw.data, procs["PHC0"], procs["PHC1"], 0.0).real
    return raw, ts


@pytest.mark.parametrize("name, expected", [
    ("jmod", True), ("JMOD", True), ("apt", True), ("dept135", True), ("deptsp135", True),
    ("deptqgpsp", True), ("zg30", False), ("zgpg30", False), ("cosygpppqf", False), ("", False),
])
def test_mixed_sign_experiments_are_recognised(name, expected):
    assert is_mixed_sign_experiment(name) is expected


@needs_data
def test_jmod_mixed_phasing_matches_topspin():
    raw, ts = _topspin_jmod()
    p0, p1 = auto_phase_mixed(raw)
    ours = phase_correct(raw.data, p0, p1, 0.0).real
    assert _corr(ours, ts) > 0.998
    assert _corr(ours, load_processed_1d(JMOD).real) > 0.998


@needs_data
def test_jmod_mixed_phasing_is_better_than_the_entropy_method():
    raw, ts = _topspin_jmod()
    acme = phase_correct(raw.data, *auto_phase(raw), 0.0).real
    mixed = phase_correct(raw.data, *auto_phase_mixed(raw), 0.0).real
    assert _corr(acme, ts) < 0.95  # the known failure this method fixes
    assert _corr(mixed, ts) > 0.998


@needs_data
@pytest.mark.parametrize("lb_hz, si", [(0.3, 65536), (3.0, 131072), (5.0, 16384), (0.0, 32768)])
def test_jmod_mixed_phasing_is_stable_across_processing(lb_hz, si):
    raw, ts = _topspin_jmod(lb_hz, si)
    ours = phase_correct(raw.data, *auto_phase_mixed(raw), 0.0).real
    assert _corr(ours, ts) > 0.998


@needs_data
def test_jmod_sign_convention_ch_and_ch3_up_cdcl3_down():
    raw, _ = _topspin_jmod()
    p0, p1 = auto_phase_mixed(raw)
    spec = phase_correct(raw.data, p0, p1, 0.0).real
    ppm = raw.ppm

    def value_at(target):
        window = np.abs(ppm - target) < 0.15
        idx = np.flatnonzero(window)[np.argmax(np.abs(spec[window]))]
        return spec[idx]

    assert value_at(70.73) > 0  # CH (tallest peak)
    assert value_at(20.66) > 0  # acetyl CH3
    assert value_at(77.04) < 0  # CDCl3 (carbon bearing deuterium behaves like quaternary C)
    assert value_at(61.23) < 0  # CH2
    assert value_at(169.99) < 0  # C=O


def test_mixed_phasing_recovers_a_synthetic_phase_error():
    n = 8192
    x = np.arange(n)
    lines = [(1500, 1.0), (3000, -0.7), (4200, 0.9), (6500, -0.5), (7400, 0.6)]
    width = 4.0
    spec = sum(a / (width + 1j * (x - c)) * width for c, a in lines)  # pure absorption
    true_p0, true_p1 = 37.0, -120.0
    phase = np.deg2rad(true_p0 + true_p1 * x / n)
    observed = Spectrum(data=spec * np.exp(1j * phase), ppm=np.linspace(10, 0, n),
                        sw_hz=5000.0, sf_mhz=500.0)
    p0, p1 = auto_phase_mixed(observed)
    assert p1 == pytest.approx(true_p1, abs=2.0)
    assert (p0 - true_p0 + 180.0) % 360.0 - 180.0 == pytest.approx(0.0, abs=2.0)


@needs_data
def test_session_switches_mixed_sign_on_for_jmod_only():
    session = Session()
    session.load(JMOD)
    assert session.fid.pulse_program == "jmod"
    assert session.settings.mixed_sign
    session.load(PROTON)
    assert not session.settings.mixed_sign


@needs_data
def test_session_auto_phase_uses_mixed_method_for_jmod():
    session = Session()
    session.load(JMOD)
    session.settings.zero_fill = 1  # SI 32768, the same as TopSpin's processing
    session.settings.lb_hz = 1.0
    session.auto_phase()
    ref = load_processed_1d(JMOD).real
    ours = session.spectrum().real
    assert len(ours) == len(ref)
    assert _corr(ours, ref) > 0.998


@needs_data
def test_flip_phase_inverts_the_spectrum():
    session = Session()
    session.load(JMOD)
    session.auto_phase()
    before = session.spectrum().real
    tol = 1e-9 * float(np.abs(before).max())
    session.flip_phase()
    assert np.allclose(session.spectrum().real, -before, rtol=0, atol=tol)
    session.flip_phase()
    assert np.allclose(session.spectrum().real, before, rtol=0, atol=tol)


def _phased_jmod_session():
    session = Session()
    session.load(JMOD)
    session.auto_phase()
    session.settings.baseline = True
    return session


@needs_data
def test_negative_peaks_are_labelled_only_in_mixed_sign_mode():
    session = _phased_jmod_session()
    spec = session.spectrum()
    both = session.all_peaks(spec)
    assert any(p.height < 0 and abs(p.ppm - 61.2) < 0.1 for p in both)  # CH2
    assert any(p.height > 0 and abs(p.ppm - 70.7) < 0.1 for p in both)  # CH
    assert [p.ppm for p in both] == sorted((p.ppm for p in both), reverse=True)
    session.settings.mixed_sign = False
    assert all(p.height > 0 for p in session.all_peaks(spec))


def test_pick_peaks_negative_on_synthetic_lines():
    n = 4000
    x = np.arange(n)
    y = (np.exp(-0.5 * ((x - 1000) / 5.0) ** 2) - 0.8 * np.exp(-0.5 * ((x - 3000) / 5.0) ** 2))
    y = y + np.random.default_rng(1).normal(0, 1e-3, n)
    spec = Spectrum(data=y.astype(complex), ppm=np.linspace(10, 0, n), sw_hz=4000.0,
                    sf_mhz=400.0)
    up_only = pick_peaks(spec, threshold=0.1)
    both = pick_peaks(spec, threshold=0.1, negative=True)
    assert [p.index for p in up_only] == [1000]
    assert [p.index for p in both] == [1000, 3000]
    assert both[1].height == pytest.approx(-0.8, abs=0.01)


@needs_data
def test_jmod_can_be_referenced_to_the_negative_cdcl3_peak():
    session = _phased_jmod_session()
    spec = session.spectrum()
    peak = session.nearest_peak(spec, 77.04)
    assert peak is not None and peak.height < 0
    session.reference_to(peak.ppm, 77.16)
    assert session.settings.reference_shift == pytest.approx(77.16 - peak.ppm)
