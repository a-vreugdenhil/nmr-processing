"""GUI-independent 2D processing (pure numpy).

Conventions follow the 1D engine (see ``processing.py``) and TopSpin:

* Spectra are stored highest chemical shift first in both dimensions; rows are F1 and
  columns F2, so ``data[i, j]`` is at (``ppm_f1[i]``, ``ppm_f2[j]``).
* Phase angles are TopSpin's PHC0 / PHC1 in degrees, referred to the left (or top) edge.
* Window functions, zero filling and the Fourier transform are the 1D ones, applied along
  each dimension in turn.

Processing order (as TopSpin's ``xfb``):

1. F2: window, zero fill, Fourier transform and phase every row.
2. Combine the rows into complex F1 interferograms according to the F1 encoding
   (``combine_f1``).
3. F1: optional forward linear prediction, window, zero fill, Fourier transform and phase.
4. Keep the real part (phase-sensitive data) or the magnitude (QF data, e.g. COSY), and
   optionally symmetrize a homonuclear spectrum.

Supported F1 encodings: QF (magnitude mode), echo-antiecho, States and States-TPPI.
QF and echo-antiecho are validated against TopSpin; States and States-TPPI still need a real
data set to confirm the F1 direction.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace

import numpy as np

from nmrproc.data import FID2D, Spectrum2D
from nmrproc.processing import WINDOWS, apodize, ppm_axis

ENCODINGS = ("qf", "states", "states-tppi", "echo-antiecho")
_ACQ_FNMODE = {1: "qf", 2: "qseq", 3: "tppi", 4: "states", 5: "states-tppi", 6: "echo-antiecho"}
_PROC_MC2 = {0: "qf", 1: "qseq", 2: "tppi", 3: "states", 4: "states-tppi", 5: "echo-antiecho"}
_TOPSPIN_WDW = {0: "none", 1: "exponential", 2: "gaussian", 3: "sine", 4: "qsine"}


def encoding_from_parameters(fnmode, mc2=None) -> str:
    """F1 encoding name from the acquisition FnMODE, falling back to the processing MC2.

    Older data sets have FnMODE = 0 ('undefined'); TopSpin then uses MC2 from proc2s.
    """
    fnmode = int(fnmode or 0)
    if fnmode in _ACQ_FNMODE:
        return _ACQ_FNMODE[fnmode]
    if mc2 is not None and int(mc2) in _PROC_MC2:
        return _PROC_MC2[int(mc2)]
    raise ValueError("Cannot tell how the F1 dimension was acquired (FnMODE and MC2 unset).")


# ---- settings ---------------------------------------------------------------------------------


@dataclass
class DimSettings:
    """Processing settings for one dimension."""

    window: str = "qsine"  # one of processing.WINDOWS
    lb_hz: float = 0.0
    gb: float = 0.1
    ssb: float = 2.0
    si: int = 1024  # number of (real) spectrum points after zero filling
    p0: float = 0.0  # TopSpin PHC0, degrees
    p1: float = 0.0  # TopSpin PHC1, degrees


@dataclass
class Settings2D:
    """Everything needed to turn a ser file into a 2D spectrum."""

    f2: DimSettings = field(default_factory=DimSettings)
    f1: DimSettings = field(default_factory=DimSettings)
    linear_prediction: bool = True  # forward LP in F1
    lp_factor: int = 2  # LP extends F1 to this many times the acquired increments
    lp_order: int = 32  # number of LP coefficients (TopSpin's NCOEF)
    symmetrize: bool = False  # homonuclear only: keep the smaller of each symmetric pair
    magnitude_f2: bool = False  # phase-sensitive data shown as magnitude in F2 (HMBC)


def _next_pow2(n: int) -> int:
    return 1 << max(int(n) - 1, 1).bit_length()


def default_settings(fid: FID2D, phase: bool = True) -> Settings2D:
    """Sensible starting settings for students, by experiment type.

    QF (magnitude) data such as COSY: unshifted squared sine bell in both dimensions, square
    and symmetrized when homonuclear. Phase-sensitive data (HSQC, NOESY, ...): squared cosine
    bell (QSINE, SSB 2) in both dimensions, F2 twice zero-filled, and (with ``phase=True``) the
    F2 phase found automatically. All use linear prediction to twice the increments.
    """
    rows, points = fid.data.shape
    ssb = 0.0 if fid.encoding == "qf" else 2.0
    hmbc = is_hmbc(fid.pulse_program) and fid.encoding != "qf"
    if fid.homonuclear:
        si2 = si1 = min(max(_next_pow2(points), 1024), 4096)
    else:  # as TopSpin's standard sets: F1 four times the number of FIDs (HSQC 1024, HMBC 2048)
        si2 = min(2 * _next_pow2(points), 4096)
        si1 = min(max(4 * _next_pow2(rows), 1024), 4096)
    settings = Settings2D(
        f2=DimSettings(window="sine" if hmbc else "qsine", ssb=0.0 if hmbc else ssb, si=si2),
        f1=DimSettings(window="qsine", ssb=ssb, si=si1),
        symmetrize=fid.encoding == "qf" and fid.homonuclear,
        magnitude_f2=hmbc,
    )
    if phase and fid.encoding != "qf" and not hmbc:
        p0, p1 = auto_phase_f2(fid, settings)
        settings.f2.p0, settings.f2.p1 = p0, p1
        if fid.homonuclear:
            settings.f1.p0, settings.f1.p1 = auto_phase_f1(fid, settings)
    return settings


def is_hmbc(pulse_program: str) -> bool:
    """HMBC experiments are usually shown in magnitude mode (TopSpin: PH_mod = mc in F2).

    Matches Bruker names (hmbcgplpndqf, hmbcetgpl3nd) and Varian ones (gHMBC, gHMBCAD)."""
    return "hmbc" in pulse_program.strip().lower()


def settings_from_topspin(procs: dict, proc2s: dict, symmetrize: bool = False) -> Settings2D:
    """Settings that reproduce TopSpin's own processing (from procs and proc2s).

    TopSpin does not record whether a spectrum was symmetrized, so pass ``symmetrize``.
    """
    def dim(p):
        return DimSettings(window=_TOPSPIN_WDW.get(int(p.get("WDW", 0)), "none"),
                           lb_hz=float(p.get("LB", 0.0)), gb=float(p.get("GB", 0.0)) or 0.1,
                           ssb=float(p.get("SSB", 0.0)), si=int(p["SI"]),
                           p0=float(p.get("PHC0", 0.0)), p1=float(p.get("PHC1", 0.0)))

    lp = int(proc2s.get("ME_mod", 0)) != 0
    return Settings2D(f2=dim(procs), f1=dim(proc2s), linear_prediction=lp,
                      lp_order=int(proc2s.get("NCOEF", 0)) or 32, symmetrize=symmetrize,
                      magnitude_f2=int(procs.get("PH_mod", 1)) == 2)


# ---- building blocks --------------------------------------------------------------------------


def fourier_transform_axis(data: np.ndarray, axis: int) -> np.ndarray:
    """The 1D engine's Fourier transform (TopSpin orientation) applied along one axis."""
    spectrum = np.flip(np.fft.fftshift(np.fft.fft(data, axis=axis), axes=axis), axis=axis)
    return np.roll(spectrum, 1, axis=axis)


def _zero_fill_axis(data: np.ndarray, n: int, axis: int) -> np.ndarray:
    current = data.shape[axis]
    if current >= n:
        return np.take(data, np.arange(n), axis=axis)
    pad = [(0, 0)] * data.ndim
    pad[axis] = (0, n - current)
    return np.pad(data, pad)


def _phase_axis(data: np.ndarray, p0: float, p1: float, axis: int) -> np.ndarray:
    if not p0 and not p1:
        return data
    n = data.shape[axis]
    factor = np.exp(-1j * np.deg2rad(p0 + p1 * np.arange(n) / n))
    shape = [1] * data.ndim
    shape[axis] = n
    return data * factor.reshape(shape)


def _window_axis(data: np.ndarray, s: DimSettings, sw_hz: float, axis: int) -> np.ndarray:
    if s.window not in WINDOWS:
        raise ValueError(f"Unknown window function {s.window!r}; choose from {WINDOWS}")
    n = data.shape[axis]
    w = apodize(np.ones(n, dtype=complex), s.window, sw_hz, lb_hz=s.lb_hz, gb=s.gb,
                ssb=s.ssb).real
    shape = [1] * data.ndim
    shape[axis] = n
    return data * w.reshape(shape)


def linear_predict(data: np.ndarray, n_total: int, order: int = 32) -> np.ndarray:
    """Forward linear prediction along axis 0 of a 2D array (each column independently).

    Extends every column to ``n_total`` points. The coefficients come from an SVD
    least-squares fit of each column; roots outside the unit circle (growing signals) are moved
    onto it, as nmrglue's ``lp(mode='f', method='svd')`` does, but all columns are handled
    together, which is many times faster.
    """
    data = np.asarray(data, dtype=complex)
    n, ncol = data.shape
    if n_total <= n:
        return data.copy()
    order = max(1, min(int(order), (n - 1) // 2))
    rows = n - order
    x = data.T  # (ncol, n)
    # LP equations D a = d, D[k, i, j] = x[k, i + j], d[k, i] = x[k, i + order].
    idx = np.arange(rows)[:, None] + np.arange(order)[None, :]
    D = x[:, idx]
    d = x[:, order:]
    U, s, Vh = np.linalg.svd(D, full_matrices=False)
    tol = s.max(axis=1, keepdims=True) * max(D.shape[1:]) * np.finfo(float).eps
    inv_s = np.where(s > tol, 1.0 / np.where(s > 0, s, 1.0), 0.0)
    projected = np.einsum("klj,kl->kj", U.conj(), d) * inv_s  # S^-1 U^H d
    coef = np.einsum("kji,kj->ki", Vh.conj(), projected)  # V S^-1 U^H d, shape (ncol, order)

    # Stabilize: characteristic polynomial z^m - sum a_j z^j, roots via companion matrices.
    companion = np.zeros((ncol, order, order), dtype=complex)
    companion[:, 0, :] = coef[:, ::-1]
    if order > 1:
        companion[:, np.arange(1, order), np.arange(order - 1)] = 1.0
    roots = np.linalg.eigvals(companion)
    size = np.abs(roots)
    roots = np.where(size > 1.0, roots / np.where(size > 0, size, 1.0), roots)
    poly = np.ones((ncol, 1), dtype=complex)  # rebuild the polynomial from its roots
    for j in range(order):
        r = roots[:, j:j + 1]
        poly = np.concatenate([poly, np.zeros((ncol, 1))], axis=1) - r * np.concatenate(
            [np.zeros((ncol, 1)), poly], axis=1)
    coef = -poly[:, :0:-1]  # oldest-first coefficients

    out = np.empty((ncol, n_total), dtype=complex)
    out[:, :n] = x
    for i in range(n, n_total):
        out[:, i] = np.einsum("kj,kj->k", out[:, i - order:i], coef)
    return out.T


LP_COLUMN_THRESHOLD = 3.0  # predict columns whose maximum is this many times the typical one


def _predict_signal_columns(data: np.ndarray, n_total: int, order: int) -> np.ndarray:
    """Linear prediction for the F2 columns that contain signal; the rest are zero filled.

    Most columns of a 2D spectrum hold only noise, where prediction adds nothing, so skipping
    them makes processing many times faster with no visible difference.
    """
    n = data.shape[0]
    if n_total <= n:
        return data
    out = np.zeros((n_total, data.shape[1]), dtype=complex)
    out[:n] = data
    peak = np.abs(data).max(axis=0)
    selected = peak > LP_COLUMN_THRESHOLD * float(np.median(peak))
    if selected.any():
        out[:, selected] = linear_predict(data[:, selected], n_total, order)
    return out


def hypercomplex_f1(rows: np.ndarray, encoding: str) -> tuple[np.ndarray, np.ndarray]:
    """The cosine- and sine-modulated F1 components (R, I) of phase-sensitive data.

    Both are complex in F2. ``combine_f1`` uses Re(R) + i Re(I) (the real F2 part, as for a
    phased spectrum); magnitude in F2 also needs Im(R) + i Im(I).
    """
    if encoding not in ENCODINGS or encoding == "qf":
        raise NotImplementedError(f"No hypercomplex components for {encoding!r} data.")
    n_pairs = rows.shape[0] // 2
    a, b = rows[0:2 * n_pairs:2], rows[1:2 * n_pairs:2]
    if encoding == "echo-antiecho":
        return 1j * (a + b), b - a
    if encoding == "states-tppi":
        sign = ((-1.0) ** np.arange(n_pairs))[:, None]
        return a * sign, b * sign
    return a, b


def combine_f1(rows: np.ndarray, encoding: str) -> np.ndarray:
    """Turn F2-processed rows into complex F1 interferograms (one per F2 column).

    * ``qf``: each row is one t1 increment; the complex conjugate gives the conventional
      (TopSpin) F1 direction.
    * ``echo-antiecho``: row pairs (echo, antiecho) combine to ``i * (antiecho - conj(echo))``,
      so that TopSpin's F1 phase values apply unchanged.
    * ``states``: row pairs give ``Re(first) + i Re(second)``.
    * ``states-tppi``: as States, with every second increment negated.
    """
    if encoding == "qf":
        return np.conj(rows)
    if encoding not in ENCODINGS:
        raise NotImplementedError(
            f"F1 encoding {encoding!r} is not supported yet (supported: {', '.join(ENCODINGS)}).")
    cosine, sine = hypercomplex_f1(rows, encoding)
    return cosine.real + 1j * sine.real


def symmetrize(data: np.ndarray) -> np.ndarray:
    """Symmetrize a square homonuclear spectrum about its diagonal.

    Each point keeps whichever of itself and its mirror image is smaller in size (TopSpin's
    ``syma``); this removes t1 noise and other artefacts that are not symmetric.
    """
    if data.shape[0] != data.shape[1]:
        raise ValueError("Symmetrization needs the same number of points in F1 and F2.")
    mirror = data.T
    return np.where(np.abs(data) <= np.abs(mirror), data, mirror)


# ---- pipeline ---------------------------------------------------------------------------------


def process_f2(fid: FID2D, s: DimSettings) -> np.ndarray:
    """Window, zero fill, Fourier transform and phase every row. Returns complex (rows, si2)."""
    data = _window_axis(fid.data, s, fid.f2.sw_hz, axis=1)
    data = _zero_fill_axis(data, s.si, axis=1)
    return _phase_axis(fourier_transform_axis(data, axis=1), s.p0, s.p1, axis=1)


def process_f1(interferograms: np.ndarray, settings: Settings2D, sw_hz: float) -> np.ndarray:
    """Linear prediction, window, zero fill, Fourier transform and phase along F1."""
    data = interferograms
    s = settings.f1
    if settings.linear_prediction:
        target = min(settings.lp_factor * data.shape[0], s.si)
        data = _predict_signal_columns(data, target, settings.lp_order)
    data = _window_axis(data, s, sw_hz, axis=0)
    data = _zero_fill_axis(data, s.si, axis=0)
    return _phase_axis(fourier_transform_axis(data, axis=0), s.p0, s.p1, axis=0)


def process_2d(fid: FID2D, settings: Settings2D | None = None) -> Spectrum2D:
    """Process a 2D data set. ``settings`` defaults to ``default_settings(fid)``."""
    settings = settings or default_settings(fid)
    if fid.encoding not in ENCODINGS:
        raise NotImplementedError(
            f"F1 encoding {fid.encoding!r} is not supported yet "
            f"(supported: {', '.join(ENCODINGS)}).")
    rows = process_f2(fid, settings.f2)
    if settings.magnitude_f2 and fid.encoding != "qf":
        # TopSpin's magnitude in F2: sqrt(rr^2 + ir^2), from both F2 parts of the data.
        cosine, sine = hypercomplex_f1(rows, fid.encoding)
        real_f2 = process_f1(cosine.real + 1j * sine.real, settings, fid.f1.sw_hz).real
        imag_f2 = process_f1(cosine.imag + 1j * sine.imag, settings, fid.f1.sw_hz).real
        out = np.hypot(real_f2, imag_f2)
        magnitude = True
    else:
        spec = process_f1(combine_f1(rows, fid.encoding), settings, fid.f1.sw_hz)
        magnitude = fid.encoding == "qf"
        out = np.abs(spec) if magnitude else spec.real
    symmetrized = False
    same_axes = (np.isclose(fid.f1.sw_hz, fid.f2.sw_hz, rtol=1e-6)
                 and np.isclose(fid.f1.left_ppm, fid.f2.left_ppm, atol=1e-6))
    if settings.symmetrize and fid.homonuclear and same_axes and out.shape[0] == out.shape[1]:
        out = symmetrize(out)
        symmetrized = True
    si1, si2 = out.shape
    return Spectrum2D(
        data=out,
        ppm_f1=ppm_axis(si1, fid.f1.sw_hz, fid.f1.bf_mhz, fid.f1.left_ppm),
        ppm_f2=ppm_axis(si2, fid.f2.sw_hz, fid.f2.bf_mhz, fid.f2.left_ppm),
        f1=fid.f1,
        f2=fid.f2,
        magnitude=magnitude,
        info={"settings": replace(settings), "encoding": fid.encoding,
              "symmetrized": symmetrized},
    )


def auto_phase_f2(fid: FID2D, settings: Settings2D) -> tuple[float, float]:
    """Automatic F2 phase (PHC0, PHC1) for phase-sensitive 2D data.

    Heteronuclear data (HSQC): the phase is read off the strongest cross peaks of the whole
    spectrum (``f2_phase_from_cross_peaks``), which uses all of the signal and so also works for
    weak data whose first increment is mostly noise (Varian gradient HSQC with 4 scans). If too
    few cross peaks are found, and for homonuclear data, the first increment (the first pair of
    rows) is Fourier transformed in F2 and phased with the sign-independent 1D method, which
    suits edited HSQC with its negative CH2 peaks. For echo-antiecho data that phase is 90
    degrees away from the one the combined spectrum needs. The overall sign is then chosen so
    that the strongest cross peaks of the full spectrum are mostly positive. QF (magnitude)
    data need no phasing and return (0, 0).

    Typically within a few degrees of a manual phase; check and fine-tune if needed.
    """
    from nmrproc.data import Spectrum
    from nmrproc.phasing import auto_phase_mixed

    if fid.encoding == "qf":
        return 0.0, 0.0
    unphased = replace(settings.f2, p0=0.0, p1=0.0)
    rows = process_f2(fid, unphased)
    first = rows[0] + rows[1] if rows.shape[0] > 1 else rows[0]
    n = len(first)
    trace = Spectrum(data=first, ppm=np.linspace(1.0, 0.0, n), sw_hz=fid.f2.sw_hz,
                     sf_mhz=fid.f2.bf_mhz)
    p0, p1 = auto_phase_mixed(trace)
    if fid.encoding == "echo-antiecho":
        p0 += 90.0
    if not fid.homonuclear:
        found = f2_phase_from_cross_peaks(fid, settings, rows=rows, fallback_p1=p1)
        if found is not None:
            p0, p1 = found
    trial = replace(settings, f2=replace(settings.f2, p0=p0, p1=p1), symmetrize=False)
    data = process_2d(fid, trial).data
    strong = np.abs(data) > 0.3 * float(np.abs(data).max())
    if np.sum(data[strong]) < 0:
        p0 += 180.0
    return (p0 + 180.0) % 360.0 - 180.0, p1


CROSS_PEAK_LEVEL = 0.1  # points used for the F2 phase: at least this fraction of the tallest


def f2_phase_from_cross_peaks(fid: FID2D, settings: Settings2D, rows: np.ndarray | None = None,
                              fallback_p1: float = 0.0) -> tuple[float, float] | None:
    """F2 phase (PHC0, PHC1) from the cross peaks of the whole (F1-transformed) spectrum.

    The F2-unphased spectrum is transformed in F1, keeping both F2 parts (rr + i*ir). Summing
    it over F1, but only at points inside cross peaks (``CROSS_PEAK_LEVEL`` of the tallest, so
    that noise stays out), gives a 1D F2 trace with every cross peak in it and the full signal
    to noise of the 2D data. That trace is phased with the sign-independent 1D method (edited
    HSQC has negative CH2 peaks). ``fallback_p1`` is unused but kept for callers. Returns None
    if no cross peak is found. The overall sign is left to the caller.
    """
    from scipy.ndimage import binary_dilation

    from nmrproc.data import Spectrum
    from nmrproc.phasing import auto_phase_mixed

    if fid.encoding == "qf":
        return None
    if rows is None:
        rows = process_f2(fid, replace(settings.f2, p0=0.0, p1=0.0))
    quick = replace(settings, linear_prediction=False,
                    f1=replace(settings.f1, si=min(settings.f1.si, 1024)))
    cosine, sine = hypercomplex_f1(rows, fid.encoding)
    rr = process_f1(cosine.real + 1j * sine.real, quick, fid.f1.sw_hz).real
    ir = process_f1(cosine.imag + 1j * sine.imag, quick, fid.f1.sw_hz).real
    size = np.hypot(rr, ir)
    tallest = float(size.max())
    if tallest <= 0:
        return None
    inside = binary_dilation(size > CROSS_PEAK_LEVEL * tallest, iterations=2)
    if not inside.any():
        return None
    trace = np.where(inside, rr + 1j * ir, 0.0).sum(axis=0)
    n = len(trace)
    spectrum = Spectrum(data=trace, ppm=np.linspace(1.0, 0.0, n), sw_hz=fid.f2.sw_hz,
                        sf_mhz=fid.f2.bf_mhz)
    p0, p1 = auto_phase_mixed(spectrum)
    return float(p0), float(p1)


def auto_phase_f1(fid: FID2D, settings: Settings2D, columns: int = 8) -> tuple[float, float]:
    """Automatic F1 phase (PHC0, PHC1) for homonuclear phase-sensitive data (NOESY, ROESY,
    TOCSY).

    Each of the strongest F2 columns holds a diagonal peak and its cross peaks along F1, enough
    to fix both phase orders; the sign-independent 1D method phases each and the median is
    taken. The diagonal is then made positive. Heteronuclear spectra (one peak per column, which
    cannot fix a first-order phase) and magnitude data return their current F1 phase.
    Typically gives 90 / -180 for States-TPPI pulse programs with a half-dwell first increment.
    """
    from nmrproc.data import Spectrum
    from nmrproc.phasing import auto_phase_mixed

    if fid.encoding == "qf" or settings.magnitude_f2 or not fid.homonuclear:
        return settings.f1.p0, settings.f1.p1
    trial = replace(settings, f1=replace(settings.f1, p0=0.0, p1=0.0), symmetrize=False)
    rows = process_f2(fid, trial.f2)
    spec = process_f1(combine_f1(rows, fid.encoding), trial, fid.f1.sw_hz)
    strongest = np.argsort(-np.abs(spec).max(axis=0))[:columns]
    estimates = []
    for j in strongest:
        trace = Spectrum(data=spec[:, j], ppm=np.linspace(1.0, 0.0, spec.shape[0]),
                         sw_hz=fid.f1.sw_hz, sf_mhz=fid.f1.bf_mhz)
        estimates.append(auto_phase_mixed(trace))
    p1 = float(np.median([e[1] for e in estimates]))
    p0 = float(np.degrees(np.angle(np.mean([np.exp(2j * np.radians(e[0] + (e[1] - p1) * 0.5))
                                            for e in estimates]))) / 2)
    phased = replace(trial, f1=replace(trial.f1, p0=p0, p1=p1))
    data = process_2d(fid, phased).data
    n = min(data.shape)
    rows_i = np.linspace(0, data.shape[0] - 1, n).astype(int)
    cols_j = np.linspace(0, data.shape[1] - 1, n).astype(int)
    if np.sum(data[rows_i, cols_j]) < 0:  # diagonal points: make the diagonal positive
        p0 += 180.0
    return (p0 + 180.0) % 360.0 - 180.0, p1
