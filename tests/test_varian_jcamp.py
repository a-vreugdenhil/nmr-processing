"""Varian / Agilent and JCAMP-DX reading.

The tests build small synthetic data sets with known peaks, so they run anywhere. The real
Varian and Nanalysis test data are not in the repository; point the environment variable
``NMRPROC_EXTRA_TESTDATA`` at a folder holding them (the maintainer's ``Testdata`` folder) to
also run the checks against them at the end of this file.
"""
from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import nmrglue as ng
import numpy as np
import pytest

from nmrproc import jcamp, varian
from nmrproc.io import data_format, dimensions, load_fid_1d, load_fid_2d, read_procs_file
from nmrproc.peaks import pick_peaks
from nmrproc.peaks2d import pick_peaks_2d
from nmrproc.phasing import auto_phase_checked
from nmrproc.processing import fourier_transform, process_1d
from nmrproc.processing2d import (
    DimSettings,
    Settings2D,
    auto_phase_f2,
    default_settings,
    is_hmbc,
    process_2d,
)

# ---- writing synthetic Varian data ---------------------------------------------------------


def _write_procpar(path: Path, params: dict) -> None:
    """A minimal procpar: numbers as real parameters, strings (or lists of them) as strings."""
    lines = []
    for name, value in params.items():
        values = value if isinstance(value, list | tuple) else [value]
        if all(isinstance(v, int | float) for v in values):
            lines.append(f"{name} 1 1 1e+18 -1e+18 0 2 1 0 1 64")
            lines.append(f"{len(values)} " + " ".join(repr(float(v)) for v in values))
        else:
            lines.append(f"{name} 1 2 256 0 0 2 1 0 1 64")
            lines.append(f"{len(values)} " + "\n".join(f'"{v}"' for v in values))
        lines.append("0")
    path.write_text("\n".join(lines) + "\n")


def _write_fid(path: Path, rows: np.ndarray) -> None:
    rows = np.atleast_2d(rows).astype(np.complex64)
    udic = ng.fileiobase.create_blank_udic(2)
    udic[0].update(size=rows.shape[0], complex=False)
    udic[1].update(size=rows.shape[1], complex=True)
    ng.varian.write_fid(str(path), ng.varian.create_dic(udic), rows, overwrite=True)


def _bruker_sense_fid(offsets_hz, sw_hz, n, decay=8.0):
    """An FID with signals at the given offsets from the carrier, in Bruker's frequency sense
    (positive offsets at higher ppm with ``processing.fourier_transform``)."""
    t = np.arange(n) / sw_hz
    return sum(np.exp((2j * np.pi * f - decay) * t) for f in offsets_hz)


SFRQ, SW = 499.5499388, 8000.0  # 1H at 500 MHz
RFL, RFP = 1000.0, 0.0  # VnmrJ referencing: 0 ppm lies 1000 Hz from the right edge


def _zero_ppm(carrier, sw, rfl, rfp):
    return carrier + (-sw / 2 + rfl - rfp) * 1e-6


def _varian_1d(folder: Path, ppm=(7.26, 1.25), dc=0.0, lsfid=0, n=4096, extra=None) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    zero = _zero_ppm(SFRQ, SW, RFL, RFP)
    offsets = [p * zero + (zero - SFRQ) * 1e6 for p in ppm]
    fid = _bruker_sense_fid(offsets, SW, n)
    if lsfid < 0:  # what lsfid = -k undoes: k points missing at the start
        fid = fid[-lsfid:]
        fid = np.concatenate([fid, np.zeros(-lsfid)])
    stored = np.conj(fid) * 1000.0 + dc  # Varian's sense is the complex conjugate
    _write_fid(folder / "fid", stored)
    params = {"seqfil": "s2pul", "tn": "H1", "dn": "C13", "sfrq": SFRQ, "sw": SW,
              "np": 2 * n, "rfl": RFL, "rfp": RFP, "lsfid": lsfid, "solvent": "cdcl3",
              "dcg": "cdc", "ni": 1, "sw1": 0.0, "array": ""}
    params.update(extra or {})
    _write_procpar(folder / "procpar", params)
    (folder / "text").write_text("synthetic sample\n")
    return folder


def _peak_ppms(spec, count):
    peaks = sorted(pick_peaks(spec, snr=10), key=lambda p: -abs(p.height))[:count]
    return sorted(p.ppm for p in peaks)


def _processed(fid, lb=1.0):
    spec = process_1d(fid, lb_hz=lb)
    p0, p1 = auto_phase_checked(spec)
    return process_1d(fid, lb_hz=lb, p0=p0, p1=p1)


# ---- Varian 1D ------------------------------------------------------------------------------


def test_nucleus_names():
    assert [varian.nucleus_name(x) for x in ("H1", "C13", "F19", "P31", "Si29")] == [
        "1H", "13C", "19F", "31P", "29Si"]
    assert [jcamp.nucleus_name(x) for x in ("^19F", "19F", "F19", "^1H")] == [
        "19F", "19F", "19F", "1H"]


def test_zero_ppm_matches_vnmrj_reffrq():
    # Values from a real VnmrJ procpar: reffrq = 499.546941475
    assert abs(varian.zero_ppm_mhz(499.5499388, 7992.80647417, 999.078237061, 0.0)
               - 499.546941475) < 1e-9


def test_varian_1d_peaks_are_where_vnmrj_puts_them(tmp_path):
    folder = _varian_1d(tmp_path / "PROTON_01.fid")
    assert data_format(folder) == "varian" and dimensions(folder) == 1
    fid = load_fid_1d(folder)
    assert fid.nucleus == "1H" and fid.solvent == "cdcl3" and fid.pulse_program == "s2pul"
    assert fid.title == "synthetic sample" and not fid.processed
    assert np.allclose(_peak_ppms(_processed(fid), 2), [1.25, 7.26], atol=0.01)
    assert read_procs_file(folder) is None  # no TopSpin parameters: the defaults are used


def test_varian_file_inside_the_folder_also_opens(tmp_path):
    folder = _varian_1d(tmp_path / "PROTON_01.fid")
    assert data_format(folder / "fid") == "varian"
    assert np.allclose(load_fid_1d(folder / "fid").data, load_fid_1d(folder).data)


def test_varian_dc_offset_is_removed(tmp_path):
    clean = load_fid_1d(_varian_1d(tmp_path / "a.fid"))
    offset = load_fid_1d(_varian_1d(tmp_path / "b.fid", dc=500.0 + 300.0j))
    assert np.allclose(clean.data, offset.data, atol=2.0)  # 1000x signal, offset of ~580
    off = load_fid_1d(_varian_1d(tmp_path / "c.fid", dc=500.0, extra={"dcg": ""}))
    assert abs(off.data[-100:].mean()) > 100  # VnmrJ's dc correction switched off: kept


def test_varian_negative_lsfid_restores_missing_points(tmp_path):
    fid = load_fid_1d(_varian_1d(tmp_path / "C13.fid", lsfid=-3))
    assert np.allclose(fid.data[:3], 0)  # three points put back in front
    assert np.allclose(_peak_ppms(_processed(fid), 2), [1.25, 7.26], atol=0.01)


def test_apply_lsfid_both_ways():
    data = np.arange(1, 7, dtype=complex)
    assert np.allclose(varian.apply_lsfid(data, 2), [3, 4, 5, 6, 0, 0])
    assert np.allclose(varian.apply_lsfid(data, -2), [0, 0, 1, 2, 3, 4])
    assert varian.apply_lsfid(data, 0) is data


def test_arrayed_1d_is_refused(tmp_path):
    folder = tmp_path / "array.fid"
    folder.mkdir()
    _write_fid(folder / "fid", np.ones((3, 64)))
    _write_procpar(folder / "procpar", {"tn": "H1", "sfrq": SFRQ, "sw": SW, "np": 128,
                                        "array": "d1", "ni": 1, "sw1": 0.0})
    with pytest.raises(ValueError, match="arrayed"):
        load_fid_1d(folder)


# ---- Varian 2D ------------------------------------------------------------------------------

DFRQ, SW1, RFL1 = 125.6205992, 21000.0, 1257.2  # 13C in F1


def _varian_hsqc(folder: Path, peaks, dfrq2=None, n=512, ni=64) -> Path:
    """A gradient HSQC as VnmrJ stores it: phase = 1,2 per increment, f1coef for
    echo-antiecho and rp1 = 180, with the given (1H ppm, 13C ppm) peaks, all positive."""
    folder.mkdir(parents=True, exist_ok=True)
    zero2 = _zero_ppm(SFRQ, SW, RFL, RFP)
    zero1 = _zero_ppm(DFRQ, SW1, RFL1, 0.0)
    carrier1 = dfrq2 if dfrq2 else DFRQ  # where the 13C pulses really were
    t2 = np.arange(n) / SW
    rows = []
    for k in range(ni):
        t1 = k / SW1
        a = np.zeros(n, dtype=complex)
        b = np.zeros(n, dtype=complex)
        for h, c in peaks:
            f2 = h * zero2 + (zero2 - SFRQ) * 1e6
            f1 = c * zero1 + (zero1 - carrier1) * 1e6
            s2 = np.exp((2j * np.pi * f2 - 10.0) * t2) * np.exp(-20.0 * t1)
            # Chosen so that f1coef = '1 0 1 0 0 1 0 -1' (R = A + B, I = i(A - B)) and then
            # rp1 = 180 give the States pair cos(w1 t1) s2, sin(w1 t1) s2.
            a += -0.5 * np.exp(-2j * np.pi * f1 * t1) * s2
            b += -0.5 * np.exp(2j * np.pi * f1 * t1) * s2
        rows += [np.conj(a) * 1000, np.conj(b) * 1000]
    _write_fid(folder / "fid", np.array(rows))
    params = {"seqfil": "gHSQC", "tn": "H1", "dn": "C13", "dn2": "C13", "sfrq": SFRQ,
              "dfrq": DFRQ, "dfrq2": dfrq2 if dfrq2 else DFRQ, "sw": SW, "sw1": SW1,
              "np": 2 * n, "ni": ni, "phase": [1.0, 2.0], "array": "phase", "rfl": RFL,
              "rfp": RFP, "rfl1": RFL1, "rfp1": 0.0, "rp1": 180.0, "lp1": 0.0,
              "f1coef": "1 0 1 0 0 1 0 -1", "refsource1": "dfrq", "dcg": "cdc",
              "solvent": "cdcl3", "mult": 0.0}
    _write_procpar(folder / "procpar", params)
    return folder


PEAKS = [(4.38, 60.9), (1.40, 14.3), (8.05, 129.5)]


def _strongest_peaks(spec, count):
    peaks = pick_peaks_2d(spec, 0.2 * float(np.abs(spec.data).max()))[:count]
    return sorted((p.ppm_f2, p.ppm_f1, p.height > 0) for p in peaks)


def _matches(found, expected, tol_f2=0.02, tol_f1=0.3):
    """Every expected (F2, F1) peak found, positive, within the tolerances."""
    if len(found) != len(expected):
        return False
    return all(any(abs(f2 - h) < tol_f2 and abs(f1 - c) < tol_f1 and positive
                   for f2, f1, positive in found) for h, c in expected)


def test_varian_hsqc_opens_with_peaks_in_place_and_positive(tmp_path):
    folder = _varian_hsqc(tmp_path / "gHSQC_01.fid", PEAKS)
    assert dimensions(folder) == 2
    fid = load_fid_2d(folder)
    assert fid.encoding == "states" and fid.data.shape == (128, 512)
    assert (fid.f2.nucleus, fid.f1.nucleus) == ("1H", "13C") and not fid.homonuclear
    spec = process_2d(fid, default_settings(fid))
    assert _matches(_strongest_peaks(spec, 3), PEAKS)


def test_second_decoupler_carries_f1_when_both_channels_are_13c(tmp_path):
    # Trent's Inova: dn2 = dn = C13 and dof2 not matching dof. The peaks are only in place
    # with dfrq2 as the F1 carrier; VnmrJ's 0 ppm frequency is kept.
    shifted = DFRQ + 2483.7e-6
    folder = _varian_hsqc(tmp_path / "gHSQC_01.fid", PEAKS, dfrq2=shifted)
    fid = load_fid_2d(folder)
    assert abs(fid.f1.sfo_mhz - shifted) < 1e-9
    assert abs(fid.f1.bf_mhz - _zero_ppm(DFRQ, SW1, RFL1, 0.0)) < 1e-9
    spec = process_2d(fid, default_settings(fid))
    assert _matches(_strongest_peaks(spec, 3), PEAKS)


def test_second_decoupler_ignored_for_another_nucleus():
    p = {"dn": ["C13"], "dn2": ["N15"], "dfrq": [125.62], "dfrq2": [50.66]}
    assert varian._second_decoupler_carrier(p) is None
    same = {"dn": ["C13"], "dn2": ["C13"], "dfrq": [125.62], "dfrq2": [125.62]}
    assert varian._second_decoupler_carrier(same) is None


def test_varian_gcosy_is_magnitude_data(tmp_path):
    folder = tmp_path / "gCOSY_01.fid"
    folder.mkdir()
    t = np.arange(128) / SW
    signal = np.exp((2j * np.pi * 500.0 - 300.0) * t)  # decays well before the end
    _write_fid(folder / "fid", 1.0 + 0.5 * np.tile(signal, (32, 1)))  # with a DC offset of 1
    _write_procpar(folder / "procpar", {
        "seqfil": "gCOSY", "tn": "H1", "dn": "C13", "sfrq": SFRQ, "sw": SW, "sw1": SW,
        "np": 256, "ni": 32, "phase": [1.0], "array": "", "rfl": RFL, "rfp": RFP,
        "rfl1": RFL, "rfp1": 0.0, "f1coef": "1 0 0 1", "refsource1": "sfrq"})
    fid = load_fid_2d(folder)
    assert fid.encoding == "qf" and fid.homonuclear and fid.data.shape == (32, 128)
    assert abs(fid.data[:, -8:]).max() < 0.01  # the DC offset (1.0) is gone


def test_rotate_f1():
    c, s = np.array([1.0 + 0j]), np.array([0.0 + 0j])
    assert np.allclose(varian.rotate_f1(c, s, 180.0), (-c, -s))
    rc, rs = varian.rotate_f1(c, s, 90.0)
    assert np.allclose(rc + 1j * rs, (c + 1j * s) * np.exp(-1j * np.pi / 2))
    same = varian.rotate_f1(c, s, 0.0)
    assert same[0] is c and same[1] is s


def test_hmbc_names_from_both_vendors():
    assert is_hmbc("gHMBC") and is_hmbc("gHMBCAD") and is_hmbc("hmbcetgpl3nd")
    assert not is_hmbc("gHSQC")


# ---- F2 phase from the cross peaks ----------------------------------------------------------


def test_f2_auto_phase_uses_the_whole_spectrum(tmp_path):
    """Weak, noisy data with a phase error: the first increment alone is mostly noise, but the
    phase found from the cross peaks of the whole spectrum puts them back in absorption."""
    fid = load_fid_2d(_varian_hsqc(tmp_path / "gHSQC_01.fid", PEAKS))
    rng = np.random.default_rng(1)
    noise = rng.standard_normal(fid.data.shape) + 1j * rng.standard_normal(fid.data.shape)
    weak = replace(fid, data=fid.data * np.exp(1j * np.radians(70.0)) + 400.0 * noise)
    settings = default_settings(weak, phase=False)
    p0, p1 = auto_phase_f2(weak, settings)
    assert abs(((p0 + p1 / 2 - 70.0) + 180.0) % 360.0 - 180.0) < 15.0  # at the centre
    phased = process_2d(weak, replace(settings, f2=replace(settings.f2, p0=p0, p1=p1)))
    assert _matches(_strongest_peaks(phased, 3), PEAKS)


# ---- JCAMP-DX -------------------------------------------------------------------------------

NAN_BF = 56.85841525069144  # Nanalysis 60, 19F: the 0 ppm frequency
NAN_O1 = -5685.27299776937  # carrier at -100 ppm
NAN_SW = 12500.0


def _affn_lines(x0, step, values, per_line=4):
    out = []
    for i in range(0, len(values), per_line):
        chunk = values[i:i + per_line]
        out.append(f"{x0 + i * step:.8f} " + " ".join(f"{v:.6f}" for v in chunk))
    return out


def _write_jcamp_fid(path: Path, ppm=(-63.2, -112.8), n=2048, labels=True) -> Path:
    offsets = [p * NAN_BF - NAN_O1 for p in ppm]
    fid = _bruker_sense_fid(offsets, NAN_SW, n, decay=5.0) * 1000
    dwell = 1.0 / NAN_SW
    head = ["##TITLE=synthetic 19F", "##JCAMP-DX=5.01", "##DATA TYPE=NMR FID",
            "##DATA CLASS=NTUPLES", f"##.OBSERVE FREQUENCY={NAN_BF + NAN_O1 * 1e-6}",
            "##.OBSERVE NUCLEUS=^19F", "##.SOLVENT NAME=THF", "##.PULSE SEQUENCE=1DPULSEACQUIRE"]
    if labels:
        head += [f"##$BF1={NAN_BF}", f"##$SF={NAN_BF}", f"##$O1={NAN_O1}",
                 f"##$SFO1={NAN_BF + NAN_O1 * 1e-6}", "##$WDW=1", "##$LB=0.2"]
    else:
        head += ["##$O1P=-100.0"]
    head += ["##NTUPLES=NMR FID", "##VAR_NAME=TIME,FID/REAL,FID/IMAG,PAGE NUMBER",
             "##SYMBOL=X,R,I,N", "##VAR_TYPE=INDEPENDENT,DEPENDENT,DEPENDENT,PAGE",
             "##VAR_FORM=AFFN,AFFN,AFFN,AFFN", f"##VAR_DIM={n},{n},{n},2",
             "##UNITS=SECONDS,ARBITRARY UNITS,ARBITRARY UNITS,",
             f"##FACTOR={dwell},1,1,1", "##PAGE=N=1",
             "##DATA TABLE= (X++(R..R)), XYDATA"]
    body = _affn_lines(0, 1, fid.real) + ["##PAGE=N=2", "##DATA TABLE= (X++(I..I)), XYDATA"]
    body += _affn_lines(0, 1, fid.imag) + ["##END NTUPLES=NMR FID", "##END="]
    path.write_text("\n".join(head + body) + "\n")
    return path


def _write_jcamp_spectrum(path: Path, units="HZ", ascending=False) -> tuple[Path, np.ndarray]:
    offsets = [p * NAN_BF - NAN_O1 for p in (-63.2, -112.8)]
    fid = _bruker_sense_fid(offsets, NAN_SW, 2048, decay=5.0)
    fid = np.concatenate([fid, np.zeros(2048)])
    real = fourier_transform(fid).real * 1000
    n = len(real)
    step_hz = NAN_SW / n
    centre_hz = NAN_O1  # carrier, relative to 0 ppm
    x_hz = centre_hz + (n // 2 - np.arange(n)) * step_hz  # highest first
    x = x_hz / NAN_BF if units == "PPM" else x_hz
    y = real
    if ascending:
        x, y = x[::-1], y[::-1]
    head = ["##TITLE=synthetic spectrum", "##JCAMP-DX=5.01", "##DATA TYPE=NMR SPECTRUM",
            "##DATA CLASS=XYDATA", f"##.OBSERVE FREQUENCY={NAN_BF}",
            "##.OBSERVE NUCLEUS=^19F", f"##$SF={NAN_BF}", f"##XUNITS={units}",
            "##YUNITS=ARBITRARY UNITS", f"##FIRSTX={x[0]:.10f}", f"##LASTX={x[-1]:.10f}",
            "##XFACTOR=1", "##YFACTOR=1", f"##NPOINTS={n}", "##XYDATA= (X++(Y..Y))"]
    body = _affn_lines(x[0], (x[-1] - x[0]) / (n - 1), y) + ["##END="]
    path.write_text("\n".join(head + body) + "\n")
    return path, real


def test_jcamp_fid_peaks(tmp_path):
    path = _write_jcamp_fid(tmp_path / "sample.dx")
    assert data_format(path) == "jcamp" and dimensions(path) == 1
    fid = load_fid_1d(path)
    assert fid.nucleus == "19F" and fid.solvent == "THF" and not fid.processed
    assert abs(fid.sw_hz - NAN_SW) < 1e-6 and abs(fid.bf_mhz - NAN_BF) < 1e-9
    assert np.allclose(_peak_ppms(_processed(fid), 2), [-112.8, -63.2], atol=0.05)
    assert read_procs_file(path) == {"WDW": 1.0, "LB": 0.2, "SF": NAN_BF}


def test_jcamp_fid_with_only_standard_labels(tmp_path):
    fid = load_fid_1d(_write_jcamp_fid(tmp_path / "plain.jdx", labels=False))
    assert np.allclose(_peak_ppms(_processed(fid), 2), [-112.8, -63.2], atol=0.05)


@pytest.mark.parametrize("units, ascending", [("HZ", False), ("PPM", False), ("HZ", True)])
def test_jcamp_spectrum_round_trip(tmp_path, units, ascending):
    path, real = _write_jcamp_spectrum(tmp_path / "spec.jdx", units, ascending)
    fid = load_fid_1d(path)
    assert fid.processed and len(fid.data) == len(real) // 2
    spec = process_1d(fid, lb_hz=0.0, window="none", si=len(real))
    assert np.allclose(spec.real, real, atol=1e-6 * np.abs(real).max())
    assert np.allclose(_peak_ppms(spec, 2), [-112.8, -63.2], atol=0.02)


def test_fid_from_real_spectrum_is_exact():
    fid = _bruker_sense_fid([600.0, -1300.0], 5000.0, 1024, decay=20.0)
    fid = np.concatenate([fid, np.zeros(1024)])
    spec = fourier_transform(fid)
    assert np.allclose(jcamp.fid_from_real_spectrum(spec.real), fid[:1024])


def test_jcamp_detection_and_errors(tmp_path):
    other = tmp_path / "notes.txt"
    other.write_text("hello\n")
    with pytest.raises(ValueError):
        data_format(other)
    with pytest.raises(FileNotFoundError):
        data_format(tmp_path)  # an empty folder holds no experiment
    no_ext = tmp_path / "export"
    no_ext.write_text("##TITLE=x\n##END=\n")
    assert jcamp.is_jcamp_file(no_ext)


def test_processed_spectrum_opens_without_extra_broadening(tmp_path):
    from nmrproc.gui.session import Session

    path, _ = _write_jcamp_spectrum(tmp_path / "spec.jdx")
    session = Session()
    session.load(path)
    assert session.settings.window == "none" and session.settings.lb_hz == 0.0
    fid_session = Session()
    fid_session.load(_write_jcamp_fid(tmp_path / "f.dx"))
    assert fid_session.settings.window == "exponential"
    assert abs(fid_session.settings.lb_hz - 0.2) < 1e-9  # from the file's $LB


# ---- the real data, when available ----------------------------------------------------------

EXTRA = Path(os.environ.get("NMRPROC_EXTRA_TESTDATA", "/nonexistent"))
needs_extra = pytest.mark.skipif(not EXTRA.is_dir(), reason="NMRPROC_EXTRA_TESTDATA not set")


def _one(pattern):
    found = sorted(EXTRA.glob(pattern))
    if not found:
        pytest.skip(f"{pattern} not in {EXTRA}")
    return found[0]


@needs_extra
@pytest.mark.parametrize("pattern, expected", [
    ("Varian-data-Ethylbenzoate*/*PROTON_01.fid", [1.40, 4.38, 7.44, 7.55, 8.05]),
    ("Varian-data-Ethylbenzoate*/*CARBON_01.fid", [14.3, 60.9, 77.0, 128.3, 129.5, 130.5,
                                                   132.8, 166.6]),
    ("Varian-data-butyliodide*/*CARBON_01.fid", [7.0, 13.0, 23.6, 35.5, 77.0]),
    ("Varian-19F*/*.fid", [-123.0, -115.5]),
])
def test_real_varian_1d(pattern, expected):
    spec = _processed(load_fid_1d(_one(pattern)))
    found = [p.ppm for p in pick_peaks(spec, snr=20)]
    for ppm in expected:
        assert min(abs(f - ppm) for f in found) < 0.1, ppm


@needs_extra
def test_real_varian_ethyl_benzoate_hsqc_needs_the_second_decoupler():
    fid = load_fid_2d(_one("Varian-data-Ethylbenzoate*/*gHSQC_01.fid"))
    spec = process_2d(fid, default_settings(fid))
    found = [(p.ppm_f2, p.ppm_f1) for p in pick_peaks_2d(spec, 0.1 * np.abs(spec.data).max())]
    for h, c in [(4.38, 60.9), (1.40, 14.3), (8.05, 129.5), (7.44, 128.3)]:
        assert min(abs(f2 - h) + abs(f1 - c) / 10 for f2, f1 in found) < 0.1, (h, c)


@needs_extra
def test_real_nanalysis_spectrum_round_trip():
    path = _one("Nanalysis*.jdx")
    params, data = jcamp.read_jcamp(path)
    x, y = jcamp._spectrum_points(params, data)
    fid = load_fid_1d(path)
    spec = process_1d(fid, lb_hz=0.0, window="none", si=2 * len(fid.data))
    assert np.allclose(spec.real, y, atol=1e-9 * np.abs(y).max())
    assert np.allclose(spec.ppm, x / fid.bf_mhz, atol=1e-9)


def test_settings_are_untouched_by_reading(tmp_path):
    # Reading Varian data must not depend on, or change, the 2D defaults' dataclasses.
    assert Settings2D().f2 == DimSettings()
