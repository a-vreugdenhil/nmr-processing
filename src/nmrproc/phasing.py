"""Automatic phase correction.

Two methods:

* ``auto_phase``: ACME (Automated phase Correction based on Minimization of Entropy) with a
  penalty for negative intensity. Best for ordinary spectra where all peaks should be positive.
  Reference: L. Chen et al., J. Magn. Reson. 158, 164-168 (2002).
* ``auto_phase_mixed``: for spectra with positive *and* negative peaks (JMOD/APT, DEPT-135,
  INEPT).
  It minimises the total absolute real intensity, which is smallest when every line is in pure
  absorption whatever its sign, because dispersion components have long tails.
"""
from __future__ import annotations

import re

import numpy as np
from scipy.ndimage import maximum_filter1d, median_filter
from scipy.optimize import minimize
from scipy.signal import find_peaks

from nmrproc.data import Spectrum
from nmrproc.processing import phase_correct


def _acme_cost(spec, p0, p1, pivot, gamma, p1_weight):
    r = phase_correct(spec, p0, p1, pivot).real
    d = np.abs(np.diff(r))
    total = d.sum()
    if total == 0:
        return 0.0
    h = d / total
    h = h[h > 0]
    entropy = -np.sum(h * np.log(h))
    neg = r[r < 0]
    penalty = gamma * np.sum(neg**2) / (np.sum(r**2) + 1e-30)
    # Weak preference for small first-order phase: with few peaks p1 is poorly determined.
    return entropy + penalty + p1_weight * (p1 / 360.0) ** 2


def auto_phase(spectrum: Spectrum, gamma=20.0, p1_weight=0.5, p1_max=720.0, fit_p1=True):
    """Find the additional zero- and first-order phase (degrees) that best phases the spectrum.

    Minimises the entropy of the spectrum's derivative plus a penalty for negative intensity.
    The search first scans zero-order phase alone, then refines both terms, with the first-order
    phase pivoted on the tallest peak (well conditioned) and kept within +/- ``p1_max``.
    Set ``fit_p1=False`` to fit the zero-order phase only.

    Automatic phasing is a good starting point, typically within a few degrees but occasionally
    10 degrees or more off when the first-order error is large or few peaks are present; check
    the result and refine it by hand if needed.

    The returned values refer to the left edge of the spectrum (TopSpin convention) and can be
    passed straight to ``phase_spectrum`` or ``phase_correct``. Returns (p0, p1).
    """
    spec = np.asarray(spectrum.data, dtype=complex)
    n = len(spec)
    pivot = float(np.argmax(np.abs(spec))) / n

    # Stage 1: coarse scan of p0 with p1 = 0, then polish p0 alone.
    grid = np.arange(0.0, 360.0, 10.0)
    costs = [_acme_cost(spec, p, 0.0, pivot, gamma, p1_weight) for p in grid]
    start = float(grid[int(np.argmin(costs))])
    res = minimize(lambda v: _acme_cost(spec, v[0], 0.0, pivot, gamma, p1_weight), [start],
                   method="Nelder-Mead", options={"xatol": 0.01, "fatol": 1e-10})
    p0_pivot, p1 = float(res.x[0]), 0.0

    # Stage 2: refine p0 and p1 together.
    if fit_p1:
        res = minimize(lambda v: _acme_cost(spec, v[0], v[1], pivot, gamma, p1_weight),
                       [p0_pivot, 0.0], method="Nelder-Mead",
                       bounds=[(None, None), (-p1_max, p1_max)],
                       options={"xatol": 0.01, "fatol": 1e-10, "maxiter": 800})
        p0_pivot, p1 = float(res.x[0]), float(res.x[1])

    # Convert from "pivot at tallest peak" to "pivot at left edge"; wrap p0 into (-180, 180].
    p0 = p0_pivot - p1 * pivot
    p0 = (p0 + 180.0) % 360.0 - 180.0
    return p0, p1


# Pulse programs whose spectra normally contain negative peaks (Bruker names, case-insensitive).
_MIXED_SIGN = re.compile(r"^(jmod|apt|dept|inept)", re.IGNORECASE)


def is_mixed_sign_experiment(pulse_program: str) -> bool:
    """True for experiments (JMOD/APT, DEPT, INEPT) whose peaks can point both up and down."""
    return bool(_MIXED_SIGN.match(pulse_program.strip()))


def auto_phase_mixed(spectrum: Spectrum, p1_max=720.0, search_points=16384):
    """Zero- and first-order phase (degrees) for a spectrum with positive and negative peaks.

    Minimises the sum of the absolute real intensity. This is sign-independent, so it works for
    JMOD/APT and DEPT-135 where the entropy method's negative-peak penalty fails. The search starts
    from several first-order phases (on a thinned copy of the spectrum, for speed) and the best
    one is refined on the full spectrum.

    The overall sign is ambiguous for such spectra; the result is chosen so that the stronger
    peaks are mostly positive (for JMOD, CH and CH3 then usually point up, as in TopSpin). Use a
    180 degree flip if the opposite convention is wanted.

    Returns (p0, p1) referred to the left edge of the spectrum (TopSpin convention).
    """
    spec = np.asarray(spectrum.data, dtype=complex)
    n = len(spec)
    pivot = float(np.argmax(np.abs(spec))) / n
    step = max(1, n // search_points)
    sub, x_sub = spec[::step], np.arange(0, n, step) / n
    x_full = np.arange(n) / n

    def cost(v, data, x):
        p0, p1 = v  # p0 at the pivot
        phase = np.deg2rad(p0 + p1 * (x - pivot))
        return float(np.sum(np.abs((data * np.exp(-1j * phase)).real)))

    bounds = [(None, None), (-p1_max, p1_max)]
    grid = np.arange(0.0, 180.0, 10.0)
    p0_start = float(grid[int(np.argmin([cost((p, 0.0), sub, x_sub) for p in grid]))])
    best = None
    for p1_start in (0.0, -180.0, 180.0, -360.0, 360.0):
        res = minimize(cost, [p0_start, p1_start], args=(sub, x_sub), method="Nelder-Mead",
                       bounds=bounds, options={"xatol": 0.01, "fatol": 1e-10, "maxiter": 800})
        if best is None or res.fun < best.fun:
            best = res
    res = minimize(cost, best.x, args=(spec, x_full), method="Nelder-Mead", bounds=bounds,
                   options={"xatol": 0.01, "fatol": 1e-10, "maxiter": 800})
    p0_pivot, p1 = float(res.x[0]), float(res.x[1])
    p0 = p0_pivot - p1 * pivot

    # Choose the overall sign: the strong peaks should be mostly positive.
    real = phase_correct(spec, p0, p1, 0.0).real
    strong, _ = find_peaks(np.abs(real), height=0.1 * float(np.abs(real).max()))
    if strong.size and np.sum(real[strong]) < 0:
        p0 += 180.0
    p0 = (p0 + 180.0) % 360.0 - 180.0
    return p0, p1


# ---- checking an automatic phase against the individual peak groups ---------------------------
#
# Both methods above look at the whole spectrum. When a few huge peaks dominate and a large broad
# background is present (for example 19F with probe background, where the first-order phase can
# also be large), they can settle on a phase that suits the background rather than the peaks.
# The check below measures the phase of each group of sharp peaks separately (as the phase of
# its area, after removing the local background, which is insensitive to multiplet structure)
# and, only when those groups agree with each other far better than with the result, replaces
# the result by the phase that fits the groups. Ordinary spectra keep the result unchanged.

AGREEMENT_NEEDED = 0.95  # how consistent the peak groups must be to override
AGREEMENT_GAIN = 0.10  # and how much better than the original result they must fit


def _running_median(values, width):
    n = len(values)
    step = max(1, width // 31)  # median of a thinned copy, then interpolated: fast for any n
    thinned = median_filter(values[::step], size=max(3, (width // step) | 1), mode="nearest")
    return np.interp(np.arange(n), np.arange(0, n, step), thinned)


def _without_broad_background(spec, fraction=0.01):
    """The complex spectrum minus its broad features (running median of real and imaginary)."""
    width = max(31, int(len(spec) * fraction) | 1)
    return spec - (_running_median(spec.real, width) + 1j * _running_median(spec.imag, width))


def peak_groups(spec, snr=10.0):
    """(start, end) index ranges of groups of sharp peaks, found on the background-free
    magnitude; neighbouring groups closer than about 0.25% of the spectrum are merged so that
    multiplets and clusters stay whole."""
    spec = np.asarray(spec, dtype=complex)
    n = len(spec)
    sharp = np.abs(_without_broad_background(spec))
    noise = 1.4826 * float(np.median(np.abs(sharp - np.median(sharp)))) or 1.0
    grow = max(4, n // 8192)
    signal = maximum_filter1d((sharp > snr * noise).astype(np.uint8), size=2 * grow + 1) > 0
    edges = np.flatnonzero(np.diff(np.concatenate([[0], signal.astype(int), [0]])))
    gap = max(4 * grow, n // 400)
    groups = []
    for start, end in zip(edges[0::2], edges[1::2] - 1, strict=True):
        if groups and start - groups[-1][1] <= gap:
            groups[-1] = (groups[-1][0], int(end))
        else:
            groups.append((int(start), int(end)))
    return groups


def _group_phases(spec, groups):
    """(position as a fraction of the spectrum, phase in radians, weight) of each peak group."""
    clean = _without_broad_background(spec)
    n = len(spec)
    rows = []
    for start, end in groups:
        start, end = max(start, 1), min(end, n - 2)
        if end <= start:
            continue
        ramp = np.linspace(0.0, 1.0, end - start + 1)
        segment = clean[start:end + 1] - (clean[start] + (clean[end] - clean[start]) * ramp)
        area = segment.sum()
        rows.append(((start + end) / 2 / n, float(np.angle(area)), float(np.sqrt(abs(area)))))
    return np.array(rows).reshape(-1, 3)


def _agreement(rows, p0, p1, k):
    x, theta, w = rows.T
    return float(np.sum(w * np.cos(k * (theta - np.radians(p0 + p1 * x)))) / np.sum(w))


def _group_solution(rows, k, p1_max=1440.0):
    """The (p0, p1) that best fits the group phases (k = 2: sign-independent)."""
    x, theta, w = rows.T
    grid = np.arange(-p1_max, p1_max + 0.1, 0.5)
    sums = (np.exp(1j * k * (theta[None, :] - np.radians(grid)[:, None] * x[None, :]))
            * w).sum(axis=1)
    p1 = float(grid[int(np.argmax(np.abs(sums)))])
    fine = np.arange(p1 - 0.5, p1 + 0.5, 0.01)
    sums = (np.exp(1j * k * (theta[None, :] - np.radians(fine)[:, None] * x[None, :]))
            * w).sum(axis=1)
    j = int(np.argmax(np.abs(sums)))
    return float(np.degrees(np.angle(sums[j])) / k), float(fine[j])


def auto_phase_checked(spectrum: Spectrum, mixed_sign: bool = False):
    """Automatic phase with a safety net for spectra dominated by a broad background.

    Runs ``auto_phase`` (or ``auto_phase_mixed`` when ``mixed_sign``), then compares the result
    with the phases of the individual peak groups. If at least three groups agree with each
    other well (``AGREEMENT_NEEDED``) and clearly better than with the first result
    (``AGREEMENT_GAIN``), the phase that fits the groups is used instead.
    Returns (p0, p1) in the TopSpin convention, like the other methods.
    """
    first = auto_phase_mixed(spectrum) if mixed_sign else auto_phase(spectrum)
    spec = np.asarray(spectrum.data, dtype=complex)
    rows = _group_phases(spec, peak_groups(spec))
    if len(rows) < 3:
        return first
    k = 2 if mixed_sign else 1
    alternative = _group_solution(rows, k)
    if not (_agreement(rows, *alternative, k) >= AGREEMENT_NEEDED
            and _agreement(rows, *alternative, k) - _agreement(rows, *first, k)
            >= AGREEMENT_GAIN):
        return first
    p0, p1 = alternative
    if mixed_sign:  # as auto_phase_mixed: strongest peaks mostly positive
        real = phase_correct(spec, p0, p1, 0.0).real
        strong, _ = find_peaks(np.abs(real), height=0.1 * float(np.abs(real).max()))
        if strong.size and np.sum(real[strong]) < 0:
            p0 += 180.0
    return (p0 + 180.0) % 360.0 - 180.0, p1
