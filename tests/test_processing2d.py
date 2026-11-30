"""2D processing engine: loading, linear prediction, F1 encodings and agreement with TopSpin."""
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

from nmrproc.data import FID2D, Axis
from nmrproc.io import dimensions, load_fid_2d, load_processed_2d, read_proc_params_2d
from nmrproc.processing2d import (
    ENCODINGS,
    DimSettings,
    Settings2D,
    auto_phase_f2,
    combine_f1,
    default_settings,
    encoding_from_parameters,
    linear_predict,
    process_2d,
    settings_from_topspin,
    symmetrize,
)

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
PROTON = DATA / "10"
COSY = DATA / "11"
HSQC = DATA / "13"

needs_data = pytest.mark.skipif(not COSY.exists(), reason="testdata/ folder not present")


def _corr(a, b):
    return float(np.corrcoef(np.ravel(a), np.ravel(b))[0, 1])


def _topspin_settings(path, symmetrize_=False):
    return settings_from_topspin(*read_proc_params_2d(path), symmetrize=symmetrize_)


# ---- parameters and loading --------------------------------------------------------------------


@pytest.mark.parametrize("fnmode, mc2, expected", [
    (1, None, "qf"), (4, None, "states"), (5, None, "states-tppi"), (6, None, "echo-antiecho"),
    (0, 0, "qf"), (0, 3, "states"), (0, 4, "states-tppi"), (0, 5, "echo-antiecho"),
    (3, None, "tppi"),
])
def test_encoding_from_parameters(fnmode, mc2, expected):
    assert encoding_from_parameters(fnmode, mc2) == expected


def test_encoding_unknown_raises():
    with pytest.raises(ValueError):
        encoding_from_parameters(0, None)


@needs_data
def test_dimensions_tells_1d_from_2d():
    assert dimensions(PROTON) == 1
    assert dimensions(COSY) == 2
    assert dimensions(HSQC) == 2
    with pytest.raises(FileNotFoundError):
        dimensions(DATA)


@needs_data
def test_load_cosy_and_hsqc():
    cosy = load_fid_2d(COSY)
    assert cosy.encoding == "qf" and cosy.homonuclear
    assert cosy.data.shape[0] == 128 and cosy.pulse_program == "cosygpppqf"
    hsqc = load_fid_2d(HSQC)
    assert hsqc.encoding == "echo-antiecho" and not hsqc.homonuclear
    assert hsqc.data.shape[0] == 256
    assert (hsqc.f2.nucleus, hsqc.f1.nucleus) == ("1H", "13C")
    procs, proc2s = read_proc_params_2d(HSQC)  # HSQC was not referenced in TopSpin
    assert hsqc.f2.left_ppm == pytest.approx(procs["OFFSET"], abs=1e-4)
    assert hsqc.f1.left_ppm == pytest.approx(proc2s["OFFSET"], abs=1e-3)


@needs_data
def test_loading_a_1d_folder_as_2d_raises():
    with pytest.raises(ValueError):
        load_fid_2d(PROTON)


# ---- linear prediction --------------------------------------------------------------------------


def test_linear_prediction_extends_decaying_signals_exactly():
    t = np.arange(64)
    columns = [np.exp((2j * np.pi * f - d) * t) for f, d in ((0.11, 0.01), (-0.27, 0.03),
                                                              (0.4, 0.0))]
    data = np.stack(columns, axis=1)
    full_t = np.arange(128)
    expected = np.stack([np.exp((2j * np.pi * f - d) * full_t) for f, d in
                         ((0.11, 0.01), (-0.27, 0.03), (0.4, 0.0))], axis=1)
    predicted = linear_predict(data, 128, order=8)
    assert predicted.shape == (128, 3)
    assert np.allclose(predicted[:64], data)
    assert np.allclose(predicted, expected, atol=1e-6)


def test_linear_prediction_never_grows():
    rng = np.random.default_rng(0)
    noise = rng.normal(size=(40, 5)) + 1j * rng.normal(size=(40, 5))
    predicted = linear_predict(noise, 400, order=16)
    assert np.abs(predicted[40:]).max() < 5 * np.abs(noise).max()


@needs_data
@pytest.mark.filterwarnings("ignore::PendingDeprecationWarning")
def test_linear_prediction_matches_nmrglue():
    from nmrglue.process import proc_lp

    from nmrproc.processing2d import process_f2

    fid = load_fid_2d(HSQC)
    rows = process_f2(fid, DimSettings(window="qsine", ssb=2, si=2048))
    c = combine_f1(rows, fid.encoding)
    peak_columns = np.argsort(-np.abs(c).max(axis=0))[:20]
    sub = c[:, peak_columns]
    ours = linear_predict(sub, 256, order=32)
    ref = proc_lp.lp(sub.T, pred=128, order=32, mode="f", append="after", method="svd").T
    assert np.allclose(ours, ref, rtol=1e-6, atol=1e-6 * np.abs(sub).max())


def test_linear_prediction_short_or_no_extension():
    data = np.ones((10, 2), dtype=complex)
    assert np.array_equal(linear_predict(data, 10), data)
    assert linear_predict(data, 12, order=32).shape == (12, 2)  # order clipped to the data


# ---- F1 encodings -------------------------------------------------------------------------------


def _synthetic_states(nu1, nu2, n1=64, n2=256, tppi=False):
    """A single peak (F1 offset nu1, F2 offset nu2, both as fractions of SW) as States data."""
    t1 = np.arange(n1)[:, None]
    t2 = np.arange(n2)[None, :]
    f2 = np.exp((2j * np.pi * nu2 - 0.02) * t2)
    cos = np.cos(2 * np.pi * nu1 * t1) * np.exp(-0.03 * t1) * f2
    sin = np.sin(2 * np.pi * nu1 * t1) * np.exp(-0.03 * t1) * f2
    if tppi:
        sign = ((-1.0) ** np.arange(n1))[:, None]
        cos, sin = cos * sign, sin * sign
    rows = np.empty((2 * n1, n2), dtype=complex)
    rows[0::2], rows[1::2] = cos, sin
    axis = Axis(sw_hz=1000.0, bf_mhz=500.0, sfo_mhz=500.0, o1_hz=0.0, nucleus="1H")
    axis1 = Axis(sw_hz=1000.0, bf_mhz=125.0, sfo_mhz=125.0, o1_hz=0.0, nucleus="13C")
    return FID2D(data=rows, f2=axis, f1=axis1, encoding="states-tppi" if tppi else "states")


@pytest.mark.parametrize("tppi", [False, True])
def test_states_peak_appears_at_its_frequencies(tppi):
    nu1, nu2 = 0.2, -0.15  # positive offset = higher ppm (left / top)
    fid = _synthetic_states(nu1, nu2, tppi=tppi)
    settings = Settings2D(f2=DimSettings(window="none", si=256), f1=DimSettings(window="none",
                          si=128), linear_prediction=False)
    spec = process_2d(fid, settings)
    i, j = np.unravel_index(np.argmax(spec.data), spec.data.shape)
    centre1 = fid.f1.left_ppm - fid.f1.sw_hz / 2 / fid.f1.bf_mhz
    centre2 = fid.f2.left_ppm - fid.f2.sw_hz / 2 / fid.f2.bf_mhz
    expect1 = centre1 + nu1 * fid.f1.sw_hz / fid.f1.bf_mhz
    expect2 = centre2 + nu2 * fid.f2.sw_hz / fid.f2.bf_mhz
    assert spec.ppm_f1[i] == pytest.approx(expect1, abs=2 * fid.f1.sw_hz / fid.f1.bf_mhz / 128)
    assert spec.ppm_f2[j] == pytest.approx(expect2, abs=2 * fid.f2.sw_hz / fid.f2.bf_mhz / 256)
    assert spec.data[i, j] > 0 and not spec.magnitude


def test_unsupported_encoding_raises():
    fid = _synthetic_states(0.1, 0.1)
    fid.encoding = "tppi"
    with pytest.raises(NotImplementedError):
        process_2d(fid, Settings2D(linear_prediction=False))
    assert "tppi" not in ENCODINGS


def test_symmetrize_keeps_the_smaller_of_each_pair():
    a = np.array([[1.0, 5.0], [2.0, -3.0]])
    s = symmetrize(a)
    assert np.array_equal(s, s.T)
    assert np.array_equal(s, [[1.0, 2.0], [2.0, -3.0]])
    with pytest.raises(ValueError):
        symmetrize(np.zeros((2, 3)))


# ---- agreement with TopSpin ---------------------------------------------------------------------


@needs_data
def test_cosy_with_topspin_settings_matches_topspin():
    fid = load_fid_2d(COSY)
    spec = process_2d(fid, _topspin_settings(COSY, symmetrize_=True))
    ref = load_processed_2d(COSY)
    assert spec.magnitude and spec.info["symmetrized"]
    assert spec.data.shape == ref.data.shape == (1024, 1024)
    assert _corr(spec.data, ref.data) > 0.999


@needs_data
def test_hsqc_with_topspin_settings_matches_topspin():
    fid = load_fid_2d(HSQC)
    spec = process_2d(fid, _topspin_settings(HSQC))
    ref = load_processed_2d(HSQC)
    assert spec.data.shape == ref.data.shape == (1024, 2048)
    assert _corr(spec.data, ref.data) > 0.995
    assert np.allclose(spec.ppm_f1, ref.ppm_f1, atol=1e-3)
    assert np.allclose(spec.ppm_f2, ref.ppm_f2, atol=1e-4)


@needs_data
@pytest.mark.parametrize("path, minimum", [(COSY, 0.999), (HSQC, 0.994)])
def test_default_settings_reproduce_topspin(path, minimum):
    fid = load_fid_2d(path)
    settings = default_settings(fid)
    spec = process_2d(fid, settings)
    ref = load_processed_2d(path)
    assert spec.data.shape == ref.data.shape  # same sizes TopSpin chose
    assert _corr(spec.data, ref.data) > minimum


@needs_data
def test_hsqc_auto_phase_is_close_to_topspin():
    fid = load_fid_2d(HSQC)
    procs, _ = read_proc_params_2d(HSQC)
    settings = default_settings(fid, phase=False)
    p0, p1 = auto_phase_f2(fid, settings)
    # Compare at the strongest F2 column, where the phase matters most.
    ref = load_processed_2d(HSQC).data
    x = np.argmax(np.abs(ref).max(axis=0)) / ref.shape[1]
    diff = (p0 + p1 * x) - (procs["PHC0"] + procs["PHC1"] * x)
    assert abs((diff + 180.0) % 360.0 - 180.0) < 10.0


@needs_data
def test_cosy_needs_no_phase_and_symmetrize_can_be_switched_off():
    fid = load_fid_2d(COSY)
    settings = default_settings(fid)
    assert (settings.f2.p0, settings.f2.p1) == (0.0, 0.0) and settings.symmetrize
    assert auto_phase_f2(fid, settings) == (0.0, 0.0)
    plain = process_2d(fid, replace(settings, symmetrize=False))
    assert not plain.info["symmetrized"]
    assert not np.allclose(plain.data, plain.data.T)
    sym = process_2d(fid, settings)
    assert np.allclose(sym.data, sym.data.T)


@needs_data
def test_hsqc_is_never_symmetrized_and_lp_can_be_switched_off():
    fid = load_fid_2d(HSQC)
    settings = replace(default_settings(fid), symmetrize=True)
    assert not process_2d(fid, settings).info["symmetrized"]  # heteronuclear: ignored
    with_lp = process_2d(fid, settings).data
    without = process_2d(fid, replace(settings, linear_prediction=False)).data
    assert with_lp.shape == without.shape
    assert not np.allclose(with_lp, without)
    assert _corr(with_lp, without) > 0.8  # same spectrum, different F1 resolution
