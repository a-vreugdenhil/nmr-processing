"""Plain data containers shared by the I/O, processing and GUI layers (no GUI imports)."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np


@dataclass
class FID:
    """A 1D time-domain signal (digital filter already removed) plus its acquisition parameters."""

    data: np.ndarray  # complex
    sw_hz: float  # spectral width, Hz
    bf_mhz: float  # base frequency (BF1), MHz
    sfo_mhz: float  # frequency at the carrier (SFO1), MHz
    o1_hz: float  # carrier offset from the base frequency, Hz
    nucleus: str = ""
    solvent: str = ""
    title: str = ""
    path: str = ""
    pulse_program: str = ""  # Bruker PULPROG, e.g. 'zg30' or 'jmod'
    processed: bool = False  # rebuilt from an already processed spectrum (JCAMP-DX XYDATA)


@dataclass
class Spectrum:
    """A 1D frequency-domain spectrum, ordered like TopSpin: highest ppm first (left to right)."""

    data: np.ndarray  # complex
    ppm: np.ndarray  # chemical-shift axis, same length as data, decreasing
    sw_hz: float
    sf_mhz: float  # frequency of 0 ppm, MHz
    nucleus: str = ""
    info: dict = field(default_factory=dict)

    @property
    def real(self) -> np.ndarray:
        return self.data.real


@dataclass
class Axis:
    """Acquisition parameters of one dimension of a 2D experiment."""

    sw_hz: float  # spectral width, Hz
    bf_mhz: float  # base frequency, MHz
    sfo_mhz: float  # frequency at the carrier, MHz
    o1_hz: float  # carrier offset from the base frequency, Hz
    nucleus: str = ""

    @property
    def left_ppm(self) -> float:
        """Unreferenced chemical shift of the left-most (highest) point."""
        return (self.o1_hz + self.sw_hz / 2) / self.bf_mhz


@dataclass
class FID2D:
    """A 2D Bruker data set (ser file), digital filter removed.

    ``data`` has one row per acquired FID (t1 increment, or one half of a States or
    echo-antiecho pair) and one column per complex point in t2.
    """

    data: np.ndarray  # complex, shape (rows, points)
    f2: Axis  # direct dimension (acquisition)
    f1: Axis  # indirect dimension
    encoding: str  # 'qf', 'states', 'states-tppi', 'echo-antiecho', 'tppi' or 'qseq'
    pulse_program: str = ""
    solvent: str = ""
    title: str = ""
    path: str = ""

    @property
    def homonuclear(self) -> bool:
        return self.f1.nucleus == self.f2.nucleus


@dataclass
class Spectrum2D:
    """A processed 2D spectrum: rows are F1 (highest ppm first), columns F2 (highest first)."""

    data: np.ndarray  # real, shape (si1, si2): the real part, or the magnitude
    ppm_f1: np.ndarray  # decreasing
    ppm_f2: np.ndarray  # decreasing
    f1: Axis
    f2: Axis
    magnitude: bool = False  # True when ``data`` is a magnitude (always positive) spectrum
    info: dict = field(default_factory=dict)
