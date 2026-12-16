"""Reading Varian / Agilent (VnmrJ, VNMR) data: a ``.fid`` folder holding ``fid`` and ``procpar``.

The data are turned into the same ``FID`` and ``FID2D`` objects as Bruker data, so everything
downstream (processing, phasing, the 1D and 2D windows) works unchanged:

* Frequencies: ``bf_mhz`` is the frequency of 0 ppm as VnmrJ has it referenced (from ``rfl`` and
  ``rfp``; the same as ``reffrq``), and ``o1_hz`` the carrier's offset from it. Spectra therefore
  open with VnmrJ's referencing, the way Bruker data open with TopSpin's.
* Varian's FIDs are conjugated on reading, to give Bruker's frequency sense.
* The receiver's DC offset is removed, as VnmrJ does with ``dcg='cdc'`` (its default).
* ``lsfid`` (VnmrJ's left shift of the FID; negative values shift right) is applied when the data
  are read, so only a small first-order phase is left, as with Bruker data.
* 2D data: the FIDs of each t1 increment are combined with VnmrJ's own ``f1coef`` into the cosine-
  and sine-modulated pair that the 2D engine calls States data, so gradient (echo-antiecho) and
  States experiments are handled alike. Single-FID experiments (``phase=1``, e.g. gCOSY) are
  magnitude ("qf") data. VnmrJ's F1 zero-order phase ``rp1`` is applied at the same time.
"""
from __future__ import annotations

import re
import warnings
from pathlib import Path

import numpy as np

from nmrproc.data import FID, FID2D, Axis


def is_varian_folder(path) -> bool:
    """True for a Varian experiment folder (contains ``procpar`` and ``fid``)."""
    path = Path(path)
    return path.is_dir() and (path / "procpar").is_file() and (path / "fid").is_file()


def varian_folder(path) -> Path:
    """The ``.fid`` folder for a path that is the folder itself or a file inside it."""
    path = Path(path)
    if path.is_file() and path.name in ("fid", "procpar", "text", "log"):
        path = path.parent
    if not is_varian_folder(path):
        raise FileNotFoundError(f"{path} is not a Varian experiment folder (needs 'procpar' and "
                                "'fid')")
    return path


# ---- procpar ------------------------------------------------------------------------------


def read_procpar(path) -> dict:
    """procpar as {name: [values]}: numbers become floats, strings stay strings."""
    import nmrglue as ng

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw = ng.varian.read_procpar(str(Path(path) / "procpar"))
    out = {}
    for name, entry in raw.items():
        values = entry.get("values", [])
        if str(entry.get("basictype")) == "1":  # real
            try:
                values = [float(v) for v in values]
            except ValueError:
                pass
        out[name] = values
    return out


def _value(p: dict, name: str, default=None):
    values = p.get(name)
    if not values:
        return default
    return values[0]


def _float(p: dict, name: str, default: float = 0.0) -> float:
    try:
        return float(_value(p, name, default))
    except (TypeError, ValueError):
        return default


def nucleus_name(varian_name: str) -> str:
    """Varian's nucleus names ('H1', 'C13', 'F19', 'P31', 'Si29') in the usual form ('1H')."""
    m = re.fullmatch(r"\s*([A-Za-z]+)(\d+)\s*", str(varian_name))
    if not m:
        return str(varian_name).strip()
    letters = m.group(1)
    return f"{m.group(2)}{letters[0].upper()}{letters[1:].lower()}"


def zero_ppm_mhz(carrier_mhz: float, sw_hz: float, rfl: float, rfp: float) -> float:
    """Frequency (MHz) of 0 ppm from VnmrJ's referencing.

    The point ``rfl`` Hz from the right edge of the spectrum has the shift ``rfp`` (Hz); the right
    edge lies sw/2 below the carrier.
    """
    return carrier_mhz + (-sw_hz / 2 + rfl - rfp) * 1e-6


def _axis(carrier_mhz: float, sw_hz: float, rfl: float, rfp: float, nucleus: str) -> Axis:
    zero = zero_ppm_mhz(carrier_mhz, sw_hz, rfl, rfp)
    return Axis(sw_hz=sw_hz, bf_mhz=zero, sfo_mhz=carrier_mhz,
                o1_hz=(carrier_mhz - zero) * 1e6, nucleus=nucleus)


def _f2_axis(p: dict) -> Axis:
    return _axis(_float(p, "sfrq"), _float(p, "sw"), _float(p, "rfl"), _float(p, "rfp"),
                 nucleus_name(_value(p, "tn", "")))


def _f1_axis(p: dict) -> Axis:
    """The indirect dimension: the observe channel when homonuclear, else the decoupler."""
    source = str(_value(p, "refsource1", "") or "").strip().lower()
    if source == "sfrq":
        homonuclear = True
    elif source.startswith("dfrq"):
        homonuclear = False
    else:  # no refsource1: homonuclear when sw1 sits on the observe frequency's reference
        homonuclear = abs(_float(p, "reffrq1", -1.0) - _float(p, "reffrq", -2.0)) < 1e-3
    if homonuclear:
        carrier, nucleus = _float(p, "sfrq"), _value(p, "tn", "")
    elif source == "dfrq2":
        carrier, nucleus = _float(p, "dfrq2"), _value(p, "dn2", "")
    else:
        carrier, nucleus = _float(p, "dfrq"), _value(p, "dn", "")
    axis = _axis(carrier, _float(p, "sw1"), _float(p, "rfl1"), _float(p, "rfp1"),
                 nucleus_name(nucleus))
    if source == "dfrq":
        actual = _second_decoupler_carrier(p)
        if actual is not None:  # VnmrJ's 0 ppm stays; only the carrier moves
            axis = Axis(sw_hz=axis.sw_hz, bf_mhz=axis.bf_mhz, sfo_mhz=actual,
                        o1_hz=(actual - axis.bf_mhz) * 1e6, nucleus=axis.nucleus)
    return axis


def _second_decoupler_carrier(p: dict) -> float | None:
    """The second decoupler's frequency when it, not the first, carried the F1 pulses.

    Some spectrometers (Trent's Inova among them) have the same nucleus on both decoupler
    channels (``dn2`` = ``dn``) and pulse the indirect nucleus on the second. When ``dof2`` was not
    set to match ``dof``, VnmrJ draws F1 from ``dfrq`` and every cross peak is off by the
    difference: ethyl benzoate's HSQC by about 20 ppm. Checked against the 1D 13C spectrum, the
    peaks fall in place with ``dfrq2``. Returns None when the two channels agree or differ in
    nucleus.
    """
    dn, dn2 = str(_value(p, "dn", "") or "").strip(), str(_value(p, "dn2", "") or "").strip()
    dfrq, dfrq2 = _float(p, "dfrq"), _float(p, "dfrq2")
    if not dn or dn != dn2 or dfrq2 <= 0 or abs(dfrq2 - dfrq) < 1e-7:
        return None
    return dfrq2


# ---- fid file -----------------------------------------------------------------------------


def _read_fid_blocks(path) -> np.ndarray:
    """All FIDs in the file, one per row (complex), conjugated to Bruker's frequency sense.

    Varian stores the quadrature channels the other way round from Bruker: without the complex
    conjugate, the Fourier transform used for Bruker data gives a spectrum mirrored about the
    carrier."""
    import nmrglue as ng

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        _dic, data = ng.varian.read_fid(str(Path(path) / "fid"))
    data = np.conj(np.asarray(data, dtype=complex))
    if data.ndim == 1:
        data = data[np.newaxis, :]
    return data.reshape(-1, data.shape[-1])


DC_TAIL_FRACTION = 1 / 16  # the last part of each FID, used to measure its DC offset


def remove_dc(data: np.ndarray, cycle: int = 1) -> np.ndarray:
    """Subtract the receiver's DC offset, measured in the last ``DC_TAIL_FRACTION`` of the FIDs.

    VnmrJ does this when processing (``dcg='cdc'``); without it an uncancelled offset (large in
    the single-scan increments of a gCOSY) makes a spike or a stripe at the carrier. The offset
    is the same in every FID, so with several FIDs (rows) it is averaged over all of them, for
    each of the ``cycle`` FIDs of a t1 increment separately: in short 2D FIDs the tail still
    holds some signal, which averages out over the increments but would make a stripe if each
    FID were corrected on its own.
    """
    data = np.atleast_2d(data)
    n = data.shape[-1]
    tail = max(16, int(n * DC_TAIL_FRACTION))
    if n < 4 * tail:
        return data
    out = data.copy()
    cycle = max(1, min(int(cycle), data.shape[0]))
    for k in range(cycle):
        out[k::cycle] -= data[k::cycle, -tail:].mean()
    return out


def _prepare(blocks: np.ndarray, p: dict, cycle: int = 1) -> np.ndarray:
    """DC correction (unless switched off in VnmrJ) and then VnmrJ's left shift."""
    if str(_value(p, "dcg", "cdc") or "").strip().lower() == "cdc":
        blocks = remove_dc(blocks, cycle)
    return apply_lsfid(blocks, _float(p, "lsfid", 0.0))


def apply_lsfid(data: np.ndarray, lsfid: float) -> np.ndarray:
    """VnmrJ's left shift along the last axis: drop ``lsfid`` points, or for a negative value
    add that many zeros in front (keeping the length)."""
    n = round(float(lsfid))
    if n == 0:
        return data
    out = np.zeros_like(data)
    if n > 0:
        out[..., : data.shape[-1] - n] = data[..., n:]
    else:
        out[..., -n:] = data[..., : data.shape[-1] + n]
    return out


def _title(path: Path) -> str:
    try:
        return (path / "text").read_text(errors="replace").strip()
    except OSError:
        return ""


def _solvent(p: dict) -> str:
    return str(_value(p, "solvent", "") or "").strip()


def _array_names(p: dict) -> list[str]:
    raw = str(_value(p, "array", "") or "")
    return [name for name in re.split(r"[,()\s]+", raw) if name]


def dimensions(path) -> int:
    """1 or 2: a 2D experiment has a second spectral width and more than one increment."""
    p = read_procpar(varian_folder(path))
    ni = int(_float(p, "ni", 1.0) or 1)
    sw1 = _float(p, "sw1", 0.0)
    return 2 if ni > 1 and sw1 > 0 else 1


def load_fid_1d(path) -> FID:
    """Read a 1D Varian experiment (``.fid`` folder)."""
    path = varian_folder(path)
    p = read_procpar(path)
    if dimensions(path) != 1:
        raise ValueError(f"{path} is a 2D data set")
    blocks = _read_fid_blocks(path)
    if blocks.shape[0] > 1:
        arrayed = ", ".join(_array_names(p)) or "an array"
        raise ValueError(f"{path} holds {blocks.shape[0]} FIDs (arrayed over {arrayed}); only "
                         "single 1D spectra can be opened.")
    data = _prepare(blocks, p)[0]
    axis = _f2_axis(p)
    return FID(
        data=data,
        sw_hz=axis.sw_hz,
        bf_mhz=axis.bf_mhz,
        sfo_mhz=axis.sfo_mhz,
        o1_hz=axis.o1_hz,
        nucleus=axis.nucleus,
        solvent=_solvent(p),
        title=_title(path),
        path=str(path),
        pulse_program=str(_value(p, "seqfil", "") or "").strip(),
    )


def f1_coefficients(p: dict, n_fids: int) -> np.ndarray | None:
    """VnmrJ's ``f1coef`` as a (2, n_fids) complex matrix: row 0 makes the cosine-modulated
    (real) t1 component, row 1 the sine-modulated (imaginary) one, from the ``n_fids`` FIDs of one
    increment. None if not given."""
    raw = str(_value(p, "f1coef", "") or "").split()
    try:
        numbers = [float(x) for x in raw]
    except ValueError:
        return None
    if len(numbers) != 4 * n_fids:
        return None
    pairs = np.array(numbers[0::2]) + 1j * np.array(numbers[1::2])
    return pairs.reshape(2, n_fids)


def rotate_f1(cosine: np.ndarray, sine: np.ndarray, degrees: float):
    """Apply a zero-order F1 phase to the (cosine, sine) pair, i.e. multiply the t1 signal
    cosine + i*sine by exp(-i*angle), as ``processing.phase_correct`` does in F2.

    Used for VnmrJ's ``rp1``: Varian's gradient HSQC needs 180 degrees, and with it the cross
    peaks open positive and in absorption, as in VnmrJ.
    """
    angle = np.deg2rad(degrees)
    if abs(np.sin(angle)) < 1e-12 and np.cos(angle) > 0:
        return cosine, sine
    c, s = np.cos(angle), np.sin(angle)
    return cosine * c + sine * s, sine * c - cosine * s


def _phase_cycle_count(p: dict) -> int:
    """Number of FIDs per t1 increment from the ``phase`` parameter (1 for magnitude data)."""
    values = p.get("phase") or [1.0]
    return max(1, len(values))


def load_fid_2d(path) -> FID2D:
    """Read a 2D Varian experiment (``.fid`` folder) as an FID2D."""
    path = varian_folder(path)
    p = read_procpar(path)
    blocks = _read_fid_blocks(path)
    ni = int(_float(p, "ni", 1.0))
    n_phase = _phase_cycle_count(p)
    names = _array_names(p)
    if n_phase > 1 and "phase" not in names:
        n_phase = 1  # 'phase' listed but not arrayed
    others = [name for name in names if name != "phase"]
    if others:
        raise ValueError(f"{path} is arrayed over {', '.join(others)} as well as t1; such data "
                         "cannot be opened.")
    expected = ni * n_phase
    if blocks.shape[0] < expected:  # stopped early: keep the complete increments
        ni = blocks.shape[0] // n_phase
        expected = ni * n_phase
        if ni < 2:
            raise ValueError(f"{path} holds too few increments to process.")
    blocks = _prepare(blocks[:expected], p, cycle=n_phase)
    if names and names[0] != "phase" and n_phase > 1:
        raise ValueError(f"{path}: unexpected array order {names}")
    seqfil = str(_value(p, "seqfil", "") or "").strip()
    common = {"f2": _f2_axis(p), "f1": _f1_axis(p), "pulse_program": seqfil,
              "solvent": _solvent(p), "title": _title(path), "path": str(path)}
    if n_phase == 1:
        return FID2D(data=blocks, encoding="qf", **common)
    # The phase cycle varies fastest: rows are (t1 0, phase 1), (t1 0, phase 2), (t1 1, ...).
    per_increment = blocks.reshape(ni, n_phase, -1)
    coef = f1_coefficients(p, n_phase)
    if coef is None:
        if n_phase != 2:
            raise ValueError(f"{path}: {n_phase} FIDs per increment and no f1coef to combine "
                             "them.")
        coef = np.array([[1, 0], [0, 1]], dtype=complex)  # plain States (hypercomplex)
    cosine = np.einsum("j,kjn->kn", coef[0], per_increment)
    sine = np.einsum("j,kjn->kn", coef[1], per_increment)
    cosine, sine = rotate_f1(cosine, sine, _float(p, "rp1", 0.0))
    rows = np.empty((2 * ni, blocks.shape[1]), dtype=complex)
    rows[0::2], rows[1::2] = cosine, sine
    return FID2D(data=rows, encoding="states", **common)
