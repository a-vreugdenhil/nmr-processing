<img src="packaging/icons/nmrproc.png" alt="ExcaliNMR icon" width="96" align="right">

# ExcaliNMR

A simple, cross-platform (Windows + macOS) program for processing 1D and 2D NMR data from
Bruker and Varian / Agilent spectrometers (and 1D JCAMP-DX files, such as those from Nanalysis
benchtop instruments), intended as a lightweight replacement for SpinWorks for undergraduate
use.

The name nods to Trent University's Excalibur; the icon is a sword whose blade is an NMR
peak. The program was called nmrproc in its first betas, and the Python package, the
`python -m nmrproc` command and saved `.nmrproc` session files keep that name.

**Scope:** loading, apodization, zero filling, Fourier transform, phasing, baseline
correction, referencing, peak picking/integration. No spectral simulation and no advanced
multi-dimensional experiments.

**Status:** beta. 1D processing (window functions, zero filling, Fourier transform, phasing,
baseline correction, referencing, peak picking, integration, J couplings) and 2D processing
(COSY, HSQC, HMBC, NOESY, ROESY) are in place and checked against TopSpin on real data, with
sessions, CSV and image export. Several 1D spectra can be open at once, each in its own
window (Window menu: arrange stacked or side by side, link the zoom). What each tester version
added: [CHANGELOG.md](CHANGELOG.md).

## Installing (beta)

Installers for Windows and macOS (14 Sonoma or newer) need no Python. During the beta they
are shared with testers directly; public versions will be on the
[Releases page](https://github.com/a-vreugdenhil/nmr-processing/releases). To build them
yourself: Actions > Build installers > Run workflow. The beta is not yet signed, so see
[docs/INSTALL.md](docs/INSTALL.md) (also as a
[PDF](docs/ExcaliNMR-install-guide.pdf)) for the one-time first-launch steps. Report problems with *Help > Report a problem* in the program.
New users: the two-page [quick user guide](docs/ExcaliNMR-1d-user-guide.pdf) covers opening,
phasing, peak picking, integration and J-coupling measurement; the two-page
[2D quick user guide](docs/ExcaliNMR-2d-user-guide.pdf) covers COSY, HSQC, HMBC and NOESY spectra.

## Development setup

```
git clone https://github.com/a-vreugdenhil/nmr-processing.git
cd nmr-processing
python -m venv .venv
# Windows:  .venv\Scripts\activate
# macOS:    source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## Running the program

```
python -m nmrproc                      # then File > Open (or drag an experiment folder onto the window)
python -m nmrproc testdata/dppe-31P/10 # or open a data set directly
```

Choose the Bruker *experiment* folder, the one that directly contains `fid` and `acqus`, or a
Varian experiment folder (its name ends in `.fid`; it contains `fid` and `procpar`). JCAMP-DX
files (`.dx`, `.jdx`: an FID, or a spectrum already processed on the instrument) open with
File > Open JCAMP-DX file, or by dragging the file onto the window.

Data processed in TopSpin open with TopSpin's referencing and line broadening; Varian data
with the referencing set in VnmrJ.

**Process tab:** window function (none, exponential, Gaussian resolution enhancement, sine
bell, squared sine bell; a short explanation is shown for each), zero filling, manual and
automatic phasing (while you adjust the phase, a dotted red line marks the pivot for
first-order phase; tick "Click spectrum to set pivot" and click a peak to move it), and baseline
correction ("Smooth curve" follows rolling baselines and broad humps, as in many 19F spectra;
"Polynomial" fits one curve across the spectrum). For JMOD, APT, DEPT and INEPT spectra,
"Mixed-sign peaks" keeps negative peaks negative when phasing automatically (switched on by
itself for those pulse programs), and "Flip 180°" turns a spectrum upside down. "Fit height to
visible region" rescales the plot after every zoom or pan.

**Analyze tab:**
- *Chemical-shift reference:* click a peak and choose a standard (for example CDCl3 at 7.26 ppm)
  or type a shift. Integration ranges move with the peaks.
- *Peaks:* labels with an adjustable signal-to-noise threshold.
- *Integrals:* "Draw integrals", then drag across a peak or multiplet to add a range, drag a
  range's edge to adjust it, or click inside a range to select it. "Suggest ranges" proposes
  ranges automatically, using its own signal-to-noise threshold (raise it to skip small
  impurity peaks). Select a row and set it to a known value (for example 3.00 for a CH3)
  to calibrate the others. "Show integrals" hides or shows the integral curves; the shaded
  range boxes appear only while "Draw integrals" is on.
- *J coupling:* "Measure J" then click two lines: the splitting is listed in Hz and drawn on the
  spectrum (labels can be hidden). "Analyse multiplet" then drag across one multiplet: its lines
  and spacings are listed, and simple first-order patterns (d, t, q, quintet, sextet, septet,
  dd) are recognised with their J values. The digital resolution (Hz per point) is shown as a
  guide to precision.

A yellow banner above the plot shows which click mode is active (pivot, reference, integrate,
J or multiplet); press Esc to leave it. Starting a mode switches off the toolbar's zoom/pan
tool, which would otherwise swallow the clicks.

**Several spectra at once:** File > New window (Ctrl+N) opens another window; each has its own
spectrum, settings, integrals and session. The Window menu switches between windows, arranges
the 1D windows stacked (to compare spectra on one ppm scale) or side by side, and "Link zoom"
makes windows showing the same nucleus follow each other's zoom. File > Close window (Ctrl+W)
closes one; File > Quit closes them all, asking about any unsaved work. A file opened from the
Finder or the command line goes to an empty or new window, never over work already open.

**2D spectra:** choosing a 2D experiment folder (Bruker, or a Varian 2D `.fid`) opens it in a
2D window of its own, leaving the 1D window as it was. COSY and HMBC are shown in magnitude
mode; HSQC (also edited, CH2 negative), NOESY and ROESY are phase-sensitive and phased
automatically ("Flip 180°" if an edited HSQC opens upside down). The 2D window has contour
levels, 1D spectra along the axes (other experiments of the same sample), referencing in both
dimensions, a crosshair (X), row and column slices for phasing, cross-peak picking with CSV
export, image export and 2D sessions. See the
[2D quick user guide](docs/ExcaliNMR-2d-user-guide.pdf).

## Saving your work

- **Save session / Open session** (File menu, Ctrl+S): a session file (`.nmrproc`) records your
  processing choices, chemical-shift reference, integrals, J couplings and zoom, and where the
  data folder (or JCAMP-DX file) is. It does not contain the data. Reopening it restores everything, and you can also double-click
  it in the file dialog, drag it onto the window, or run `python -m nmrproc my_lab.nmrproc`.
  Keep the session file and the data folder together (for example both in one folder): the
  session finds its data relative to its own location, so the folder can be moved or copied to
  another computer. If the data cannot be found, the program asks you to locate the folder.
- **Export processed spectrum (CSV):** ppm and intensity of the spectrum as currently processed,
  for plotting in Excel, Origin or Python. Peak lists, integrals and J couplings can be exported
  too.
- **Export image** (File menu, Ctrl+E): the plot as shown, as TIFF, PNG, PDF or SVG, at 150, 300
  or 600 dpi (or another resolution) and a chosen size; white background, without the controls.
- A `*` in the window title means there are unsaved changes; closing the window or opening other
  data then asks whether to save them first.
- Session files are plain text (JSON), so they are safe to keep in version control or email.
  A damaged or newer-format file is reported with a message and never disturbs the work you
  have open.

Zoom and pan with the toolbar; Home shows the whole spectrum again.

## Quick example

```python
from nmrproc.baseline import correct_baseline
from nmrproc.integration import find_integral_regions, integrate, normalize_integrals
from nmrproc.io import load_fid_1d
from nmrproc.peaks import pick_peaks
from nmrproc.phasing import auto_phase
from nmrproc.processing import phase_spectrum, process_1d

fid = load_fid_1d("testdata/triphenylphosphine-1H/10")
spec = process_1d(fid, lb_hz=0.3, si=65536)          # apodize, zero fill, FT
p0, p1 = auto_phase(spec)                            # automatic phasing (refine by hand if needed)
spec = correct_baseline(phase_spectrum(spec, p0, p1))

peaks = pick_peaks(spec)                             # list of Peak(ppm, hz, height, ...)
regions = find_integral_regions(spec)                # suggested integration ranges
integrals = normalize_integrals(integrate(spec, regions), which=0, value=1.0)
```

Phase angles use TopSpin's PHC0/PHC1 convention, so values from TopSpin can be passed straight
to `process_1d(..., p0=..., p1=...)`.

## Layout

- `src/nmrproc/data.py` – plain containers (`FID`, `Spectrum`, `FID2D`, `Spectrum2D`)
- `src/nmrproc/io.py` – reading data: picks the reader for a Bruker folder, a Varian folder or a
  JCAMP-DX file (`data_format`); Bruker reading and TopSpin's processed data
- `src/nmrproc/varian.py` – reading Varian / Agilent (VnmrJ) data, 1D and 2D
- `src/nmrproc/jcamp.py` – reading JCAMP-DX files (1D FIDs and processed spectra)
- `src/nmrproc/processing.py` – window functions, zero filling, FT, phasing, referencing (pure numpy)
- `src/nmrproc/phasing.py` – automatic phase correction (ACME)
- `src/nmrproc/baseline.py` – baseline correction and noise estimation
- `src/nmrproc/peaks.py` – peak picking
- `src/nmrproc/integration.py` – integration ranges, integrals, integral curves
- `src/nmrproc/coupling.py` – J-coupling measurement and first-order multiplet analysis
- `src/nmrproc/export.py` – CSV export of peaks, integrals, J couplings and spectra
- `src/nmrproc/processing2d.py` – 2D processing (F2, F1 combination, linear prediction, F1,
  automatic phase); `peaks2d.py` – 2D cross-peak picking
- `src/nmrproc/anonymize.py` – removes user, computer and sample names from Bruker test data
- `src/nmrproc/gui/` – user interface, kept separate from the processing code: `session.py`
  and `session2d.py` (settings and pipeline, no Qt), `sessionfile.py` and `sessionfile2d.py`
  (save/reopen sessions, no Qt), `main_window.py` (1D window), `window2d.py` (2D window),
  `windows.py` (several windows: Window menu, Quit, linked zoom), `image_export.py`,
  `toolbar.py`, `widgets.py`, `app.py` (start-up, splash screen, `--self-test`), `support.py`
  (error log, version, help links)
- `packaging/` – installer recipes (PyInstaller, Inno Setup for Windows, macOS disk image)
  and the app icon; built by `.github/workflows/release.yml`
- `packaging/branding/` – SVG masters of the icon, mark and splash screen (Trent Green
  `#003e2d` and white); `python packaging/make_icons.py` rebuilds every icon and splash image
- `docs/INSTALL.md` – installation guide for testers; `docs/ExcaliNMR-install-guide.pdf` is the
  same as a PDF, rebuilt with `python docs/make_install_guide.py`
- `docs/ExcaliNMR-1d-user-guide.pdf` – quick user guide; rebuild it with
  `python docs/make_user_guide.py` after changing the program
- `docs/ExcaliNMR-2d-user-guide.pdf` – 2D quick user guide; rebuild it with
  `python docs/make_user_guide_2d.py` after changing the 2D window
- `tests/` – automated tests (run on Windows, macOS, and Linux in CI)
- `testdata/` – real, anonymized Bruker data sets used to check results against TopSpin: 1H
  (triphenylphosphine), 31P (dppe), 19F (PFOA/TFE), a glycan (1H, 13C JMOD, COSY, edited
  HSQC) and dimethylphenylsilanol (1H, 29Si INEPT, NOESY). Varian and JCAMP-DX reading is
  tested with synthetic files (`tests/test_varian_jcamp.py`); further real data are kept out
  of the repository (set `NMRPROC_EXTRA_TESTDATA` to check against them locally).

## Conventions

Spectra are ordered like TopSpin (highest ppm first), and phase angles use TopSpin's
PHC0/PHC1 convention, so results can be compared directly with Bruker's own processing.

## Test data and privacy

TopSpin records the operating-system account, the computer name and the data folder names (user
group and sample) inside every data set. Before adding Bruker data to `testdata/`, remove them
(the tool handles Bruker data only; Varian and JCAMP-DX files would need checking by hand):

```
python -m nmrproc.anonymize testdata --dry-run    # see what would change (names are masked)
python -m nmrproc.anonymize testdata              # rewrite the text files in place
```

Names are replaced by neutral placeholders (`user`, `instrument`, `sample`); the numerical data
files are never touched, so results are identical. Read the warnings it prints: it cannot edit
binary files or rename folders, and it reports anything of that kind it finds. If a name is not
in the headers (for example in a title), add `--also "the name"`. A test fails if `testdata/`
contains un-anonymized data, so this cannot slip through unnoticed. Note that TopSpin's own
audit-trail integrity check will report anonymized copies as modified, which is expected.

Also avoid committing session files that contain a full path (`data_path`); the tool clears it.

## Cross-platform rules

Use `pathlib` for all paths, no Windows-only libraries, no hard-coded path separators.

## License

Copyright (C) 2026 A. Vreugdenhil.

ExcaliNMR is free software: you can redistribute it and/or modify it under the terms of the
GNU General Public License as published by the Free Software Foundation, either version 3 of
the License, or (at your option) any later version. It is distributed in the hope that it will
be useful, but WITHOUT ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or
FITNESS FOR A PARTICULAR PURPOSE. See `LICENSE` for the full text.

In short: anyone may use, study, share and modify ExcaliNMR, but anyone who distributes it, or a
modified version, must do so under the same license, with the source code and with the
copyright notices kept. Copies released before 14 December 2026 (including the 0.1.0b1 and
0.1.0b2 betas) were released under the MIT License.
