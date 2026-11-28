"""J-coupling measurement for 1D spectra: line spacings in Hz and simple multiplet analysis."""
from __future__ import annotations

import itertools
from dataclasses import dataclass

import numpy as np

from nmrproc.baseline import baseline_noise
from nmrproc.data import Spectrum
from nmrproc.peaks import Peak, pick_peaks

MULTIPLET_NAMES = {2: "doublet (d)", 3: "triplet (t)", 4: "quartet (q)", 5: "quintet",
                   6: "sextet", 7: "septet"}
MIN_LINE_FRACTION = 0.03  # multiplet lines smaller than this fraction of the tallest are ignored


@dataclass
class Coupling:
    """A measured splitting between two lines, in the spectrum's current ppm scale."""

    ppm_a: float  # higher ppm line
    ppm_b: float  # lower ppm line

    def hz(self, sf_mhz: float) -> float:
        return abs(self.ppm_a - self.ppm_b) * sf_mhz


@dataclass
class Multiplet:
    lines: list[Peak]  # high to low ppm
    spacings_hz: list[float]  # between neighbouring lines
    couplings_hz: list[float]  # J values from a first-order reading (largest first); may be empty
    name: str  # e.g. 'triplet (t)', or '' if the pattern was not recognised
    center_ppm: float
    width_hz: float  # first to last line

    def describe(self) -> str:
        """A short plain-text summary for students."""
        if len(self.lines) < 2:
            return "Fewer than two lines found in that range: no splitting to measure."
        spacing = ", ".join(f"{s:.2f}" for s in self.spacings_hz)
        lines = [(f"{len(self.lines)} lines centred at {self.center_ppm:.4f} ppm, "
                  f"{self.width_hz:.2f} Hz wide."), f"Line spacings (Hz): {spacing}"]
        if self.couplings_hz:
            js = ", ".join(f"{j:.2f}" for j in self.couplings_hz)
            lines.append(f"Looks like a {self.name}: J = {js} Hz.")
        else:
            lines.append("Pattern not recognised as a simple first-order multiplet; "
                         "measure individual splittings by clicking pairs of lines.")
        return "\n".join(lines)


def hz_per_point(spectrum: Spectrum) -> float:
    """Digital resolution: the spacing between data points, in Hz."""
    return abs(float(spectrum.ppm[1] - spectrum.ppm[0])) * spectrum.sf_mhz


def nearest_line(spectrum: Spectrum, ppm: float, window_ppm: float, snr: float = 3.0):
    """The line (local maximum) closest to ``ppm`` within ``window_ppm``, or None."""
    found = pick_peaks(spectrum, snr=snr, ppm_range=(ppm - window_ppm, ppm + window_ppm))
    return min(found, key=lambda p: abs(p.ppm - ppm)) if found else None


def multiplet_lines(spectrum: Spectrum, start_ppm: float, end_ppm: float,
                    snr: float = 3.0) -> list[Peak]:
    """The lines of a multiplet between two shifts (either order), high to low ppm.

    Lines must stand ``snr`` times above the noise and be at least ``MIN_LINE_FRACTION`` of the
    tallest line in the range, which keeps noise and small impurities out of the pattern.
    """
    hi, lo = max(start_ppm, end_ppm), min(start_ppm, end_ppm)
    inside = (spectrum.ppm <= hi) & (spectrum.ppm >= lo)
    if inside.sum() < 3:
        return []
    tallest = float(spectrum.real[inside].max())
    threshold = max(snr * baseline_noise(spectrum.real), MIN_LINE_FRACTION * tallest)
    return pick_peaks(spectrum, threshold=threshold, ppm_range=(lo, hi))


def _close(a: float, b: float, tolerance: float) -> bool:
    return abs(a - b) <= tolerance


def analyse_multiplet(spectrum: Spectrum, start_ppm: float, end_ppm: float,
                      snr: float = 3.0) -> Multiplet:
    """Measure the lines in a range and try a first-order reading of the pattern.

    Recognised: equally spaced patterns (doublet to septet, one J) and the doublet of doublets
    (four lines spaced a, b, a: J = a + b and a). Anything else reports only the spacings.
    """
    lines = multiplet_lines(spectrum, start_ppm, end_ppm, snr=snr)
    sf = spectrum.sf_mhz
    hz = [p.ppm * sf for p in lines]
    spacings = [float(a - b) for a, b in itertools.pairwise(hz)]
    center = float(np.mean([p.ppm for p in lines])) if lines else 0.5 * (start_ppm + end_ppm)
    width = float(hz[0] - hz[-1]) if len(hz) >= 2 else 0.0
    tolerance = max(0.4, 1.5 * hz_per_point(spectrum))
    name, couplings = "", []
    if spacings:
        mean = float(np.mean(spacings))
        if len(lines) in MULTIPLET_NAMES and all(_close(s, mean, tolerance) for s in spacings):
            name, couplings = MULTIPLET_NAMES[len(lines)], [mean]
        elif (len(lines) == 4 and _close(spacings[0], spacings[2], tolerance)
              and not _close(spacings[0], spacings[1], tolerance)):
            small = 0.5 * (spacings[0] + spacings[2])
            name, couplings = "doublet of doublets (dd)", [small + spacings[1], small]
    return Multiplet(lines=lines, spacings_hz=spacings, couplings_hz=couplings, name=name,
                     center_ppm=center, width_hz=width)
