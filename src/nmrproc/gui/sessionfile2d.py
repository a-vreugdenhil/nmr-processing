"""Saving and reopening a 2D session (same ``.nmrproc`` file type as 1D; no Qt, so testable).

A 2D session records the processing settings, referencing, picked cross peaks and display
choices (contour levels, the spectra along the axes, the view), plus where the data live.
Files are written with ``version: 2`` and ``dimensions: 2``, so the 1D-only beta refuses them
with a "newer version" message instead of failing in a confusing way.
"""
from __future__ import annotations

import json
import os
from dataclasses import fields
from pathlib import Path

from nmrproc.gui.session2d import Session2D
from nmrproc.gui.sessionfile import (
    FORMAT,
    VERSION_2D,
    SessionFileError,
    _number,
    _program_version,
    _relative_path,
)
from nmrproc.peaks2d import Peak2D
from nmrproc.processing import WINDOWS
from nmrproc.processing2d import DimSettings, Settings2D

TRACE_KEYWORDS = ("projection", "none")


def _path_entry(folder, session_path: Path) -> dict:
    folder = Path(folder).resolve()
    return {"path": str(folder), "relative": _relative_path(folder, session_path)}


def save_session_2d(session: Session2D, path, display: dict | None = None) -> None:
    """Write a 2D session to ``path`` atomically.

    ``display`` (from the window) may hold ``lowest_level``, ``levels``, ``positive``,
    ``negative``, ``view`` ({"xlim": [...], "ylim": [...]}) and ``traces``
    ({"f2": "projection" | "none" | folder, "f1": ...}); trace folders are stored with a path
    relative to the session file as well, like the data folder.
    """
    if session.data_path is None:
        raise ValueError("There is no data set loaded to save a session for.")
    path = Path(path)
    display = dict(display or {})
    traces = {}
    for dim, choice in (display.pop("traces", None) or {}).items():
        traces[dim] = choice if choice in TRACE_KEYWORDS else _path_entry(choice, path)
    payload = {
        "format": FORMAT,
        "version": VERSION_2D,
        "dimensions": 2,
        "program_version": _program_version(),
        "data_path": str(session.data_path),
        "data_path_relative": _relative_path(session.data_path, path),
        **session.snapshot(),
        "display": {**display, "traces": traces},
    }
    temporary = path.with_name(path.name + ".tmp")
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def _checked_dim(saved, name: str) -> DimSettings:
    if not isinstance(saved, dict):
        raise SessionFileError(f"The session file's {name} settings are not in the expected form.")
    dim = DimSettings()
    window = saved.get("window", dim.window)
    if window not in WINDOWS:
        raise SessionFileError(f"The session file uses an unknown window function '{window}'.")
    dim.window = window
    dim.lb_hz = _number(saved.get("lb_hz", dim.lb_hz), f"{name} lb_hz", low=-50.0, high=50.0)
    dim.gb = _number(saved.get("gb", dim.gb), f"{name} gb", low=1e-6, high=1.0)
    dim.ssb = _number(saved.get("ssb", dim.ssb), f"{name} ssb", low=0.0, high=16.0)
    si = _number(saved.get("si", dim.si), f"{name} si", low=16, high=65536, integer=True)
    if si & (si - 1):
        raise SessionFileError(f"The session file has an invalid value for '{name} si'.")
    dim.si = si
    dim.p0 = _number(saved.get("p0", 0.0), f"{name} p0")
    dim.p1 = _number(saved.get("p1", 0.0), f"{name} p1")
    if window == "gaussian" and dim.lb_hz >= 0:
        raise SessionFileError("The session file asks for a Gaussian window with a "
                               "non-negative line broadening, which is not valid.")
    return dim


def _checked_settings(saved) -> Settings2D:
    if not isinstance(saved, dict):
        raise SessionFileError("The session file's settings are not in the expected form.")
    settings = Settings2D(f2=_checked_dim(saved.get("f2", {}), "F2"),
                          f1=_checked_dim(saved.get("f1", {}), "F1"))
    for field in fields(Settings2D):
        if field.name in ("f2", "f1") or field.name not in saved:
            continue
        value = saved[field.name]
        if isinstance(getattr(settings, field.name), bool):
            if not isinstance(value, bool):
                raise SessionFileError(f"The session file has an invalid value for "
                                       f"'{field.name}'.")
        else:
            value = _number(value, field.name, low=1, high=256, integer=True)
        setattr(settings, field.name, value)
    return settings


def _checked_peaks(saved) -> list[Peak2D]:
    if not isinstance(saved, list):
        raise SessionFileError("The session file's cross peaks are not in the expected form.")
    peaks = []
    for item in saved:
        if not isinstance(item, dict):
            raise SessionFileError("A cross peak in the session file is not valid.")
        peaks.append(Peak2D(_number(item.get("ppm_f2"), "ppm_f2"),
                            _number(item.get("ppm_f1"), "ppm_f1"),
                            _number(item.get("height", 0.0), "height")))
    return peaks


def resolve_trace(entry, session_path) -> str | None:
    """A saved trace choice as the window uses it: 'projection', 'none' or an existing folder
    (relative to the session file first, then the saved full path); None if the folder is gone.
    """
    if entry in TRACE_KEYWORDS:
        return entry
    if not isinstance(entry, dict):
        return None
    candidates = []
    if isinstance(entry.get("relative"), str) and entry["relative"]:
        candidates.append((Path(session_path).resolve().parent / entry["relative"]).resolve())
    if isinstance(entry.get("path"), str) and entry["path"]:
        candidates.append(Path(entry["path"]))
    for candidate in candidates:
        if candidate.exists():  # a folder, or a JCAMP-DX file
            return str(candidate)
    return None


def checked_display(data: dict) -> dict:
    """The display part of a 2D session, checked; missing items are simply left out."""
    saved = data.get("display", {})
    if not isinstance(saved, dict):
        raise SessionFileError("The session file's display settings are not in the expected "
                               "form.")
    display = {}
    if "lowest_level" in saved:
        display["lowest_level"] = _number(saved["lowest_level"], "lowest_level", low=0.001,
                                          high=100.0)
    if "levels" in saved:
        display["levels"] = _number(saved["levels"], "levels", low=1, high=30, integer=True)
    for key in ("positive", "negative", "crosshair"):
        if key in saved:
            if not isinstance(saved[key], bool):
                raise SessionFileError(f"The session file has an invalid value for '{key}'.")
            display[key] = saved[key]
    view = saved.get("view")
    if isinstance(view, dict):
        limits = {}
        for key in ("xlim", "ylim"):
            pair = view.get(key)
            if isinstance(pair, list) and len(pair) == 2:
                limits[key] = [_number(pair[0], key), _number(pair[1], key)]
        if len(limits) == 2:
            display["view"] = limits
    traces = saved.get("traces", {})
    if isinstance(traces, dict):
        display["traces"] = {dim: traces[dim] for dim in ("f2", "f1") if dim in traces}
    return display


def apply_session_2d(session: Session2D, data: dict) -> dict:
    """Put a saved 2D session's settings, referencing and cross peaks into a loaded session.

    Everything is checked before anything changes, so a bad file leaves the session as it was.
    Returns the checked display settings for the window to apply.
    """
    if not session.loaded:
        raise ValueError("Load the data set before applying a session to it.")
    settings = _checked_settings(data.get("settings", {}))
    reference_f2 = _number(data.get("reference_f2", 0.0), "reference_f2")
    reference_f1 = _number(data.get("reference_f1", 0.0), "reference_f1")
    skip_diagonal = data.get("skip_diagonal", True)
    if not isinstance(skip_diagonal, bool):
        raise SessionFileError("The session file has an invalid value for 'skip_diagonal'.")
    peaks = _checked_peaks(data.get("peaks", []))
    display = checked_display(data)
    session.settings = settings
    session.reference_f2, session.reference_f1 = reference_f2, reference_f1
    session.skip_diagonal = skip_diagonal
    session.peaks = peaks
    session._sort_peaks()
    return display
