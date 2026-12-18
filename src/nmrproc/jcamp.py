"""Reading JCAMP-DX NMR files (``.dx``, ``.jdx``): 1D FIDs and processed 1D spectra.

Written with the files of Nanalysis benchtop spectrometers (NMReady) in mind, which carry
TopSpin-style parameters (``$BF1``, ``$SFO1``, ``$O1``, ``$SWH``); files with only the standard
JCAMP-DX labels (``.OBSERVE FREQUENCY``, ``.SHIFT REFERENCE``) work too.

* An FID (``##DATA TYPE= NMR FID``: real and imaginary pages of an ``NTUPLES`` block) becomes an
  ``FID`` like a Bruker one. If the file records a Bruker digital filter (``$GRPDLY`` or
  ``$DECIM`` and ``$DSPFVS``, as TopSpin exports have), it is removed.
* A processed spectrum (``##DATA TYPE= NMR SPECTRUM``, ``XYDATA``) holds only the real part. It
  is turned back into an FID (the causal inverse Fourier transform, exact for a phased real
  spectrum), so the same window can show, reference, integrate and peak-pick it; the FID is
  marked ``processed=True`` and opens without further line broadening.
"""
from __future__ import annotations

import re
import warnings
from pathlib import Path

import numpy as np

from nmrproc.data import FID

EXTENSIONS = (".dx", ".jdx", ".jcamp", ".jcm")


def is_jcamp_file(path) -> bool:
    """True for a file that looks like JCAMP-DX (by extension, or a ``##TITLE=`` first line)."""
    path = Path(path)
    if not path.is_file():
        return False
    if path.suffix.lower() in EXTENSIONS:
        return True
    try:
        with path.open("rb") as f:
            head = f.read(200).lstrip()
    except OSError:
        return False
    return head.upper().startswith(b"##TITLE=")


def _norm(label: str) -> str:
    """JCAMP-DX label matching ignores case, spaces, dashes, slashes and underscores."""
    return re.sub(r"[\s\-/_]", "", label).upper()


def read_jcamp(path) -> tuple[dict, object]:
    """(parameters, data) from nmrglue's JCAMP-DX reader, with labels normalized (``_norm``)."""
    import nmrglue as ng

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        raw, data = ng.jcampdx.read(str(path))
    params = {}
    for key, value in raw.items():
        if key.startswith("_"):
            continue
        params[_norm(key)] = value[0] if isinstance(value, list) and value else value
    return params, data


def _number(params: dict, *labels: str, default=None):
    for label in labels:
        value = params.get(_norm(label))
        if value is None:
            continue
        text = str(value).split("$$")[0].strip().strip("<>")
        try:
            return float(text.split(",")[0])
        except ValueError:
            continue
    return default


def _text(params: dict, *labels: str) -> str:
    for label in labels:
        value = params.get(_norm(label))
        if value:
            return str(value).split("$$")[0].strip().strip("<>")
    return ""


def nucleus_name(text: str) -> str:
    """'^19F', '19F', 'F19' -> '19F'."""
    text = str(text).strip().lstrip("^")
    m = re.fullmatch(r"(\d+)([A-Za-z]+)", text)
    if m:
        return f"{m.group(1)}{m.group(2)[0].upper()}{m.group(2)[1:].lower()}"
    m = re.fullmatch(r"([A-Za-z]+)(\d+)", text)
    if m:
        return f"{m.group(2)}{m.group(1)[0].upper()}{m.group(1)[1:].lower()}"
    return text


def data_kind(params: dict) -> str:
    """'fid' or 'spectrum', from ``DATA TYPE`` (or the NTUPLES name)."""
    kind = (_text(params, "DATA TYPE") + " " + _text(params, "NTUPLES")).upper()
    if "FID" in kind:
        return "fid"
    if "SPECTRUM" in kind:
        return "spectrum"
    raise ValueError(f"Not an NMR FID or spectrum (DATA TYPE = {kind.strip()!r}).")


def _frequencies(params: dict, observe_mhz: float, sw_hz: float) -> tuple[float, float, float]:
    """(bf_mhz, sfo_mhz, o1_hz): the frequency of 0 ppm, the carrier, and their difference.

    TopSpin-style labels are used when present ($BF1 and $SF: the 0 ppm frequency is SF;
    $SFO1 or $O1: the carrier). Otherwise the carrier is the observe frequency and
    ``.SHIFT REFERENCE`` (``…, point, ppm``) or ``$O1P`` places the scale.
    """
    sfo = _number(params, "$SFO1", default=observe_mhz)
    bf1 = _number(params, "$BF1")
    sf = _number(params, "$SF")
    zero = sf or bf1
    o1 = _number(params, "$O1")
    if zero and o1 is not None:
        return zero, zero + o1 * 1e-6, o1
    if zero:
        return zero, sfo, (sfo - zero) * 1e6
    o1p = _number(params, "$O1P")
    if o1p is not None:  # carrier shift in ppm
        zero = sfo / (1 + o1p * 1e-6)
        return zero, sfo, (sfo - zero) * 1e6
    return sfo, sfo, 0.0


def _remove_bruker_filter(params: dict, data: np.ndarray) -> np.ndarray:
    import nmrglue as ng

    grpdly = _number(params, "$GRPDLY")
    decim = _number(params, "$DECIM")
    dspfvs = _number(params, "$DSPFVS")
    if not ((grpdly and grpdly > 0) or (decim and dspfvs)):
        return data
    acqus = {"GRPDLY": grpdly if grpdly is not None else -1,
             "DECIM": decim or 1, "DSPFVS": dspfvs or 0}
    return ng.bruker.remove_digital_filter({"acqus": acqus}, data)


def _fid_from_ntuples(params: dict, data) -> tuple[np.ndarray, float]:
    """(complex FID, dwell time in s) from the real and imaginary pages."""
    if not isinstance(data, list) or len(data) < 2:
        raise ValueError("The FID needs both a real and an imaginary page.")
    real, imag = (np.asarray(page, dtype=float) for page in data[:2])
    n = min(len(real), len(imag))
    fid = real[:n] + 1j * imag[:n]
    dwell = _number(params, "DELTAX")
    if not dwell:  # (X++(R..R)): X counts points and its FACTOR is the dwell time
        dwell = _number(params, "FACTOR")
    if not dwell:
        first = _number(params, "FIRST")
        last = _number(params, "LAST")
        if first is not None and last is not None and n > 1:
            dwell = (last - first) / (n - 1)
    if not dwell:
        swh = _number(params, "$SWH")
        dwell = 1.0 / swh if swh else None
    if not dwell or dwell <= 0:
        raise ValueError("The file does not give the dwell time (or spectral width) of the FID.")
    return fid, float(dwell)


def fid_from_real_spectrum(real: np.ndarray) -> np.ndarray:
    """The FID whose Fourier transform (``processing.fourier_transform``) has this real part and
    the matching (Hilbert) imaginary part: half as many points as the spectrum.

    Exact for a phased spectrum of a causal FID; the first point is kept as is, the rest
    doubled, as the inverse transform of the real part alone splits the signal evenly between
    the first half (positive times) and its mirror image.
    """
    real = np.asarray(real, dtype=float)
    n = len(real)
    shifted = np.fft.ifftshift(np.roll(real, -1)[::-1])  # undo fourier_transform's ordering
    full = np.fft.ifft(shifted)
    half = n // 2
    fid = 2.0 * full[:half]
    fid[0] = full[0]
    return fid


def _spectrum_points(params: dict, data) -> tuple[np.ndarray, np.ndarray]:
    """(x, y) of an XYDATA spectrum, x in the file's own units."""
    y = np.asarray(data if not isinstance(data, list) else data[0], dtype=float)
    n = len(y)
    first = _number(params, "FIRSTX")
    last = _number(params, "LASTX")
    if first is None or last is None:
        raise ValueError("The spectrum has no FIRSTX / LASTX.")
    return np.linspace(first, last, n), y


def load_fid_1d(path) -> FID:
    """Read a JCAMP-DX file (FID or processed spectrum) as an ``FID``."""
    path = Path(path)
    params, data = read_jcamp(path)
    kind = data_kind(params)
    nucleus = nucleus_name(_text(params, ".OBSERVE NUCLEUS", "$NUC1", "$SPECTYP"))
    observe = _number(params, ".OBSERVE FREQUENCY", "$SFO1", "$BF1")
    if not observe:
        raise ValueError(f"{path.name} does not give the observe frequency.")
    title = _text(params, "TITLE")
    common = {"nucleus": nucleus, "solvent": _text(params, ".SOLVENT NAME", "$SOLVENT"),
              "title": title, "path": str(path),
              "pulse_program": _text(params, "$PULPROG", ".PULSE SEQUENCE")}
    if kind == "fid":
        fid, dwell = _fid_from_ntuples(params, data)
        fid = _remove_bruker_filter(params, fid)
        sw_hz = 1.0 / dwell
        bf, sfo, o1 = _frequencies(params, observe, sw_hz)
        return FID(data=fid, sw_hz=sw_hz, bf_mhz=bf, sfo_mhz=sfo, o1_hz=o1, **common)

    x, y = _spectrum_points(params, data)
    units = _text(params, "XUNITS").upper()
    bf, _sfo, _o1 = _frequencies(params, observe, 0.0)
    if units == "PPM":
        x_hz = x * bf
    elif units in ("HZ", ""):
        x_hz = x
    else:
        raise ValueError(f"Unknown x units {units!r} (expected HZ or PPM).")
    if x_hz[0] < x_hz[-1]:  # stored low to high: turn round to highest first
        x_hz, y = x_hz[::-1], y[::-1]
    n = len(y)
    step = (x_hz[0] - x_hz[-1]) / (n - 1)
    sw_hz = step * n
    # fourier_transform puts the carrier at index n // 2 (counting from the left, highest first)
    centre_hz = x_hz[0] - (n // 2) * step
    return FID(data=fid_from_real_spectrum(y), sw_hz=sw_hz, bf_mhz=bf,
               sfo_mhz=bf + centre_hz * 1e-6, o1_hz=centre_hz, processed=True, **common)


def processing_parameters(path) -> dict | None:
    """TopSpin-style processing parameters stored in the file (WDW, LB, GB, SSB, SF), or None.

    Nanalysis FIDs carry these, so a file opens with the line broadening used on the
    instrument, as Bruker data open with TopSpin's.
    """
    try:
        params, _ = read_jcamp(path)
    except Exception:  # noqa: BLE001 - any problem: no parameters
        return None
    out = {}
    for name in ("WDW", "LB", "GB", "SSB", "SF"):
        value = _number(params, f"${name}")
        if value is not None:
            out[name] = value
    return out or None
