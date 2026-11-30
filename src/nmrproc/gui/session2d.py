"""State behind the 2D window: data set, processing settings, referencing and 1D traces.

No Qt here, so it can be tested directly. Processing is cached: ``spectrum()`` only
reprocesses when the settings have changed.
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np

from nmrproc.data import FID2D, Spectrum, Spectrum2D
from nmrproc.io import dimensions, load_fid_2d
from nmrproc.processing2d import Settings2D, auto_phase_f2, default_settings, process_2d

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
        self._cache_key = None
        self._cached: Spectrum2D | None = None
        self._traces: dict[str, Spectrum] = {}

    @property
    def loaded(self) -> bool:
        return self.fid is not None

    @property
    def phase_sensitive(self) -> bool:
        return self.fid is not None and self.fid.encoding != "qf"

    def load(self, path) -> FID2D:
        """Load a 2D experiment folder with default settings (F2 phase found automatically)."""
        fid = load_fid_2d(path)
        settings = default_settings(fid)
        self.fid, self.settings = fid, settings
        self.data_path = Path(path).resolve()
        self.reference_f1 = self.reference_f2 = 0.0
        self._cache_key, self._cached, self._traces = None, None, {}
        return fid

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
        p0, p1 = auto_phase_f2(self.fid, self.settings)
        self.settings.f2.p0, self.settings.f2.p1 = wrap_angle(p0), p1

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

    # ---- traces along the axes -----------------------------------------------------------

    def projection(self, dim: str):
        """(ppm, values) of the skyline projection onto F2 (``dim='f2'``) or F1."""
        spec = self.spectrum()
        if dim == "f2":
            return spec.ppm_f2, skyline(spec.data, axis=0)
        return spec.ppm_f1, skyline(spec.data, axis=1)

    def partner_1d_folders(self) -> dict[str, list[Path]]:
        """1D experiments in the same sample folder, grouped by nucleus (e.g. {'1H': [...]})."""
        found: dict[str, list[Path]] = {}
        if self.data_path is None:
            return found
        from nmrproc.io import load_fid_1d

        siblings = [p for p in self.data_path.parent.iterdir() if p.is_dir() and p.name.isdigit()]
        for folder in sorted(siblings, key=lambda p: int(p.name)):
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
        corrected, with the 2D referencing of that dimension applied."""
        from nmrproc.gui.session import Session

        key = str(Path(folder).resolve())
        if key not in self._traces:
            session = Session()
            session.load(folder)
            session.auto_phase()
            session.settings.baseline = True
            self._traces[key] = session.spectrum()
        spec = self._traces[key]
        shift = self.reference_f2 if dim == "f2" else self.reference_f1
        return spec.ppm + shift, spec.real
