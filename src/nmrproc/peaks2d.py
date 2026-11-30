"""Cross-peak picking for 2D spectra (no GUI imports)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.ndimage import maximum_filter

from nmrproc.data import Spectrum2D

MERGE_HZ = 20.0  # maxima closer than this (in each dimension) count as one cross peak
MAX_PEAKS = 500


@dataclass
class Peak2D:
    ppm_f2: float
    ppm_f1: float
    height: float  # spectrum value at the peak (negative for negative peaks)


def _refine(y_minus, y0, y_plus) -> float:
    """Sub-point offset (-0.5..0.5) of a maximum from a parabola through three points."""
    denom = y_minus - 2 * y0 + y_plus
    if denom == 0:
        return 0.0
    return float(np.clip(0.5 * (y_minus - y_plus) / denom, -0.5, 0.5))


def _odd(n: float) -> int:
    n = max(3, round(n))
    return n if n % 2 else n + 1


def neighbourhood(spectrum: Spectrum2D, f1_resolution_hz: float | None = None,
                  merge_hz: float = MERGE_HZ) -> tuple[int, int]:
    """Size (F1, F2 points) of the region within which only the strongest maximum is kept.

    ``merge_hz`` in F2; in F1 at least twice the acquired resolution (``f1_resolution_hz``,
    SW1 divided by the number of increments after linear prediction), because F1 lines are
    much broader than F2 lines and would otherwise give several maxima each.
    """
    n1, n2 = spectrum.data.shape
    hz2 = spectrum.f2.sw_hz / n2
    hz1 = spectrum.f1.sw_hz / n1
    merge_f1 = max(merge_hz, 2.0 * f1_resolution_hz) if f1_resolution_hz else merge_hz
    return _odd(merge_f1 / hz1), _odd(merge_hz / hz2)


def pick_peaks_2d(spectrum: Spectrum2D, threshold: float, negative: bool = True,
                  region=None, f1_resolution_hz: float | None = None,
                  skip_diagonal: bool = False, merge_hz: float = MERGE_HZ,
                  max_peaks: int = MAX_PEAKS) -> list[Peak2D]:
    """Find cross peaks: local maxima of size above ``threshold`` (an absolute intensity).

    ``negative=False`` ignores negative peaks. ``region=(f2_low, f2_high, f1_low, f1_high)``
    in ppm limits the search (for example to the visible part). ``skip_diagonal`` drops peaks
    on the diagonal of a homonuclear spectrum. Positions are refined to better than the point
    spacing. Peaks are returned strongest first, at most ``max_peaks``.
    """
    data = spectrum.data
    size = np.abs(data) if negative and not spectrum.magnitude else data
    s1, s2 = neighbourhood(spectrum, f1_resolution_hz, merge_hz)
    is_max = (size == maximum_filter(size, size=(s1, s2), mode="nearest")) & (size > threshold)
    if region is not None:
        f2_lo, f2_hi, f1_lo, f1_hi = region
        f2_ok = (spectrum.ppm_f2 >= min(f2_lo, f2_hi)) & (spectrum.ppm_f2 <= max(f2_lo, f2_hi))
        f1_ok = (spectrum.ppm_f1 >= min(f1_lo, f1_hi)) & (spectrum.ppm_f1 <= max(f1_lo, f1_hi))
        is_max &= f1_ok[:, None] & f2_ok[None, :]
    rows, cols = np.nonzero(is_max)
    order = np.argsort(-size[rows, cols])[:max_peaks]
    n1, n2 = data.shape
    dppm1 = float(spectrum.ppm_f1[1] - spectrum.ppm_f1[0])
    dppm2 = float(spectrum.ppm_f2[1] - spectrum.ppm_f2[0])
    peaks = []
    for i, j in zip(rows[order], cols[order], strict=True):
        if i in (0, n1 - 1) or j in (0, n2 - 1):
            continue
        di = _refine(size[i - 1, j], size[i, j], size[i + 1, j])
        dj = _refine(size[i, j - 1], size[i, j], size[i, j + 1])
        ppm_f1 = float(spectrum.ppm_f1[i]) + di * dppm1
        ppm_f2 = float(spectrum.ppm_f2[j]) + dj * dppm2
        if skip_diagonal:
            diagonal_hz = abs(ppm_f2 - ppm_f1) * spectrum.f2.bf_mhz
            if diagonal_hz < merge_hz:
                continue
        peaks.append(Peak2D(ppm_f2=ppm_f2, ppm_f1=ppm_f1, height=float(data[i, j])))
    return peaks


def peak_near(spectrum: Spectrum2D, ppm_f2: float, ppm_f1: float, window: int = 6) -> Peak2D:
    """The strongest point (by size) within ``window`` points of a position, refined."""
    data = spectrum.data
    n1, n2 = data.shape
    i = int(np.argmin(np.abs(spectrum.ppm_f1 - ppm_f1)))
    j = int(np.argmin(np.abs(spectrum.ppm_f2 - ppm_f2)))
    i0, j0 = max(0, i - window), max(0, j - window)
    block = np.abs(data[i0:i + window + 1, j0:j + window + 1])
    di, dj = np.unravel_index(int(np.argmax(block)), block.shape)
    i, j = i0 + int(di), j0 + int(dj)
    size = np.abs(data)
    off1 = _refine(size[i - 1, j], size[i, j], size[i + 1, j]) if 0 < i < n1 - 1 else 0.0
    off2 = _refine(size[i, j - 1], size[i, j], size[i, j + 1]) if 0 < j < n2 - 1 else 0.0
    dppm1 = float(spectrum.ppm_f1[1] - spectrum.ppm_f1[0])
    dppm2 = float(spectrum.ppm_f2[1] - spectrum.ppm_f2[0])
    return Peak2D(ppm_f2=float(spectrum.ppm_f2[j]) + off2 * dppm2,
                  ppm_f1=float(spectrum.ppm_f1[i]) + off1 * dppm1, height=float(data[i, j]))
