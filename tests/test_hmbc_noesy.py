"""Magnitude mode in F2 (HMBC), States-TPPI NOESY and the F1 auto-phase."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from nmrproc.data import FID2D, Axis
from nmrproc.io import load_fid_2d, load_processed_2d, read_proc_params_2d
from nmrproc.processing2d import (
    DimSettings,
    Settings2D,
    auto_phase_f1,
    combine_f1,
    default_settings,
    hypercomplex_f1,
    is_hmbc,
    process_2d,
    settings_from_topspin,
)

DATA = Path(__file__).resolve().parent.parent / "testdata"
NOESY = DATA / "dimethylphenylsilanol" / "12"
HSQC = DATA / "glycan-1d-2d" / "13"
needs_noesy = pytest.mark.skipif(not NOESY.exists(), reason="NOESY test data not present")


def _corr(a, b):
    return float(np.corrcoef(np.ravel(a), np.ravel(b))[0, 1])


def _synthetic(encoding, nu1=0.15, nu2=-0.2, phase2=40.0, n1=64, n2=256):
    """One peak recorded with the given F1 encoding, with an F2 phase error."""
    t1 = np.arange(n1)[:, None]
    t2 = np.arange(n2)[None, :]
    f2 = np.exp((2j * np.pi * nu2 - 0.02) * t2 + 1j * np.radians(phase2))
    decay = np.exp(-0.03 * t1)
    if encoding == "echo-antiecho":  # pairs whose combination gives exp(+i 2 pi nu1 t1)
        cos_part = np.cos(2 * np.pi * nu1 * t1) * decay * f2
        sin_part = np.sin(2 * np.pi * nu1 * t1) * decay * f2
        # invert hypercomplex_f1: R = i(a + b) = cos_part, I = b - a = sin_part
        b = (-1j * cos_part + sin_part) / 2
        a = (-1j * cos_part - sin_part) / 2
    else:
        a = np.cos(2 * np.pi * nu1 * t1) * decay * f2
        b = np.sin(2 * np.pi * nu1 * t1) * decay * f2
    rows = np.empty((2 * n1, n2), dtype=complex)
    rows[0::2], rows[1::2] = a, b
    ax2 = Axis(sw_hz=1000.0, bf_mhz=500.0, sfo_mhz=500.0, o1_hz=0.0, nucleus="1H")
    ax1 = Axis(sw_hz=4000.0, bf_mhz=125.0, sfo_mhz=125.0, o1_hz=0.0, nucleus="13C")
    return FID2D(data=rows, f2=ax2, f1=ax1, encoding=encoding, pulse_program="hmbcetgpl3nd")


def test_hmbc_is_recognised():
    assert is_hmbc("hmbcetgpl3nd") and is_hmbc("HMBCGPLPNDQF")
    assert not is_hmbc("hsqcedetgpsp.3") and not is_hmbc("noesygpphpp")


@pytest.mark.parametrize("encoding", ["echo-antiecho", "states"])
def test_combine_is_the_real_f2_part_of_the_hypercomplex_pair(encoding):
    fid = _synthetic(encoding)
    cosine, sine = hypercomplex_f1(fid.data, encoding)
    assert np.allclose(combine_f1(fid.data, encoding), cosine.real + 1j * sine.real)


@pytest.mark.parametrize("encoding", ["echo-antiecho", "states"])
def test_magnitude_in_f2_needs_no_f2_phase(encoding):
    fid = _synthetic(encoding, phase2=40.0)
    plain = Settings2D(f2=DimSettings(window="none", si=256),
                       f1=DimSettings(window="none", si=128), linear_prediction=False)
    magnitude = replace(plain, magnitude_f2=True)
    spec = process_2d(fid, magnitude)
    assert spec.magnitude and spec.data.min() >= 0
    other = process_2d(replace(fid, data=fid.data * np.exp(1j * 1.0)), magnitude)
    assert np.allclose(spec.data, other.data)  # independent of the F2 phase
    phased = process_2d(fid, replace(plain, f2=replace(plain.f2, p0=40.0)))
    assert np.unravel_index(np.argmax(spec.data), spec.data.shape) == \
        np.unravel_index(np.argmax(phased.data), phased.data.shape)  # same peak position


def test_hmbc_defaults_use_magnitude_and_topspin_like_windows():
    fid = _synthetic("echo-antiecho")
    settings = default_settings(fid)
    assert settings.magnitude_f2
    assert (settings.f2.window, settings.f2.ssb) == ("sine", 0.0)
    assert (settings.f2.p0, settings.f2.p1) == (0.0, 0.0)  # no phasing needed


def test_settings_from_topspin_reads_magnitude_mode():
    procs = {"SI": 4096, "WDW": 3, "SSB": 0, "PH_mod": 2}
    proc2s = {"SI": 2048, "WDW": 4, "SSB": 2, "ME_mod": 2, "NCOEF": 32}
    assert settings_from_topspin(procs, proc2s).magnitude_f2
    assert not settings_from_topspin({**procs, "PH_mod": 1}, proc2s).magnitude_f2


@pytest.mark.skipif(not HSQC.exists(), reason="test data not present")
def test_hsqc_keeps_phase_sensitive_defaults_and_its_f1_phase():
    fid = load_fid_2d(HSQC)
    settings = default_settings(fid)
    assert not settings.magnitude_f2
    assert (settings.f1.p0, settings.f1.p1) == (0.0, 0.0)
    assert auto_phase_f1(fid, settings) == (0.0, 0.0)  # heteronuclear: left alone


@needs_noesy
def test_noesy_with_topspin_settings_matches_topspin():
    fid = load_fid_2d(NOESY)
    assert fid.encoding == "states-tppi" and fid.homonuclear
    procs, proc2s = read_proc_params_2d(NOESY)
    spec = process_2d(fid, settings_from_topspin(procs, proc2s))
    assert _corr(spec.data, load_processed_2d(NOESY).data) > 0.999


@needs_noesy
def test_noesy_defaults_find_both_phases():
    fid = load_fid_2d(NOESY)
    settings = default_settings(fid)
    assert settings.f1.p0 == pytest.approx(90.0, abs=3.0)
    assert settings.f1.p1 == pytest.approx(-180.0, abs=3.0)
    assert settings.f2.p0 == pytest.approx(9.56, abs=5.0)
    # TopSpin used no linear prediction here; with it off the defaults reproduce TopSpin.
    spec = process_2d(fid, replace(settings, linear_prediction=False))
    assert _corr(spec.data, load_processed_2d(NOESY).data) > 0.999


@needs_noesy
def test_noesy_cross_peaks_have_the_opposite_sign_to_the_diagonal():
    """Small molecule: negative NOE. Si(CH3)2 (0.35 ppm) to ortho-H (about 7.6 ppm)."""
    fid = load_fid_2d(NOESY)
    spec = process_2d(fid, default_settings(fid))

    def value(f2, f1, window=0.05):
        rows = np.abs(spec.ppm_f1 - f1) < window
        cols = np.abs(spec.ppm_f2 - f2) < window
        block = spec.data[np.ix_(rows, cols)]
        return block.flat[np.argmax(np.abs(block))]

    diagonal_offset = spec.ppm_f2[np.argmax(spec.data.max(axis=0))]  # the methyl singlet
    assert value(diagonal_offset, diagonal_offset) > 0
    assert value(diagonal_offset, diagonal_offset + 7.28) < 0
