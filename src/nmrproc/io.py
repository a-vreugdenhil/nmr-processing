"""Reading Bruker data (1D and 2D)."""
from __future__ import annotations

import warnings
from pathlib import Path

import nmrglue as ng
import numpy as np

from nmrproc.data import FID, FID2D, Axis, Spectrum, Spectrum2D
from nmrproc.processing import ppm_axis
from nmrproc.processing2d import encoding_from_parameters


def _read(path):
    # nmrglue warns when the pulse program text cannot be located; this is harmless for us.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return ng.bruker.read(str(path))


def load_bruker(path):
    """Load a Bruker experiment directory (the folder containing fid/ser).

    Returns (dic, data) with the digital filter removed for 1D data.
    """
    path = Path(path)
    dic, data = _read(path)
    data = ng.bruker.remove_digital_filter(dic, data)
    return dic, data


def load_fid_1d(path) -> FID:
    """Load a 1D Bruker experiment folder as an FID with its acquisition parameters."""
    path = Path(path)
    dic, data = load_bruker(path)
    if data.ndim != 1:
        raise ValueError(f"{path} is not a 1D data set (data has {data.ndim} dimensions)")
    acqus = dic["acqus"]
    return FID(
        data=data,
        sw_hz=float(acqus["SW_h"]),
        bf_mhz=float(acqus["BF1"]),
        sfo_mhz=float(acqus["SFO1"]),
        o1_hz=float(acqus["O1"]),
        nucleus=str(acqus.get("NUC1", "")).strip("<>"),
        solvent=str(acqus.get("SOLVENT", "")).strip("<>"),
        title=_read_title(path),
        path=str(path),
        pulse_program=str(acqus.get("PULPROG", "")).strip("<>"),
    )


def _read_title(path: Path, procno: int = 1) -> str:
    title_file = path / "pdata" / str(procno) / "title"
    try:
        return title_file.read_text(errors="replace").strip()
    except OSError:
        return ""


def read_proc_params(path, procno: int = 1) -> dict:
    """Return TopSpin's processing parameters (procs) for a processed data set as a dict.

    Useful keys: LB, SI, PHC0, PHC1, WDW, OFFSET, SF.
    """
    pdic, _ = _read_pdata(Path(path) / "pdata" / str(procno))
    return pdic["procs"]


def read_procs_file(path, procno: int = 1) -> dict | None:
    """TopSpin's processing parameters (procs) only, without reading the processed spectrum.

    Returns None when the data set has never been processed in TopSpin (no procs file) or the
    file cannot be read, so callers can simply fall back to their own defaults.
    """
    procs = Path(path) / "pdata" / str(procno) / "procs"
    if not procs.is_file():
        return None
    try:
        return ng.bruker.read_jcamp(str(procs))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def read_proc2s_file(path, procno: int = 1) -> dict | None:
    """TopSpin's F1 processing parameters (proc2s) of a 2D data set, or None if absent."""
    proc2s = Path(path) / "pdata" / str(procno) / "proc2s"
    if not proc2s.is_file():
        return None
    try:
        return ng.bruker.read_jcamp(str(proc2s))
    except (OSError, ValueError, UnicodeDecodeError):
        return None


def topspin_reference_ppm(params: dict | None, bf_mhz: float) -> float:
    """The referencing TopSpin applied to one dimension, as a ppm shift of our axis.

    SR = SF - BF1 (Hz) is where TopSpin put 0 ppm; data never referenced there have SF = BF1
    and give 0. Uses SR rather than OFFSET because OFFSET also moves with TopSpin's plot region.
    """
    if not params:
        return 0.0
    try:
        sf = float(params.get("SF", 0.0))
    except (TypeError, ValueError):
        return 0.0
    sr_hz = (sf - bf_mhz) * 1e6 if sf > 0 else 0.0
    return -sr_hz / bf_mhz if abs(sr_hz) > 0.01 else 0.0


def _read_pdata(pdata_dir):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        return ng.bruker.read_pdata(str(pdata_dir))


def load_processed_1d(path, procno: int = 1) -> Spectrum:
    """Load the spectrum TopSpin already processed (real part only), e.g. for validation."""
    path = Path(path)
    pdic, data = _read_pdata(path / "pdata" / str(procno))
    procs = pdic["procs"]
    acqus = ng.bruker.read_jcamp(str(path / "acqus"))
    sw_hz = float(procs["SW_p"])
    sf_mhz = float(procs["SF"])
    n = len(data)
    # OFFSET is the shift (ppm) of the left-most point; points are evenly spaced across SW.
    ppm = ppm_axis(n, sw_hz, sf_mhz, float(procs["OFFSET"]))
    return Spectrum(
        data=np.asarray(data, dtype=complex),
        ppm=ppm,
        sw_hz=sw_hz,
        sf_mhz=sf_mhz,
        nucleus=str(acqus.get("NUC1", "")).strip("<>"),
        info={"procno": procno, "source": "TopSpin"},
    )



def dimensions(path) -> int:
    """Number of dimensions of a Bruker experiment folder: 1 (fid) or 2 (ser with acqu2s)."""
    path = Path(path)
    if (path / "ser").exists() and (path / "acqu2s").exists():
        return 2
    if (path / "fid").exists():
        return 1
    raise FileNotFoundError(f"{path} contains neither a fid nor a ser file")


def _axis(acq: dict) -> Axis:
    return Axis(sw_hz=float(acq["SW_h"]), bf_mhz=float(acq["BF1"]), sfo_mhz=float(acq["SFO1"]),
                o1_hz=float(acq["O1"]), nucleus=str(acq.get("NUC1", "")).strip("<>"))


def load_fid_2d(path) -> FID2D:
    """Load a 2D Bruker experiment folder (ser file) with its acquisition parameters."""
    path = Path(path)
    dic, data = load_bruker(path)
    if data.ndim != 2:
        raise ValueError(f"{path} is not a 2D data set (data has {data.ndim} dimensions)")
    acqus, acqu2s = dic["acqus"], dic["acqu2s"]
    mc2 = None
    proc2s = path / "pdata" / "1" / "proc2s"
    if proc2s.exists():
        mc2 = ng.bruker.read_jcamp(str(proc2s)).get("MC2")
    rows = int(acqu2s.get("TD", data.shape[0]))
    return FID2D(
        data=np.asarray(data[:rows], dtype=complex),  # drop any rows beyond TD1
        f2=_axis(acqus),
        f1=_axis(acqu2s),
        encoding=encoding_from_parameters(acqu2s.get("FnMODE", 0), mc2),
        pulse_program=str(acqus.get("PULPROG", "")).strip("<>"),
        solvent=str(acqus.get("SOLVENT", "")).strip("<>"),
        title=_read_title(path),
        path=str(path),
    )


def read_proc_params_2d(path, procno: int = 1) -> tuple[dict, dict]:
    """TopSpin's processing parameters for a 2D data set: (procs for F2, proc2s for F1)."""
    pdic, _ = _read_pdata(Path(path) / "pdata" / str(procno))
    return pdic["procs"], pdic["proc2s"]


def load_processed_2d(path, procno: int = 1) -> Spectrum2D:
    """Load TopSpin's own processed 2D spectrum (2rr), e.g. for validation."""
    path = Path(path)
    pdic, data = _read_pdata(path / "pdata" / str(procno))
    procs, proc2s = pdic["procs"], pdic["proc2s"]
    fid = load_fid_2d(path)
    si1, si2 = data.shape
    return Spectrum2D(
        data=np.asarray(data, dtype=float),
        ppm_f1=ppm_axis(si1, float(proc2s["SW_p"]), float(proc2s["SF"]), float(proc2s["OFFSET"])),
        ppm_f2=ppm_axis(si2, float(procs["SW_p"]), float(procs["SF"]), float(procs["OFFSET"])),
        f1=fid.f1,
        f2=fid.f2,
        magnitude=fid.encoding == "qf",
        info={"procno": procno, "source": "TopSpin"},
    )
