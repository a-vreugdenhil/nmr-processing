"""State behind the 2D window: data set, processing settings, referencing and 1D traces.

No Qt here, so it can be tested directly. Processing is cached: ``spectrum()`` only
reprocesses when the settings have changed.
"""
from __future__ import annotations

from dataclasses import asdict, replace
from pathlib import Path

import numpy as np

from nmrproc.data import FID2D, Spectrum, Spectrum2D
from nmrproc.io import (
    dimensions,
    load_fid_2d,
    read_proc2s_file,
    read_procs_file,
    topspin_reference_ppm,
)
from nmrproc.peaks2d import Peak2D, peak_near, pick_peaks_2d
from nmrproc.processing2d import (
    Settings2D,
    auto_phase_f1,
    auto_phase_f2,
    default_settings,
    process_2d,
)

SIZE_CHOICES = (256, 512, 1024, 2048, 4096, 8192)
LEVEL_FACTOR = 1.4  # ratio between neighbouring contour levels


def wrap_angle(angle: float) -> float:
    return (angle + 180.0) % 360.0 - 180.0


def noise_level(data: np.ndarray) -> float:
    """Robust estimate of the noise standard deviation of a 2D spectrum."""
    sample = np.ravel(data)[:: max(1, data.size // 200_000)]
    return float(1.4826 * np.median(np.abs(sample - np.median(sample))))


def reduce_for_display(data: np.ndarray, ppm_f1: np.ndarray, ppm_f2: np.ndarray,
                       max_points: int):
    """Shrink a 2D array to at most ``max_points`` per axis for contouring.

    Each block of points is replaced by the point of largest magnitude (keeping its sign), so
    narrow peaks are never lost the way they would be by simply skipping points.
    """
    n1, n2 = data.shape
    f1 = max(1, int(np.ceil(n1 / max_points)))
    f2 = max(1, int(np.ceil(n2 / max_points)))
    if f1 == 1 and f2 == 1:
        return data, ppm_f1, ppm_f2
    m1, m2 = n1 // f1, n2 // f2
    if m1 < 2 or m2 < 2:
        return data, ppm_f1, ppm_f2
    blocks = data[: m1 * f1, : m2 * f2].reshape(m1, f1, m2, f2).transpose(0, 2, 1, 3)
    blocks = blocks.reshape(m1, m2, f1 * f2)
    pick = np.argmax(np.abs(blocks), axis=2)[..., None]
    reduced = np.take_along_axis(blocks, pick, axis=2)[..., 0]
    axis1 = ppm_f1[: m1 * f1].reshape(m1, f1).mean(axis=1)
    axis2 = ppm_f2[: m2 * f2].reshape(m2, f2).mean(axis=1)
    return reduced, axis1, axis2


def skyline(data: np.ndarray, axis: int) -> np.ndarray:
    """Projection keeping, along ``axis``, the value of largest magnitude (with its sign)."""
    pick = np.expand_dims(np.argmax(np.abs(data), axis=axis), axis)
    return np.take_along_axis(data, pick, axis=axis).squeeze(axis)


class Session2D:
    """A loaded 2D data set with its processing settings and referencing."""

    def __init__(self):
        self.fid: FID2D | None = None
        self.data_path: Path | None = None
        self.settings: Settings2D | None = None
        self.reference_f1 = 0.0  # ppm added to the F1 axis by referencing
        self.reference_f2 = 0.0
        self.topspin_reference_f1 = 0.0  # TopSpin's referencing found at load
        self.topspin_reference_f2 = 0.0
        self._cache_key = None
        self._cached: Spectrum2D | None = None
        self._traces: dict[str, Spectrum] = {}
        self.peaks: list[Peak2D] = []  # picked cross peaks, unreferenced positions
        self.skip_diagonal = True  # homonuclear spectra: leave diagonal peaks out of picking

    @property
    def loaded(self) -> bool:
        return self.fid is not None

    @property
    def phase_sensitive(self) -> bool:
        """True when the spectrum is phased (not a magnitude spectrum such as COSY or HMBC)."""
        return (self.fid is not None and self.fid.encoding != "qf"
                and not (self.settings is not None and self.settings.magnitude_f2))

    @property
    def can_show_magnitude(self) -> bool:
        """Phase-sensitive data can be shown in magnitude mode in F2 instead (HMBC style)."""
        return self.fid is not None and self.fid.encoding != "qf"

    def load(self, path) -> FID2D:
        """Load a 2D experiment folder with default settings (F2 phase found automatically)."""
        fid = load_fid_2d(path)
        settings = default_settings(fid)
        self.fid, self.settings = fid, settings
        self.data_path = Path(path).resolve()
        # Start from TopSpin's referencing of each dimension, as the 1D window does.
        self.topspin_reference_f2 = topspin_reference_ppm(read_procs_file(path), fid.f2.bf_mhz)
        self.topspin_reference_f1 = topspin_reference_ppm(read_proc2s_file(path), fid.f1.bf_mhz)
        self.reference_f2 = self.topspin_reference_f2
        self.reference_f1 = self.topspin_reference_f1
        self._cache_key, self._cached, self._traces = None, None, {}
        self.peaks = []
        self.skip_diagonal = True
        return fid

    @property
    def referenced_as_in_topspin(self) -> bool:
        return bool((self.topspin_reference_f2 or self.topspin_reference_f1)
                    and abs(self.reference_f2 - self.topspin_reference_f2) < 1e-9
                    and abs(self.reference_f1 - self.topspin_reference_f1) < 1e-9)

    # ---- processing ----------------------------------------------------------------------

    def _unreferenced(self) -> Spectrum2D:
        key = repr(self.settings)
        if key != self._cache_key:
            self._cached = process_2d(self.fid, replace(self.settings))
            self._cache_key = key
        return self._cached

    def spectrum(self) -> Spectrum2D:
        """The processed spectrum for the current settings, with referencing applied."""
        spec = self._unreferenced()
        return replace(spec, ppm_f1=spec.ppm_f1 + self.reference_f1,
                       ppm_f2=spec.ppm_f2 + self.reference_f2)

    def auto_phase(self) -> None:
        """F2 phase from the first increment; for homonuclear spectra (NOESY, ROESY) also the
        F1 phase from the strongest columns. Heteronuclear F1 phases are left as they are."""
        p0, p1 = auto_phase_f2(self.fid, self.settings)
        self.settings.f2.p0, self.settings.f2.p1 = wrap_angle(p0), p1
        f1_p0, f1_p1 = auto_phase_f1(self.fid, self.settings)
        self.settings.f1.p0, self.settings.f1.p1 = wrap_angle(f1_p0), f1_p1

    def flip_phase(self) -> None:
        """Turn the spectrum upside down: 180 degrees added to the F2 zero-order phase.

        For an edited HSQC that opens with CH2 positive and CH/CH3 negative: the automatic
        phase cannot tell the overall sign from the data when most cross peaks are CH2."""
        self.settings.f2.p0 = wrap_angle(self.settings.f2.p0 + 180.0)

    def reset_phase(self) -> None:
        for dim in (self.settings.f2, self.settings.f1):
            dim.p0 = dim.p1 = 0.0

    def default_lowest_level(self) -> float:
        """A first lowest contour level, as a percentage of the tallest point.

        The limiting artefact in 2D spectra is usually t1 noise: a streak along F1 through the
        strongest peaks. The level is set just above that streak (the 99th percentile of the
        column holding the tallest point) and never below a few times the thermal noise.
        """
        data = self._unreferenced().data
        top = float(np.abs(data).max()) or 1.0
        column = np.abs(data[:, int(np.argmax(np.abs(data).max(axis=0)))])
        level = max(float(np.percentile(column, 99)), 6.0 * noise_level(data))
        return float(np.clip(100.0 * level / top, 1.0, 20.0))

    # ---- picking and referencing ---------------------------------------------------------

    def nearest_peak(self, ppm_f2: float, ppm_f1: float, window: int = 6):
        """The strongest point (by size) within ``window`` points of a click: (ppm_f2, ppm_f1)."""
        spec = self.spectrum()
        i = int(np.argmin(np.abs(spec.ppm_f1 - ppm_f1)))
        j = int(np.argmin(np.abs(spec.ppm_f2 - ppm_f2)))
        i0, j0 = max(0, i - window), max(0, j - window)
        block = np.abs(spec.data[i0:i + window + 1, j0:j + window + 1])
        di, dj = np.unravel_index(int(np.argmax(block)), block.shape)
        return float(spec.ppm_f2[j0 + dj]), float(spec.ppm_f1[i0 + di])

    def reference_to(self, observed_f2: float, target_f2: float, observed_f1: float,
                     target_f1: float) -> None:
        """Shift the axes so the point now at (observed_f2, observed_f1) sits at the targets."""
        self.reference_f2 += target_f2 - observed_f2
        self.reference_f1 += target_f1 - observed_f1

    def clear_reference(self) -> None:
        self.reference_f1 = self.reference_f2 = 0.0

    # ---- cross peaks ---------------------------------------------------------------------

    def f1_resolution_hz(self) -> float:
        """F1 digital resolution of the acquired (and linearly predicted) data, in Hz."""
        rows = self.fid.data.shape[0]
        increments = rows if self.fid.encoding == "qf" else rows // 2
        if self.settings.linear_prediction:
            increments *= self.settings.lp_factor
        return self.fid.f1.sw_hz / max(increments, 1)

    def displayed_peaks(self) -> list[Peak2D]:
        """The picked peaks with the current referencing applied, high to low F2 shift."""
        shown = [Peak2D(p.ppm_f2 + self.reference_f2, p.ppm_f1 + self.reference_f1, p.height)
                 for p in self.peaks]
        return shown

    def _sort_peaks(self) -> None:
        self.peaks.sort(key=lambda p: (-p.ppm_f2, -p.ppm_f1))

    def pick_peaks(self, threshold: float, negative: bool = True, region=None) -> int:
        """Pick cross peaks above ``threshold`` (absolute intensity), replacing any already
        picked inside ``region`` ((f2_low, f2_high, f1_low, f1_high) in displayed ppm, or the
        whole spectrum). Returns the number of peaks found."""
        spec = self._unreferenced()
        if region is not None:
            f2_lo, f2_hi, f1_lo, f1_hi = region
            region = (f2_lo - self.reference_f2, f2_hi - self.reference_f2,
                      f1_lo - self.reference_f1, f1_hi - self.reference_f1)
        found = pick_peaks_2d(spec, threshold, negative=negative, region=region,
                              f1_resolution_hz=self.f1_resolution_hz(),
                              skip_diagonal=self.skip_diagonal and self.fid.homonuclear)
        if region is None:
            self.peaks = []
        else:
            f2_lo, f2_hi, f1_lo, f1_hi = region
            self.peaks = [p for p in self.peaks
                          if not (min(f2_lo, f2_hi) <= p.ppm_f2 <= max(f2_lo, f2_hi)
                                  and min(f1_lo, f1_hi) <= p.ppm_f1 <= max(f1_lo, f1_hi))]
        self.peaks.extend(found)
        self._sort_peaks()
        return len(found)

    def add_peak_near(self, ppm_f2: float, ppm_f1: float) -> Peak2D:
        """Add the peak nearest a clicked (displayed) position; returns it (displayed ppm)."""
        peak = peak_near(self._unreferenced(), ppm_f2 - self.reference_f2,
                         ppm_f1 - self.reference_f1)
        self.peaks = [p for p in self.peaks if (p.ppm_f2, p.ppm_f1) != (peak.ppm_f2,
                                                                         peak.ppm_f1)]
        self.peaks.append(peak)
        self._sort_peaks()
        return Peak2D(peak.ppm_f2 + self.reference_f2, peak.ppm_f1 + self.reference_f1,
                      peak.height)

    def remove_peaks(self, indices) -> None:
        drop = set(indices)
        self.peaks = [p for n, p in enumerate(self.peaks) if n not in drop]

    def clear_peaks(self) -> None:
        self.peaks = []

    # ---- saving ----------------------------------------------------------------------------

    def snapshot(self) -> dict:
        """What a saved 2D session records about the processing (plain Python values).

        Two snapshots are equal exactly when settings, referencing and peaks are the same, which
        is how the window knows whether there is unsaved work.
        """
        return {
            "settings": asdict(self.settings),
            "reference_f2": float(self.reference_f2),
            "reference_f1": float(self.reference_f1),
            "skip_diagonal": bool(self.skip_diagonal),
            "peaks": [{"ppm_f2": float(p.ppm_f2), "ppm_f1": float(p.ppm_f1),
                       "height": float(p.height)} for p in self.peaks],
        }

    # ---- traces along the axes -----------------------------------------------------------

    def projection(self, dim: str):
        """(ppm, values) of the skyline projection onto F2 (``dim='f2'``) or F1."""
        spec = self.spectrum()
        if dim == "f2":
            return spec.ppm_f2, skyline(spec.data, axis=0)
        return spec.ppm_f1, skyline(spec.data, axis=1)

    def partner_1d_folders(self) -> dict[str, list[Path]]:
        """1D experiments in the same sample folder, grouped by nucleus (e.g. {'1H': [...]}).

        Bruker: the numbered experiment folders; Varian: the other .fid folders beside it."""
        found: dict[str, list[Path]] = {}
        if self.data_path is None:
            return found
        from nmrproc.io import load_fid_1d
        from nmrproc.varian import is_varian_folder

        def experiment(p):  # Bruker numbered folders, or Varian .fid folders of the same sample
            return p.is_dir() and (p.name.isdigit() or is_varian_folder(p))

        siblings = [p for p in self.data_path.parent.iterdir() if experiment(p)]
        for folder in sorted(siblings, key=lambda p: (not p.name.isdigit(),
                                                      int(p.name) if p.name.isdigit() else 0,
                                                      p.name)):
            try:
                if dimensions(folder) != 1:
                    continue
                nucleus = load_fid_1d(folder).nucleus
            except Exception:  # noqa: BLE001, S112 - unreadable folders are simply skipped
                continue
            found.setdefault(nucleus, []).append(folder)
        return found

    def trace_1d(self, folder, dim: str):
        """(ppm, values) of a 1D spectrum to draw along an axis, auto-phased and baseline
        corrected, with the 2D referencing of that dimension applied.

        The 1D spectrum's own referencing (e.g. from TopSpin) is removed first: the trace must
        follow the 2D axis, whatever either was referenced to, or it would not line up with the
        contours (same sample and spectrometer, so the unreferenced axes agree)."""
        from nmrproc.gui.session import Session

        key = str(Path(folder).resolve())
        if key not in self._traces:
            session = Session()
            session.load(folder)
            session.clear_reference()
            session.auto_phase()
            session.settings.baseline = True
            self._traces[key] = session.spectrum()
        spec = self._traces[key]
        shift = self.reference_f2 if dim == "f2" else self.reference_f1
        return spec.ppm + shift, spec.real
