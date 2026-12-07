"""Baseline correction: a curve fitted to the signal-free regions of the spectrum, subtracted.

Two curves are available:

* ``"smooth"`` (the program's default): a Whittaker smoother, a flexible curve fitted to the baseline points
  only. It follows rolling baselines and broad background humps (for example the probe
  background in 19F spectra) that a single polynomial cannot.
* ``"polynomial"``: one Chebyshev polynomial across the whole spectrum (the original method,
  and the default of ``correct_baseline`` itself, for compatibility).
"""
from __future__ import annotations

import numpy as np
from numpy.polynomial import Chebyshev
from scipy.linalg import solveh_banded

from nmrproc.data import Spectrum
from nmrproc.processing import estimate_noise

METHODS = ("smooth", "polynomial")
# Flexibility of the smooth curve: the shortest baseline feature it follows, as a fraction of
# the spectral width.
FLEXIBILITY_CHOICES = {"stiff": 0.10, "normal": 0.03, "flexible": 0.01}


def find_baseline_points(y, window=None, factor=3.0, margin=None):
    """Boolean mask marking points that contain only baseline (no NMR signal).

    A point is signal if the local roughness (standard deviation of point-to-point differences
    in a sliding window) exceeds ``factor`` times the noise level. Signal regions are widened
    by ``margin`` points so that peak tails are excluded.
    """
    y = np.asarray(y, dtype=float)
    n = len(y)
    window = window or max(16, n // 512)
    margin = margin if margin is not None else window
    d = np.diff(y, prepend=y[0])
    noise = estimate_noise(y)
    # sliding RMS of the differences
    kernel = np.ones(window) / window
    local = np.sqrt(np.convolve(d**2, kernel, mode="same"))
    signal = local > factor * np.sqrt(2) * noise
    if margin > 0:
        signal = np.convolve(signal.astype(float), np.ones(2 * margin + 1), mode="same") > 0
    return ~signal


def baseline_noise(y, mask=None):
    """Effective noise level: robust spread of the intensity in the signal-free regions.

    Unlike ``estimate_noise`` (white noise only), this includes slow baseline wobble, so it is
    the right yardstick for deciding whether something is a real peak.
    """
    y = np.asarray(y, dtype=float)
    if mask is None:
        mask = find_baseline_points(y)
    v = y[mask]
    return float(1.4826 * np.median(np.abs(v - np.median(v))))


def fit_baseline(y, mask, order=5, n_iter=5, clip=3.0):
    """Fit a Chebyshev polynomial of the given order to y[mask]; return the baseline curve.

    Points further than ``clip`` standard deviations from the fit are dropped and the fit
    repeated, so that leftover signal tails do not pull the baseline.
    """
    y = np.asarray(y, dtype=float)
    x = np.linspace(-1.0, 1.0, len(y))
    use = mask.copy()
    if use.sum() <= order + 1:
        raise ValueError("Too few baseline points to fit; lower the order or the threshold")
    fit = Chebyshev.fit(x[use], y[use], order)
    for _ in range(n_iter):
        resid = y - fit(x)
        sigma = np.std(resid[use])
        keep = use & (np.abs(resid) < clip * sigma)
        if keep.sum() <= order + 1 or keep.sum() == use.sum():
            break
        use = keep
        fit = Chebyshev.fit(x[use], y[use], order)
    return fit(x)


def _whittaker(y, weights, lam):
    """Minimise sum(w (y - z)^2) + lam * sum((second difference of z)^2) for z.

    The normal equations are a symmetric 5-band system, solved directly (fast for any length).
    """
    n = len(y)
    d0 = np.full(n, 6.0)
    d0[[0, -1]] = 1.0
    d0[[1, -2]] = 5.0
    d1 = np.full(n - 1, -4.0)
    d1[[0, -1]] = -2.0
    bands = np.zeros((3, n))
    bands[2] = weights + lam * d0
    bands[1, 1:] = lam * d1
    bands[0, 2:] = lam
    return solveh_banded(bands, weights * y)


def smooth_baseline(y, mask, flexibility=0.03, n_iter=5, clip=3.0):
    """A smooth curve through the baseline points (``mask`` True) of ``y``.

    ``flexibility`` is the length of the shortest baseline feature the curve follows, as a
    fraction of the spectrum (0.03 = 3%, about 7 ppm of a 240 ppm 19F spectrum). Signal regions
    are bridged smoothly. As with the polynomial, points far from the curve are dropped and the
    fit repeated, so leftover peak tails do not pull it.
    """
    y = np.asarray(y, dtype=float)
    n = len(y)
    if n < 5 or mask.sum() < 3:
        raise ValueError("Too few baseline points to fit a baseline")
    lam = (flexibility * n / (2.0 * np.pi)) ** 4
    weights = mask.astype(float)
    curve = _whittaker(y, weights, lam)
    for _ in range(n_iter):
        resid = y - curve
        sigma = np.std(resid[weights > 0])
        keep = (weights > 0) & (np.abs(resid) < clip * sigma)
        if keep.sum() < 3 or keep.sum() == (weights > 0).sum():
            break
        weights = keep.astype(float)
        curve = _whittaker(y, weights, lam)
    return curve


def correct_baseline(spectrum: Spectrum, order=5, mask=None, window=None, factor=3.0,
                     method="polynomial", flexibility=0.03) -> Spectrum:
    """Return a copy of the spectrum with a baseline subtracted from the real part.

    ``method`` is ``"smooth"`` (flexible curve, see ``smooth_baseline``) or ``"polynomial"``
    (of the given ``order``). ``mask`` may be given to choose the baseline points yourself
    (True = baseline); otherwise they are found automatically. The imaginary part is left
    unchanged.
    """
    if method not in METHODS:
        raise ValueError(f"Unknown baseline method {method!r}; choose from {METHODS}")
    y = spectrum.real
    if mask is None:
        mask = find_baseline_points(y, window=window, factor=factor)
    if method == "smooth":
        base = smooth_baseline(y, mask, flexibility=flexibility)
    else:
        base = fit_baseline(y, mask, order=order)
    info = dict(spectrum.info)
    info["baseline_method"] = method
    if method == "smooth":
        info["baseline_flexibility"] = flexibility
    else:
        info["baseline_order"] = order
    return Spectrum(
        data=(y - base) + 1j * spectrum.data.imag,
        ppm=spectrum.ppm,
        sw_hz=spectrum.sw_hz,
        sf_mhz=spectrum.sf_mhz,
        nucleus=spectrum.nucleus,
        info=info,
    )
