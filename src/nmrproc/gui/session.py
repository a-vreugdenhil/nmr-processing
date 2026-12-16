"""State and processing pipeline behind the interactive 1D view (no Qt imports, so testable)."""
from __future__ import annotations

from dataclasses import dataclass, fields
from pathlib import Path

import numpy as np

from nmrproc.baseline import FLEXIBILITY_CHOICES, correct_baseline
from nmrproc.coupling import Coupling
from nmrproc.data import FID, Spectrum
from nmrproc.integration import Integral, find_integral_regions, integrate, normalize_integrals
from nmrproc.io import load_fid_1d, read_procs_file, topspin_reference_ppm
from nmrproc.peaks import Peak, pick_peaks
from nmrproc.phasing import auto_phase_checked, is_mixed_sign_experiment
from nmrproc.processing import default_si, process_1d, set_reference

ZERO_FILL_CHOICES = (1, 2, 4, 8)  # multiples of the next power of two above the FID length
MIN_REGION_POINTS = 3  # an integration range must span at least this many data points

# Reference peaks commonly used for chemical-shift referencing: (label, nucleus, ppm).
COMMON_REFERENCES = (
    ("TMS / DSS", "1H", 0.00),
    ("CDCl3 (residual CHCl3)", "1H", 7.26),
    ("DMSO-d6", "1H", 2.50),
    ("Acetone-d6", "1H", 2.05),
    ("Methanol-d4", "1H", 3.31),
    ("Benzene-d6", "1H", 7.16),
    ("D2O (HDO)", "1H", 4.79),
    ("TMS", "13C", 0.00),
    ("CDCl3", "13C", 77.16),
    ("DMSO-d6", "13C", 39.52),
    ("Acetone-d6", "13C", 29.84),
    ("Methanol-d4", "13C", 49.00),
    ("Benzene-d6", "13C", 128.06),
    ("85% H3PO4", "31P", 0.00),
    ("CFCl3", "19F", 0.00),
    ("C6F6", "19F", -164.9),
    ("Trifluoroacetic acid (TFA)", "19F", -76.55),
    ("Trifluorotoluene (PhCF3)", "19F", -63.72),
    ("TMS", "29Si", 0.00),
)

# Line broadening (Hz) used when a data set has no TopSpin processing parameters: 0.3 Hz keeps
# 1H multiplets sharp; heteronuclei usually have broader lines and less signal, so 1 Hz.
DEFAULT_LB_HZ = {"1H": 0.3}
DEFAULT_LB_OTHER_HZ = 1.0
# TopSpin's WDW codes and the window names used here.
_TOPSPIN_WINDOWS = {0: "none", 1: "exponential", 2: "gaussian", 3: "sine", 4: "qsine"}


def wrap_angle(angle: float) -> float:
    """Wrap an angle in degrees into the range [-180, 180)."""
    return (angle + 180.0) % 360.0 - 180.0


@dataclass
class Settings:
    window: str = "exponential"  # 'none', 'exponential', 'gaussian', 'sine' or 'qsine'
    lb_hz: float = 0.3
    gb: float = 0.1  # Gaussian maximum as a fraction of the acquisition time
    ssb: float = 2.0  # sine-bell start (TopSpin's SSB)
    zero_fill: int = 2
    p0: float = 0.0  # zero-order phase at the pivot, degrees
    p1: float = 0.0  # first-order phase across the full spectral width, degrees
    pivot: float = 0.0  # fraction of the spectrum (0 = left edge, 1 = right edge)
    mixed_sign: bool = False  # auto phase allows negative peaks (JMOD/APT, DEPT, INEPT)
    baseline: bool = False
    baseline_method: str = "smooth"  # "smooth" (follows rolling baselines) or "polynomial"
    baseline_flexibility: str = "normal"  # smooth curve: "stiff", "normal" or "flexible"
    baseline_order: int = 5  # polynomial only
    reference_shift: float = 0.0  # ppm added to the axis by referencing
    show_peaks: bool = True
    peak_snr: float = 6.0
    show_integrals: bool = True
    integral_snr: float = 5.0  # signal-to-noise needed for 'Suggest ranges' to find a signal
    show_couplings: bool = True


@dataclass
class Region:
    """An integration range, in the spectrum's current ppm scale."""

    start_ppm: float  # higher ppm edge
    end_ppm: float  # lower ppm edge
    reference: bool = False  # True for the integral that is set to ``reference_value``


class Session:
    """Holds the loaded FID, the processing settings and the integration ranges."""

    def __init__(self):
        self.fid: FID | None = None
        self.data_path: Path | None = None
        self.settings = Settings()
        self.regions: list[Region] = []
        self.couplings: list[Coupling] = []
        self.reference_value = 1.0
        self.topspin_reference = 0.0  # referencing found in TopSpin's parameters at load (ppm)

    @property
    def loaded(self) -> bool:
        return self.fid is not None

    def load(self, path) -> FID:
        """Load a 1D experiment (Bruker or Varian folder, JCAMP-DX file) and reset all settings
        and integrals."""
        self.fid = load_fid_1d(path)
        self.data_path = Path(path).resolve()
        self.settings = Settings()
        self.regions = []
        self.couplings = []
        self.reference_value = 1.0
        self.topspin_reference = 0.0
        self._start_from_topspin(path)
        if self.fid.processed:  # an already processed spectrum: show it as it was
            self.settings.window, self.settings.lb_hz = "none", 0.0
        self.settings.pivot = self._tallest_peak_fraction()
        self.settings.mixed_sign = is_mixed_sign_experiment(self.fid.pulse_program)
        return self.fid

    def _start_from_topspin(self, path) -> None:
        """Take the window function, line broadening and chemical-shift referencing from
        TopSpin's processing parameters when the data were processed there; otherwise use the
        defaults for the nucleus (``DEFAULT_LB_HZ``) and leave the spectrum unreferenced.

        Students then start from what they see in TopSpin, and 31P, 19F and 29Si spectra, which
        often have no internal reference peak, keep the facility's referencing.
        """
        s = self.settings
        s.lb_hz = DEFAULT_LB_HZ.get(self.fid.nucleus, DEFAULT_LB_OTHER_HZ)
        procs = read_procs_file(path)
        if procs is None:
            return
        window = _TOPSPIN_WINDOWS.get(int(procs.get("WDW", 1) or 0))
        if window is not None:
            s.window = window
        try:
            lb = float(procs.get("LB", s.lb_hz))
            gb = float(procs.get("GB", 0.0))
            ssb = float(procs.get("SSB", s.ssb))
            sf = float(procs.get("SF", 0.0))
        except (TypeError, ValueError):
            return
        if window == "gaussian":
            if lb < 0 and 0 < gb <= 1:  # TopSpin's GM needs negative LB and a GB fraction
                s.lb_hz, s.gb = lb, gb
            else:
                s.window = "exponential"
        elif window == "exponential":
            if 0 <= lb <= 100:
                s.lb_hz = lb
        elif window in ("sine", "qsine"):
            s.ssb = ssb if 0 <= ssb <= 16 else s.ssb
        # TopSpin's referencing: SR = SF - BF1 (in Hz), the shift of 0 ppm from the base
        # frequency. Data never referenced there have SF = BF1.
        if sf > 0:
            self.topspin_reference = topspin_reference_ppm(procs, self.fid.bf_mhz)
            s.reference_shift = self.topspin_reference

    def snapshot(self) -> dict:
        """Everything a saved session records, as plain Python values.

        Two snapshots are equal exactly when the processing, reference and integrals are the same,
        which is how the window knows whether there is unsaved work.
        """
        defaults = Settings()
        settings = {f.name: type(getattr(defaults, f.name))(getattr(self.settings, f.name))
                    for f in fields(Settings)}
        regions = [{"start_ppm": float(r.start_ppm), "end_ppm": float(r.end_ppm),
                    "reference": bool(r.reference)} for r in self.regions]
        couplings = [{"ppm_a": float(c.ppm_a), "ppm_b": float(c.ppm_b)} for c in self.couplings]
        return {"settings": settings, "reference_value": float(self.reference_value),
                "regions": regions, "couplings": couplings}

    @property
    def si(self) -> int:
        return (default_si(len(self.fid.data)) // 2) * self.settings.zero_fill

    def set_window(self, window: str) -> None:
        """Choose the window function, adjusting line broadening to a sensible sign."""
        s = self.settings
        s.window = window
        if window == "gaussian" and s.lb_hz >= 0:
            s.lb_hz = -1.0
        elif window == "exponential" and s.lb_hz < 0:
            s.lb_hz = 0.3

    def _process(self, p0=0.0, p1=0.0, pivot=0.0) -> Spectrum:
        s = self.settings
        return process_1d(self.fid, lb_hz=s.lb_hz, si=self.si, p0=p0, p1=p1, pivot=pivot,
                          window=s.window, gb=s.gb, ssb=s.ssb)

    def _unphased(self) -> Spectrum:
        return self._process()

    def _tallest_peak_fraction(self) -> float:
        data = self._unphased().data
        return float(np.argmax(np.abs(data))) / len(data)

    def spectrum(self) -> Spectrum:
        """The processed spectrum for the current settings."""
        s = self.settings
        spec = self._process(s.p0, s.p1, s.pivot)
        if s.baseline:
            spec = correct_baseline(spec, method=s.baseline_method, order=s.baseline_order,
                                    flexibility=FLEXIBILITY_CHOICES[s.baseline_flexibility])
        if s.reference_shift:
            spec = set_reference(spec, 0.0, s.reference_shift)
        return spec

    def all_peaks(self, spectrum: Spectrum) -> list[Peak]:
        """Peaks above the current signal-to-noise threshold (whether or not labels are shown)."""
        return pick_peaks(spectrum, snr=self.settings.peak_snr,
                          negative=self.settings.mixed_sign)

    def peaks(self, spectrum: Spectrum) -> list[Peak]:
        """Peaks to label on screen: none if labels are switched off."""
        return self.all_peaks(spectrum) if self.settings.show_peaks else []

    # ---- phase -------------------------------------------------------------------------

    def topspin_phase(self) -> tuple[float, float]:
        """Current phase as TopSpin-style PHC0/PHC1 (pivot at the left edge)."""
        s = self.settings
        return s.p0 - s.p1 * s.pivot, s.p1

    def auto_phase(self) -> None:
        """Set the phase automatically, keeping the current pivot.

        Uses the mixed-sign method when ``settings.mixed_sign`` is on (JMOD/APT, DEPT), otherwise
        the entropy (ACME) method, each checked against the individual peak groups (see
        ``phasing.auto_phase_checked``), which rescues spectra with a large broad background.
        """
        p0, p1 = auto_phase_checked(self._unphased(), mixed_sign=self.settings.mixed_sign)
        s = self.settings
        s.p1 = p1
        s.p0 = wrap_angle(p0 + p1 * s.pivot)

    def flip_phase(self) -> None:
        """Turn the spectrum upside down (add 180 degrees to the zero-order phase)."""
        self.settings.p0 = wrap_angle(self.settings.p0 + 180.0)

    def reset_phase(self) -> None:
        self.settings.p0 = 0.0
        self.settings.p1 = 0.0

    def set_pivot(self, fraction: float) -> None:
        """Move the pivot without changing the phase of the displayed spectrum."""
        s = self.settings
        fraction = min(max(float(fraction), 0.0), 1.0)
        s.p0 = wrap_angle(s.p0 + s.p1 * (fraction - s.pivot))
        s.pivot = fraction

    # ---- chemical-shift referencing ----------------------------------------------------

    def nearest_peak(self, spectrum: Spectrum, ppm: float, window_ppm: float = 0.15):
        """The peak closest to ``ppm`` (within ``window_ppm``), or None if there is none."""
        found = pick_peaks(spectrum, snr=3.0, ppm_range=(ppm - window_ppm, ppm + window_ppm),
                           negative=self.settings.mixed_sign)
        return min(found, key=lambda p: abs(p.ppm - ppm)) if found else None

    def reference_to(self, observed_ppm: float, target_ppm: float) -> None:
        """Shift the axis so the peak now at ``observed_ppm`` sits at ``target_ppm``."""
        shift = target_ppm - observed_ppm
        self._shift_axis(shift)

    def clear_reference(self) -> None:
        self._shift_axis(-self.settings.reference_shift)

    def _shift_axis(self, shift: float) -> None:
        self.settings.reference_shift += shift
        if abs(self.settings.reference_shift) < 1e-12:
            self.settings.reference_shift = 0.0
        for region in self.regions:  # integration ranges follow the peaks they enclose
            region.start_ppm += shift
            region.end_ppm += shift
        for coupling in self.couplings:  # and so do J-coupling measurements
            coupling.ppm_a += shift
            coupling.ppm_b += shift

    # ---- integration ranges ------------------------------------------------------------

    def add_region(self, spectrum: Spectrum, ppm_a: float, ppm_b: float) -> Region | None:
        """Add an integration range (clipped to the spectrum); None if it is too narrow."""
        low, high = float(spectrum.ppm.min()), float(spectrum.ppm.max())
        start = min(max(max(ppm_a, ppm_b), low), high)
        end = min(max(min(ppm_a, ppm_b), low), high)
        spacing = abs(float(spectrum.ppm[1] - spectrum.ppm[0]))
        if start - end < MIN_REGION_POINTS * spacing:
            return None
        region = Region(start, end)
        self.regions.append(region)
        self.regions.sort(key=lambda r: -r.start_ppm)
        return region

    def region_at(self, ppm: float) -> int | None:
        """Index of the first integration range containing ``ppm``, or None."""
        for index, region in enumerate(self.regions):
            if region.end_ppm <= ppm <= region.start_ppm:
                return index
        return None

    def move_region_edge(self, spectrum: Spectrum, index: int, edge: str, ppm: float) -> int:
        """Drag one edge ('start' = high ppm, 'end' = low ppm) of a range to a new position.

        The range keeps a minimum width and stays within the spectrum. Returns the range's
        (possibly changed) index, because the list is kept sorted from high to low ppm.
        """
        low, high = float(spectrum.ppm.min()), float(spectrum.ppm.max())
        min_width = MIN_REGION_POINTS * abs(float(spectrum.ppm[1] - spectrum.ppm[0]))
        region = self.regions[index]
        ppm = min(max(float(ppm), low), high)
        if edge == "start":
            region.start_ppm = min(max(ppm, region.end_ppm + min_width), high)
        elif edge == "end":
            region.end_ppm = max(min(ppm, region.start_ppm - min_width), low)
        else:
            raise ValueError("edge must be 'start' or 'end'")
        self.regions.sort(key=lambda r: -r.start_ppm)
        return self.regions.index(region)

    def remove_region(self, index: int) -> None:
        del self.regions[index]

    def clear_regions(self) -> None:
        self.regions = []

    def auto_regions(self, spectrum: Spectrum) -> None:
        """Replace the integration ranges with ones suggested from the signals present."""
        found = find_integral_regions(spectrum, snr=self.settings.integral_snr)
        self.regions = [Region(a, b) for a, b in found]

    def set_reference_region(self, index: int, value: float) -> None:
        """Make integral ``index`` the reference, with the given value (e.g. 3.00 for a CH3)."""
        for i, region in enumerate(self.regions):
            region.reference = i == index
        self.reference_value = float(value)

    def integrals(self, spectrum: Spectrum) -> list[Integral]:
        """Integrals of all ranges, scaled so the reference range has the reference value.

        With no range marked as the reference, the first (highest-ppm) range is used.
        """
        if not self.regions:
            return []
        ranges = [(r.start_ppm, r.end_ppm) for r in self.regions]
        results = integrate(spectrum, ranges)
        which = next((i for i, r in enumerate(self.regions) if r.reference), 0)
        if results[which].area == 0:
            return results  # nothing to scale by; values stay at zero
        return normalize_integrals(results, which=which, value=self.reference_value)

    # ---- J couplings -------------------------------------------------------------------

    def add_coupling(self, ppm_a: float, ppm_b: float) -> Coupling | None:
        """Record the splitting between two lines; None if they are the same line."""
        if abs(ppm_a - ppm_b) < 1e-9:
            return None
        coupling = Coupling(max(ppm_a, ppm_b), min(ppm_a, ppm_b))
        self.couplings.append(coupling)
        self.couplings.sort(key=lambda c: -c.ppm_a)
        return coupling

    def remove_coupling(self, index: int) -> None:
        del self.couplings[index]

    def clear_couplings(self) -> None:
        self.couplings = []

    def coupling_hz(self, coupling: Coupling) -> float:
        """The splitting in Hz (the ppm axis is built from BF1, so that converts exactly)."""
        return coupling.hz(self.fid.bf_mhz)
