"""Cross-peak picking (engine and session) and 2D session files."""
import json
from pathlib import Path

import numpy as np
import pytest

from nmrproc.data import Axis, Spectrum2D
from nmrproc.export import cross_peaks_to_csv
from nmrproc.gui.session2d import Session2D
from nmrproc.gui.sessionfile import SessionFileError, read_session_file, session_dimensions
from nmrproc.gui.sessionfile2d import apply_session_2d, resolve_trace, save_session_2d
from nmrproc.peaks2d import Peak2D, neighbourhood, peak_near, pick_peaks_2d

DATA = Path(__file__).resolve().parent.parent / "testdata" / "glycan-1d-2d"
COSY, HSQC, PROTON = DATA / "11", DATA / "13", DATA / "10"
needs_data = pytest.mark.skipif(not COSY.exists(), reason="testdata/ folder not present")


def _synthetic(peaks, n1=256, n2=512, homonuclear=False):
    """A 2D spectrum with Gaussian peaks at (row, column, height)."""
    r = np.arange(n1)[:, None]
    c = np.arange(n2)[None, :]
    data = np.zeros((n1, n2))
    for i, j, h in peaks:
        data += h * np.exp(-((r - i) ** 2) / 8.0 - ((c - j) ** 2) / 8.0)
    f2 = Axis(sw_hz=5000.0, bf_mhz=500.0, sfo_mhz=500.0, o1_hz=2500.0, nucleus="1H")
    f1 = f2 if homonuclear else Axis(sw_hz=20000.0, bf_mhz=125.0, sfo_mhz=125.0, o1_hz=10000.0,
                                     nucleus="13C")
    return Spectrum2D(data=data, ppm_f1=np.linspace(f1.left_ppm, f1.left_ppm - f1.sw_hz /
                                                    f1.bf_mhz, n1, endpoint=False),
                      ppm_f2=np.linspace(f2.left_ppm, f2.left_ppm - f2.sw_hz / f2.bf_mhz, n2,
                                         endpoint=False), f1=f1, f2=f2)


# ---- engine ------------------------------------------------------------------------------------


def test_picks_positive_and_negative_peaks_above_threshold():
    spec = _synthetic([(50, 100, 1.0), (150, 300, -0.6), (200, 450, 0.05)])
    found = pick_peaks_2d(spec, threshold=0.1)
    assert len(found) == 2
    assert found[0].height == pytest.approx(1.0, abs=0.01)  # strongest first
    assert found[1].height == pytest.approx(-0.6, abs=0.01)
    assert found[0].ppm_f2 == pytest.approx(spec.ppm_f2[100], abs=1e-6)
    assert found[0].ppm_f1 == pytest.approx(spec.ppm_f1[50], abs=1e-6)
    assert len(pick_peaks_2d(spec, threshold=0.1, negative=False)) == 1
    assert len(pick_peaks_2d(spec, threshold=0.01)) == 3


def test_positions_are_refined_between_points():
    spec = _synthetic([(80.3, 200.6, 1.0)])
    (peak,) = pick_peaks_2d(spec, threshold=0.1)
    d1 = spec.ppm_f1[1] - spec.ppm_f1[0]
    d2 = spec.ppm_f2[1] - spec.ppm_f2[0]
    assert peak.ppm_f1 == pytest.approx(spec.ppm_f1[80] + 0.3 * d1, abs=0.1 * abs(d1))
    assert peak.ppm_f2 == pytest.approx(spec.ppm_f2[200] + 0.6 * d2, abs=0.1 * abs(d2))


def test_region_limits_the_search():
    spec = _synthetic([(50, 100, 1.0), (150, 300, 1.0)])
    region = (spec.ppm_f2[90], spec.ppm_f2[110], spec.ppm_f1[40], spec.ppm_f1[60])
    found = pick_peaks_2d(spec, threshold=0.1, region=region)
    assert len(found) == 1 and found[0].ppm_f2 == pytest.approx(spec.ppm_f2[100], abs=1e-6)


def test_close_maxima_merge_into_one_peak():
    spec = _synthetic([(100, 200, 1.0), (100, 202, 0.9)])  # 2 points = about 20 Hz apart
    assert len(pick_peaks_2d(spec, threshold=0.1)) == 1
    assert len(pick_peaks_2d(spec, threshold=0.1, merge_hz=5.0)) >= 1
    s1, s2 = neighbourhood(spec, f1_resolution_hz=500.0)
    assert s1 % 2 and s2 % 2 and s1 >= 3  # odd sizes, F1 widened by its resolution


def test_skip_diagonal_for_homonuclear_spectra():
    spec = _synthetic([(100, 100, 1.0), (100, 300, 0.5)], n1=512, homonuclear=True)
    assert len(pick_peaks_2d(spec, threshold=0.1)) == 2
    off = pick_peaks_2d(spec, threshold=0.1, skip_diagonal=True)
    assert len(off) == 1 and off[0].height == pytest.approx(0.5, abs=0.01)


def test_peak_near_finds_the_local_maximum():
    spec = _synthetic([(60, 120, -0.8)])
    peak = peak_near(spec, spec.ppm_f2[124], spec.ppm_f1[57])
    assert peak.height == pytest.approx(-0.8, abs=0.01)
    assert peak.ppm_f2 == pytest.approx(spec.ppm_f2[120], abs=1e-6)


def test_cross_peaks_csv(tmp_path):
    out = tmp_path / "peaks.csv"
    cross_peaks_to_csv(out, [Peak2D(4.62, 88.3, 2.0), Peak2D(4.18, 61.2, -1.0)], "1H", "13C",
                       tallest=4.0)
    lines = out.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "number,f2_1H_ppm,f1_13C_ppm,intensity,percent_of_tallest"
    assert lines[1] == "1,4.6200,88.3000,2,50.00"
    assert lines[2].endswith("-25.00")


# ---- real data ---------------------------------------------------------------------------------


@needs_data
def test_hsqc_picking_finds_the_sugar_cross_peaks():
    s = Session2D()
    s.load(HSQC)
    top = float(np.abs(s.spectrum().data).max())
    s.pick_peaks(top * s.default_lowest_level() / 100)
    shifts = [(round(p.ppm_f2, 2), round(p.ppm_f1)) for p in s.peaks]
    for expected in ((4.62, 88), (5.43, 67), (4.03, 73), (4.18, 61), (5.17, 68)):
        assert expected in shifts
    ch2 = [p for p in s.peaks if round(p.ppm_f1) == 61]
    assert ch2 and ch2[0].height < 0  # edited HSQC: CH2 negative
    assert [p.ppm_f2 for p in s.peaks] == sorted((p.ppm_f2 for p in s.peaks), reverse=True)


@needs_data
def test_cosy_picking_skips_the_diagonal_unless_asked():
    s = Session2D()
    s.load(COSY)
    threshold = float(np.abs(s.spectrum().data).max()) * s.default_lowest_level() / 100
    s.pick_peaks(threshold)
    assert s.peaks and all(abs(p.ppm_f2 - p.ppm_f1) > 0.04 for p in s.peaks)
    off_diagonal = len(s.peaks)
    s.skip_diagonal = False
    s.pick_peaks(threshold)
    assert len(s.peaks) > off_diagonal


@needs_data
def test_session_peaks_follow_referencing_and_region_picking():
    s = Session2D()
    s.load(HSQC)
    top = float(np.abs(s.spectrum().data).max())
    s.pick_peaks(top * 0.02)
    total = len(s.peaks)
    s.reference_to(4.62, 4.72, 88.3, 89.3)
    shown = s.displayed_peaks()
    assert any(abs(p.ppm_f2 - 4.72) < 0.02 and abs(p.ppm_f1 - 89.3) < 0.5 for p in shown)
    # picking again in a region (displayed ppm) replaces only the peaks there
    s.pick_peaks(top * 0.02, region=(4.5, 4.9, 85.0, 95.0))
    assert len(s.peaks) == total
    added = s.add_peak_near(4.72, 89.3)  # the same peak again: not duplicated
    assert added.ppm_f2 == pytest.approx(4.72, abs=0.02) and len(s.peaks) == total
    s.remove_peaks([0, 1])
    assert len(s.peaks) == total - 2
    s.clear_peaks()
    assert s.peaks == []


# ---- session files -----------------------------------------------------------------------------


@needs_data
def test_2d_session_round_trip(tmp_path):
    s = Session2D()
    s.load(HSQC)
    s.settings.f1.window = "exponential"
    s.settings.f1.lb_hz = 5.0
    s.settings.f2.si = 1024
    s.settings.linear_prediction = False
    s.reference_to(4.62, 4.70, 88.3, 89.0)
    s.add_peak_near(4.70, 89.0)
    path = tmp_path / "hsqc.nmrproc"
    display = {"lowest_level": 3.5, "levels": 8, "positive": True, "negative": False,
               "view": {"xlim": [6.0, 3.5], "ylim": [100.0, 50.0]},
               "traces": {"f2": str(PROTON), "f1": "none"}}
    save_session_2d(s, path, display=display)
    data = read_session_file(path)
    assert session_dimensions(data) == 2 and data["version"] == 2
    relative = data["data_path_relative"]  # None when data and file are on different drives
    assert relative is None or (path.parent / relative).resolve() == HSQC.resolve()
    other = Session2D()
    other.load(HSQC)
    restored = apply_session_2d(other, data)
    assert other.snapshot() == s.snapshot()
    assert restored["lowest_level"] == 3.5 and restored["levels"] == 8
    assert restored["negative"] is False
    assert restored["view"] == {"xlim": [6.0, 3.5], "ylim": [100.0, 50.0]}
    assert resolve_trace(restored["traces"]["f2"], path) == str(PROTON.resolve())
    assert resolve_trace(restored["traces"]["f1"], path) == "none"
    assert resolve_trace({"path": "/nowhere/at/all", "relative": "missing"}, path) is None


@needs_data
@pytest.mark.parametrize("change, message", [
    (lambda d: d["settings"]["f2"].update(window="banana"), "unknown window"),
    (lambda d: d["settings"]["f1"].update(si=1000), "si"),
    (lambda d: d["settings"].update(linear_prediction="yes"), "linear_prediction"),
    (lambda d: d.update(peaks=[{"ppm_f2": "x", "ppm_f1": 1.0}]), "ppm_f2"),
    (lambda d: d.update(reference_f1=float("nan")), "reference_f1"),
    (lambda d: d["display"].update(levels=99), "levels"),
])
def test_bad_2d_session_files_are_refused_and_change_nothing(tmp_path, change, message):
    s = Session2D()
    s.load(HSQC)
    path = tmp_path / "s.nmrproc"
    save_session_2d(s, path, display={"levels": 12})
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    target = Session2D()
    target.load(HSQC)
    before = target.snapshot()
    with pytest.raises(SessionFileError, match=message):
        apply_session_2d(target, data)
    assert target.snapshot() == before


@needs_data
def test_1d_sessions_are_still_1d(tmp_path):
    from nmrproc.gui.session import Session
    from nmrproc.gui.sessionfile import save_session

    s = Session()
    s.load(PROTON)
    path = tmp_path / "one.nmrproc"
    save_session(s, path)
    data = read_session_file(path)
    assert session_dimensions(data) == 1 and data["version"] == 1


def test_newer_session_versions_are_refused(tmp_path):
    path = tmp_path / "future.nmrproc"
    path.write_text(json.dumps({"format": "nmrproc-session", "version": 3}), encoding="utf-8")
    with pytest.raises(SessionFileError, match="newer version"):
        read_session_file(path)
