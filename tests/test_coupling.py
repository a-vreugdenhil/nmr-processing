"""J-coupling measurement on synthetic multiplets with known couplings, and on real data."""
from pathlib import Path

import numpy as np
import pytest

from nmrproc.coupling import Coupling, analyse_multiplet, hz_per_point, nearest_line
from nmrproc.data import Spectrum

SF = 400.13  # MHz
SW = 8000.0  # Hz
N = 65536


def synthetic(lines, width_hz=0.8, noise=1e-4, seed=0):
    """A spectrum of Lorentzian lines given as (ppm, height), with a little noise."""
    ppm = 10.0 - (SW / SF / N) * np.arange(N)
    hz = ppm * SF
    y = np.zeros(N)
    for centre, height in lines:
        y += height / (1 + ((hz - centre * SF) / (width_hz / 2)) ** 2)
    y += np.random.default_rng(seed).normal(0, noise, N)
    return Spectrum(data=y.astype(complex), ppm=ppm, sw_hz=SW, sf_mhz=SF)


def pattern(centre_ppm, js_hz):
    """First-order multiplet lines (ppm, relative height) for couplings to single spins."""
    lines = [(0.0, 1.0)]
    for j in js_hz:
        lines = [(f + s * j / 2, h / 2) for f, h in lines for s in (1, -1)]
    merged = {}
    for f, h in lines:
        merged[round(f, 6)] = merged.get(round(f, 6), 0) + h
    return [(centre_ppm + f / SF, h) for f, h in merged.items()]


def test_coupling_in_hz():
    assert Coupling(2.0, 1.99).hz(400.0) == pytest.approx(4.0)


def test_digital_resolution():
    assert hz_per_point(synthetic([(5.0, 1.0)])) == pytest.approx(SW / N)


@pytest.mark.parametrize(("js", "name"), [
    ([7.1], "doublet (d)"),
    ([7.1, 7.1], "triplet (t)"),
    ([7.1, 7.1, 7.1], "quartet (q)"),
])
def test_equally_spaced_multiplets_are_recognised(js, name):
    spec = synthetic(pattern(3.0, js))
    result = analyse_multiplet(spec, 3.05, 2.95)
    assert result.name == name
    assert len(result.lines) == len(js) + 1
    assert result.couplings_hz[0] == pytest.approx(7.1, abs=0.05)
    assert result.center_ppm == pytest.approx(3.0, abs=1e-4)
    assert result.width_hz == pytest.approx(7.1 * len(js), abs=0.1)


def test_doublet_of_doublets_gives_both_couplings():
    spec = synthetic(pattern(6.5, [10.2, 3.4]))
    result = analyse_multiplet(spec, 6.55, 6.45)
    assert result.name.startswith("doublet of doublets")
    assert result.couplings_hz == pytest.approx([10.2, 3.4], abs=0.05)


def test_range_order_does_not_matter_and_noise_is_ignored():
    spec = synthetic(pattern(3.0, [7.0]), noise=2e-3)
    forward, backward = analyse_multiplet(spec, 3.05, 2.95), analyse_multiplet(spec, 2.95, 3.05)
    assert len(forward.lines) == len(backward.lines) == 2


def test_unrecognised_pattern_still_reports_spacings():
    spec = synthetic([(3.0, 1.0), (2.99, 0.6), (2.985, 0.3)])
    result = analyse_multiplet(spec, 3.01, 2.98)
    assert result.name == "" and result.couplings_hz == []
    assert result.spacings_hz == pytest.approx([0.01 * SF, 0.005 * SF], abs=0.05)
    assert "not recognised" in result.describe()


def test_a_single_line_has_nothing_to_measure():
    result = analyse_multiplet(synthetic([(3.0, 1.0)]), 3.05, 2.95)
    assert result.spacings_hz == []
    assert "Fewer than two lines" in result.describe()


def test_nearest_line_snaps_to_the_closest_local_maximum():
    spec = synthetic(pattern(3.0, [7.0, 7.0]))  # triplet: outer lines half the height
    near_outer = 3.0 + 7.0 / SF + 0.002
    assert nearest_line(spec, near_outer, 0.01).ppm == pytest.approx(3.0 + 7.0 / SF, abs=1e-4)
    assert nearest_line(spec, 5.0, 0.01) is None


GLYCAN = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d" / "10"


@pytest.mark.skipif(not GLYCAN.exists(), reason="testdata/ folder not present")
@pytest.mark.parametrize(("start", "end", "j_low", "j_high"), [
    (5.45, 5.42, 2.5, 4.0),  # small (alpha-like) anomeric doublet
    (4.64, 4.59, 7.5, 9.5),  # large (beta-like) anomeric doublet
])
def test_real_anomeric_doublets(start, end, j_low, j_high):
    from nmrproc.gui.session import Session

    session = Session()
    session.load(GLYCAN)
    session.clear_reference()  # TopSpin referenced it; the ranges above are unreferenced ppm
    session.auto_phase()
    result = analyse_multiplet(session.spectrum(), start, end)
    assert result.name == "doublet (d)"
    assert j_low <= result.couplings_hz[0] <= j_high
